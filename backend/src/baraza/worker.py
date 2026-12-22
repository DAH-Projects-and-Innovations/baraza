"""Background task worker (arq + Redis).

Run with: ``uv run arq baraza.worker.WorkerSettings``
"""

import asyncio
import time
from datetime import timedelta
from pathlib import Path
from typing import Any, ClassVar

import httpx
import structlog
from arq import cron
from arq.connections import RedisSettings
from arq.worker import func
from fastapi import HTTPException

from baraza.adapters.base import CaptureStatus
from baraza.adapters.vexa import VexaAdapter
from baraza.api.dependencies import GenerationQueue, get_engine, get_meeting_store
from baraza.api.imports import upload_path
from baraza.api.meetings import submit_transcript
from baraza.config import get_settings
from baraza.core.captures import VexaCaptureService
from baraza.core.minutes_review import record_generated
from baraza.core.notifications import Kind, notify
from baraza.core.pipeline import generate_checked_minutes
from baraza.core.transcription import (
    SOURCE_ADAPTER,
    NoSpeechFound,
    TranscriptionUnavailable,
    WhisperTranscriber,
    recognition_to_transcript,
)
from baraza.db.session import Database
from baraza.llm.resilient import ResilientLLMClient
from baraza.storage.captures import SqlCaptureStore
from baraza.storage.sql import SqlSegmentStore
from baraza.vexa.client import VexaClient


async def generate_minutes_task(ctx: dict[str, Any], meeting_id: str) -> None:
    store = ctx.get("meeting_store") or get_meeting_store()
    meeting = await store.get(meeting_id)
    if meeting is None or meeting.status != CaptureStatus.PROCESSING:
        return
    if meeting.transcript is None:
        meeting.status = CaptureStatus.FAILED
        meeting.error = "No validated transcript is available."
        await store.save(meeting)
        return
    try:
        llm = ctx.get("llm") or ResilientLLMClient.from_settings(get_settings())
        # Out-of-range sources, unsupported owners and unsupported deadlines are removed and
        # traced in ``corrections`` rather than shown as facts.
        minutes, corrections, prompt_version = await generate_checked_minutes(
            meeting.transcript,
            llm,
            meeting_date=meeting.started_at.date(),
            template=meeting.template,
        )
        record_generated(meeting, minutes)
        meeting.corrections = corrections
        meeting.prompt_version = prompt_version
        meeting.model_name = get_settings().llm_model
        meeting.status = CaptureStatus.DONE
        meeting.error = None
    except Exception:
        # No model response or transcript text in logs or user-facing errors.
        if meeting.minutes is not None:
            # A regeneration failed: the draft that was there stays, with a note.
            meeting.status = CaptureStatus.DONE
            meeting.error = "Regeneration failed. The previous draft is kept; try again later."
        else:
            meeting.status = CaptureStatus.FAILED
            meeting.error = "Draft generation failed. Check the model service, then retry."
    await store.save(meeting)
    await _notify_outcome(ctx, meeting)


async def _notify_outcome(ctx: dict[str, Any], meeting: Any) -> None:
    """Tell the person who started the meeting: draft ready, or generation failed."""
    failed = meeting.status == CaptureStatus.FAILED or bool(meeting.error)
    kind: Kind = "error" if failed else "ready"
    send = ctx.get("mailer") or notify
    try:
        await send(meeting, kind, get_settings())
    except Exception:
        # A notification problem never changes the outcome of the generation.
        structlog.get_logger().warning("notification_error", meeting_id=meeting.capture_id)


class _WorkerQueue(GenerationQueue):
    """Queue the draft from inside the worker, on its own Redis connection."""

    def __init__(self, redis: Any) -> None:
        self.redis = redis

    async def enqueue(self, meeting_id: str) -> None:
        await self.redis.enqueue_job(
            "generate_minutes_task", meeting_id, _job_id=f"minutes:{meeting_id}"
        )


_transcriber: WhisperTranscriber | None = None


def _default_transcriber() -> WhisperTranscriber:
    # One model per worker process: loading it takes seconds and hundreds of MB.
    global _transcriber
    if _transcriber is None:
        _transcriber = WhisperTranscriber(get_settings())
    return _transcriber


async def transcribe_file_task(ctx: dict[str, Any], meeting_id: str, extension: str) -> None:
    """Turn an imported recording into a transcript, then queue its draft.

    The recording is deleted afterwards, whatever the outcome (unless the deployment keeps
    audio on purpose). No transcript text goes to logs or user-facing errors.
    """
    store = ctx.get("meeting_store") or get_meeting_store()
    path = upload_path(meeting_id, extension)
    try:
        meeting = await store.get(meeting_id)
        if (
            meeting is None
            or meeting.adapter != SOURCE_ADAPTER
            or meeting.status != CaptureStatus.CAPTURING
        ):
            return
        transcriber = ctx.get("transcriber") or _default_transcriber()
        try:
            recognition = await asyncio.to_thread(transcriber.transcribe, path)
            transcript = recognition_to_transcript(
                recognition, title=meeting.title, started_at=meeting.started_at
            )
        except asyncio.CancelledError:
            # The job timed out (BARAZA_TRANSCRIPTION_TIMEOUT_MINUTES) or the worker stopped.
            meeting.status = CaptureStatus.FAILED
            meeting.error = (
                "Transcription took too long or was interrupted. Import a shorter file or retry."
            )
            await asyncio.shield(store.save(meeting))
            raise
        except Exception as error:
            meeting.status = CaptureStatus.FAILED
            meeting.error = _transcription_error(error)
            structlog.get_logger().warning(
                "transcription_failed", meeting_id=meeting_id, error=type(error).__name__
            )
            await store.save(meeting)
            await _notify_outcome(ctx, meeting)
            return
        segments = ctx.get("segment_store") or SqlSegmentStore(get_engine())
        queue = ctx.get("queue") or _WorkerQueue(ctx["redis"])
        try:
            await submit_transcript(
                meeting, transcript.model_dump(mode="json"), store, segments, queue
            )
        except HTTPException:
            # submit_transcript has already recorded the failure on the meeting.
            failed = await store.get(meeting_id)
            if failed is not None:
                await _notify_outcome(ctx, failed)
    finally:
        if get_settings().delete_audio_after_transcription:
            path.unlink(missing_ok=True)


