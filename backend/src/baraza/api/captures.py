"""Frontend capture contract, independent of the concrete capture provider."""

from typing import Annotated, Literal

import httpx
import structlog
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, StringConstraints, field_validator

from baraza.adapters.base import CaptureAdapter, CaptureStatus
from baraza.api.dependencies import get_capture_adapter
from baraza.api.meeting_access import meeting_access, require_creator
from baraza.api.meetings import (
    ActorDep,
    MeetingStoreDep,
    QueueDep,
    enqueue_transcript_generation,
    require_meeting,
    submit_transcript,
)
from baraza.config import get_settings
from baraza.core.auth import normalize_email
from baraza.core.capture_records import refresh_record_capture
from baraza.core.meeting_access import Permission
from baraza.core.meeting_record import Meeting
from baraza.core.templates import TEMPLATES
from baraza.core.transcription import SOURCE_ADAPTER

router = APIRouter(prefix="/captures", tags=["captures"])
AdapterDep = Annotated[CaptureAdapter | None, Depends(get_capture_adapter)]


def require_adapter(adapter: CaptureAdapter | None) -> CaptureAdapter:
    if adapter is None:
        raise HTTPException(
            status_code=503,
            detail="Live capture is unavailable. Configure Vexa or use the labelled demo.",
        )
    return adapter


class StartCaptureRequest(BaseModel):
    meeting_url: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True,
            pattern=r"^https://meet\.google\.com/(?:meet/)?[a-z]{3}-[a-z]{4}-[a-z]{3}(\?[^\s#]*)?$",
        ),
    ]
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    template: str | None = None  # None: the configured default
    participants_informed: Literal[True]
    participant_emails: list[str] = Field(default_factory=list, max_length=500)

    @field_validator("participant_emails")
    @classmethod
    def normalize_participants(cls, values: list[str]) -> list[str]:
        return list(dict.fromkeys(normalize_email(value) for value in values))

    @field_validator("template")
    @classmethod
    def known_template(cls, value: str | None) -> str | None:
        if value is not None and value not in TEMPLATES:
            raise ValueError("Unknown minutes template")
        return value

    @field_validator("meeting_url")
    @classmethod
    def canonical_meet_url(cls, value: str) -> str:
        return value.replace("https://meet.google.com/meet/", "https://meet.google.com/")


class CaptureResponse(BaseModel):
    capture_id: str
    meeting_id: str
    title: str
    status: CaptureStatus
    simulated: bool
    stop_requested: bool = False
    error: str | None = None
    can_retry: bool = False
    # Made from an imported file, not a live capture: nothing to admit or stop.
    imported: bool = False
    phase: str = Field(description="Human-readable processing stage; no invented percentage.")


IMPORT_ADAPTER = SOURCE_ADAPTER


def capture_response(meeting: Meeting) -> CaptureResponse:
    imported = meeting.adapter == IMPORT_ADAPTER
    return CaptureResponse(
        capture_id=meeting.capture_id,
        meeting_id=meeting.capture_id,
        title=meeting.title,
        status=meeting.status,
        simulated=meeting.simulated,
        stop_requested=meeting.stop_requested,
        error=meeting.error,
        can_retry=meeting.status == CaptureStatus.FAILED and meeting.transcript is not None,
        imported=imported,
        phase={
            CaptureStatus.WAITING_ADMISSION: "Waiting for admission",
            CaptureStatus.CAPTURING: "Transcribing the recording"
            if imported
            else "Receiving transcript",
            CaptureStatus.PROCESSING: "Generating draft minutes",
            CaptureStatus.DONE: "Draft ready for review",
            CaptureStatus.FAILED: "Action required",
        }[meeting.status],
    )


def ambiguous_start_failure(error: Exception) -> bool:
    """The capture service may have created a bot although the request failed.

    A timeout, a dropped connection or a server error can happen after the bot was spawned. A
    4xx answer means the request was refused: there is nothing of ours to clean up, and the
    bot that might exist (a conflict) belongs to another capture.
    """
    if isinstance(error, httpx.TimeoutException | httpx.NetworkError):
        return True
    return isinstance(error, httpx.HTTPStatusError) and error.response.status_code >= 500


async def meeting_already_captured(store: MeetingStoreDep, meeting_url: str) -> bool:
    live = (CaptureStatus.WAITING_ADMISSION, CaptureStatus.CAPTURING)
    return any(m.meeting_url == meeting_url and m.status in live for m in await store.list_all())


