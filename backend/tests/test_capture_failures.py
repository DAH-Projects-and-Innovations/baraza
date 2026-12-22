"""A failed capture says why, and a failed start does not leave an unknown bot in the meeting."""

from typing import ClassVar, cast

import httpx
import pytest
import respx
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_sprint3_flow import REQUEST, RecordingQueue, flow  # noqa: F401

from baraza.adapters.base import CaptureStatus
from baraza.adapters.fake import FakeCaptureAdapter
from baraza.adapters.vexa import VexaAdapter
from baraza.api.dependencies import get_capture_adapter
from baraza.config import Settings
from baraza.core.capture_failures import FailureKind, classify, failure_message
from baraza.storage.sql import SqlMeetingStore
from baraza.vexa.client import BotResponse, VexaClient

Flow = tuple[TestClient, SqlMeetingStore, RecordingQueue]
BASE = "http://vexa.test"
BOT = {"id": 42, "platform": "google_meet", "native_meeting_id": "abc-defg-hij"}


@pytest.mark.parametrize(
    ("reason", "stage", "kind"),
    [
        ("join_failure", "joining", "join_refused"),
        (None, "joining", "join_refused"),
        ("awaiting_admission_timeout", None, "not_admitted"),
        ("admission_rejected", "awaiting_admission", "not_admitted"),
        ("left_alone", "active", "unknown"),
        (None, None, "unknown"),
    ],
)
def test_reason_codes_are_classified(reason: str | None, stage: str | None, kind: str) -> None:
    assert classify(reason, stage) == kind


def test_join_refusal_points_to_meeting_access() -> None:
    message = failure_message("join_refused")
    assert "Meeting access" in message and "import the recording" in message
    assert failure_message(None) == failure_message("unknown")


def test_failure_details_are_read_at_top_level_or_in_data() -> None:
    top = BotResponse.model_validate(
        {**BOT, "status": "failed", "completion_reason": "join_failure", "failure_stage": "joining"}
    )
    nested = BotResponse.model_validate(
        {**BOT, "status": "failed", "data": {"completion_reason": "join_failure", "x": 1}}
    )
    odd = BotResponse.model_validate({**BOT, "status": "failed", "data": {"failure_stage": 3}})
    assert top.failure_details() == ("join_failure", "joining")
    assert nested.failure_details() == ("join_failure", None)
    assert odd.failure_details() == (None, None)


@pytest.fixture
def vexa() -> VexaAdapter:
    settings = Settings(vexa_base_url=BASE, vexa_api_key="test-key", vexa_retries=0)
    return VexaAdapter(VexaClient(settings), settings)


@respx.mock
async def test_vexa_adapter_remembers_why_the_bot_failed(vexa: VexaAdapter) -> None:
    respx.post(f"{BASE}/bots").respond(201, json={**BOT, "status": "requested"})
    capture_id = await vexa.start("https://meet.google.com/abc-defg-hij")
    assert vexa.failure_kind(capture_id) is None
    respx.get(f"{BASE}/meetings/42").respond(
        200,
        json={**BOT, "status": "failed", "data": {"completion_reason": "join_failure"}},
    )
    assert await vexa.status(capture_id) == CaptureStatus.FAILED
    assert vexa.failure_kind(capture_id) == "join_refused"


@respx.mock
async def test_vexa_abandon_stops_the_bot_and_never_raises(vexa: VexaAdapter) -> None:
    route = respx.delete(f"{BASE}/bots/google_meet/abc-defg-hij").respond(
        202, json={"status": "stopping", "meeting_id": 42}
    )
    await vexa.abandon("https://meet.google.com/abc-defg-hij")
    assert route.called
    route.respond(404)
    await vexa.abandon("https://meet.google.com/abc-defg-hij")
    await vexa.abandon("not a meet link")


class StartFails(FakeCaptureAdapter):
    error: ClassVar[Exception] = httpx.ReadTimeout("timeout")
    abandoned: ClassVar[list[str]] = []

    async def start(self, meeting_url: str) -> str:
        raise self.error

    async def abandon(self, meeting_url: str) -> None:
        self.abandoned.append(meeting_url)


def http_error(code: int) -> httpx.HTTPStatusError:
    request = httpx.Request("POST", f"{BASE}/bots")
    return httpx.HTTPStatusError("x", request=request, response=httpx.Response(code))


@pytest.mark.parametrize(
    ("error", "abandoned"),
    [
        (httpx.ReadTimeout("timeout"), True),
        (httpx.ConnectError("reset"), True),
        (http_error(502), True),
        (http_error(409), False),
        (http_error(403), False),
        (ValueError("Vexa returned a different meeting"), False),
    ],
)
def test_only_an_ambiguous_start_failure_abandons_the_bot(
    flow: Flow,  # noqa: F811
    error: Exception,
    abandoned: bool,
) -> None:
    client, _, _ = flow
    StartFails.error = error
    StartFails.abandoned = []
    cast(FastAPI, client.app).dependency_overrides[get_capture_adapter] = StartFails
    assert client.post("/captures", json=REQUEST).status_code == 502
    assert StartFails.abandoned == ([REQUEST["meeting_url"]] if abandoned else [])


def test_the_bot_of_another_live_capture_is_never_abandoned(flow: Flow) -> None:  # noqa: F811
    client, _, _ = flow
    assert client.post("/captures", json=REQUEST).status_code == 201
    StartFails.error = httpx.ReadTimeout("timeout")
    StartFails.abandoned = []
    cast(FastAPI, client.app).dependency_overrides[get_capture_adapter] = StartFails
    assert client.post("/captures", json=REQUEST).status_code == 502
    assert StartFails.abandoned == []


class Refused(FakeCaptureAdapter):
    kind: ClassVar[FailureKind | None] = "join_refused"

    async def status(self, capture_id: str) -> CaptureStatus:
        return CaptureStatus.FAILED

    def failure_kind(self, capture_id: str) -> FailureKind | None:
        return self.kind


@pytest.mark.parametrize("kind", ["join_refused", "not_admitted", None])
def test_the_meeting_page_gets_an_actionable_reason(
    flow: Flow,  # noqa: F811
    kind: FailureKind | None,
) -> None:
    client, _, _ = flow
    capture_id = client.post("/captures", json=REQUEST).json()["capture_id"]
    Refused.kind = kind
    cast(FastAPI, client.app).dependency_overrides[get_capture_adapter] = Refused
    body = client.get(f"/captures/{capture_id}").json()
    assert body["status"] == "failed"
    assert body["error"] == failure_message(kind)
