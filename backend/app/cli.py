"""Command-line tasks run on the server.

    python -m app.cli create-admin --name "Meera Rao" --email meera@example.com
    python -m app.cli check-llm
    python -m app.cli check-mail you@example.com
    python -m app.cli seed-demo   [--allow-production]
    python -m app.cli seed-sample [--allow-production]
    python -m app.cli export-api
    python -m app.cli try-plan --scope tests/fixtures/scopes/landing_page.txt [--step Design ...]
    python -m app.cli try-plan --transcript meeting.vtt [--meeting-date 2027-01-08]

create-admin asks for the password twice without echo, or reads TASKFLOW_ADMIN_PASSWORD for
scripts. check-llm sends a one-line test request to each configured model; check-mail sends one test
email at once through the SMTP_* settings and prints the server's reply. seed-demo adds the demo
people and seed-sample four sample projects with history (on a production server only with
--allow-production and a TASKFLOW_DEMO_PASSWORD of your own). export-api writes the generated API
reference into docs/. try-plan drafts a plan for a made-up project with this server's team, from
a scope or a meeting transcript, and prints its token counts and time per call; it saves nothing
(for measuring the model with a real key).
"""

import argparse
import getpass
import os
import sys
import time
from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path
from typing import Any

from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.ai.client import OpenAICompatibleClient
from app.ai.context import trial_context
from app.ai.meeting import draft_from_transcript, part_size
from app.ai.pacer import ModelPacer
from app.ai.plan_errors import MESSAGES, PlanFailedError
from app.ai.planner import draft_from_scope
from app.ai.redact import Redactor
from app.ai.transcript import normalise, split_parts
from app.core.clock import Clock, get_clock
from app.core.config import Settings, env_file_path, get_settings
from app.core.errors import AIQuotaError, AIUnavailableError, DomainError
from app.core.storage import UPLOADS_DIR, FileStorage
from app.db.session import SessionLocal
from app.mail.mailer import MailConnectionLostError, Mailer, MailRefusedError, MailSettingsError
from app.mail.message import Email
from app.mail.render import UnaddressableError, render
from app.models import User
from app.schemas.common import PASSWORD_MIN_LENGTH
from app.schemas.users import AdminCreate
from app.seed import (
    ARCHIVED_PROJECT,
    DEFAULT_DEMO_PASSWORD,
    DEMO_PEOPLE,
    SAMPLE_PLAN_PROJECT,
    other_projects,
    people_on_the_published_password,
    queue_sample_alerts,
    seed_invites,
    seed_people,
    seed_plan,
    seed_projects,
)
from app.seed_history import (
    SampleHistory,
    SeedStorage,
    archive_sample,
    has_history,
    history_obstacle,
)
from app.services.plans import TRANSCRIPT_TIDY_CHARS
from app.services.users import UserService


def _read_password() -> str:
    from_env = os.environ.get("TASKFLOW_ADMIN_PASSWORD")
    if from_env:
        return from_env
    first = getpass.getpass("Password (10+ characters): ")
    if first != getpass.getpass("Repeat password: "):
        sys.exit("Passwords did not match.")
    return first


def create_admin(session: Session, name: str, email: str, password: str) -> User:
    """Create an admin who can sign in; raises on invalid input or a taken email."""
    data = AdminCreate(name=name, email=email, password=password)
    return UserService(session, get_clock(), get_settings()).create_admin(data)


def check_llm(client: OpenAICompatibleClient) -> int:
    """Print one line per model; 0 if at least one answered, 1 otherwise."""
    if not client.endpoints:
        env = env_file_path()
        source = f"in {env}" if env else "in the environment (TASKFLOW_ENV_FILE turns the file off)"
        print(f"AI planning is off: set LLM_API_KEY {source} (see docs/DEPLOY_NUTANIX.md).")
        return 1
    results = client.probe()
    for result in results:
        status = "OK  " if result.ok else "FAIL"
        print(f"{status} {result.model}  {result.seconds:.1f}s  {result.detail}")
    if not results[0].ok and any(r.ok for r in results):
        print("The first model failed; planning will use the fallback until it recovers.")
    return 0 if any(r.ok for r in results) else 1


DEMO_PASSWORD_MIN = PASSWORD_MIN_LENGTH  # the app's own minimum for a password


