"""Persisted MVP record; separate from Thierry's meeting lifecycle in PR #197."""

from datetime import UTC, datetime
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, Field

from baraza.adapters.base import CaptureStatus
from baraza.core.anti_invention import Correction
from baraza.core.minutes import Minutes
from baraza.core.transcript import Transcript


class MinutesRevision(BaseModel):
    """One saved version of the minutes: the assistant's draft, then each human save."""

    version: int
    saved_by: str
    saved_at: datetime
    status: Literal["draft", "validated"]
    content: Minutes


class GenerationJob(BaseModel):
    id: str = Field(default_factory=lambda: uuid4().hex)
    type: Literal["generate_minutes"] = "generate_minutes"
    status: Literal["queued", "running", "completed", "failed"] = "queued"
    attempts: int = 0
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    last_error: str | None = None


class Meeting(BaseModel):
    capture_id: str
    title: str
    meeting_url: str
    adapter: str
    template: str = "standard"
    participants_informed: Literal[True]
    started_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    status: CaptureStatus = CaptureStatus.WAITING_ADMISSION
    transcript: Transcript | None = None
    minutes: Minutes | None = None
    # Traces des contrôles anti-invention, montrées aux relecteurs avec le brouillon.
    corrections: list[Correction] = Field(default_factory=list)
    prompt_version: str | None = None
    # Model that wrote the current draft (setting at generation time), shown with the draft.
    model_name: str | None = None
    # Review state of the minutes (see baraza.core.minutes_review).
    minutes_status: Literal["draft", "validated"] = "draft"
    minutes_version: int = 0
    validated_by: str | None = None
    validated_at: datetime | None = None
    revisions: list[MinutesRevision] = Field(default_factory=list)
    error: str | None = None
    simulated: bool = False
    # Who started the meeting (their email when signed in): the person notified about the draft.
    created_by: str | None = None
    participant_emails: list[str] = Field(default_factory=list)
    stop_requested: bool = False
    generation_job: GenerationJob | None = None

    def queue_generation(self) -> None:
        self.status = CaptureStatus.PROCESSING
        self.error = None
        self.generation_job = GenerationJob()

    def generation_queue_failed(self, message: str, *, keep_draft: bool = False) -> None:
        self.status = CaptureStatus.DONE if keep_draft else CaptureStatus.FAILED
        self.error = message
        if self.generation_job is not None:
            self.generation_job.status = "failed"
            self.generation_job.last_error = message
            self.generation_job.updated_at = datetime.now(UTC)
