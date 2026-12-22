# Changelog

All notable changes to this project are documented here.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- Import a meeting from a file: `POST /imports` takes a JSON transcript in the common format or
  an audio/video recording, transcribed on the worker with faster-whisper (optional
  `transcription` extra, installed in the Docker image). The recording is deleted once
  transcribed. Lines are attributed to "Speaker 1" (no speaker separation yet). The new meeting
  page offers "Import a file". This is the fallback when the bot cannot join a call. See
  `docs/file-import.md`.
- Export to Word and PDF (#145, #146): `GET /meetings/{id}/minutes/export?format=md|docx|pdf`
  returns validated minutes as a file; a draft is refused with `409`. Missing owners and
  deadlines read "not specified". The meeting page offers Word and PDF next to Markdown.
- Visible bot (#128): the start form shows the name the assistant will have in the meeting and
  reminds the organizer to tell participants (`GET /captures/bot`), since the pinned Vexa cannot post
  a notice in the meeting chat.
- Email notifications (#148, #71): the person who started a meeting is emailed when the draft is
  ready or could not be generated. Emails hold the title and a link only, are sent with retries and
  never block a generation. SMTP settings with TLS required, and an optional Mailpit service
  (`--profile mail`). See `docs/notifications.md`.
- Minutes templates (#132): `standard`, `team_meeting`, `committee` and `general_assembly`, chosen
  when starting a capture (default `BARAZA_DEFAULT_TEMPLATE`) or when regenerating a draft;
  `GET /templates` lists them. A template only adds instructions; the structure and the
  anti-invention rules do not change.
- Regenerate a draft (#136): `POST /meetings/{id}/minutes/regenerate` asks the model again; the
  previous draft and any manual edits stay in the revisions, validated minutes are refused, and a
  failed regeneration keeps the previous draft. The model that wrote the draft is recorded (#89).
- Sign in: email and password, server-side sessions in an HttpOnly cookie, every route except
  `/health` protected, login throttling, writes from unknown origins refused, accounts created
  with `python -m baraza.cli`. The frontend has a sign in page and a sign out button, and
  revisions record the signed in person's email. See `docs/authentication.md`.
- Frontend (#104): the home page is a meeting dashboard (waiting for review, in progress,
  recent). The meeting page lets a person edit the draft (summary, decisions, actions, owners,
  deadlines, open points), save, and validate with a confirmation. Validated minutes are shown
  locked, with the history and the checks the assistant applied. The browser simulation stays
  read-only. The API now accepts cross-origin `PUT` with `If-Match`.
- Speaker naming (#138): give a name to a speaker the capture could not name; the transcript and
  the draft's action owners follow. The transcript shows the speakers that still need a name,
  and the links from decisions and actions land on the highlighted line (#141).
- Minutes review (#135): edit a draft with optimistic locking, validate and lock it, keep every
  revision (the assistant's original stays as version 1).
- Meeting history: `GET /meetings` with status and needs-review filters, pagination and counts.
- `BARAZA_CAPTURE_MODE=vexa`: `POST /captures` now starts the real Vexa bot through `VexaAdapter`;
  in-progress captures survive an API restart and the Vexa HTTP client is closed at shutdown.
- Resilient LLM client and anti-invention checks in minutes generation; corrections are kept
  with the draft so reviewers can see what was removed or nulled.
- Sprint 3 capture API integration with explicit consent, meeting persistence, validated final
  transcript ingestion, queued draft generation, retrieval and failed-generation retry.
- Published transcript/segment JSON Schemas with a CI drift check and a segment-export converter.
- Meeting title/template controls, live processing/error feedback, recovery pages and explicit
  simulation labels; `/meet/` Google Meet links are normalized to the canonical meeting URL.
- Internal demo runbook distinguishing backend rehearsal, browser fallback and pending real
  Google Meet/Vexa validation.

- Async database lifecycle, transactional FastAPI sessions and named constraints.
- Alembic baseline and minutes migrations, a Compose migration gate, and CI schema drift checks.
- Versioned draft/validated minutes with JSONB content, provenance, revision history,
  optimistic locking and service-enforced immutability after validation.
- Versioned minutes read endpoint (`GET /meetings/{id}/minutes/stored`) with a version ETag;
  `GET /meetings/{id}/minutes` still serves the meeting record until the worker writes versions.
- Opt-in Postgres/Redis integration infrastructure and tests.
- Configurable browser origins and build-time frontend API/mock settings in Compose.
- Vexa Compose validation and an opt-in real health probe (`backend/scripts/check_vexa.py`).
- Capture control API: start and stop Vexa capture, and read durable meeting status with
  transition timestamps. Duplicate starts are rejected before creating another bot.
- Initial repository structure: backend (FastAPI, uv), frontend (Next.js), Docker Compose,
  documentation and continuous integration.
- Common transcript format (v1.0) and minutes schema.
- Capture adapter contract.
- Transcript segment format for live capture and segment ingestion (`POST/GET /meetings/{id}/segments`)
  with validation and database storage.

### Fixed

- Failed captures say why (#40): Vexa's `completion_reason` and `failure_stage` are read, logged
  (codes only) and turned into an action: Meet refused the assistant (set Meeting access to
  Trusted or Open), or nobody admitted it. The start form explains the Meeting access setting.
- A capture start that fails ambiguously (timeout, network error, 5xx) now stops the bot Vexa may
  have created, unless another live capture uses the same link. Refusals (4xx) stop nothing.
- `BARAZA_VEXA_TIMEOUT_SECONDS` defaults to 60 instead of 15 (a cold Vexa took longer during the
  first real test); the web interface waits up to 90 s for a capture to start.
- Frontend design: shared styles are in CSS layers, so component colours apply again (pills, the
  validated panel, empty fields to fill in, field errors, the single focus ring).
- Frontend trust: a meeting shows its date, length and speakers instead of an internal id, a
  simulated capture is no longer described as a Google Meet transcript, actions no longer look
  like checkboxes, and the page says to admit the assistant while it waits.
- A failed bot start is now logged with the kind of error and the upstream HTTP status (no link,
  title or response body), so a `502` can be diagnosed.
- Report an admitted Vexa bot as capturing even when its transcript is not available yet.
- Reject blank bot display names.
