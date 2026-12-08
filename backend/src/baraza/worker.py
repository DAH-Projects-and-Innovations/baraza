"""Background task worker (arq + Redis).

Run with: ``uv run arq baraza.worker.WorkerSettings``
"""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any, ClassVar

import httpx
import structlog
from arq import Retry, cron
from arq.connections import RedisSettings
from arq.worker import func
from redis.exceptions import LockError

from baraza.adapters.base import CaptureStatus
from baraza.adapters.vexa import VexaAdapter
from baraza.api.dependencies import enqueue_generation, get_meeting_store
from baraza.config import get_settings
from baraza.core.capture_records import refresh_record_capture
from baraza.core.captures import VexaCaptureService
from baraza.core.meeting_record import GenerationJob
from baraza.core.minutes_review import record_generated
from baraza.core.notifications import Kind, notify
from baraza.core.pipeline import generate_checked_minutes
from baraza.db.session import Database
from baraza.llm.errors import LLMServerError, LLMTimeoutError, ModelUnreachableError
from baraza.llm.resilient import ResilientLLMClient
from baraza.logging import configure_logging
from baraza.storage.captures import SqlCaptureStore
from baraza.storage.sql import SqlMeetingStore, SqlSegmentStore
from baraza.vexa.client import VexaClient

GENERATION_ATTEMPTS = 3
JOB_TIMEOUT_S = 600


@asynccontextmanager
async def llm_slot(ctx: dict[str, Any]) -> AsyncIterator[None]:
    redis = ctx.get("redis")
    if redis is None:
        yield
        return
    while True:
        for index in range(get_settings().llm_concurrency):
            lock = redis.lock(f"baraza:llm-slot:{index}", timeout=JOB_TIMEOUT_S + 30)
            if await lock.acquire(blocking=False):
                try:
                    yield
                finally:
                    try:
                        await lock.release()
                    except LockError:
                        structlog.get_logger().warning("llm_slot_expired")
                return
        await asyncio.sleep(0.25)


async def generate_minutes_task(
    ctx: dict[str, Any], meeting_id: str, generation_id: str | None = None
) -> None:
    store = ctx.get("meeting_store") or get_meeting_store()
    meeting = await store.get(meeting_id)
    if meeting is None or meeting.status != CaptureStatus.PROCESSING:
        return
    if generation_id is not None and (
        meeting.generation_job is None or meeting.generation_job.id != generation_id
    ):
        return
    previous = meeting.model_dump_json()
    if meeting.transcript is None:
        meeting.generation_queue_failed("No validated transcript is available.")
        await store.replace_if_unchanged(meeting, previous)
        return
    job = meeting.generation_job or GenerationJob()
    meeting.generation_job = job
    if job.attempts >= GENERATION_ATTEMPTS:
        meeting.generation_queue_failed(
            "Draft generation was interrupted too many times. Please retry.",
            keep_draft=meeting.minutes is not None,
        )
        if await store.replace_if_unchanged(meeting, previous):
            await _notify_outcome(ctx, meeting)
        return
    job.attempts += 1
    job.status = "running"
    job.updated_at = datetime.now(UTC)
    if not await store.replace_if_unchanged(meeting, previous):
        return
    running = meeting.model_dump_json()
    try:
        llm = ctx.get("llm") or ResilientLLMClient.from_settings(get_settings())
        async with llm_slot(ctx):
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
        job.status = "completed"
        job.last_error = None
    except Exception as error:
        transient = isinstance(error, (LLMTimeoutError, ModelUnreachableError, LLMServerError))
        if transient and job.attempts < GENERATION_ATTEMPTS and "redis" in ctx:
            job.status = "queued"
            job.last_error = "The model service is temporarily unavailable."
            job.updated_at = datetime.now(UTC)
            if await store.replace_if_unchanged(meeting, running):
                raise Retry(defer=5 * 2 ** (job.attempts - 1)) from None
            return
        keep_draft = meeting.minutes is not None
        message = (
            "Regeneration failed. The previous draft is kept; try again later."
            if keep_draft
            else "Draft generation failed. Check the model service, then retry."
        )
        meeting.generation_queue_failed(message, keep_draft=keep_draft)
    job.updated_at = datetime.now(UTC)
    if await store.replace_if_unchanged(meeting, running):
        await _notify_outcome(ctx, meeting)


