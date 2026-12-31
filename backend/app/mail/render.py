"""Putting an email together: the template's words, both parts, and safe headers."""

from datetime import datetime
from email.message import EmailMessage
from email.utils import format_datetime, formataddr, make_msgid, parseaddr

from jinja2 import Environment, PackageLoader, StrictUndefined, select_autoescape

from app.core.config import Settings
from app.mail.message import Email

_templates = Environment(
    loader=PackageLoader("app.mail", "templates"),
    # Names and task titles are escaped in the HTML part only: subjects and the plain-text part
    # are not HTML, and "Tom's & co" must read as written there.
    autoescape=select_autoescape(["html"], default_for_string=False),
    undefined=StrictUndefined,  # a missing value is a bug, not an empty gap in an email
    trim_blocks=True,
    lstrip_blocks=True,
)
_templates.filters["day"] = lambda d: f"{d:%a} {d.day} {d:%b}"  # Fri 15 Jan

# The subject of each email; one line, saying what to do or what changed.
SUBJECTS = {
    "invite": "You're invited to TaskFlow",
    "check": "TaskFlow test email",
    "reminder": (
        "{% set late = tasks|selectattr('days_late')|list|length %}"
        "{% if tasks|length == 1 and late %}Overdue: {{ tasks[0].title }}"
        "{% elif tasks|length == 1 %}Due {{ tasks[0].due_words or (tasks[0].due|day) }}: "
        "{{ tasks[0].title }}"
        "{% elif late == tasks|length %}{{ late }} tasks are overdue"
        "{% elif late %}{{ tasks|length }} tasks need you: {{ late }} overdue, "
        "{{ tasks|length - late }} due soon"
        "{% else %}{{ tasks|length }} tasks due by {{ last_due|day }}{% endif %}"
    ),
    "escalation": (
        "{% if tasks|length == 1 %}Late: {{ tasks[0].title }}"
        "{% else %}{{ tasks|length }} late tasks need you{% endif %}"
    ),
    "blocked": (
        "{% if tasks|length == 1 %}Blocked: {{ tasks[0].title }}"
        "{% else %}{{ tasks|length }} tasks are blocked{% endif %}"
    ),
    "issue": (
        "{% if issues|length == 1 %}Critical issue: {{ issues[0].title }}"
        "{% else %}{{ issues|length }} critical issues need you{% endif %}"
    ),
    "weekly": (
        "Weekly report: {{ projects|length }} "
        "{{ 'project' if projects|length == 1 else 'projects' }}"
        "{% if off_track %}, {{ off_track }} off track{% endif %}"
    ),
}


def one_line(value: str) -> str:
    """Line breaks and tabs collapsed: a header with a raw newline is refused (or, worse, read as
    another header)."""
    return " ".join(value.split())


class UnaddressableError(ValueError):
    """An address this server can't put in a header (a non-ASCII name before the @)."""


def ascii_address(address: str) -> str:
    """The address as SMTP needs it: an internationalised domain in its ASCII (IDNA) form; a
    non-ASCII local part can't be sent without SMTPUTF8, so it is refused clearly."""
    local, _, domain = one_line(address).rpartition("@")
    if not local.isascii():
        raise UnaddressableError(
            "This address has accented letters before the @, which can't be emailed: "
            "copy a link instead."
        )
    return f"{local}@{domain.encode('idna').decode('ascii')}"


def render(email: Email, settings: Settings, now: datetime) -> EmailMessage:
    """The email ready to send: plain-text and HTML parts from `<template>.txt` and `.html`, with
    a Message-ID that the sender records on the rows it carried."""
    context = {**email.context, "app_url": settings.app_base_url}
    subject = _templates.from_string(SUBJECTS[email.template]).render(context)
    message = EmailMessage()
    sender = settings.smtp_from or ""
    message["From"] = sender
    message["To"] = formataddr((one_line(email.to_name), ascii_address(email.to_address)))
    message["Subject"] = one_line(subject)
    message["Date"] = format_datetime(now)
    domain = parseaddr(sender)[1].rpartition("@")[2] or "taskflow.local"
    message["Message-ID"] = make_msgid(domain=domain)
    message["Auto-Submitted"] = "auto-generated"  # RFC 3834: out-of-office replies stay quiet
    message.set_content(_templates.get_template(f"{email.template}.txt").render(context))
    message.add_alternative(
        _templates.get_template(f"{email.template}.html").render(context), subtype="html"
    )
    return message
