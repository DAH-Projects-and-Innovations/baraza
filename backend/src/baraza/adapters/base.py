"""Capture adapter contract.

A contributor should be able to write an adapter by reading only this file
and ``baraza.core.transcript``. See docs/adapters.md.
"""

from abc import ABC, abstractmethod
from enum import StrEnum

from pydantic import BaseModel

from baraza.core.capture_failures import FailureKind
from baraza.core.transcript import Transcript


class CaptureStatus(StrEnum):
    WAITING_ADMISSION = "waiting_admission"
    CAPTURING = "capturing"
    PROCESSING = "processing"
    DONE = "done"
    FAILED = "failed"


class AdapterCapabilities(BaseModel):
    platforms: list[str]
    realtime: bool
    provides_speaker_names: bool


class CaptureAdapter(ABC):
    """Interface shared by all adapters."""

    #: Stable identifier, copied into ``Transcript.source_adapter``.
    name: str

    @abstractmethod
    def capabilities(self) -> AdapterCapabilities: ...

    def restore_capture(self, capture_id: str, meeting_url: str) -> None:  # noqa: B027
        """Re-register a capture started before a restart, from trusted storage.

        Adapters that keep in-memory handles override this; others need nothing.
        """

    @abstractmethod
    async def start(self, meeting_url: str) -> str:
        """Start capturing and return a capture identifier."""

    async def abandon(self, meeting_url: str) -> None:  # noqa: B027
        """Best effort: stop a bot that ``start`` may have created before it failed.

        Called only when the start failed ambiguously (timeout, server error). Must not raise.
        """

    def failure_kind(self, capture_id: str) -> FailureKind | None:
        """Why the capture failed, once ``status`` has returned FAILED; None if unknown."""
        return None

    @abstractmethod
    async def stop(self, capture_id: str) -> None: ...

    @abstractmethod
    async def status(self, capture_id: str) -> CaptureStatus: ...

    @abstractmethod
    async def fetch_transcript(self, capture_id: str) -> Transcript:
        """Return the transcript in the common format once capture is done."""
