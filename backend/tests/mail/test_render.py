"""Putting an email together: both parts, escaping, and headers that can't be split."""

from datetime import UTC, datetime

import pytest

from app.core.config import Settings
from app.mail.message import Email
from app.mail.render import SUBJECTS, one_line, render

NOW = datetime(2027, 1, 11, 3, 30, tzinfo=UTC)
SETTINGS = Settings(
    _env_file=None,
    smtp_host="mailpit",
    smtp_starttls=False,
    smtp_from="TaskFlow <taskflow@example.com>",
    app_base_url="https://taskflow.lab",
)


def invite(name: str = "Asha Rao", address: str = "asha@example.com") -> Email:
    return Email(
        template="invite",
        to_name=name,
        to_address=address,
        context={
            "name": name,
            "url": "https://taskflow.lab/set-password#token=abc",
            "hours": 72,
            "expires": NOW,
        },
        row_ids=[1],
    )


def test_an_invite_has_a_plain_and_an_html_part_with_the_link() -> None:
    message = render(invite(), SETTINGS, NOW)

    assert message["Subject"] == "You're invited to TaskFlow"
    assert message["To"] == "Asha Rao <asha@example.com>"
    assert message["From"] == "TaskFlow <taskflow@example.com>"
    assert message["Auto-Submitted"] == "auto-generated"
    assert str(message["Message-ID"]).endswith("@example.com>")
    plain = message.get_body(("plain",)).get_content()
    html = message.get_body(("html",)).get_content()
    for part in (plain, html):
        assert "https://taskflow.lab/set-password#token=abc" in part
        assert "expires in 72 hours" in part


def test_names_are_escaped_in_html() -> None:
    message = render(invite(name="<b>Asha</b> & co"), SETTINGS, NOW)

    html = message.get_body(("html",)).get_content()
    assert "&lt;b&gt;Asha&lt;/b&gt; &amp; co" in html
    assert "<b>Asha</b>" not in html


def test_a_line_break_in_a_header_value_is_collapsed() -> None:
    message = render(invite(name="Asha\r\nBcc: everyone@example.com"), SETTINGS, NOW)

    assert message["Bcc"] is None
    assert message["To"] == '"Asha Bcc: everyone@example.com" <asha@example.com>'
    assert one_line(" a\tb\n c ") == "a b c"


def test_subjects_and_plain_text_are_not_html_escaped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(SUBJECTS, "invite", "Blocked: {{ name }}")

    message = render(invite(name="Tom's <login> & co"), SETTINGS, NOW)

    assert message["Subject"] == "Blocked: Tom's <login> & co"
    assert "Hi Tom's <login> & co," in message.get_body(("plain",)).get_content()
