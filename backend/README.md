# Baraza – backend

Application core (Python, FastAPI, arq). See the [main README](../README.md).
See the [Sprint 05 backend and capture status](../docs/sprint05-thierry.md) for
implementation and verification details.

```bash
uv sync                                        # install dependencies
uv run alembic upgrade head                     # apply schema before API/worker startup
uv run fastapi dev src/baraza/main.py          # API on http://localhost:8000
uv run arq baraza.worker.WorkerSettings        # worker (requires Redis)
uv run pytest -m 'not integration'              # tests without Postgres/Redis
uv run ruff check . && uv run ruff format .    # lint and format
uv run mypy src                                # type checking
```

Set `BARAZA_WORKER_CONCURRENCY` to control how many jobs each worker can run and
`BARAZA_LLM_CONCURRENCY` to limit concurrent model calls across workers sharing Redis.
Use the same LLM limit on all workers. Scale with `docker compose up --scale worker=N`.
The worker recovers interrupted generations after the Redis job lease expires. It also
scans for stale jobs on startup and once per minute. Set `BARAZA_JOB_STALE_AFTER_S` to
change the age at which a missing queue entry can be restored. Authorized callers can
read a meeting's latest generation state at `GET /meetings/{meeting_id}/job`.

Compose uses `GET /ready` to check Postgres and Redis. Enable
`BARAZA_READINESS_CHECK_LLM` to check the configured gateway as well. Production requires
a random `BARAZA_SECRET_KEY` of at least 32 characters and non-default credentials for
Postgres, the LLM gateway, and any configured authenticated services.

Configure `BARAZA_DATABASE_URL` before running migrations. Compose runs its one-shot
`migrate` service before starting API and worker. See the
[Sprint 04 database guide](../docs/sprint04-thierry.md) for migration authoring,
real Postgres/Redis integration tests, and versioned minutes.

## Layout

```
src/baraza/
├── main.py            # FastAPI application
├── config.py          # configuration (BARAZA_* variables)
├── db/                # shared metadata, async engine and session dependency
├── api/               # HTTP routes
├── core/              # common transcript format, minutes schema, generation
├── adapters/          # capture adapter contract + implementations
├── llm/               # OpenAI-compatible client + fake model
├── prompts/           # versioned prompts, one folder per language
└── worker.py          # background tasks
```

## Optional Vexa backend

See [Vexa setup, polling, meeting states and validation](../docs/vexa-backend.md)
for issues #124–#128 and #77.