def _why_not_seed(command: str, environment: str, allow_production: bool) -> str | None:
    """None when seeding may go ahead; otherwise one line saying what to do. On a production
    server only on purpose (--allow-production), and never with the password in the README, so a
    lab demo is possible but nobody can sign in to it with a published password."""
    if environment != "production":
        return None
    if not allow_production:
        return (
            f"{command} never runs in production. To demo this server anyway, run it with "
            f"--allow-production and TASKFLOW_DEMO_PASSWORD set (see docs/DEPLOY_NUTANIX.md)."
        )
    password = os.environ.get("TASKFLOW_DEMO_PASSWORD")
    if not password:
        return "On production, set TASKFLOW_DEMO_PASSWORD (the demo accounts' password) first."
    if len(password) < DEMO_PASSWORD_MIN:
        return f"TASKFLOW_DEMO_PASSWORD needs {DEMO_PASSWORD_MIN} or more characters."
    if password == DEFAULT_DEMO_PASSWORD:
        return (
            "On production, use a TASKFLOW_DEMO_PASSWORD of your own, "
            "not the published demo password."
        )
    return None


def _published_password_in_use(session: Session, environment: str) -> str | None:
    """On production, one line naming demo people who still open with the README's password."""
    if environment != "production" or not (emails := people_on_the_published_password(session)):
        return None
    return (
        f"{', '.join(emails)} still sign in with the published demo password; give them a new "
        "one (People, Reset link) or deactivate them first."
    )


def _say_how_to_sign_in(added: list[str]) -> None:
    """Who to sign in as and which password, never the password itself when it's the operator's."""
    password = os.environ.get("TASKFLOW_DEMO_PASSWORD", DEFAULT_DEMO_PASSWORD)
    shown = "your TASKFLOW_DEMO_PASSWORD" if "TASKFLOW_DEMO_PASSWORD" in os.environ else password
    print(
        f"Sign in as meera@example.com (admin), asha@example.com or ravi@example.com "
        f"(employees) with the password: {shown}"
    )
    if len(added) < len(DEMO_PEOPLE):
        print("Demo people who already existed keep the password they were given.")


def seed_demo(session: Session, environment: str, allow_production: bool = False) -> int:
    """Add the demo people; on production only on purpose, with a password of the operator's own."""
    why = _why_not_seed("seed-demo", environment, allow_production)
    if why := why or _published_password_in_use(session, environment):
        print(why, file=sys.stderr)
        return 1
    password = os.environ.get("TASKFLOW_DEMO_PASSWORD", DEFAULT_DEMO_PASSWORD)
    added = seed_people(session, password)
    print(f"Added {', '.join(added)}." if added else "Demo people already exist.")
    _say_how_to_sign_in(added)
    return 0


def seed_sample(
    session: Session,
    settings: Settings,
    clock: Clock,
    storage: FileStorage,
    allow_production: bool = False,
) -> int:
    """Add the demo people if missing, then the sample projects; on production only on purpose,
    with a password of the operator's own, and only beside no project of its own. All of it or, if
    anything fails, nothing: a half-made sample would look finished to the next run."""
    why = _why_not_seed("seed-sample", settings.environment, allow_production)
    if why := why or _published_password_in_use(session, settings.environment):
        print(why, file=sys.stderr)
        return 1
    if settings.environment == "production" and (real := other_projects(session)):
        shown = ", ".join(real[:3]) + (f" and {len(real) - 3} more" if len(real) > 3 else "")
        print(
            f"This server already has projects of its own ({shown}); "
            "seed-sample adds sample projects only beside none.",
            file=sys.stderr,
        )
        return 1
    files = SeedStorage(storage)
    try:
        # The services commit as they go. On a session of its own inside this one's transaction
        # those commits are savepoints, so only the commit below saves anything.
        with Session(
            bind=session.connection(),
            join_transaction_mode="create_savepoint",
            autoflush=False,
            expire_on_commit=False,
        ) as whole:
            people, lines = _add_samples(whole, settings, clock, files)
        session.commit()
    except BaseException:
        session.rollback()
        files.undo()
        print("Nothing was added: seed-sample stopped before it finished.", file=sys.stderr)
        raise
    print("\n".join(lines))
    _say_how_to_sign_in(people)
    return 0


def _add_samples(
    session: Session, settings: Settings, clock: Clock, storage: FileStorage
) -> tuple[list[str], list[str]]:
    """Add what is missing: the emails of the people added, and what to tell the operator."""
    people = seed_people(session, os.environ.get("TASKFLOW_DEMO_PASSWORD", DEFAULT_DEMO_PASSWORD))
    added = seed_projects(session, clock.today(), clock.timezone)
    lines = [f"Added {', '.join(added)}." if added else "The sample projects already exist."]
    if archive_sample(session, clock, added):
        lines.append(f"Archived {ARCHIVED_PROJECT}.")
    history, issue_emails = None, 0
    if (obstacle := history_obstacle(session, added)) is None:
        history = SampleHistory(session, clock, settings)
        issue_emails = history.write()
        lines.append("Added comments, issues, notifications and two attachments.")
    elif not has_history(session):
        lines.append(f"No comments, issues, notifications or attachments were added: {obstacle}.")
    rang, task_emails = queue_sample_alerts(session, clock, settings, added)
    if rang:
        lines.append(f"Notified the manager of {rang} blocked task(s).")
    if emails := task_emails + issue_emails:
        lines.append(
            f"Queued {emails} alert email(s): {task_emails} about a blocked task, {issue_emails} "
            "about a Critical issue. They go to example.com addresses, so use the demo inbox "
            "(Mailpit), not a real mail server."
        )
    if seed_plan(session, clock.today()):
        lines.append(f"Added a plan waiting for review on {SAMPLE_PLAN_PROJECT}.")
    if invited := seed_invites(session, clock.now()):
        lines.append(f"Added invited people {', '.join(invited)}.")
    if history is not None:
        history.attach(storage)  # last, so that little can still fail once files are on disk
    return people, lines