def _transcription_error(error: Exception) -> str:
    if isinstance(error, NoSpeechFound):
        return "No speech was found in the recording. Check the file and import it again."
    if isinstance(error, TranscriptionUnavailable):
        return "Recording import is not installed on this server. Import a JSON transcript."
    return "The recording could not be transcribed. Check that it plays, then import it again."


def remove_stale_uploads(upload_dir: Path, older_than: timedelta) -> int:
    """Delete recordings left by a crash: no job can still be working on them.

    A file younger than the transcription timeout may belong to a queued job and is kept.
    """
    if not upload_dir.is_dir():
        return 0
    limit = time.time() - older_than.total_seconds()
    removed = 0
    for path in upload_dir.iterdir():
        if path.is_file() and path.stat().st_mtime < limit:
            path.unlink(missing_ok=True)
            removed += 1
    return removed


async def startup(ctx: dict[str, Any]) -> None:
    settings = get_settings()
    if settings.delete_audio_after_transcription:
        removed = remove_stale_uploads(
            settings.upload_dir, timedelta(minutes=settings.transcription_timeout_minutes)
        )
        if removed:
            structlog.get_logger().info("stale_uploads_removed", count=removed)
    database = Database(settings.database_url)
    ctx["database"] = database
    if not settings.vexa_enabled:
        return
    try:
        client = VexaClient(settings)
    except Exception:
        await database.dispose()
        ctx.pop("database")
        raise
    engine = database.engine
    ctx["vexa_engine"] = engine
    ctx["vexa_client"] = client
    ctx["vexa_service"] = VexaCaptureService(
        VexaAdapter(client, settings),
        SqlCaptureStore(engine),
        SqlSegmentStore(engine),
    )


async def shutdown(ctx: dict[str, Any]) -> None:
    try:
        if "vexa_client" in ctx:
            await ctx["vexa_client"].aclose()
    finally:
        if "database" in ctx:
            await ctx["database"].dispose()


async def start_vexa_capture_task(
    ctx: dict[str, Any],
    meeting_id: str,
    meeting_url: str,
) -> str:
    service: VexaCaptureService = ctx["vexa_service"]
    return await service.start(meeting_id, meeting_url)


async def stop_vexa_capture_task(ctx: dict[str, Any], meeting_id: str) -> None:
    service: VexaCaptureService = ctx["vexa_service"]
    await service.stop(meeting_id)


async def enqueue_vexa_poll(ctx: dict[str, Any]) -> None:
    if "vexa_service" in ctx:
        # Normal jobs release their in-progress marker immediately; ARQ cron keeps it for 60s.
        await ctx["redis"].enqueue_job("poll_vexa_captures", _job_id="vexa-status-poll")


async def poll_vexa_captures(ctx: dict[str, Any]) -> None:
    service: VexaCaptureService | None = ctx.get("vexa_service")
    if service is None:
        return
    for capture in await service.captures.captures():
        try:
            await service.poll(capture)
        except httpx.HTTPError:
            # Keep the handle active: network/auth errors are not proof the meeting failed.
            structlog.get_logger().warning("vexa_poll_http_error", meeting_id=capture.meeting_id)
        except ValueError:
            # Malformed/mismatched data must never finish a capture or ingest another meeting.
            structlog.get_logger().warning("vexa_poll_invalid_data", meeting_id=capture.meeting_id)


class WorkerSettings:
    functions: ClassVar[list[Any]] = [
        generate_minutes_task,
        func(start_vexa_capture_task, max_tries=1),
        stop_vexa_capture_task,
        func(poll_vexa_captures, keep_result=0, max_tries=1),
        # Never retried: a second attempt would find the recording already deleted.
        func(
            transcribe_file_task,
            max_tries=1,
            timeout=timedelta(minutes=get_settings().transcription_timeout_minutes),
        ),
    ]
    on_startup = startup
    on_shutdown = shutdown
    # Dispatch a normal job with a stable id, preventing overlapping sweeps across workers.
    cron_jobs: ClassVar[list[Any]] = [
        cron(
            enqueue_vexa_poll,
            second=set(range(0, 60, 5)),
            run_at_startup=True,
            keep_result=0,
        )
    ]
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
    max_tries = 3
    keep_result = 0
