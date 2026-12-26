"""Replay preserved Vexa PCM through local ASR, sequentially and with original timing.

Outputs a partial transcript file; never imports it or prints participant speech.
"""

import argparse
import base64
import io
import json
import math
import os
import struct
import sys
import time
import wave
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

RATE = 16000


def read_frames(path: Path) -> list[dict[str, Any]]:
    frames = []
    with path.open(encoding="utf-8") as source:
        header = json.loads(next(source))
        if header.get("sample_rate") != RATE:
            raise ValueError("Only 16 kHz capture tapes are supported")
        for line in source:
            frame = json.loads(line)
            if "pcm" not in frame:
                continue
            if not math.isfinite(frame["ts"]) or not isinstance(frame["speakerIndex"], int):
                raise ValueError("Invalid capture timestamp or channel")
            raw = base64.b64decode(frame["pcm"], validate=True)
            if len(raw) != frame["pcm_len"] * 4 or not raw:
                raise ValueError("PCM length mismatch")
            samples = struct.unpack(f"<{frame['pcm_len']}f", raw)
            if not all(math.isfinite(sample) and abs(sample) <= 1.01 for sample in samples):
                raise ValueError("Invalid floating-point PCM")
            frames.append({**frame, "samples": samples})
    if not frames:
        raise ValueError("No audio frames were recorded")
    return sorted(frames, key=lambda f: (f["ts"], f["speakerIndex"]))


