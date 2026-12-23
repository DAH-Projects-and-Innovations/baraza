"""SQLAlchemy storage for transcript segments (PostgreSQL in production)."""

from sqlalchemy import (
    JSON,
    Boolean,
    Float,
    String,
    Text,
    cast,
    delete,
    insert,
    select,
    type_coerce,
    update,
)
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker
from sqlalchemy.orm import Mapped, mapped_column

from baraza.adapters.base import CaptureStatus
from baraza.core.meeting_record import Meeting
from baraza.core.segments import TranscriptSegment
from baraza.db.base import Base


class SegmentRow(Base):
    __tablename__ = "transcript_segments"

    meeting_id: Mapped[str] = mapped_column(String(200), primary_key=True)
    segment_id: Mapped[str] = mapped_column(String(200), primary_key=True)
    speaker: Mapped[str] = mapped_column(String(200))
    speaker_id: Mapped[str | None] = mapped_column(String(200), nullable=True)
    start: Mapped[float] = mapped_column(Float, index=True)
    end: Mapped[float] = mapped_column(Float)
    text: Mapped[str] = mapped_column(Text)
    language: Mapped[str | None] = mapped_column(String(16), nullable=True)
    is_final: Mapped[bool] = mapped_column(Boolean, default=True)


class SqlSegmentStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine
        self._sessions = async_sessionmaker(engine, expire_on_commit=False)

    async def replace(self, meeting_id: str, segments: list[TranscriptSegment]) -> None:
        async with self._sessions() as session, session.begin():
            await session.execute(delete(SegmentRow).where(SegmentRow.meeting_id == meeting_id))
            session.add_all(SegmentRow(**segment.model_dump()) for segment in segments)

    async def upsert(self, segments: list[TranscriptSegment]) -> None:
        async with self._sessions() as session, session.begin():
            for segment in segments:
                current = await session.get(SegmentRow, (segment.meeting_id, segment.segment_id))
                if current is None or not current.is_final or segment.is_final:
                    await session.merge(SegmentRow(**segment.model_dump()))

    async def list(self, meeting_id: str) -> list[TranscriptSegment]:
        statement = (
            select(SegmentRow)
            .where(SegmentRow.meeting_id == meeting_id)
            .order_by(SegmentRow.start, SegmentRow.end, SegmentRow.segment_id)
        )
        async with self._sessions() as session:
            rows = (await session.scalars(statement)).all()
        return [
            TranscriptSegment(
                meeting_id=r.meeting_id,
                segment_id=r.segment_id,
                speaker=r.speaker,
                speaker_id=r.speaker_id,
                start=r.start,
                end=r.end,
                text=r.text,
                language=r.language,
                is_final=r.is_final,
            )
            for r in rows
        ]


class MeetingRecordRow(Base):
    __tablename__ = "meeting_records"

    capture_id: Mapped[str] = mapped_column(String(200), primary_key=True)
    payload: Mapped[str] = mapped_column(Text)


class SqlMeetingStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine
        self._sessions = async_sessionmaker(engine, expire_on_commit=False)

    async def get(self, capture_id: str) -> Meeting | None:
        async with self._sessions() as session:
            row = await session.get(MeetingRecordRow, capture_id)
            return Meeting.model_validate_json(row.payload) if row else None

    async def save(self, meeting: Meeting) -> None:
        async with self._sessions() as session, session.begin():
            await session.merge(
                MeetingRecordRow(capture_id=meeting.capture_id, payload=meeting.model_dump_json())
            )

    async def list_all(self) -> list[Meeting]:
        """Every meeting record. Fine for a pilot; add indexed columns before it grows."""
        async with self._sessions() as session:
            rows = (await session.scalars(select(MeetingRecordRow))).all()
        return [Meeting.model_validate_json(row.payload) for row in rows]

    async def list_in_progress(
        self, *statuses: CaptureStatus, adapter: str | None = None
    ) -> list[Meeting]:
        raw = MeetingRecordRow.payload
        payload = (
            type_coerce(raw, JSON) if self._engine.dialect.name == "sqlite" else cast(raw, JSON)
        )
        statement = select(raw).where(payload["status"].as_string().in_(statuses))
        if adapter is not None:
            statement = statement.where(payload["adapter"].as_string() == adapter)
        async with self._sessions() as session:
            return [
                Meeting.model_validate_json(value) for value in await session.scalars(statement)
            ]

    async def replace_if_unchanged(
        self,
        meeting: Meeting,
        previous: str,
        *,
        final_segments: list[TranscriptSegment] | None = None,
    ) -> bool:
        """Claim a transition without overwriting a concurrent stop or worker result."""
        async with self._engine.begin() as connection:
            payload = await connection.scalar(
                select(MeetingRecordRow.payload).where(
                    MeetingRecordRow.capture_id == meeting.capture_id
                )
            )
            if (
                payload is None
                or Meeting.model_validate_json(payload).model_dump_json() != previous
            ):
                return False
            result = await connection.execute(
                update(MeetingRecordRow)
                .where(
                    MeetingRecordRow.capture_id == meeting.capture_id,
                    MeetingRecordRow.payload == payload,
                )
                .values(payload=meeting.model_dump_json())
            )
            if result.rowcount != 1:
                return False
            if final_segments is not None:
                await connection.execute(
                    delete(SegmentRow).where(SegmentRow.meeting_id == meeting.capture_id)
                )
                await connection.execute(
                    insert(SegmentRow), [segment.model_dump() for segment in final_segments]
                )
            return True
