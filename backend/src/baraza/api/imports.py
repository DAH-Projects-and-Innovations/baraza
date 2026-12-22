"""Import a meeting from a file: the fallback when the bot cannot join a call.

- A JSON transcript in the common format goes straight to draft generation.
- An audio or video recording is stored for the worker, transcribed, then drafted. The file is
  deleted once transcribed (``BARAZA_DELETE_AUDIO_AFTER_TRANSCRIPTION``).

The same consent rule as a live capture applies: the person confirms that participants were
informed.
"""

import json
import uuid
from datetime import UTC, date, datetime, time
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, UploadFile
from pydantic import ValidationError

from baraza.adapters.base import CaptureStatus
from baraza.api.captures import CaptureResponse, capture_response
from baraza.api.meeting_access import require_creator
from baraza.api.meetings import ActorDep, MeetingStoreDep, QueueDep, submit_transcript
from baraza.config import get_settings
from baraza.core.meeting_record import Meeting
from baraza.core.templates import TEMPLATES
from baraza.core.transcript import Transcript
from baraza.core.transcription import MEDIA_EXTENSIONS, SOURCE_ADAPTER

router = APIRouter(prefix="/imports", tags=["imports"])

CHUNK = 1024 * 1024
JSON_MAX_BYTES = 10 * 1024 * 1024
INVALID_TRANSCRIPT = "Invalid transcript: check schema_version, non-empty segments and timestamps."


def upload_path(meeting_id: str, extension: str) -> Path:
    """Where the worker finds an uploaded recording. Both parts come from us, never the client."""
    if extension not in MEDIA_EXTENSIONS or not meeting_id.isalnum():
        raise ValueError("Unexpected upload name")
    return get_settings().upload_dir / f"{meeting_id}{extension}"


async def save_upload(file: UploadFile, target: Path, limit: int) -> None:
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    size = 0
    try:
        with target.open("xb") as out:
            while chunk := await file.read(CHUNK):
                size += len(chunk)
                if size > limit:
                    raise HTTPException(
                        status_code=413,
                        detail=f"The file is larger than {limit // CHUNK} MB.",
                    )
                out.write(chunk)
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    if size == 0:
        target.unlink(missing_ok=True)
        raise HTTPException(status_code=422, detail="The file is empty.")


# Like starting a capture: readers cannot create meetings.
@router.post("", status_code=201, dependencies=[Depends(require_creator)])
async def import_file(
    file: UploadFile,
    title: Annotated[str, Form(min_length=1, max_length=200)],
    participants_informed: Annotated[bool, Form()],
    store: MeetingStoreDep,
    queue: QueueDep,
    actor: ActorDep,
    template: Annotated[str | None, Form()] = None,
    meeting_date: Annotated[date | None, Form()] = None,
) -> CaptureResponse:
    """Create a meeting from a transcript (.json) or a recording (audio or video)."""
    if not participants_informed:
        raise HTTPException(
            status_code=422, detail="Confirm that participants were informed and consented."
        )
    title = title.strip()
    if not title:
        raise HTTPException(status_code=422, detail="Enter a meeting title.")
    if template is not None and template not in TEMPLATES:
        raise HTTPException(status_code=422, detail="Unknown minutes template")
    extension = Path(file.filename or "").suffix.lower()
    if extension != ".json" and extension not in MEDIA_EXTENSIONS:
        accepted = ", ".join(sorted({".json", *MEDIA_EXTENSIONS}))
        raise HTTPException(status_code=415, detail=f"Unsupported file type. Accepted: {accepted}")

    transcript: Transcript | None = None
    if extension == ".json":
        raw = await file.read(JSON_MAX_BYTES + 1)
        if len(raw) > JSON_MAX_BYTES:
            raise HTTPException(status_code=413, detail="The transcript is larger than 10 MB.")
        try:
            transcript = Transcript.model_validate(json.loads(raw))
        except (ValueError, ValidationError) as error:
            # Never echo the input: it is private transcript text.
            raise HTTPException(status_code=422, detail=INVALID_TRANSCRIPT) from error

    started_at = (
        datetime.combine(meeting_date, time(), tzinfo=UTC)
        if meeting_date is not None
        else transcript.meeting.started_at
        if transcript is not None
        else datetime.now(UTC)
    )
    meeting = Meeting(
        capture_id=uuid.uuid4().hex,
        title=title,
        meeting_url="",
        adapter=SOURCE_ADAPTER,
        participants_informed=True,
        template=template or get_settings().default_template,
        started_at=started_at,
        status=CaptureStatus.CAPTURING,
        created_by=actor,
    )

    if transcript is not None:
        await store.save(meeting)
        payload = transcript.model_dump(mode="json")
        meeting = await submit_transcript(meeting, payload, store, queue)
        return capture_response(meeting)

    target = upload_path(meeting.capture_id, extension)
    await save_upload(file, target, get_settings().upload_max_mb * CHUNK)
    try:
        await store.save(meeting)
        await queue.enqueue_transcription(meeting.capture_id, extension)
    except Exception as error:
        target.unlink(missing_ok=True)
        meeting.status = CaptureStatus.FAILED
        meeting.error = "Transcription could not be queued. Import the file again later."
        await store.save(meeting)
        raise HTTPException(status_code=503, detail=meeting.error) from error
    return capture_response(meeting)
