"""Shared API and worker logging configuration."""

import logging
import sys
from collections.abc import MutableMapping
from typing import Any

import structlog

from baraza.config import Settings

SENSITIVE_KEYS = {
    "password",
    "password_hash",
    "secret",
    "secret_key",
    "token",
    "access_token",
    "refresh_token",
    "reset_token",
    "api_key",
    "authorization",
    "cookie",
    "set_cookie",
    "text",
    "content",
    "email",
    "transcript",
    "minutes",
    "prompt",
    "exc_info",
    "stack_info",
}


class ServiceLogHandler(logging.Handler):
    """Keep third-party diagnostics without forwarding request data or exception messages."""

    def emit(self, record: logging.LogRecord) -> None:
        structlog.get_logger().log(
            record.levelno,
            "service_event",
            component=record.name,
            exception=record.exc_info[0].__name__
            if record.exc_info and record.exc_info[0]
            else None,
        )


def redact(_logger: Any, _method: str, event: MutableMapping[str, Any]) -> dict[str, Any]:
    def clean(value: Any) -> Any:
        if isinstance(value, dict):
            return {
                key: "[redacted]"
                if str(key).lower().replace("-", "_") in SENSITIVE_KEYS
                else clean(item)
                for key, item in value.items()
            }
        if isinstance(value, (list, tuple)):
            return [clean(item) for item in value]
        return value

    return {
        key: value
        for key, value in clean(dict(event)).items()
        if key not in {"exc_info", "stack_info"}
    }


def configure_logging(settings: Settings) -> None:
    level = logging.getLevelNamesMapping().get(settings.log_level.upper(), logging.INFO)
    renderer = (
        structlog.processors.JSONRenderer()
        if settings.env == "production"
        else structlog.dev.ConsoleRenderer(colors=False)
    )
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            redact,
            renderer,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(level),
        logger_factory=structlog.PrintLoggerFactory(file=sys.stderr),
    )
    # Access logs and HTTP client traces can contain query strings and upstream URLs.
    for name in ("uvicorn.access", "httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.CRITICAL + 1)
    for name in ("arq", "uvicorn.error"):
        service_logger = logging.getLogger(name)
        service_logger.handlers = [ServiceLogHandler()]
        service_logger.propagate = False
        service_logger.setLevel(max(level, logging.WARNING))
    structlog.get_logger().info(
        "settings_loaded",
        settings=[
            "BARAZA_ENV",
            "BARAZA_DATABASE_URL",
            "BARAZA_REDIS_URL",
            "BARAZA_LLM_BASE_URL",
            "BARAZA_CAPTURE_MODE",
            "BARAZA_AUTH_ENABLED",
        ],
    )
