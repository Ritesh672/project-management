"""Application settings, read from environment variables and an optional backend/.env file.

The file is always backend/.env, whichever folder the app is started from. Environment variables
win over the file. TASKFLOW_ENV_FILE points elsewhere ("" = no file; the tests use that so a
developer's own .env never changes their results).
"""

import ipaddress
import os
import re
import sys
from email.utils import parseaddr
from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_SECRET_KEY = "dev-only-secret-change-me-before-deploying"
BACKEND_DIR = Path(__file__).resolve().parents[2]
ENV_FILE = BACKEND_DIR / ".env"
_LOCAL_NAMES = {"localhost", "host.docker.internal"}


def _is_local_host(host: str) -> bool:
    """Loopback, private-network or local names: plain http is acceptable there.

    A name without dots (a compose service such as `vllm`) can't be a public internet host.
    """
    # a service name starts with a letter; "134744072" is a public IPv4 address in disguise
    single_label = re.fullmatch(r"[a-z][a-z0-9_-]*", host) is not None
    if host in _LOCAL_NAMES or host.endswith(".local") or single_label:
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return address.is_loopback or address.is_private


def env_file_path() -> Path | None:
    """backend/.env, unless TASKFLOW_ENV_FILE says otherwise ("" = no file)."""
    override = os.environ.get("TASKFLOW_ENV_FILE")
    if override is not None:
        return Path(override) if override else None
    return ENV_FILE


def check_env_file(path: Path | None) -> list[str]:
    """Catch the .env mistakes Windows editors make, with a message that says what to do.

    A UTF-16 file can't be read at all, so it's an error; a pasted Markdown code fence (```)
    only breaks its own line, so it's a warning. A UTF-8 byte-order mark is fine: the file is
    read as utf-8-sig.
    """
    if path is None or not path.is_file():
        return []
    raw = path.read_bytes()
    save_as_utf8 = "(VS Code: click the encoding in the status bar, 'Save with Encoding', UTF-8)."
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise RuntimeError(
            f"{path} is saved as UTF-16 and can't be read. Save it as UTF-8 {save_as_utf8}"
        )
    if b"\x00" in raw:
        # PowerShell 5's `>>` appends UTF-16 to a UTF-8 file; those lines are silently skipped.
        raise RuntimeError(
            f"{path} contains NUL bytes (part of it is UTF-16, often from PowerShell's >>). "
            f"Save it as UTF-8 {save_as_utf8}"
        )
    text = raw.decode("utf-8-sig", errors="replace")
    return [
        f"{path.name} line {number} is a Markdown code fence (```); delete that line."
        for number, line in enumerate(text.splitlines(), start=1)
        if line.strip().startswith("```")
    ]


