"""Import a meeting from a transcript or a recording: the fallback when the bot cannot join."""

import asyncio
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import create_async_engine
from test_sprint3_flow import RecordingQueue

from baraza.adapters.fake import FakeCaptureAdapter
from baraza.api.dependencies import get_capture_adapter, get_generation_queue, get_meeting_store
from baraza.api.segments import get_segment_store
from baraza.config import get_settings
from baraza.core.transcription import NoSpeechFound, Recognition, RecognizedLine
from baraza.core.transcription import recognition_to_transcript as to_transcript
from baraza.db.migrations import upgrade_database
from baraza.main import create_app
from baraza.storage.sql import SqlMeetingStore, SqlSegmentStore
from baraza.worker import remove_stale_uploads, transcribe_file_task

FIXTURES = Path(__file__).parent / "fixtures"
FORM = {"title": "Fictional board meeting", "participants_informed": "true"}


class ImportQueue(RecordingQueue):
    def __init__(self) -> None:
        super().__init__()
        self.transcriptions: list[tuple[str, str]] = []

    async def enqueue_transcription(self, meeting_id: str, extension: str) -> None:
        if self.fail:
            raise ConnectionError("private connection details")
        self.transcriptions.append((meeting_id, extension))


class FakeTranscriber:
    def __init__(self, lines: list[RecognizedLine]) -> None:
        self.lines = lines
        self.paths: list[Path] = []

    def transcribe(self, path: Path) -> Recognition:
        self.paths.append(path)
        return Recognition(lines=self.lines, language="fr", duration=12.0)


Setup = tuple[TestClient, SqlMeetingStore, SqlSegmentStore, ImportQueue, Path]


@pytest.fixture
def setup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Setup]:
    uploads = tmp_path / "uploads"
    monkeypatch.setenv("BARAZA_UPLOAD_DIR", str(uploads))
    monkeypatch.setenv("BARAZA_UPLOAD_MAX_MB", "1")
    get_settings.cache_clear()
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'import.db'}")
    asyncio.run(upgrade_database(engine))
    store = SqlMeetingStore(engine)
    segments = SqlSegmentStore(engine)
    queue = ImportQueue()
    app = create_app()
    app.dependency_overrides[get_meeting_store] = lambda: store
    app.dependency_overrides[get_segment_store] = lambda: segments
    app.dependency_overrides[get_generation_queue] = lambda: queue
    app.dependency_overrides[get_capture_adapter] = FakeCaptureAdapter
    with TestClient(app) as client:
        yield client, store, segments, queue, uploads
    asyncio.run(engine.dispose())


def upload(client: TestClient, name: str, content: bytes, **form: str) -> httpx.Response:
    return client.post("/imports", data={**FORM, **form}, files={"file": (name, content)})


def test_json_transcript_goes_straight_to_generation(setup: Setup) -> None:
    client, _, _, queue, _ = setup
    response = upload(client, "meeting.json", (FIXTURES / "fictional_meeting.json").read_bytes())
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == "processing"
    assert body["imported"] is True and body["simulated"] is False
    assert queue.jobs == [body["capture_id"]]
    transcript = client.get(f"/meetings/{body['capture_id']}/transcript").json()
    assert transcript["meeting"]["title"] == FORM["title"]
    assert client.get(f"/captures/{body['capture_id']}").json()["status"] == "processing"


def test_invalid_transcript_creates_nothing_and_echoes_nothing(setup: Setup) -> None:
    client = setup[0]
    response = upload(client, "meeting.json", b'{"segments": [{"text": "private words"}]}')
    assert response.status_code == 422
    assert "private words" not in response.text
    assert upload(client, "meeting.json", b"not json").status_code == 422
    assert client.get("/meetings").json()["total"] == 0


def test_type_consent_title_and_template_are_checked(setup: Setup) -> None:
    client = setup[0]
    assert upload(client, "notes.txt", b"x").status_code == 415
    refused = client.post(
        "/imports",
        data={"title": "T", "participants_informed": "false"},
        files={"file": ("a.mp3", b"x")},
    )
    assert refused.status_code == 422
    assert upload(client, "a.mp3", b"x", title="   ").status_code == 422
    assert upload(client, "a.mp3", b"x", template="nope").status_code == 422
    assert client.get("/meetings").json()["total"] == 0


def test_recording_is_stored_and_queued_for_transcription(setup: Setup) -> None:
    client, _, _, queue, uploads = setup
    response = upload(client, "Call.M4A", b"fake audio", meeting_date="2026-12-01")
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == "capturing"
    assert body["phase"] == "Transcribing the recording"
    assert queue.transcriptions == [(body["capture_id"], ".m4a")]
    assert (uploads / f"{body['capture_id']}.m4a").read_bytes() == b"fake audio"
    # Nothing to poll at a capture service, and nothing to stop.
    assert client.get(f"/captures/{body['capture_id']}").json()["status"] == "capturing"
    assert client.post(f"/captures/{body['capture_id']}/stop").status_code == 409
    listed = client.get("/meetings").json()["items"][0]
    assert listed["started_at"].startswith("2026-12-01")


def test_too_large_or_empty_recordings_leave_no_file(setup: Setup) -> None:
    client, _, _, queue, uploads = setup
    big = upload(client, "a.wav", b"0" * (1024 * 1024 + 1))
    assert big.status_code == 413
    assert upload(client, "a.wav", b"").status_code == 422
    assert not any(uploads.glob("*")) and queue.transcriptions == []
    assert client.get("/meetings").json()["total"] == 0


