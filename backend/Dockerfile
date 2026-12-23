FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /uvx /bin/

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_NO_DEV=1

COPY pyproject.toml uv.lock README.md ./
# "transcription" adds faster-whisper, for meetings imported from a recording.
RUN uv sync --locked --no-install-project --extra transcription
COPY src ./src
COPY alembic.ini ./
COPY alembic ./alembic
RUN uv sync --locked --extra transcription

ENV PATH="/app/.venv/bin:$PATH"
EXPOSE 8000
CMD ["uvicorn", "baraza.main:app", "--host", "0.0.0.0", "--port", "8000"]
