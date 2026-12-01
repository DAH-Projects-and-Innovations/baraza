# Real Google Meet capture: first attempt (issue #40)

- **Dates**: 17 and 18 November 2026
- **Capture path**: Vexa bot ([ADR 0001](../decisions/0001-capture-approach-vexa.md))
- **Code**: `development` after #224, plus one local log line in the capture start error path
- **Result**: **failed**. The bot never entered the meeting, so there is no transcript and no
  minutes from a real meeting.

No meeting link, transcript or personal data is recorded here.

## Setup

| Item | Value |
|---|---|
| Machine | Windows 11, Docker Desktop, no GPU, about 9.6 GiB given to Docker |
| Capture | `vexaai/vexa-lite:v0.12.26`, its Postgres, faster-whisper `small` on CPU |
| Baraza | API, worker, frontend, Postgres, Redis from `docker compose --profile vexa` |
| Model | Gemini through its OpenAI-compatible endpoint. Configured, **never exercised** |

## What worked

- All containers started; Vexa reported healthy and published no port on the host.
- Signing in with an account created by `python -m baraza.cli create-user`.
- After the fixes below, `POST /captures` returned `201` and Vexa spawned a bot.
- The bot opened the Google Meet page.

## What failed

### 1. Google refused the bot (blocking)

The bot stayed in `joining` for about three minutes, then ended as `failed`
(`failure_stage: joining`, `completion_reason: join_failure`). The two attempts we examined ended
this way; earlier ones also ended as `failed` and were not examined.

The bot's screenshot of the last attempt shows the Meet page **"You can't join this video call"**, with "No one can join
a meeting unless invited or admitted by the host". The bot log shows a `403` ("The caller does not
have permission") and no guest name field, so the bot never reached the lobby and no admission
request could be sent.

The bot joins as an anonymous guest. We did **not** establish why this meeting refused it: meeting
access settings, the account that created the meeting, or Google's handling of automated browsers.

### 2. Capture start returned `502` (partly explained)

- Vexa was very slow when cold (`GET /bots/status` took 15.5 s; one request failed with an internal
  authentication timeout) while Baraza gave up after 15 s. Raising
  `BARAZA_VEXA_TIMEOUT_SECONDS` to 90 helped.
- Some later `502` answers happened although Vexa had accepted a bot request. Their cause was
  **not identified**: the API did not log the underlying error. Later attempts succeeded.
- Requests that failed on the Baraza side can leave bots in Vexa that Baraza does not know about.

### 3. Other observations

- Vexa logs `ValueError: Invalid endpoint: http://` and answers `500` when the bot uploads its
  capture tape and log (no storage is configured; recording is disabled). It was not shown to cause
  the join failure.
- `docker compose up` reads `.env` when the command starts. A key added during the image build was
  not seen by the containers until they were recreated.
- Docker Desktop had trouble stopping some containers at the end of the session.

## Not measured

Transcript quality, speaker names, timestamps, language detection, delay until the transcript is
available, minutes quality on a real meeting, stop from Baraza, recovery after a restart. Sections
2 to 5 of the [checklist](../e2e-real-meet-checklist.md) remain to be run.

`backend/scripts/convert_capture.py` converts a segment export to the common transcript format. It
has not been run on a real export.

## Next steps

1. Open the meeting link in a private window, signed out. If it shows the same refusal, no anonymous
   bot can enter that meeting.
2. If so, change the meeting's host access settings, or create the meeting from another account, and
   try again.
3. If anonymous guests stay refused, the team has to choose:
   - a signed-in bot. Vexa's
     [documentation](https://docs.vexa.ai/authenticated-bots) says this is not available in the
     Lite build we pin (to be checked for v0.12.26), so it means running the full Vexa stack and a
     dedicated Google account, with a stored session that is a credential;
   - or the native Meet transcript (Meet REST API, epic #22), which needs a Workspace plan.
4. Settle the written decision at the same time: a comment on #32 (2 October) announces the native
   option, while ADR 0001 (13 October, accepted) chooses Vexa. The milestones still follow the
   comment.
