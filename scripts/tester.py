"""The tester's release check: run before every push, writes a report for the exact commit.

    python scripts/tester.py                       # the full check for HEAD
    python scripts/tester.py --note "Pager: Next disabled on last page, ok"
    python scripts/tester.py --fail "Search box loses text after Back"

1. `scripts/verify.py` (lint, format, all backend tests, frontend typecheck and build).
2. Starts a throwaway copy of the app: resets the E2E database, migrates it, adds the demo
   people, starts the API and the Vite dev server on their own ports.
3. Takes screenshots of the main screens (`e2e/shots.mjs`, into `.factory/screenshots/<commit>/`)
   for the UI review, runs the browser checks in `e2e/` against it, then stops both servers.
4. Writes `.factory/test-reports/<commit>.md` ending in `VERDICT: PASS` or `VERDICT: FAIL`.

`--note` adds an exploratory check to HEAD's report; `--fail` adds one and a final
`VERDICT: FAIL` (the last verdict counts). Reports are written only through this script: the
Claude guard refuses other writes to `.factory/test-reports/`.

`git push` is refused without a PASS report for the commit being pushed (`.githooks/pre-push`
for everyone, `.claude/hooks/guard.py` for Claude). A PASS needs a clean working tree, because the
report vouches for a commit, not for files on disk.

Environment (defaults suit the dev compose file):
    E2E_DATABASE_URL   postgresql+psycopg://taskflow:taskflow@localhost:5433/taskflow_e2e
    E2E_API_PORT       8001
    E2E_WEB_PORT       5174
    CHROME_PATH        an installed Chrome; otherwise Playwright's Chromium
"""

import argparse
import datetime as dt
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "backend"
FRONTEND = ROOT / "frontend"
E2E = ROOT / "e2e"
REPORTS = ROOT / ".factory" / "test-reports"
TAIL = 60

DEFAULT_E2E_DB = "postgresql+psycopg://taskflow:taskflow@localhost:5433/taskflow_e2e"
WINDOWS = os.name == "nt"


def git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.strip()


def run(cmd: list[str], cwd: Path, env: dict[str, str] | None = None) -> tuple[bool, str]:
    exe = shutil.which(cmd[0]) or cmd[0]
    proc = subprocess.run(
        [exe, *cmd[1:]],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",  # Playwright prints box-drawing characters; Windows' default can't
        errors="replace",
        env={**(env or os.environ), "PYTHONUTF8": "1"},
    )
    return proc.returncode == 0, (proc.stdout or "") + (proc.stderr or "")


def port_in_use(port: str) -> bool:
    """True if anything listens on the port, IPv4 or IPv6 (Node 17+ may bind only ::1)."""
    for family, host in ((socket.AF_INET, "127.0.0.1"), (socket.AF_INET6, "::1")):
        try:
            with socket.socket(family) as probe:
                probe.settimeout(0.5)
                if probe.connect_ex((host, int(port))) == 0:
                    return True
        except OSError:
            continue  # no IPv6 on this machine
    return False


def tail(output: str, lines: int = TAIL) -> str:
    return "\n".join(output.strip().splitlines()[-lines:])


# --- throwaway app -------------------------------------------------------------------------


def reset_database(url: str) -> None:
    """Create the E2E database if needed and empty it. Refuses names without 'e2e'."""
    target = make_url(url)
    if "e2e" not in (target.database or ""):
        raise SystemExit(f"E2E_DATABASE_URL must name a database containing 'e2e': {target}")
    server = create_engine(target.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with server.connect() as conn:
        exists = conn.scalar(
            text("SELECT 1 FROM pg_database WHERE datname = :n"), {"n": target.database}
        )
        if not exists:
            conn.execute(text(f'CREATE DATABASE "{target.database}"'))
    server.dispose()
    db = create_engine(target)
    with db.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    db.dispose()


def start(cmd: list[str], cwd: Path, env: dict[str, str], log: Path) -> subprocess.Popen:
    exe = shutil.which(cmd[0]) or cmd[0]
    with log.open("w") as handle:  # the child keeps its own copy of the file handle
        kwargs: dict = {"cwd": cwd, "env": env, "stdout": handle, "stderr": subprocess.STDOUT}
        if WINDOWS:
            kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        else:
            kwargs["start_new_session"] = True  # so stop() takes npm's child processes too
        return subprocess.Popen([exe, *cmd[1:]], **kwargs)


def stop(proc: subprocess.Popen) -> None:
    """Stop the process and everything it started, even if the leader already exited."""
    if WINDOWS:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
    else:
        for sig in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(proc.pid, sig)
            except ProcessLookupError:
                break  # the whole group is gone
            try:
                proc.wait(timeout=10)
                time.sleep(0.5)  # give children a moment to follow the leader
            except subprocess.TimeoutExpired:
                continue
    if proc.poll() is None:
        proc.kill()
        proc.wait(timeout=5)


def wait_for(url: str, seconds: int = 90) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=3) as response:
                if response.status == 200:
                    return True
        except (urllib.error.URLError, ConnectionError, TimeoutError):
            pass
        time.sleep(1)
    return False


