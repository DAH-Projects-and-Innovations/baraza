"""Transcribe an uploaded recording into the common transcript format.

This is the fallback when the meeting bot cannot join: the organizer records the meeting (or
exports the platform's recording) and imports the file.

Speech recognition uses faster-whisper, an optional dependency (``uv sync --extra
transcription``; the Docker image installs it). There is no speaker separation yet: every
line is attributed to "Speaker 1", and a reviewer can rename it. The transcript never claims
to know who spoke.
"""

import importlib
from dataclasses import dataclass
from datetime import datetime
from functools import cached_property
from pathlib import Path
from typing import Any, Protocol

from baraza.config import Settings
from baraza.core.transcript import MeetingMetadata, Participant, Segment, Transcript

UNKNOWN_SPEAKER = "Speaker 1"
SOURCE_ADAPTER = "file_import"

# Containers faster-whisper (through PyAV) reads. JSON is the common transcript format itself.
MEDIA_EXTENSIONS = frozenset(
    {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".oga", ".opus", ".flac", ".webm", ".mp4", ".mkv"}
)


class TranscriptionUnavailable(RuntimeError):
    """faster-whisper is not installed in this environment."""


class NoSpeechFound(ValueError):
    """The recording contains no recognizable speech."""


@dataclass(frozen=True)
class RecognizedLine:
    start: float
    end: float
    text: str


@dataclass(frozen=True)
class Recognition:
    lines: list[RecognizedLine]
    language: str
    duration: float | None = None


class Transcriber(Protocol):
    def transcribe(self, path: Path) -> Recognition: ...


class WhisperTranscriber:
    """faster-whisper on the worker. The model loads on first use, then stays in memory.

    ``BARAZA_WHISPER_MODEL`` is a model size ("small") or a local directory. A size is
    downloaded from Hugging Face on first use; set a local directory for an offline deployment.
    """

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    @cached_property
    def model(self) -> Any:
        try:
            module = importlib.import_module("faster_whisper")
        except ImportError as error:
            raise TranscriptionUnavailable(
                "Recording import needs faster-whisper: uv sync --extra transcription"
            ) from error
        return module.WhisperModel(
            self.settings.whisper_model,
            device=self.settings.whisper_device,
            compute_type=self.settings.whisper_compute_type,
        )

    def transcribe(self, path: Path) -> Recognition:
        segments, info = self.model.transcribe(
            str(path),
            language=self.settings.whisper_language or None,
            vad_filter=True,
        )
        # ``segments`` is lazy: recognition happens while iterating.
        lines = [
            RecognizedLine(start=float(s.start), end=float(s.end), text=s.text.strip())
            for s in segments
            if s.text.strip()
        ]
        return Recognition(
            lines=lines,
            language=info.language if len(info.language or "") == 2 else "und",
            duration=float(info.duration) if info.duration else None,
        )


def recognition_to_transcript(
    recognition: Recognition, *, title: str, started_at: datetime
) -> Transcript:
    if not recognition.lines:
        raise NoSpeechFound("No speech was recognized in the file.")
    duration = recognition.duration
    if duration is not None:
        # Recognition can end a few milliseconds past the container's announced duration.
        duration = max(duration, *(line.end for line in recognition.lines))
    return Transcript(
        meeting=MeetingMetadata(
            title=title,
            started_at=started_at,
            duration_seconds=duration,
            platform="file",
        ),
        participants=[Participant(name=UNKNOWN_SPEAKER)],
        segments=[
            Segment(
                speaker=UNKNOWN_SPEAKER,
                start=line.start,
                end=max(line.end, line.start),
                text=line.text,
            )
            for line in recognition.lines
        ],
        language=recognition.language,
        source_adapter=SOURCE_ADAPTER,
    )