SCOPE_CHARS = 6_000  # the same limit as Plan with AI's scope box


def try_plan(
    session: Session,
    pacer: ModelPacer,
    clock: Clock,
    scope: str,
    steps: list[str] | None,
    answer_tokens: int = 3000,
) -> int:
    """Draft a plan for a made-up six-week project with this server's team; print the cost and
    the draft. Saves nothing. 0 when a draft came back, 1 otherwise."""
    if not pacer.client.endpoints:
        print("AI planning is off: set LLM_API_KEY (see docs/DEPLOY_NUTANIX.md).")
        return 1
    if not scope.strip() or len(scope) > SCOPE_CHARS:
        print(f"The scope must be 1 to {SCOPE_CHARS} characters (this one is {len(scope)}).")
        return 1
    context = trial_context(session, clock.today())
    return _report(
        lambda: draft_from_scope(context, scope, steps, pacer, lambda: True, answer_tokens)
    )


def try_meeting(
    session: Session, pacer: ModelPacer, clock: Clock, transcript: str, meeting_date: date | None
) -> int:
    """Draft a plan from a meeting transcript, tidied as the API does, for the same made-up
    project; print each part's cost, the tasks with their quotes, and how long it all took."""
    if not pacer.client.endpoints:
        print("AI planning is off: set LLM_API_KEY (see docs/DEPLOY_NUTANIX.md).")
        return 1
    tidy = normalise(transcript)
    if not tidy.strip() or len(tidy) > TRANSCRIPT_TIDY_CHARS:
        print(
            f"The transcript must have 1 to {TRANSCRIPT_TIDY_CHARS:,} characters once tidied "
            f"(this one has {len(tidy):,})."
        )
        return 1
    held = meeting_date or clock.today()
    context = trial_context(session, clock.today())
    redacted = Redactor(context.people).redact(tidy)[0]
    parts = len(split_parts(redacted, part_size(context, held)))  # cut as the worker does
    print(f"{len(tidy):,} characters once tidied, {parts} part{'s' if parts != 1 else ''}")
    started = time.monotonic()
    code = _report(
        lambda: draft_from_transcript(
            context, tidy, held, pacer, lambda: True, lambda done, total: None
        )
    )
    print(f"Took {time.monotonic() - started:.0f}s")
    return code


def _report(draft: Callable[[], dict[str, Any]]) -> int:
    """Run the draft and print what it cost and what came back. 0 when a draft came back."""
    try:
        result = draft()
    except PlanFailedError as failed:
        _print_calls(failed.calls)
        print(f"FAIL {failed.code.value}: {MESSAGES[failed.code]}")
        return 1
    except (AIQuotaError, AIUnavailableError) as unavailable:
        print(f"FAIL: {unavailable.message}")
        return 1
    _print_calls(result["calls"])
    tasks = result["tasks"]
    hours = sum(task["estimate_hours"] for task in tasks)
    print(f"{len(result['steps'])} steps, {len(tasks)} tasks, {hours:g} hours")
    for index, step in enumerate(result["steps"]):
        print(f"{index + 1}. {step['name']}")
        for task in (t for t in tasks if t["step"] == index):
            flags = "; ".join(flag["message"] for flag in task["flags"])
            when = f", due {task['due_date']}" if task.get("due_date") else ""
            print(
                f"   - {task['title']} ({task['job_role']}, {task['estimate_hours']:g} h, "
                f"{task['priority']}{when})" + (f"  [{flags}]" if flags else "")
            )
            if task.get("quote"):
                print(f'     "{task["quote"]}" {task.get("quote_time") or "(not found)"}')
    for note in result["notes"]:
        print(f"Note: {note}")
    if result.get("ends_on"):
        late = result["overrun_working_days"]
        print(
            f"Ends {result['ends_on']}"
            + (f", {late} working days past the deadline" if late else "")
        )
    return 0


