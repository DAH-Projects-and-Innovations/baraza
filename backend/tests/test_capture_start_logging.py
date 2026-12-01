"""A failed bot start leaves a trace that says what kind of failure it was, and nothing else."""

from typing import cast

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient
from structlog.testing import capture_logs
from test_sprint3_flow import REQUEST, RecordingQueue, flow  # noqa: F401

from baraza.adapters.fake import FakeCaptureAdapter
from baraza.api.dependencies import get_capture_adapter
from baraza.storage.sql import SqlMeetingStore

Flow = tuple[TestClient, SqlMeetingStore, RecordingQueue]


class RefusingAdapter(FakeCaptureAdapter):
    async def start(self, meeting_url: str) -> str:
        request = httpx.Request("POST", "http://vexa.test/bots")
        response = httpx.Response(409, request=request, text="private body")
        raise httpx.HTTPStatusError("private message", request=request, response=response)


def test_the_log_names_the_failure_without_the_link_or_the_body(flow: Flow) -> None:  # noqa: F811
    client, _, _ = flow
    app = cast(FastAPI, client.app)
    app.dependency_overrides[get_capture_adapter] = RefusingAdapter

    with capture_logs() as logs:
        response = client.post("/captures", json=REQUEST)

    assert response.status_code == 502
    entry = next(e for e in logs if e["event"] == "capture_start_failed")
    assert entry["error"] == "HTTPStatusError"
    assert entry["upstream_status"] == 409
    written = str(logs)
    assert REQUEST["meeting_url"] not in written
    assert "private" not in written
