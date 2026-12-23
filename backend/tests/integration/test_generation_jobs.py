import asyncio
import os
import sys
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from arq import Worker, create_pool
from arq.connections import RedisSettings
from arq.constants import in_progress_key_prefix
from arq.jobs import Job

from baraza.adapters.base import CaptureStatus
from baraza.api.dependencies import GenerationQueue, enqueue
from baraza.core.meeting_record import Meeting
from baraza.llm.client import FakeLLMClient
from baraza.storage.sql import SqlMeetingStore
from baraza.worker import (
    WorkerSettings,
    generate_minutes_task,
    resume_generation,
    shutdown,
    startup,
)

pytestmark = pytest.mark.integration


async def echo_job(_ctx, value):
    return value


@pytest.fixture
def redis_settings():
    url = os.environ.get("BARAZA_TEST_REDIS_URL")
    if not url:
        pytest.skip("Set BARAZA_TEST_REDIS_URL to run the jobs integration tests")
    return RedisSettings.from_dsn(url)


async def run_worker(settings, functions, ctx=None, on_startup=None):
    worker = Worker(
        functions,
        redis_settings=settings,
        ctx=ctx,
        on_startup=on_startup,
        burst=True,
        handle_signals=False,
        poll_delay=0.01,
        max_jobs=3,
    )
    try:
        await worker.async_run()
    finally:
        await worker.close()


async def test_enqueue_runs_a_job_in_redis(redis_settings):
    pool = await create_pool(redis_settings)
    job_id = uuid4().hex
    try:
        await enqueue(pool, "echo_job", job_id, value="completed")
        await run_worker(redis_settings, [echo_job])
        assert await Job(job_id, pool).result(timeout=1) == "completed"
    finally:
        await pool.aclose()


async def test_restart_recovers_one_interrupted_draft_and_two_other_meetings(
    redis_settings, postgres_database, transcript
):
    store = SqlMeetingStore(postgres_database.engine)
    meetings = [
        Meeting(
            capture_id=uuid4().hex,
            title="Fictional agenda",
            meeting_url="https://meet.google.com/abc-defg-hij",
            adapter="fake",
            participants_informed=True,
            transcript=transcript,
        )
        for _ in range(3)
    ]
    for meeting in meetings:
        meeting.queue_generation()
        await store.save(meeting)

    llm = FakeLLMClient(
        '{"summary":"Fictional draft","decisions":[],"actions":[],"open_points":[]}'
    )
    pool = await create_pool(redis_settings)
    try:
        queue = GenerationQueue(pool, store)
        await queue.enqueue(meetings[0].capture_id)
        event_key = f"test:generation-entered:{uuid4().hex}"
        env = {
            **os.environ,
            "BARAZA_DATABASE_URL": postgres_database.engine.url.render_as_string(
                hide_password=False
            ),
            "BARAZA_REDIS_URL": os.environ["BARAZA_TEST_REDIS_URL"],
            "BARAZA_LLM_CONCURRENCY": "1",
        }
        interrupted = await asyncio.create_subprocess_exec(
            sys.executable, __file__, event_key, env=env
        )
        try:
            async with asyncio.timeout(15):
                while not await pool.exists(event_key):
                    assert interrupted.returncode is None
                    await asyncio.sleep(0.05)
        finally:
            if interrupted.returncode is None:
                interrupted.kill()
            await interrupted.wait()
            await pool.delete(event_key)

        pending = await store.get(meetings[0].capture_id)
        assert pending is not None and pending.generation_job is not None
        assert pending.generation_job.attempts == 1
        assert pending.minutes is None
        pending.generation_job.updated_at = datetime.now(UTC) - timedelta(days=1)
        await store.save(pending)
        # Let the abandoned leases expire without waiting for the production job timeout.
        first_job_id = f"minutes:{pending.capture_id}:{pending.generation_job.id}"
        assert await pool.pexpire(in_progress_key_prefix + first_job_id, 1)
        assert await pool.pexpire("baraza:llm-slot:0", 1)
        for meeting in meetings[1:]:
            await queue.enqueue(meeting.capture_id)
        await run_worker(
            redis_settings,
            [generate_minutes_task],
            {"meeting_store": store, "llm": llm},
            on_startup=resume_generation,
        )
        for index, meeting in enumerate(meetings):
            completed = await store.get(meeting.capture_id)
            assert completed is not None and completed.generation_job is not None
            assert completed.status == CaptureStatus.DONE
            assert completed.generation_job.status == "completed"
            assert completed.generation_job.attempts == (2 if index == 0 else 1)
            assert len(completed.revisions) == 1
    finally:
        await pool.aclose()


async def interruptible_worker(event_key):
    async def launch(ctx):
        await startup(ctx)

        class InterruptedClient:
            model_name = "interrupted"

            async def complete_json(self, *_args, **_kwargs):
                await ctx["redis"].set(event_key, 1, ex=60)
                await asyncio.Future()

        ctx["llm"] = InterruptedClient()

    worker = Worker(
        WorkerSettings.functions,
        redis_settings=WorkerSettings.redis_settings,
        on_startup=launch,
        on_shutdown=shutdown,
        handle_signals=False,
        poll_delay=0.01,
    )
    await worker.async_run()


if __name__ == "__main__":
    asyncio.run(interruptible_worker(sys.argv[1]))
