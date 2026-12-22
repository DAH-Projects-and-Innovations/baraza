"""Replaceable integration ports for capture, persistence and job submission."""

from functools import lru_cache
from typing import Annotated, Any

from arq.connections import ArqRedis
from fastapi import Depends, Request
from redis.asyncio import ConnectionPool
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from baraza.adapters.base import CaptureAdapter
from baraza.adapters.fake import FakeCaptureAdapter
from baraza.adapters.vexa import VexaAdapter
from baraza.api.auth import CurrentUser, require_user
from baraza.config import get_settings
from baraza.storage.sql import SqlMeetingStore
from baraza.vexa.client import VexaClient


@lru_cache
def get_engine() -> AsyncEngine:
    return create_async_engine(get_settings().database_url)


@lru_cache
def get_meeting_store() -> SqlMeetingStore:
    return SqlMeetingStore(get_engine())


@lru_cache
def get_capture_adapter() -> CaptureAdapter | None:
    settings = get_settings()
    if settings.capture_mode == "fake":
        return FakeCaptureAdapter()
    if settings.capture_mode == "vexa" and settings.vexa_api_key.get_secret_value():
        return VexaAdapter(VexaClient(settings), settings)
    # "disabled", or "vexa" without an API key: the API answers 503 instead of guessing.
    return None


async def close_capture_adapter() -> None:
    """Release the Vexa HTTP client at shutdown, if one was created."""
    if get_capture_adapter.cache_info().currsize:
        adapter = get_capture_adapter()
        if isinstance(adapter, VexaAdapter):
            await adapter.client.aclose()
        get_capture_adapter.cache_clear()


class GenerationQueue:
    def __init__(self, pool: ArqRedis | None = None, store: SqlMeetingStore | None = None) -> None:
        self.pool = pool
        self.store = store

    async def enqueue(self, meeting_id: str) -> None:
        assert self.pool is not None and self.store is not None
        meeting = await self.store.get(meeting_id)
        if meeting is not None and meeting.generation_job is not None:
            await enqueue_generation(self.pool, meeting_id, meeting.generation_job.id)

    async def enqueue_transcription(self, meeting_id: str, extension: str) -> None:
        """Transcribe an uploaded recording on the worker, then generate its draft."""
        assert self.pool is not None
        await enqueue(
            self.pool,
            "transcribe_file_task",
            f"transcription:{meeting_id}",
            meeting_id=meeting_id,
            extension=extension,
        )


def new_job_pool() -> ArqRedis:
    pool = ConnectionPool.from_url(
        get_settings().redis_url, socket_connect_timeout=2, socket_timeout=2
    )
    return ArqRedis(connection_pool=pool)


async def enqueue(pool: ArqRedis, job_name: str, job_id: str, **kwargs: Any) -> None:
    await pool.enqueue_job(job_name, _job_id=job_id, **kwargs)


async def enqueue_generation(pool: ArqRedis, meeting_id: str, generation_id: str) -> None:
    await enqueue(
        pool,
        "generate_minutes_task",
        f"minutes:{meeting_id}:{generation_id}",
        meeting_id=meeting_id,
        generation_id=generation_id,
    )


def get_generation_queue(
    request: Request, store: Annotated[SqlMeetingStore, Depends(get_meeting_store)]
) -> GenerationQueue:
    return GenerationQueue(getattr(request.app.state, "job_pool", None), store)


def get_actor(user: Annotated[CurrentUser, Depends(require_user)]) -> str:
    """Who is acting, for the revision history: the signed in person's email.

    With sign in switched off (development only) it is the placeholder ``local-user``.
    """
    return user.email
