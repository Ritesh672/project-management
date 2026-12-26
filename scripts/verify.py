"""Single quality gate for humans, agents, hooks and CI.

    python scripts/verify.py            # lint, format, tests, design contrast, frontend checks
    python scripts/verify.py --quick    # backend only
    python scripts/verify.py --hook     # used by the Claude Code Stop hook (see below)

Hook mode: reads the hook event from stdin. If the working tree has no changes it exits 0
immediately. On failure it prints the tail of the failing output to stderr and exits 2, which
makes Claude Code feed the errors back so the agent keeps working. `stop_hook_active` prevents
an endless loop: the second time round we let the agent stop and report.
"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "backend"
FRONTEND = ROOT / "frontend"
TAIL_LINES = 40
LINTED = [".", "../scripts", "../.claude/hooks"]  # relative to backend/, where the ruff config is


def run(label: str, cmd: list[str], cwd: Path) -> tuple[bool, str]:
    """Run one step, return (ok, combined output)."""
    exe = shutil.which(cmd[0])
    if exe is None:
        return False, f"command not found: {cmd[0]}"
    proc = subprocess.run(
        [exe, *cmd[1:]],
        cwd=cwd,
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONUTF8": "1"},
    )
    output = (proc.stdout or "") + (proc.stderr or "")
    return proc.returncode == 0, output


def backend_steps() -> list[tuple[str, list[str], Path]]:
    py = sys.executable
    return [
        # The factory's own scripts and hooks are code too: same rules, same config.
        ("ruff lint", [py, "-m", "ruff", "check", *LINTED], BACKEND),
        ("ruff format", [py, "-m", "ruff", "format", "--check", *LINTED], BACKEND),
        ("pytest", [py, "-m", "pytest", "-q", "-x"], BACKEND),
    ]


def frontend_steps() -> list[tuple[str, list[str], Path]]:
    # The colour contrast check needs only Python, so it runs even before npm install.
    contrast = [("design contrast", [sys.executable, "scripts/check_contrast.py"], ROOT)]
    if not (FRONTEND / "node_modules").exists():
        return contrast  # not installed: skip the rest silently (CI always installs)
    return [
        *contrast,
        ("frontend typecheck", ["npm", "run", "--silent", "lint"], FRONTEND),
        ("frontend build", ["npm", "run", "--silent", "build"], FRONTEND),
    ]


def tree_is_dirty() -> bool:
    proc = subprocess.run(
        ["git", "status", "--porcelain"], cwd=ROOT, capture_output=True, text=True
    )
    return bool(proc.stdout.strip())


def main() -> int:
    args = set(sys.argv[1:])
    hook_mode = "--hook" in args
    quick = "--quick" in args or hook_mode

    if hook_mode:
        try:
            event = json.load(sys.stdin)
        except json.JSONDecodeError:
            event = {}
        if event.get("stop_hook_active") or not tree_is_dirty():
            return 0

    steps = backend_steps() + ([] if quick else frontend_steps())
    failed = False
    for label, cmd, cwd in steps:
        ok, output = run(label, cmd, cwd)
        status = "ok" if ok else "FAILED"
        print(f"[verify] {label}: {status}", file=sys.stderr if hook_mode else sys.stdout)
        if not ok:
            failed = True
            tail = "\n".join(output.strip().splitlines()[-TAIL_LINES:])
            print(tail, file=sys.stderr)
            break  # fail fast: one problem at a time is easier to fix

    if failed:
        if hook_mode:
            print(
                "\nFix the failure above, then finish. Do not stop until verify passes.",
                file=sys.stderr,
            )
            return 2
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