@router.post("", status_code=201, dependencies=[Depends(require_creator)])
async def start_capture(
    payload: StartCaptureRequest,
    store: MeetingStoreDep,
    adapter: AdapterDep,
    actor: ActorDep,
) -> CaptureResponse:
    adapter = require_adapter(adapter)
    try:
        capture_id = await adapter.start(payload.meeting_url)
    except Exception as error:
        # The kind of failure and the HTTP status only: no link, title or response body.
        status = getattr(getattr(error, "response", None), "status_code", None)
        structlog.get_logger().warning(
            "capture_start_failed", error=type(error).__name__, upstream_status=status
        )
        # Do not leave a bot that Baraza does not know about in the meeting (report #40), but
        # never stop the bot of another capture of the same meeting.
        if ambiguous_start_failure(error) and not await meeting_already_captured(
            store, payload.meeting_url
        ):
            await adapter.abandon(payload.meeting_url)
        raise HTTPException(
            status_code=502, detail="Capture service could not start the bot."
        ) from error
    meeting = Meeting(
        capture_id=capture_id,
        title=payload.title,
        meeting_url=payload.meeting_url,
        adapter=adapter.name,
        participants_informed=True,
        simulated=adapter.name == "fake",
        template=payload.template or get_settings().default_template,
        created_by=actor,
        participant_emails=payload.participant_emails,
    )
    try:
        await store.save(meeting)
    except Exception:
        await adapter.stop(capture_id)
        raise
    return capture_response(meeting)


class BotIdentity(BaseModel):
    name: str


@router.get("/bot")
async def bot_identity() -> BotIdentity:
    """The name the assistant shows in the meeting, so the organizer can tell participants."""
    return BotIdentity(name=get_settings().vexa_bot_name)


@router.get("/{capture_id}", dependencies=[Depends(meeting_access(Permission.READ))])
async def get_capture(
    capture_id: str,
    store: MeetingStoreDep,
    queue: QueueDep,
    adapter: AdapterDep,
) -> CaptureResponse:
    meeting = await require_meeting(store, capture_id)
    if meeting.adapter == IMPORT_ADAPTER:
        # The worker moves an import forward; there is no capture service to ask.
        return capture_response(meeting)
    if meeting.status in (CaptureStatus.WAITING_ADMISSION, CaptureStatus.CAPTURING):
        adapter = require_adapter(adapter)
        try:
            refreshed, queued = await refresh_record_capture(meeting, store, adapter)
            meeting = refreshed or await require_meeting(store, capture_id)
            if queued:
                await enqueue_transcript_generation(meeting, store, queue)
        except HTTPException:
            raise
        except Exception as error:
            raise HTTPException(
                status_code=502, detail="Cannot read the capture service status."
            ) from error
    return capture_response(meeting)


@router.post("/{capture_id}/stop", dependencies=[Depends(meeting_access(Permission.EDIT))])
async def stop_capture(
    capture_id: str,
    store: MeetingStoreDep,
    queue: QueueDep,
    adapter: AdapterDep,
) -> CaptureResponse:
    meeting = await require_meeting(store, capture_id)
    if meeting.adapter == IMPORT_ADAPTER:
        raise HTTPException(status_code=409, detail="An imported file has no capture to stop.")
    if meeting.status in (CaptureStatus.PROCESSING, CaptureStatus.DONE, CaptureStatus.FAILED):
        return capture_response(meeting)
    if meeting.stop_requested:
        return capture_response(meeting)
    adapter = require_adapter(adapter)
    previous = meeting.model_dump_json()
    try:
        adapter.restore_capture(capture_id, meeting.meeting_url)
        await adapter.stop(capture_id)
        if adapter.name != "fake":
            # Vexa acknowledges the request before its final transcript is flushed.
            # Continue polling; only a completed provider status triggers ingestion.
            meeting.stop_requested = True
            if not await store.replace_if_unchanged(meeting, previous):
                meeting = await require_meeting(store, capture_id)
            return capture_response(meeting)
        transcript = await adapter.fetch_transcript(capture_id)
    except Exception as error:
        raise HTTPException(
            status_code=502, detail="Could not stop capture or retrieve its transcript. Try again."
        ) from error
    try:
        meeting = await submit_transcript(meeting, transcript.model_dump(), store, queue)
    except HTTPException as error:
        if error.status_code != 409:
            raise
        meeting = await require_meeting(store, capture_id)
    return capture_response(meeting)
