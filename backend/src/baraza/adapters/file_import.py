"""File import adapter (fallback path, works for any platform).

Parses a JSON transcript in the common format. Recordings are transcribed by
``baraza.core.transcription`` on the worker; ``POST /imports`` accepts both (docs/file-import.md).
Speaker separation (pyannote.audio) is not done yet.
"""

from baraza.core.transcript import Transcript


def import_transcript_json(raw: bytes | str) -> Transcript:
    return Transcript.model_validate_json(raw)
