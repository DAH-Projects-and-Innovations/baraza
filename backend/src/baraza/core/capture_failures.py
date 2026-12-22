"""Why a live capture failed, in words the organizer can act on.

The capture service gives a reason code (Vexa: ``completion_reason`` and ``failure_stage``). The
codes are hints, not a contract: anything not recognized gets the generic message. Reason codes
hold no meeting content, so they may be logged.
"""

from typing import Literal

FailureKind = Literal["join_refused", "not_admitted", "unknown"]

MESSAGES: dict[FailureKind, str] = {
    "join_refused": (
        "Google Meet refused the assistant before it reached the waiting room. The meeting "
        "probably only accepts invited people: in Meet, open Host controls and set Meeting access "
        "to Trusted or Open, then start a new capture. If it still fails, import the recording."
    ),
    "not_admitted": (
        "Nobody admitted the assistant in time, or it was denied. Start a new capture and admit "
        "it when Meet asks."
    ),
    "unknown": "The bot could not capture the meeting. Check admission and retry.",
}


def classify(reason: str | None, stage: str | None) -> FailureKind:
    reason = (reason or "").lower()
    stage = (stage or "").lower()
    if "admission" in reason or "admit" in reason or stage == "awaiting_admission":
        return "not_admitted"
    if "join" in reason or stage in {"joining", "requested"}:
        return "join_refused"
    return "unknown"


def failure_message(kind: FailureKind | None) -> str:
    return MESSAGES[kind or "unknown"]
