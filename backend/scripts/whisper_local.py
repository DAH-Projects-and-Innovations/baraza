"""CPU Whisper endpoint for native Vexa, with one bounded inference queue.

Run in the optional faster-whisper environment, not the Baraza API environment:
python -m uvicorn --factory whisper_local:create_app --host 127.0.0.1 --port 28000
"""

import asyncio
import io
import math
import os
import wave
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from typing import Annotated, Any

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile

SAMPLE_RATE = 16000
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_AUDIO_SECONDS = 30


def load_model() -> Any:
    # Set these before loading numpy/BLAS/CTranslate2. CPU oversubscription makes
    # short concurrent requests slower than their client deadline.
    os.environ.setdefault("OMP_NUM_THREADS", "1")
    os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
    from faster_whisper import WhisperModel

    return WhisperModel(
        os.environ.get("WHISPER__MODEL", "Systran/faster-whisper-base"),
        device="cpu",
        compute_type="int8",
        cpu_threads=int(os.environ.get("WHISPER__CPU_THREADS", "1")),
        num_workers=1,
        local_files_only=True,
    )


def decode_audio(data: bytes) -> Any:
    from faster_whisper.audio import decode_audio as decode

    return decode(io.BytesIO(data), sampling_rate=SAMPLE_RATE)


def silence_wav() -> bytes:
    data = io.BytesIO()
    with wave.open(data, "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(SAMPLE_RATE)
        output.writeframes(bytes(SAMPLE_RATE * 2))
    return data.getvalue()


def create_app(
    model_factory: Callable[[], Any] = load_model,
    decoder: Callable[[bytes], Any] = decode_audio,
) -> FastAPI:
    """Inference, including lazy segment consumption, stays off the event loop."""
    executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="baraza-whisper")
    semaphore = asyncio.Semaphore(1)
    admitted = 0
    model: Any = None
    ready = False
    language_default = os.environ.get("DEFAULT_LANGUAGE", "fr")
    served_model = os.environ.get("WHISPER__MODEL", "Systran/faster-whisper-base")

    def initialize() -> Any:
        loaded = model_factory()
        segments, _ = loaded.transcribe(
            decoder(silence_wav()),
            language=language_default,
            beam_size=1,
            temperature=0.0,
            vad_filter=False,
            condition_on_previous_text=False,
        )
        for _ in segments:
            pass
        return loaded

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        nonlocal model, ready
        model = await asyncio.get_running_loop().run_in_executor(executor, initialize)
        ready = True
        try:
            yield
        finally:
            ready = False
            executor.shutdown(wait=True, cancel_futures=True)

    app = FastAPI(lifespan=lifespan)

    @app.get("/health")
    async def health() -> dict[str, Any]:
        if not ready:
            raise HTTPException(503, "Transcription model is not ready")
        return {"status": "ok", "inference_capacity": 1, "admitted_requests": admitted}

    def infer(data: bytes, language: str, prompt: str | None, words: bool) -> dict[str, Any]:
        try:
            audio = decoder(data)
        except Exception as error:
            raise HTTPException(422, "Invalid audio file") from error
        duration = len(audio) / SAMPLE_RATE
        if not 0 < duration <= MAX_AUDIO_SECONDS:
            raise HTTPException(422, "Audio must contain at most 30 seconds")
        try:
            segments, info = model.transcribe(
                audio,
                language=language,
                initial_prompt=prompt,
                beam_size=1,
                temperature=0.0,
                vad_filter=False,
                condition_on_previous_text=False,
                word_timestamps=words,
                # Avoid encoding thirty seconds of padded silence for a short
                # live utterance. Keep longer requests within Whisper's window.
                chunk_length=min(30, max(1, math.ceil(duration))),
            )
            result = []
            for segment in segments:
                item = {
                    key: getattr(segment, key)
                    for key in (
                        "start",
                        "end",
                        "text",
                        "avg_logprob",
                        "no_speech_prob",
                        "compression_ratio",
                    )
                }
                if not all(
                    math.isfinite(item[key])
                    for key in (
                        "start",
                        "end",
                        "avg_logprob",
                        "no_speech_prob",
                        "compression_ratio",
                    )
                ):
                    raise ValueError("Invalid inference metadata")
                if words:
                    item["words"] = [
                        {key: getattr(word, key) for key in ("start", "end", "word", "probability")}
                        for word in segment.words or []
                    ]
                result.append(item)
            return {
                "text": " ".join(s["text"].strip() for s in result).strip(),
                "language": info.language,
                "language_probability": info.language_probability,
                "duration": duration,
                "segments": result,
            }
        except ValueError as error:
            raise HTTPException(422, "Audio or transcription parameters are invalid") from error

    @app.post("/v1/audio/transcriptions")
    async def transcribe(
        request: Request,
        file: Annotated[UploadFile, File()],
        language: Annotated[str | None, Form()] = None,
        model: Annotated[str, Form()] = "whisper-1",
        response_format: Annotated[str, Form()] = "verbose_json",
        prompt: Annotated[str | None, Form()] = None,
    ) -> dict[str, Any]:
        nonlocal admitted
        if not ready:
            raise HTTPException(503, "Transcription model is not ready")
        if model not in ("whisper-1", served_model):
            raise HTTPException(400, "Requested model is not installed")
        if response_format not in ("json", "verbose_json"):
            raise HTTPException(400, "Use json or verbose_json response format")
        # One active request plus one waiter; retries get explicit backpressure
        # instead of occupying dozens of workers that keep running after timeout.
        if admitted >= 2:
            raise HTTPException(429, "Transcription capacity reached", headers={"Retry-After": "2"})
        admitted += 1
        acquired = False
        try:
            data = await file.read(MAX_UPLOAD_BYTES + 1)
            if len(data) > MAX_UPLOAD_BYTES:
                raise HTTPException(413, "Audio upload is too large")
            form = await request.form()
            words = "word" in (
                form.getlist("timestamp_granularities[]") + form.getlist("timestamp_granularities")
            )
            try:
                await asyncio.wait_for(semaphore.acquire(), timeout=5)
                acquired = True
            except TimeoutError as error:
                raise HTTPException(
                    429,
                    "Transcription is busy",
                    headers={"Retry-After": "2"},
                ) from error
            future = asyncio.get_running_loop().run_in_executor(
                executor,
                infer,
                data,
                language or language_default,
                prompt,
                words,
            )
            try:
                result = await asyncio.shield(future)
            except asyncio.CancelledError:
                # A disconnected client must not free capacity while its native
                # inference is still consuming CPU.
                try:
                    await asyncio.shield(future)
                finally:
                    raise
            if response_format == "json":
                return {"text": result["text"]}
            return result
        finally:
            if acquired:
                semaphore.release()
            admitted -= 1
            await file.close()

    return app