def browser_checks() -> tuple[bool, str]:
    """Run e2e/ against a fresh copy of the app; returns (passed, output)."""
    if shutil.which("node") is None:
        return False, "node is not installed"
    if not (E2E / "node_modules" / "playwright").exists():
        return False, "run once: cd e2e && npm install && npx playwright install chromium"
    if not (FRONTEND / "node_modules").exists():
        return False, "run once: cd frontend && npm ci"

    db_url = os.environ.get("E2E_DATABASE_URL", DEFAULT_E2E_DB)
    api_port = os.environ.get("E2E_API_PORT", "8001")
    web_port = os.environ.get("E2E_WEB_PORT", "5174")
    base = f"http://localhost:{web_port}"
    busy = [port for port in (api_port, web_port) if port_in_use(port)]
    if busy:
        # Another server there would answer instead of ours: the checks would test old code
        # and write into someone else's database.
        return (
            False,
            f"port(s) {', '.join(busy)} already in use; stop that server or set E2E_*_PORT",
        )
    env = {
        **os.environ,
        "DATABASE_URL": db_url,
        "ENVIRONMENT": "test",
        "APP_BASE_URL": base,
        "LLM_API_KEY": "",  # the browser checks never call the model
        # Email on, so invites take the emailed path; no worker runs here and nothing listens on
        # this port, so nothing is ever sent and invites stay queued.
        "SMTP_HOST": "127.0.0.1",
        "SMTP_PORT": "9",
        "SMTP_STARTTLS": "false",
        "SMTP_USERNAME": "",
        "SMTP_PASSWORD": "",
        "SMTP_FROM": "TaskFlow <taskflow@example.com>",
        "VITE_API_TARGET": f"http://localhost:{api_port}",
        "BASE_URL": base,
        "TASKFLOW_DEMO_PASSWORD": os.environ.get("TASKFLOW_DEMO_PASSWORD", "demo password 1"),
    }
    try:
        reset_database(db_url)
    except Exception as exc:  # noqa: BLE001 - report any database problem in plain words
        return False, f"could not prepare the E2E database ({db_url}): {exc}"

    for label, cmd in [
        ("migrate", [sys.executable, "-m", "alembic", "upgrade", "head"]),
        ("seed", [sys.executable, "-m", "app.cli", "seed-demo"]),
        ("sample", [sys.executable, "-m", "app.cli", "seed-sample"]),  # history for the screenshots
    ]:
        ok, out = run(cmd, BACKEND, env)
        if not ok:
            return False, f"{label} failed:\n{tail(out)}"

    logs = ROOT / ".factory" / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    api = start(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--port", api_port],
        BACKEND,
        env,
        logs / "api.log",
    )
    web = start(
        ["npm", "run", "dev", "--", "--port", web_port, "--strictPort"],
        FRONTEND,
        env,
        logs / "web.log",
    )
    try:
        started = wait_for(f"{base}/api/health") and api.poll() is None and web.poll() is None
        if not started:
            api_log = tail((logs / "api.log").read_text(errors="replace"), 20)
            web_log = tail((logs / "web.log").read_text(errors="replace"), 20)
            return False, f"the app did not start\n--- api\n{api_log}\n--- web\n{web_log}"
        # Screenshots first, on the fresh demo data, so they show the app and not test leftovers.
        shots_ok, shots_out = run(["node", "shots.mjs"], E2E, env)
        if not shots_ok:
            return False, f"the screenshot script failed (a screen didn't load)\n{tail(shots_out)}"
        ok, output = run(["node", "run.mjs"], E2E, env)
        if api.poll() is not None or web.poll() is not None:
            return False, output + "\nour API or Vite server stopped during the run"
        return ok, output
    finally:
        stop(web)
        stop(api)


# --- report --------------------------------------------------------------------------------


def screenshots_line(sha: str) -> str:
    """Where this commit's screenshots are, for the UI review (named by short sha)."""
    folder = ROOT / ".factory" / "screenshots" / git("rev-parse", "--short", sha)
    count = len(list(folder.glob("*.png"))) if folder.is_dir() else 0
    if not count:
        return "(none taken)"
    return f"{count} screens at 1280 and 390 px in `{folder.relative_to(ROOT).as_posix()}/`"


