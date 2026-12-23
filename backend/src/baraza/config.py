"""Configuration read from environment variables (see .env.example)."""

import tempfile
from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_prefix="BARAZA_", extra="ignore", hide_input_in_errors=True
    )

    env: str = "development"
    log_level: str = "INFO"
    secret_key: SecretStr = SecretStr("")

    @field_validator("env")
    @classmethod
    def normalize_environment(cls, value: str) -> str:
        return value.strip().lower()

    database_url: str = "postgresql+asyncpg://baraza:baraza@localhost:5432/baraza"
    redis_url: str = "redis://localhost:6379/0"
    readiness_check_llm: bool = False
    worker_concurrency: int = Field(default=4, ge=1)
    llm_concurrency: int = Field(default=1, ge=1)
    job_stale_after_s: int = Field(default=120, ge=1)
    # Real capture is supplied through CaptureAdapter. Fake capture is opt-in for the demo.
    capture_mode: str = "disabled"
    cors_origins: list[str] = ["http://localhost:3000", "http://127.0.0.1:3000"]

    # Sign in. Switching it off is for local rehearsals and tests only: the API then trusts every
    # caller, so it is refused outside development.
    auth_enabled: bool = True
    session_ttl_days: int = Field(default=14, ge=1, le=90)
    # None = secure cookie everywhere except development (plain http on localhost).
    cookie_secure: bool | None = None
    login_max_failures: int = Field(default=5, ge=1, le=50)
    login_lockout_minutes: int = Field(default=15, ge=1, le=240)

    @property
    def secure_cookies(self) -> bool:
        return self.cookie_secure if self.cookie_secure is not None else self.env != "development"

    @model_validator(mode="after")
    def auth_stays_on_in_production(self) -> "Settings":
        if not self.auth_enabled and self.env != "development":
            raise ValueError(
                "BARAZA_AUTH_ENABLED=false is only allowed when BARAZA_ENV=development"
            )
        return self

    # OpenAI-compatible LLM gateway (LiteLLM, Ollama, vLLM, hosted provider...).
    llm_base_url: str = "http://localhost:4000/v1"
    llm_api_key: str = Field(default="changeme", repr=False)
    llm_model: str = "ollama/mistral"
    # Email notifications (draft ready, generation failed). Empty host: no email is sent.
    smtp_host: str = ""
    smtp_port: int = Field(default=587, gt=0, le=65535)
    smtp_user: str = ""
    smtp_password: SecretStr = Field(default=SecretStr(""), repr=False)
    smtp_from: str = "Baraza <no-reply@localhost>"
    smtp_starttls: bool = True
    smtp_ssl: bool = False
    # Only for a local test server such as Mailpit: lets the connection stay unencrypted.
    smtp_allow_insecure: bool = False
    smtp_timeout_s: float = Field(default=10.0, gt=0)
    smtp_retries: int = Field(default=2, ge=0, le=5)
    # Where people open the app: the links in emails point here.
    public_url: str = "http://localhost:3000"

    @model_validator(mode="after")
    def smtp_is_encrypted(self) -> "Settings":
        if self.smtp_host and not (self.smtp_starttls or self.smtp_ssl or self.smtp_allow_insecure):
            raise ValueError(
                "SMTP needs TLS: keep BARAZA_SMTP_STARTTLS or BARAZA_SMTP_SSL on, or set "
                "BARAZA_SMTP_ALLOW_INSECURE=true for a local test server"
            )
        return self

    # Minutes template used when a meeting does not choose one.
    default_template: str = "standard"
    llm_timeout_s: float = Field(default=60.0, gt=0)
    llm_max_output_tokens: int = Field(default=2048, gt=0)
    llm_max_retries: int = Field(default=3, ge=0, le=10)
    # auto | json_schema | json_object | none
    llm_structured_output: str = "auto"
    # Compatibility with existing environments. Prompt and response logging is disabled.
    llm_debug_log_content: bool = False
    # True when the gateway routes to an external provider: shown to administrators.
    llm_is_external: bool = False

    # Optional Vexa capture service; disabled until explicitly configured.
    vexa_enabled: bool = False
    vexa_base_url: str = "http://vexa:8056"
    vexa_api_key: SecretStr = Field(default=SecretStr(""), repr=False)
    vexa_bot_name: str = Field(
        default="Baraza – note taker (transcribing)",  # noqa: RUF001 - required display name
        min_length=1,
    )
    # A cold Vexa took more than 15 s to answer during the first real test (report #40).
    vexa_timeout_seconds: float = Field(default=60, gt=0, le=120)
    vexa_retries: int = Field(default=2, ge=0, le=5)
    vexa_chat_notice_enabled: bool = False

    @field_validator("vexa_bot_name")
    @classmethod
    def visible_bot_name(cls, value: str) -> str:
        name = value.strip()
        if not name:
            raise ValueError("Vexa bot name must contain visible text")
        return name

    # Import of a recording or a transcript file (fallback when the bot cannot join).
    # The API and the worker must share this directory (a Docker volume in Compose).
    upload_dir: Path = Path(tempfile.gettempdir()) / "baraza-uploads"
    upload_max_mb: int = Field(default=500, ge=1, le=4096)
    # faster-whisper: a model size ("small") or a local model directory for offline use.
    whisper_model: str = "small"
    whisper_device: str = "cpu"
    whisper_compute_type: str = "int8"
    # ISO 639-1 code; empty lets the model detect the language.
    whisper_language: str = ""
    # A long recording on a CPU takes a while: the worker gives up after this many minutes.
    transcription_timeout_minutes: int = Field(default=240, ge=5, le=1440)

    # Retention period for transcripts and minutes, in days (0 = unlimited).
    retention_days: int = 0
    delete_audio_after_transcription: bool = True

    def validate_startup(self) -> None:
        if self.env != "production":
            return
        credentials = {
            "BARAZA_SECRET_KEY": (self.secret_key.get_secret_value(), 32),
            "BARAZA_DATABASE_URL": (make_url(self.database_url).password, 12),
            "BARAZA_LLM_API_KEY": (self.llm_api_key, 12),
        }
        redis_password = make_url(self.redis_url).password
        if redis_password is not None:
            credentials["BARAZA_REDIS_URL"] = (redis_password, 12)
        if self.vexa_enabled or self.capture_mode == "vexa":
            credentials["BARAZA_VEXA_API_KEY"] = (self.vexa_api_key.get_secret_value(), 12)
        if self.smtp_host and self.smtp_user:
            credentials["BARAZA_SMTP_PASSWORD"] = (self.smtp_password.get_secret_value(), 12)
        defaults = {"changeme", "change-me", "password", "baraza", "replace-me"}
        invalid = [
            name
            for name, (value, minimum) in credentials.items()
            if value is None or len(value.strip()) < minimum or value.strip().lower() in defaults
        ]
        if not self.secure_cookies:
            invalid.append("BARAZA_COOKIE_SECURE")
        if self.smtp_allow_insecure or (
            self.smtp_host and not (self.smtp_starttls or self.smtp_ssl)
        ):
            invalid.append("BARAZA_SMTP_ALLOW_INSECURE")
        if invalid:
            raise RuntimeError("Invalid production settings: " + ", ".join(invalid))


@lru_cache
def get_settings() -> Settings:
    return Settings()