def test_queue_failure_marks_the_meeting_and_removes_the_file(setup: Setup) -> None:
    client, _, _, queue, uploads = setup
    queue.fail = True
    response = upload(client, "a.mp3", b"audio")
    assert response.status_code == 503
    assert not any(uploads.glob("*"))
    assert client.get("/meetings").json()["items"][0]["status"] == "failed"


def run_task(setup: Setup, transcriber: object) -> str:
    client, store, segments, queue, uploads = setup
    meeting_id = upload(client, "a.mp3", b"audio").json()["capture_id"]
    ctx = {
        "meeting_store": store,
        "segment_store": segments,
        "queue": queue,
        "transcriber": transcriber,
        "mailer": lambda *_: asyncio.sleep(0),
    }
    asyncio.run(transcribe_file_task(ctx, meeting_id, ".mp3"))
    assert not (uploads / f"{meeting_id}.mp3").exists()
    return str(meeting_id)


def test_worker_transcribes_then_queues_the_draft(setup: Setup) -> None:
    client, _, _, queue, _ = setup
    transcriber = FakeTranscriber(
        [RecognizedLine(0.0, 4.0, " Bonjour à tous. "), RecognizedLine(4.0, 9.5, "On valide.")]
    )
    meeting_id = run_task(setup, transcriber)
    assert queue.jobs == [meeting_id]
    transcript = client.get(f"/meetings/{meeting_id}/transcript").json()
    assert [s["speaker"] for s in transcript["segments"]] == ["Speaker 1", "Speaker 1"]
    assert transcript["segments"][0]["text"] == "Bonjour à tous."
    assert transcript["language"] == "fr"
    assert transcript["source_adapter"] == "file_import"
    assert client.get(f"/captures/{meeting_id}").json()["status"] == "processing"


def test_worker_reports_a_recording_without_speech(setup: Setup) -> None:
    client, _, _, queue, _ = setup
    meeting_id = run_task(setup, FakeTranscriber([]))
    status = client.get(f"/captures/{meeting_id}").json()
    assert status["status"] == "failed"
    assert "No speech" in status["error"]
    assert queue.jobs == []


def test_worker_hides_transcriber_errors(setup: Setup) -> None:
    class Broken:
        def transcribe(self, path: Path) -> Recognition:
            raise RuntimeError("decoder said: private detail")

    client = setup[0]
    meeting_id = run_task(setup, Broken())
    status = client.get(f"/captures/{meeting_id}").json()
    assert status["status"] == "failed"
    assert "private detail" not in status["error"]


def test_recognition_rules() -> None:
    started = datetime(2026, 12, 1, tzinfo=UTC)
    with pytest.raises(NoSpeechFound):
        to_transcript(Recognition([], "fr"), title="T", started_at=started)
    transcript = to_transcript(
        Recognition([RecognizedLine(0, 12.04, "Hello")], "en", duration=12.0),
        title="T",
        started_at=started,
    )
    # A last line that ends just past the announced duration still fits.
    assert transcript.meeting.duration_seconds == pytest.approx(12.04)
    assert transcript.meeting.platform == "file"


def test_worker_start_removes_only_old_leftover_recordings(tmp_path: Path) -> None:
    import os
    import time
    from datetime import timedelta

    old, recent = tmp_path / "old.mp3", tmp_path / "recent.mp3"
    old.write_bytes(b"a")
    recent.write_bytes(b"b")
    two_hours_ago = time.time() - 7200
    os.utime(old, (two_hours_ago, two_hours_ago))
    assert remove_stale_uploads(tmp_path, timedelta(hours=1)) == 1
    assert not old.exists() and recent.exists()
    assert remove_stale_uploads(tmp_path / "missing", timedelta(hours=1)) == 0


def test_worker_queues_the_draft_as_a_tracked_generation_job(setup: Setup) -> None:
    """Without a test queue the worker uses the generation job, like a live capture."""
    client, store, segments, _, _ = setup

    class FakeRedis:
        def __init__(self) -> None:
            self.jobs: list[tuple[str, str, dict[str, object]]] = []

        async def enqueue_job(self, name: str, *, _job_id: str, **kwargs: object) -> None:
            self.jobs.append((name, _job_id, kwargs))

    redis = FakeRedis()
    meeting_id = upload(client, "a.mp3", b"audio").json()["capture_id"]
    ctx = {
        "meeting_store": store,
        "segment_store": segments,
        "redis": redis,
        "transcriber": FakeTranscriber([RecognizedLine(0.0, 3.0, "Bonjour.")]),
        "mailer": lambda *_: asyncio.sleep(0),
    }
    asyncio.run(transcribe_file_task(ctx, meeting_id, ".mp3"))
    meeting = asyncio.run(store.get(meeting_id))
    assert meeting is not None and meeting.generation_job is not None
    job_id = meeting.generation_job.id
    assert redis.jobs == [
        (
            "generate_minutes_task",
            f"minutes:{meeting_id}:{job_id}",
            {"meeting_id": meeting_id, "generation_id": job_id},
        )
    ]
    # The final segments are stored with the transcript, in one transaction.
    assert [s.text for s in asyncio.run(segments.list(meeting_id))] == ["Bonjour."]