def ensure_hooks() -> None:
    """Point git at .githooks so the pre-push check runs (a no-op once set)."""
    current = subprocess.run(
        ["git", "config", "--get", "core.hooksPath"], cwd=ROOT, capture_output=True, text=True
    ).stdout.strip()
    if current != ".githooks":
        subprocess.run(["git", "config", "core.hooksPath", ".githooks"], cwd=ROOT, check=True)
        print("[tester] enabled the pre-push hook (git config core.hooksPath .githooks)")


def dirty_files() -> list[str]:
    return [line for line in git("status", "--porcelain").splitlines() if line.strip()]


def add_note(text: str, fail: bool) -> int:
    """Append an exploratory check to HEAD's report; --fail also adds a final FAIL verdict."""
    report = REPORTS / f"{git('rev-parse', 'HEAD')}.md"
    if not report.is_file():
        print("[tester] no report for HEAD yet: run `python scripts/tester.py` first")
        return 1
    lines = report.read_text(encoding="utf-8").rstrip("\n").splitlines()
    marker = "_The tester agent adds what it tried by hand on the changed screens here._"
    entry = f"- {'FAIL' if fail else 'ok'}: {text}"
    if marker in lines:
        lines[lines.index(marker)] = entry
    else:
        heading = lines.index("## Exploratory checks (tester agent)")
        insert_at = heading + 2
        while insert_at < len(lines) and lines[insert_at].startswith("- "):
            insert_at += 1
        lines.insert(insert_at, entry)
    if fail:
        lines += ["", "VERDICT: FAIL"]
    report.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"[tester] noted in {report.relative_to(ROOT)}" + (" (VERDICT: FAIL)" if fail else ""))
    return 0


def main() -> int:
    # Browser check names hold characters such as "→"; a Windows console (cp1252) can't print
    # them, and the run must not crash after the report is written.
    sys.stdout.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(description="The tester's release check.")
    parser.add_argument("--note", help="add an exploratory check to HEAD's report")
    parser.add_argument("--fail", help="add a failed check and a final VERDICT: FAIL")
    args = parser.parse_args()
    if args.note or args.fail:
        return add_note(args.fail or args.note, fail=bool(args.fail))

    ensure_hooks()
    sha = git("rev-parse", "HEAD")
    dirty = dirty_files()
    started = dt.datetime.now().astimezone()

    print("[tester] 1/2 verify.py")
    verify_ok, verify_out = run([sys.executable, "scripts/verify.py"], ROOT)
    print("[tester] 2/2 browser checks" if verify_ok else "[tester] verify failed")
    if verify_ok:
        e2e_ok, e2e_out = browser_checks()
    else:
        e2e_ok, e2e_out = False, "skipped: verify failed"

    # The run takes minutes: if the commit or the files changed meanwhile, the result
    # doesn't describe this commit.
    moved = git("rev-parse", "HEAD") != sha or dirty_files() != dirty
    passed = verify_ok and e2e_ok and not dirty and not moved
    checks = [line for line in e2e_out.splitlines() if line.startswith(("PASS ", "FAIL "))]
    REPORTS.mkdir(parents=True, exist_ok=True)
    report = REPORTS / f"{sha}.md"
    lines = [
        f"# Tester report for {sha[:12]}",
        "",
        f"- Commit: `{git('log', '-1', '--format=%h %s')}`",
        f"- Branch: `{git('rev-parse', '--abbrev-ref', 'HEAD')}`",
        f"- Run: {started:%Y-%m-%d %H:%M %Z}",
        f"- Working tree: {'clean' if not dirty else f'{len(dirty)} uncommitted change(s)'}",
        "",
        "## verify.py",
        "",
        "ok" if verify_ok else f"FAILED\n\n```\n{tail(verify_out)}\n```",
        "",
        "## Browser checks",
        "",
        *(checks or ["(none ran)"]),
        "",
        *([] if e2e_ok else ["```", tail(e2e_out), "```", ""]),
        "## Screenshots",
        "",
        screenshots_line(sha),
        "",
        "## Exploratory checks (tester agent)",
        "",
        "_The tester agent adds what it tried by hand on the changed screens here._",
        "",
        f"VERDICT: {'PASS' if passed else 'FAIL'}",
        "",
    ]
    if dirty:
        lines.insert(-2, "Not pushable: commit or stash the changes, then run the tester again.\n")
    if moved:
        lines.insert(
            -2, "Not pushable: the commit or files changed during the run; run it again.\n"
        )
    report.write_text("\n".join(lines), encoding="utf-8")

    print("\n".join(checks))
    if not e2e_ok and verify_ok:
        print(tail(e2e_out, 15))  # setup problems ("run once: ...", busy ports) show here too
    print(f"[tester] report: {report.relative_to(ROOT)}")
    print(f"[tester] VERDICT: {'PASS' if passed else 'FAIL'}")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
