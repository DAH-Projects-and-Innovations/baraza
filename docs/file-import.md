# Import a meeting from a file

When the assistant cannot join a call (see the
[first real capture attempt](reports/0040-real-meet-capture-attempt.md)), or the meeting happened
somewhere Baraza does not support, import it from a file. The draft, the review and the
validation are the same as for a live capture.

In the web interface: **New meeting → Import a file**. Through the API:

```bash
curl -b cookies.txt -F file=@meeting.m4a -F title="Weekly sync" \
  -F participants_informed=true -F meeting_date=2026-12-01 http://localhost:8000/imports
```

| Field | Required | Notes |
|---|---|---|
| `file` | yes | A transcript (`.json`) or a recording (see below). |
| `title` | yes | 1 to 200 characters. |
| `participants_informed` | yes | Must be `true`: the same consent rule as a live capture. |
| `template` | no | A minutes template id (`GET /templates`); the default otherwise. |
| `meeting_date` | no | `YYYY-MM-DD`. Used to read relative deadlines ("next Friday"). Defaults to the transcript's date, or the upload date. |

The answer has the same shape as `POST /captures`, with `imported: true`. Follow it with
`GET /captures/{id}` like a live capture. An import has nothing to stop: `POST /captures/{id}/stop`
answers `409`.

## Transcript (`.json`)

A transcript in the [common format](../backend/src/baraza/core/transcript.py) (schema in
[`docs/schemas/`](schemas/)), up to 10 MB. It goes straight to draft generation. An invalid file
is refused with `422` and no meeting is created.

## Recording (audio or video)

`.mp3 .wav .m4a .aac .ogg .oga .opus .flac .webm .mp4 .mkv`, up to `BARAZA_UPLOAD_MAX_MB` (500 MB
by default).

1. The API stores the file in `BARAZA_UPLOAD_DIR` and queues a transcription job. The meeting
   shows "Transcribing the recording".
2. The worker transcribes it with [faster-whisper](https://github.com/SYSTRAN/faster-whisper).
3. The transcript is ingested like a live one and the draft is generated.
4. The recording is **deleted** once the job ends, whether it succeeded or not
   (`BARAZA_DELETE_AUDIO_AFTER_TRANSCRIPTION=true`, the default).

Limits to know:

- **No speaker separation yet.** Every line is attributed to "Speaker 1". Reviewers can rename it,
  and the anti-invention checks still refuse owners who are not in the transcript. Speaker
  separation (pyannote) is a later step.
- **Speed.** On a CPU, the `small` model takes roughly the length of the recording, or more.
  `BARAZA_TRANSCRIPTION_TIMEOUT_MINUTES` (240 by default) stops a job that runs too long; the
  meeting then shows an error and the file is deleted.
- **First use downloads the model** from Hugging Face (a few hundred MB for `small`), into the
  `whisper-models` volume. For a deployment without outbound access, put a converted model
  directory in the volume and set `BARAZA_WHISPER_MODEL` to its path.
- A recording with no recognizable speech ends with "No speech was found in the recording".

## Configuration

| Variable | Default | Notes |
|---|---|---|
| `BARAZA_UPLOAD_DIR` | system temp dir | Must be shared by the API and the worker. Compose mounts the `uploads` volume on both. |
| `BARAZA_UPLOAD_MAX_MB` | `500` | |
| `BARAZA_WHISPER_MODEL` | `small` | Size or local directory. |
| `BARAZA_WHISPER_DEVICE` | `cpu` | `cuda` on an NVIDIA GPU. |
| `BARAZA_WHISPER_COMPUTE_TYPE` | `int8` | `float16` on a GPU. |
| `BARAZA_WHISPER_LANGUAGE` | empty | ISO 639-1 code; empty detects the language. |
| `BARAZA_TRANSCRIPTION_TIMEOUT_MINUTES` | `240` | |

## Development

faster-whisper is an optional dependency, so the core tests stay light:

```bash
uv sync --extra transcription   # only to transcribe real files locally
```

Without it, a recording import fails with "Recording import is not installed on this server";
JSON transcripts still work. The tests use a fake transcriber and never load a model.