class Settings(BaseSettings):
    """Typed configuration. Every variable is documented in .env.example."""

    model_config = SettingsConfigDict(
        env_file=env_file_path(),
        env_file_encoding="utf-8-sig",
        extra="ignore",
        hide_input_in_errors=True,  # a start-up error must never print part of a secret
    )

    app_name: str = "TaskFlow"
    environment: Literal["development", "test", "production"] = "development"
    database_url: str = "postgresql+psycopg://taskflow:taskflow@localhost:5433/taskflow"
    secret_key: str = DEV_SECRET_KEY
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"

    # Sessions and links
    session_hours: int = 12
    cookie_secure: bool = False
    app_base_url: str = "http://localhost:5173"
    password_token_hours: int = 72

    # "Today" for due dates and the scheduled jobs
    team_timezone: str = "Asia/Kolkata"

    # AI planning: any OpenAI-compatible chat-completions API. The default is Groq's free tier
    # serving open-weight models, so nothing runs on the VM. Without a key, AI planning is off and
    # manual task entry works as usual.
    llm_base_url: str = "https://api.groq.com/openai/v1"
    llm_api_key: SecretStr | None = None
    llm_model: str = "openai/gpt-oss-120b"
    # gpt-oss accepts low | medium | high; leave empty for models that don't take the parameter.
    llm_reasoning_effort: str | None = "low"
    # Tried when the first model is rate-limited, down or returns bad JSON. On Groq each model
    # has its own free quota, so a second model on the same key doubles the headroom.
    llm_fallback_model: str | None = "qwen/qwen3.8-27b"
    llm_fallback_base_url: str | None = None  # another provider; defaults to LLM_BASE_URL
    llm_fallback_api_key: SecretStr | None = None  # defaults to LLM_API_KEY
    llm_timeout_seconds: float = 60
    # Free tiers cap tokens per minute (Groq: 8K, counting the prompt and this budget), so the
    # planner keeps scope + answer well under it.
    llm_max_output_tokens: int = 3000

    # Email: off while SMTP_HOST is empty (nothing is queued, invites show a link to copy).
    # Docker Compose runs Mailpit, a test inbox: SMTP_HOST=mailpit catches every email.
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    smtp_from: str | None = None  # "TaskFlow <taskflow@example.com>"; required with a host
    smtp_starttls: bool = True  # port 587 with STARTTLS; implicit TLS (465) isn't supported
    smtp_timeout_seconds: float = 10

    @property
    def mail_enabled(self) -> bool:
        """Whether email is on: only then is anything queued or sent."""
        return self.smtp_host is not None

    @field_validator("log_level", mode="before")
    @classmethod
    def _upper_log_level(cls, value: object) -> object:
        """LOG_LEVEL=debug works as well as DEBUG (logging itself only takes upper case), and
        logging's alias WARN means WARNING."""
        if not isinstance(value, str):
            return value
        level = value.strip().upper()
        return "WARNING" if level == "WARN" else level

    @field_validator("team_timezone")
    @classmethod
    def _known_timezone(cls, value: str) -> str:
        """Fail at start-up, not at 9:00, if the time zone name is wrong."""
        try:
            ZoneInfo(value)
        except ZoneInfoNotFoundError as exc:
            raise ValueError(f"Unknown time zone: {value}") from exc
        return value

    @field_validator("llm_base_url", "llm_fallback_base_url")
    @classmethod
    def _http_url(cls, value: str | None) -> str | None:
        """https:// for hosted models; http:// only for a model on this machine or network,
        because the API key travels in a header."""
        if not value:
            return value
        url = urlparse(value)
        local = url.scheme == "http" and _is_local_host(url.hostname or "")
        if url.scheme != "https" and not local:
            raise ValueError("must start with https:// (http:// only for a model on your machine)")
        return value.rstrip("/")

    @field_validator(
        "llm_api_key",
        "llm_reasoning_effort",
        "llm_fallback_model",
        "llm_fallback_base_url",
        "llm_fallback_api_key",
        "smtp_host",
        "smtp_username",
        "smtp_password",
        "smtp_from",
        mode="before",
    )
    @classmethod
    def _empty_means_none(cls, value: object) -> object:
        """`LLM_API_KEY=` or `SMTP_HOST=` (as .env.example and compose pass them) means "not set":
        AI or email stays off."""
        return None if isinstance(value, str) and not value.strip() else value

    @field_validator("smtp_from")
    @classmethod
    def _an_address(cls, value: str | None) -> str | None:
        """An address, with or without a display name: "TaskFlow <taskflow@example.com>"."""
        if value is None:
            return value
        _, address = parseaddr(value)
        if "@" not in address or any(c in value for c in "\r\n"):
            raise ValueError("must be an email address, such as TaskFlow <taskflow@example.com>")
        return value.strip()

    @model_validator(mode="after")
    def _mail_settings_fit_together(self) -> "Settings":
        """A host needs a sender address, and a password never crosses a network in clear."""
        if self.smtp_host is None:
            return self
        if self.smtp_from is None:
            raise ValueError(
                "SMTP_FROM must be set when SMTP_HOST is (the address emails come from)"
            )
        has_login = self.smtp_username is not None or self.smtp_password is not None
        if has_login and not self.smtp_starttls and not _is_local_host(self.smtp_host.lower()):
            raise ValueError(
                "SMTP_USERNAME/SMTP_PASSWORD need SMTP_STARTTLS=true on a server that isn't local "
                "(the password would cross the network in clear)"
            )
        return self

    @model_validator(mode="after")
    def _fallback_key_stays_with_its_provider(self) -> "Settings":
        """Never send the primary provider's key to a different host."""
        primary, fallback = self.llm_base_url, self.llm_fallback_base_url
        other_host = fallback and urlparse(fallback).hostname != urlparse(primary).hostname
        if other_host and self.llm_fallback_model and self.llm_fallback_api_key is None:
            raise ValueError(
                "LLM_FALLBACK_BASE_URL is another provider: set LLM_FALLBACK_API_KEY for it "
                "(the primary key is never sent to a different host)"
            )
        return self

    @model_validator(mode="after")
    def _production_needs_a_real_secret(self) -> "Settings":
        """Refuse to start in production with the development secret or a short one."""
        if self.environment == "production" and (
            self.secret_key == DEV_SECRET_KEY or len(self.secret_key) < 32
        ):
            raise ValueError("SECRET_KEY must be set to a random value of 32+ characters")
        return self


@lru_cache
def get_settings() -> Settings:
    """Return the cached settings instance, after checking the .env file once."""
    for warning in check_env_file(env_file_path()):
        print(f"[settings] {warning}", file=sys.stderr)
    return Settings()
