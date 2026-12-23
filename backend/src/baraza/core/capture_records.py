"""Finalize a capture and its transcript using the same rules in API and worker."""

from baraza.adapters.base import CaptureAdapter, CaptureStatus
from baraza.adapters.vexa import VexaAdapter
from baraza.core.capture_failures import failure_message
from baraza.core.meeting_record import Meeting
from baraza.core.segments import TranscriptSegment
from baraza.core.transcript import Transcript
from baraza.storage.sql import SqlMeetingStore


async def finalize_transcript(
    meeting: Meeting, transcript: Transcript, store: SqlMeetingStore
) -> bool:
    previous = meeting.model_dump_json()
    transcript.meeting.title = meeting.title
    transcript.segments.sort(key=lambda segment: (segment.start, segment.end))
    meeting.transcript = transcript
    meeting.queue_generation()
    segments = [
        TranscriptSegment(
            **segment.model_dump(),
            meeting_id=meeting.capture_id,
            segment_id=f"final-{index:08d}",
            language=transcript.language,
        )
        for index, segment in enumerate(transcript.segments)
    ]
    return await store.replace_if_unchanged(meeting, previous, final_segments=segments)


async def refresh_record_capture(
    meeting: Meeting, store: SqlMeetingStore, adapter: CaptureAdapter
) -> tuple[Meeting | None, bool]:
    capture_id = meeting.capture_id
    adapter.restore_capture(capture_id, meeting.meeting_url)
    status = await adapter.status(capture_id)
    if status in (CaptureStatus.DONE, CaptureStatus.PROCESSING):
        transcript = await adapter.fetch_transcript(capture_id)
        claimed = await finalize_transcript(meeting, transcript, store)
        return (meeting, True) if claimed else (None, False)
    if meeting.status == status:
        return meeting, False
    previous = meeting.model_dump_json()
    joined = meeting.status == CaptureStatus.WAITING_ADMISSION and status == CaptureStatus.CAPTURING
    meeting.status = status
    if status == CaptureStatus.FAILED:
        meeting.error = failure_message(adapter.failure_kind(capture_id))
    if not await store.replace_if_unchanged(meeting, previous):
        return None, False
    if joined and isinstance(adapter, VexaAdapter):
        await adapter.announce_join(capture_id)
    return meeting, False
