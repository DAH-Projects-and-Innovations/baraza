import base64
import io
import json
import struct
import wave

import pytest

from scripts.recover_vexa_audio import accepted_segments, make_windows, read_frames, write_private


def frame(ts, channel=1, name=None, samples=None):
    samples = samples or (0.1,) * 160
    return {"ts": ts, "speakerIndex": channel, "speakerName": name, "samples": samples}


def segment(**changes):
    return {
        "start": 0.0,
        "end": 0.01,
        "text": "Une phrase correctement reconnue.",
        "avg_logprob": -0.2,
        "no_speech_prob": 0.01,
        "compression_ratio": 1.0,
        **changes,
    }


def test_separate_channels_and_missing_audio_keep_original_timing():
    windows = make_windows([frame(1000), frame(3000), frame(3000, channel=2)])
    assert len(windows) == 2
    assert windows[0]["offset"] == 0
    assert windows[1]["offset"] == 2
    with wave.open(io.BytesIO(windows[0]["wav"])) as audio:
        assert audio.getnframes() == 32160
        pcm = struct.unpack("<32160h", audio.readframes(audio.getnframes()))
        assert any(pcm[:160])
        assert not any(pcm[160:32000])
        assert any(pcm[32000:])


def test_low_confidence_and_empty_text_are_not_importable_speech():
    window = make_windows([frame(1000)])[0]
    payload = {"segments": [segment(avg_logprob=-1.8), segment(text="..."), segment(text="Oui")]}
    assert accepted_segments(payload, window) == []


def test_recovered_timestamps_are_offset_and_names_are_not_guessed():
    windows = make_windows([frame(1000), frame(22000, name="A"), frame(22005, name="B")])
    recovered = accepted_segments({"segments": [segment(end=0.02)]}, windows[1])
    assert recovered[0]["start"] == 21
    assert recovered[0]["speaker"] == "Locuteur non identifié"
    known = make_windows([frame(1000, name="A")])[0]
    assert accepted_segments({"segments": [segment()]}, known)[0]["speaker"] == "A"


@pytest.mark.parametrize("end", [4, float("nan"), float("inf"), -1])
def test_provider_cannot_invent_timestamps_outside_submitted_audio(end):
    window = make_windows([frame(1000)])[0]
    assert accepted_segments({"segments": [segment(end=end)]}, window) == []
    assert window["rejected_segments"] == 1


def test_overlapping_callback_timestamps_never_erase_captured_samples():
    windows = make_windows(
        [
            frame(1000, samples=(0.1,) * 160),
            frame(1002, samples=(-0.1,) * 160),
        ]
    )
    with wave.open(io.BytesIO(windows[0]["wav"])) as audio:
        assert audio.getnframes() == 320
        pcm = struct.unpack("<320h", audio.readframes(audio.getnframes()))
        assert all(value > 0 for value in pcm[:160])
        assert all(value < 0 for value in pcm[160:])
    assert windows[0]["timing_repaired_frames"] == 1


def test_repeated_hallucination_is_not_promoted_even_with_good_confidence():
    window = make_windows([frame(1000)])[0]
    assert accepted_segments({"segments": [segment(), segment(), segment()]}, window) == []


def test_model_cannot_promote_speech_in_an_uncaptured_silence_gap():
    window = make_windows([frame(1000), frame(3000)])[0]
    assert accepted_segments({"segments": [segment(start=1.0, end=1.5)]}, window) == []
    assert window["rejected_segments"] == 1


def test_invalid_pcm_cannot_be_silently_replayed(tmp_path):
    path = tmp_path / "capture.jsonl"
    path.write_text(
        json.dumps({"sample_rate": 16000})
        + "\n"
        + json.dumps(
            {
                "ts": 1000,
                "speakerIndex": 1,
                "pcm_len": 5,
                "pcm": base64.b64encode(struct.pack("<f", 0.1)).decode(),
            }
        )
    )
    with pytest.raises(ValueError, match="PCM length mismatch"):
        read_frames(path)


def test_progress_checkpoint_does_not_replace_completed_segments_with_logs(tmp_path):
    path = tmp_path / "transcript.json"
    write_private(path, {"segments": [segment()]})
    write_private(path.with_suffix(".progress.json"), {"windows_completed": 1})
    assert len(json.loads(path.read_text())["segments"]) == 1
    assert json.loads(path.with_suffix(".progress.json").read_text())["windows_completed"] == 1