def _print_calls(calls: list[dict[str, object]]) -> None:
    """One line per model call: who answered, how long, the token counts and how it ended."""
    for call in calls:
        seconds = call.get("seconds")
        print(
            f"{call.get('model', '?')}  "
            + (f"{seconds:.1f}s  " if isinstance(seconds, int | float) else "")
            + f"prompt {call.get('prompt_tokens')} tokens, answer {call.get('answer_tokens')} "
            f"tokens, finish {call.get('finish_reason')}"
            + ("" if call.get("usable") else "  (not usable)")
        )


def check_mail(settings: Settings, address: str, mailer: Mailer, now: datetime) -> int:
    """Send one test email straight away; 0 if the server accepted it. Prints the server's
    reply, never the settings."""
    if not settings.mail_enabled:
        print("Email is off: set SMTP_HOST and SMTP_FROM (see .env.example).")
        return 1
    if "@" not in address:
        print(f"FAIL: {address} isn't an email address.")
        return 1
    email = Email(template="check", to_name="", to_address=address, context={}, row_ids=[])
    try:
        message = render(email, settings, now)
    except (UnaddressableError, UnicodeError) as bad:
        print(f"FAIL: {bad}")
        return 1
    try:
        with mailer.connection() as connection:
            connection.send(message)
    except (MailSettingsError, MailConnectionLostError) as problem:
        print(f"FAIL: {problem}")
        return 1
    except MailRefusedError as refused:
        print(f"FAIL: the server refused it: {refused.reason}")
        return 1
    print(f"Sent to {address} through {settings.smtp_host}:{settings.smtp_port}.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    """The commands and their arguments."""
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    admin = commands.add_parser("create-admin", help="create an admin who can sign in")
    admin.add_argument("--name", required=True)
    admin.add_argument("--email", required=True)
    commands.add_parser("check-llm", help="test the configured AI model(s) with one request")
    mail = commands.add_parser("check-mail", help="send one test email through the SMTP_* settings")
    mail.add_argument("address", help="who gets the test email")
    on_production = (
        "on a production server too, for a demo; needs TASKFLOW_DEMO_PASSWORD of your own"
    )
    demo = commands.add_parser("seed-demo", help="add demo people")
    demo.add_argument("--allow-production", action="store_true", help=on_production)
    sample = commands.add_parser("seed-sample", help="add sample projects with history")
    sample.add_argument("--allow-production", action="store_true", help=on_production)
    commands.add_parser(
        "export-api", help="write docs/API.md and docs/api/openapi.json from the app (development)"
    )
    trial = commands.add_parser(
        "try-plan", help="draft a plan with the real model and print its cost (saves nothing)"
    )
    given = trial.add_mutually_exclusive_group(required=True)
    given.add_argument("--scope", type=Path, help="a text file with the scope")
    given.add_argument("--transcript", type=Path, help="a .txt, .vtt or .srt meeting transcript")
    trial.add_argument("--step", action="append", help="a step, in order (repeat); else AI decides")
    trial.add_argument(
        "--meeting-date", type=date.fromisoformat, help="when the meeting was (default today)"
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Parse arguments and run the chosen command."""
    args = build_parser().parse_args(argv)

    if args.command == "export-api":
        from app.api.reference import REPO, export

        for path in export():
            print(f"Wrote {path.relative_to(REPO).as_posix()}")
        return 0
    if args.command == "check-mail":
        settings = get_settings()
        return check_mail(settings, args.address, Mailer(settings), get_clock().now())
    if args.command == "check-llm":
        with OpenAICompatibleClient.from_settings(get_settings()) as client:
            return check_llm(client)
    if args.command == "seed-demo":
        with SessionLocal() as session:
            return seed_demo(session, get_settings().environment, args.allow_production)
    if args.command == "seed-sample":
        with SessionLocal() as session:
            storage = FileStorage(UPLOADS_DIR)
            return seed_sample(session, get_settings(), get_clock(), storage, args.allow_production)
    if args.command == "try-plan":
        given = (args.scope or args.transcript).read_text(encoding="utf-8")
        with (
            OpenAICompatibleClient.from_settings(get_settings()) as client,
            SessionLocal() as session,
        ):
            pacer = ModelPacer(client, {})
            if args.transcript:
                return try_meeting(session, pacer, get_clock(), given, args.meeting_date)
            budget = get_settings().llm_max_output_tokens
            return try_plan(session, pacer, get_clock(), given, args.step, budget)

    try:
        with SessionLocal() as session:
            user = create_admin(session, args.name, args.email, _read_password())
            print(f"Created admin {user.name} <{user.email}>.")
    except ValidationError as exc:
        print("Invalid input:", "; ".join(e["msg"] for e in exc.errors()), file=sys.stderr)
        return 1
    except DomainError as exc:
        print(exc.message, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
