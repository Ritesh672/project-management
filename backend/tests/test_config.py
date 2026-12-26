"""Settings loading: backend/.env from any folder, and the .env mistakes Windows editors make."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import ENV_FILE, Settings, check_env_file, env_file_path


def test_the_env_file_is_backend_env_wherever_the_app_starts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("TASKFLOW_ENV_FILE")
    assert env_file_path() == ENV_FILE
    assert ENV_FILE.parent.name == "backend"


def test_tests_and_tools_can_point_elsewhere_or_nowhere(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TASKFLOW_ENV_FILE", "")
    assert env_file_path() is None
    monkeypatch.setenv("TASKFLOW_ENV_FILE", "/srv/taskflow.env")
    assert env_file_path() == Path("/srv/taskflow.env")


def test_a_byte_order_mark_does_not_hide_the_first_setting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Notepad and some editors start UTF-8 files with an invisible BOM."""
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    env = tmp_path / ".env"
    env.write_text("LLM_API_KEY=gsk_from_file\nTEAM_TIMEZONE=Asia/Kolkata\n", encoding="utf-8-sig")

    settings = Settings(_env_file=env)

    assert settings.llm_api_key is not None
    assert settings.llm_api_key.get_secret_value() == "gsk_from_file"


def test_a_utf16_file_is_a_clear_error(tmp_path: Path) -> None:
    """PowerShell 5's `>` writes UTF-16, which nothing can read as settings."""
    env = tmp_path / ".env"
    env.write_text("LLM_API_KEY=gsk_x\n", encoding="utf-16")

    with pytest.raises(RuntimeError, match="UTF-16.*UTF-8"):
        check_env_file(env)


def test_a_pasted_code_fence_is_pointed_out(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text("```dotenv\nLLM_API_KEY=gsk_x\n```\n", encoding="utf-8")

    assert check_env_file(env) == [
        ".env line 1 is a Markdown code fence (```); delete that line.",
        ".env line 3 is a Markdown code fence (```); delete that line.",
    ]


def test_a_utf16_fragment_or_nul_bytes_anywhere_are_a_clear_error(tmp_path: Path) -> None:
    """PowerShell 5's `>>` appends UTF-16 to a UTF-8 file: the start looks fine, the end
    is full of NUL bytes that python-dotenv skips without a word."""
    env = tmp_path / ".env"
    env.write_bytes(b"TEAM_TIMEZONE=Asia/Kolkata\n" + "LLM_API_KEY=gsk_x\n".encode("utf-16-le"))

    with pytest.raises(RuntimeError, match="NUL bytes.*UTF-8"):
        check_env_file(env)


def test_log_level_is_not_case_sensitive() -> None:
    assert Settings(_env_file=None, log_level="debug").log_level == "DEBUG"
    assert Settings(_env_file=None, log_level="warn").log_level == "WARNING"  # logging's alias
    with pytest.raises(ValueError, match="log_level"):
        Settings(_env_file=None, log_level="chatty")


def test_a_settings_error_never_echoes_a_secret() -> None:
    """Start-up validation errors used to print the input, including the end of the API key."""
    with pytest.raises(ValueError) as raised:
        Settings(
            _env_file=None,
            environment="production",
            secret_key="short",
            llm_api_key="gsk_TOPSECRET",
        )

    assert "TOPSECRET" not in str(raised.value)


def test_a_clean_or_missing_file_has_no_complaints(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text("# comment\nLLM_API_KEY=gsk_x\n", encoding="utf-8")
    assert check_env_file(env) == []
    assert check_env_file(tmp_path / "missing.env") == []
    assert check_env_file(None) == []


def test_the_api_root_points_to_the_app_and_the_docs(client: TestClient) -> None:
    body = client.get("/").json()

    assert body["docs"] == "/docs"
    assert body["health"] == "/api/health"
    assert "app" in body


FROM = "TaskFlow <taskflow@example.com>"


def test_email_is_off_until_a_host_is_set() -> None:
    assert not Settings(_env_file=None).mail_enabled
    assert not Settings(
        _env_file=None, smtp_host="  ", smtp_from=""
    ).mail_enabled  # as compose passes
    assert Settings(
        _env_file=None, smtp_host="mailpit", smtp_from=FROM, smtp_starttls=False
    ).mail_enabled


def test_a_mail_host_needs_a_from_address() -> None:
    with pytest.raises(ValueError, match="SMTP_FROM must be set"):
        Settings(_env_file=None, smtp_host="mail.example.com")
    with pytest.raises(ValueError, match="must be an email address"):
        Settings(_env_file=None, smtp_host="mail.example.com", smtp_from="TaskFlow")


@pytest.mark.parametrize("host", ["mail.example.com", "8.8.8.8"])
def test_a_password_never_crosses_the_network_in_clear(host: str) -> None:
    with pytest.raises(ValueError, match="need SMTP_STARTTLS=true"):
        Settings(
            _env_file=None,
            smtp_host=host,
            smtp_from=FROM,
            smtp_username="taskflow",
            smtp_password="s3cret",
            smtp_starttls=False,
        )


def test_a_local_server_may_take_a_login_without_tls() -> None:
    settings = Settings(
        _env_file=None,
        smtp_host="mailpit",
        smtp_from=FROM,
        smtp_username="u",
        smtp_password="never-print-me-42",
        smtp_starttls=False,
    )

    assert settings.smtp_password is not None
    assert "never-print-me-42" not in repr(settings)  # a secret, never printed
