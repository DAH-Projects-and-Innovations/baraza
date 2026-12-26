"""The local ASR keeps health responsive and bounds work during overload."""

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

from fastapi.testclient import TestClient

from scripts.whisper_local import create_app


class Model:
    def __init__(self, block=False):
        self.block = block
        self.entered = threading.Event()
        self.release = threading.Event()
        self.calls = []

    def transcribe(self, audio, **options):
        def segments():
            if "word_timestamps" not in options:  # warm-up
                return
            self.calls.append(options)
            self.entered.set()
            if self.block:
                assert self.release.wait(4)
            yield SimpleNamespace(
                start=0.0,
                end=0.8,
                text=" Une phrase de test.",
                avg_logprob=-0.2,
                no_speech_prob=0.01,
                compression_ratio=1.1,
                words=[SimpleNamespace(start=0.0, end=0.2, word="Une", probability=0.9)],
            )

        return segments(), SimpleNamespace(language="fr", language_probability=1.0)


def post(client, **fields):
    return client.post(
        "/v1/audio/transcriptions",
        files={"file": ("audio.wav", b"test", "audio/wav")},
        data=fields,
    )


def test_vexa_form_returns_timestamps_and_scores_without_loading_requested_models():
    model = Model()
    with TestClient(create_app(lambda: model, lambda _: range(16000))) as client:
        response = post(client, model="whisper-1", language="fr", timestamp_granularities="word")
        assert response.status_code == 200
        assert response.json()["segments"][0]["words"][0]["word"] == "Une"
        assert response.json()["segments"][0]["avg_logprob"] == -0.2
        assert response.json()["duration"] == 1.0
        assert model.calls[0]["beam_size"] == 1
        assert model.calls[0]["condition_on_previous_text"] is False
        assert post(client, model="uninstalled/model").status_code == 400
        assert len(model.calls) == 1


def test_lazy_decoder_does_not_block_health_and_overload_gets_explicit_backpressure():
    model = Model(block=True)
    with (
        TestClient(create_app(lambda: model, lambda _: range(16000))) as client,
        ThreadPoolExecutor(max_workers=2) as callers,
    ):
        first = callers.submit(post, client)
        try:
            assert model.entered.wait(2)
            second = callers.submit(post, client)
            deadline = time.monotonic() + 2
            while client.get("/health").json()["admitted_requests"] != 2:
                assert time.monotonic() < deadline
                time.sleep(0.01)
            overloaded = post(client)
            assert overloaded.status_code == 429
            assert overloaded.headers["Retry-After"] == "2"
            assert client.get("/health").status_code == 200
            assert len(model.calls) == 1
        finally:
            model.release.set()
        assert first.result(timeout=3).status_code == 200
        assert second.result(timeout=3).status_code == 200
        assert client.get("/health").json()["admitted_requests"] == 0


def test_bad_audio_releases_capacity_and_does_not_expose_input():
    def decode(data):
        if data == b"test":
            raise ValueError("private speech must never appear in the response")
        return range(16000)

    with TestClient(create_app(Model, decode)) as client:
        response = post(client)
        assert response.status_code == 422
        assert "private speech" not in response.text
        assert client.get("/health").json()["admitted_requests"] == 0


def test_audio_duration_is_bounded_before_inference():
    calls = 0

    def decode(_):
        nonlocal calls
        calls += 1
        return range(16000 if calls == 1 else 16000 * 31)

    model = Model()
    with TestClient(create_app(lambda: model, decode)) as client:
        assert post(client).status_code == 422
        assert model.calls == []