async def resume_generation(ctx: dict[str, Any]) -> None:
    if "redis" not in ctx:
        return
    store = ctx["meeting_store"]
    cutoff = datetime.now(UTC) - timedelta(seconds=get_settings().job_stale_after_s)
    for meeting in await store.list_in_progress(CaptureStatus.PROCESSING):
        job = meeting.generation_job
        if (job.updated_at if job is not None else meeting.started_at) > cutoff:
            continue
        if job is None:
            previous = meeting.model_dump_json()
            job = meeting.generation_job = GenerationJob()
            if not await store.replace_if_unchanged(meeting, previous):
                continue
        await enqueue_generation(ctx["redis"], meeting.capture_id, job.id)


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


async def startup(ctx: dict[str, Any]) -> None:
    settings = get_settings()
    settings.validate_startup()
    configure_logging(settings)
    database = Database(settings.database_url)
    ctx["database"] = database
    ctx["meeting_store"] = SqlMeetingStore(database.engine)
    ctx["llm"] = ResilientLLMClient.from_settings(settings)
    try:
        await resume_generation(ctx)
    except Exception:
        structlog.get_logger().warning("generation_recovery_unavailable")
    record_capture = settings.capture_mode == "vexa" and bool(
        settings.vexa_api_key.get_secret_value()
    )
    if not settings.vexa_enabled and not record_capture:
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
    adapter = VexaAdapter(client, settings)
    if record_capture:
        ctx["vexa_record_adapter"] = adapter
    if settings.vexa_enabled:
        ctx["vexa_service"] = VexaCaptureService(
            adapter,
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
    if "vexa_service" in ctx or "vexa_record_adapter" in ctx:
        # Normal jobs release their in-progress marker immediately; ARQ cron keeps it for 60s.
        await ctx["redis"].enqueue_job("poll_vexa_captures", _job_id="vexa-status-poll")


async def poll_vexa_captures(ctx: dict[str, Any]) -> None:
    adapter: VexaAdapter | None = ctx.get("vexa_record_adapter")
    if adapter is not None:
        store = ctx["meeting_store"]
        for meeting in await store.list_in_progress(
            CaptureStatus.WAITING_ADMISSION, CaptureStatus.CAPTURING, adapter=adapter.name
        ):
            try:
                result, queued = await refresh_record_capture(meeting, store, adapter)
                if queued and result is not None and result.generation_job is not None:
                    await enqueue_generation(
                        ctx["redis"], result.capture_id, result.generation_job.id
                    )
            except (httpx.HTTPError, ValueError):
                structlog.get_logger().warning("capture_refresh_failed")
    service: VexaCaptureService | None = ctx.get("vexa_service")
    if service is None:
        return
    for capture in await service.captures.captures():
        try:
            await service.poll(capture)
        except httpx.HTTPError:
            # Keep the handle active: network/auth errors are not proof the meeting failed.
            structlog.get_logger().warning("vexa_poll_http_error")
        except ValueError:
            # Malformed/mismatched data must never finish a capture or ingest another meeting.
            structlog.get_logger().warning("vexa_poll_invalid_data")


class WorkerSettings:
    functions: ClassVar[list[Any]] = [
        func(generate_minutes_task, max_tries=20, timeout=JOB_TIMEOUT_S),
        func(start_vexa_capture_task, max_tries=1),
        stop_vexa_capture_task,
        func(poll_vexa_captures, keep_result=0, max_tries=1),
    ]
    on_startup = startup
    on_shutdown = shutdown
    # Dispatch a normal job with a stable id, preventing overlapping sweeps across workers.
    cron_jobs: ClassVar[list[Any]] = [
        cron(resume_generation, minute=set(range(0, 60)), second=0, keep_result=0),
        cron(
            enqueue_vexa_poll,
            second=set(range(0, 60, 5)),
            run_at_startup=True,
            keep_result=0,
        ),
    ]
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
    max_tries = 3
    max_jobs = get_settings().worker_concurrency
    keep_result = 0
