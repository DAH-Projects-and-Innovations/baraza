"""A failed draft says what to fix, and the log says why without any meeting content."""

import asyncio

import pytest
from fastapi.testclient import TestClient
from structlog.testing import capture_logs
from test_sprint3_flow import REQUEST, RecordingQueue, flow  # noqa: F401

from baraza.core.generation_failures import GENERIC, failure_message, failure_reason
from baraza.llm.errors import (
    InvalidModelOutputError,
    LLMAuthError,
    LLMTimeoutError,
    ModelNotFoundError,
    OutputTruncatedError,
    QuotaExceededError,
)
from baraza.storage.sql import SqlMeetingStore
from baraza.worker import generate_minutes_task

Flow = tuple[TestClient, SqlMeetingStore, RecordingQueue]


@pytest.mark.parametrize(
    ("error", "hint"),
    [
        (ModelNotFoundError("HTTP 404", status=404), "BARAZA_LLM_MODEL"),
        (LLMAuthError(status=401), "BARAZA_LLM_API_KEY"),
        (QuotaExceededError(status=429), "quota"),
        (LLMTimeoutError(), "did not answer"),
        (OutputTruncatedError(), "BARAZA_LLM_MAX_OUTPUT_TOKENS"),
        (InvalidModelOutputError(), "BARAZA_LLM_STRUCTURED_OUTPUT"),
    ],
)
def test_each_failure_says_what_to_fix(error: Exception, hint: str) -> None:
    assert hint in failure_reason(error)
    assert failure_message(error, kept_draft=False).startswith("Draft generation failed. ")
    assert failure_message(error, kept_draft=True).startswith("Regeneration failed; ")


def test_an_unknown_failure_keeps_the_generic_advice() -> None:
    assert failure_reason(RuntimeError("anything")) == GENERIC


class RetiredModel:
    async def complete_json(self, *args: object, **kwargs: object) -> str:
        raise ModelNotFoundError("HTTP 404", status=404)


def test_the_meeting_and_the_log_name_the_cause(flow: Flow) -> None:  # noqa: F811
    client, store, _ = flow
    capture_id = client.post("/captures", json=REQUEST).json()["capture_id"]
    client.post(f"/captures/{capture_id}/stop")
    with capture_logs() as logs:
        asyncio.run(
            generate_minutes_task({"meeting_store": store, "llm": RetiredModel()}, capture_id)
        )
    status = client.get(f"/captures/{capture_id}").json()
    assert status["status"] == "failed"
    assert "BARAZA_LLM_MODEL" in status["error"]
    entry = next(e for e in logs if e["event"] == "generation_failed")
    assert entry["code"] == "model_not_found"
    assert entry["upstream_status"] == 404
    # The fake transcript's text must never reach the logs.
    assert "launch" not in str(logs).lower()