def make_windows(frames: list[dict[str, Any]], seconds: int = 20) -> list[dict[str, Any]]:
    if not 4 <= seconds <= 28:
        raise ValueError("Window duration must be between 4 and 28 seconds")
    origin = min(f["ts"] for f in frames)
    groups = defaultdict(list)
    for frame in frames:
        bucket = int((frame["ts"] - origin) // (seconds * 1000))
        groups[(bucket, frame["speakerIndex"])].append(frame)
    windows = []
    for (bucket, channel), selected in sorted(groups.items()):
        start = selected[0]["ts"]
        # Arrival clocks can overlap when browser callbacks are delayed. Append
        # ALL samples in their recorded order; never overwrite earlier PCM with
        # a later frame. Keep real positive gaps as silence. Repaired timestamps
        # are estimates, recorded explicitly in the recovery report.
        samples: list[int] = []
        placed = []
        shifted_frames = 0
        for frame in selected:
            nominal = round((frame["ts"] - start) * RATE / 1000)
            offset = max(nominal, len(samples))
            shifted_frames += offset > nominal
            values = [round(max(-1, min(1, s)) * 32767) for s in frame["samples"]]
            samples.extend([0] * (offset - len(samples)))
            samples.extend(values)
            placed.append({**frame, "placed_start": offset / RATE})
        if len(samples) > RATE * 30:
            raise ValueError("Capture frame exceeds the ASR window limit")
        data = io.BytesIO()
        with wave.open(data, "wb") as output:
            output.setnchannels(1)
            output.setsampwidth(2)
            output.setframerate(RATE)
            output.writeframes(struct.pack(f"<{len(samples)}h", *samples))
        windows.append(
            {
                "channel": channel,
                "bucket": bucket,
                "offset": (start - origin) / 1000,
                "duration": len(samples) / RATE,
                "wav": data.getvalue(),
                "frames": placed,
                "timing_repaired_frames": shifted_frames,
            }
        )
    return windows


def accepted_segments(payload: dict[str, Any], window: dict[str, Any]) -> list[dict[str, Any]]:
    result = []
    texts = [s.get("text", "").strip().casefold() for s in payload.get("segments", [])]
    rejected = 0
    for segment in payload.get("segments", []):
        start, end = float(segment["start"]), float(segment["end"])
        if not (
            math.isfinite(start)
            and math.isfinite(end)
            and 0 <= start <= end <= window["duration"] + 0.05
        ):
            # Whisper can emit hallucinated tails beyond the real audio. Reject
            # those segments while allowing the remaining windows to be tested.
            rejected += 1
            continue
        text = segment.get("text", "").strip()
        scores = [
            float(segment.get(key, 0))
            for key in (
                "avg_logprob",
                "no_speech_prob",
                "compression_ratio",
            )
        ]
        if (
            not all(math.isfinite(score) for score in scores)
            or not any(c.isalpha() for c in text)
            or scores[0] < -1.3
            or scores[2] > 2.4
            or (scores[1] > 0.6 and scores[0] < -1)
            or (len(text.split()) <= 1 and len(text) < 10)
            or texts.count(text.casefold()) >= 3
        ):
            rejected += 1
            continue
        # A channel may rotate between participants. Use its carried name only
        # when every overlapping captured frame agrees; never infer identity.
        overlap = [
            f
            for f in window["frames"]
            if (f["placed_start"] < end and f["placed_start"] + len(f["samples"]) / RATE > start)
        ]
        if not overlap:
            rejected += 1
            continue
        names = {(f.get("speakerName") or "").strip() for f in overlap}
        speaker = (
            next(iter(names)) if len(names) == 1 and "" not in names else "Locuteur non identifié"
        )
        result.append(
            {
                "speaker": speaker,
                "start": window["offset"] + start,
                "end": window["offset"] + min(end, window["duration"]),
                "text": text,
            }
        )
    window["rejected_segments"] = rejected
    return result


def write_private(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as output:
        json.dump(data, output, ensure_ascii=False)
    temporary.replace(path)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tape", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--service-url", default="http://127.0.0.1:28000")
    parser.add_argument("--language", default="fr")
    parser.add_argument("--window-seconds", type=int, default=20)
    parser.add_argument("--timeout", type=float, default=120)
    args = parser.parse_args()
    frames = read_frames(args.tape)
    windows = make_windows(frames, args.window_seconds)
    start = frames[0]["ts"]
    transcript = {
        "schema_version": "1.0",
        "language": args.language,
        "source_adapter": "vexa-native-offline-partial",
        "meeting": {
            "title": "Capture partielle — récupération audio Google Meet",
            "started_at": datetime.fromtimestamp(start / 1000, UTC).isoformat(),
            "platform": "google_meet",
        },
        "participants": [],
        "segments": [],
    }
    progress = {
        "partial_capture": True,
        "windows_total": len(windows),
        "windows_completed": 0,
        "timing_repaired_frames": sum(w["timing_repaired_frames"] for w in windows),
        "rejected_segments": 0,
    }
    write_private(args.output.with_suffix(".progress.json"), progress)
    with httpx.Client(timeout=args.timeout, trust_env=False) as client:
        client.get(args.service_url.rstrip("/") + "/health").raise_for_status()
        for index, window in enumerate(windows):
            before = time.monotonic()
            response = client.post(
                args.service_url.rstrip("/") + "/v1/audio/transcriptions",
                files={"file": ("real-capture.wav", window["wav"], "audio/wav")},
                data={
                    "model": "whisper-1",
                    "language": args.language,
                    "response_format": "verbose_json",
                },
            )
            response.raise_for_status()
            accepted = accepted_segments(response.json(), window)
            transcript["segments"].extend(accepted)
            transcript["segments"].sort(key=lambda s: (s["start"], s["end"]))
            # Checkpoint after every response; a late timeout cannot erase
            # already recovered speech. No automatic upload or LLM call.
            write_private(args.output, transcript)
            progress.update(
                windows_completed=index + 1,
                recovered_segments=len(transcript["segments"]),
            )
            progress["rejected_segments"] += window["rejected_segments"]
            write_private(args.output.with_suffix(".progress.json"), progress)
            print(
                json.dumps(
                    {
                        **progress,
                        "last_http": response.status_code,
                        "last_seconds": round(time.monotonic() - before, 2),
                    }
                ),
                flush=True,
            )
    return 0 if transcript["segments"] else 2


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, httpx.HTTPError) as error:
        # Provider payloads or exception strings may contain private speech.
        print(json.dumps({"recovery_failed": type(error).__name__}), flush=True)
        sys.exit(1)
