"""The factory line: takes a backlog task, produces a verified, reviewed branch (and optional PR).

    python scripts/factory.py list
    python scripts/factory.py run T02                 # build T02 on feature/T02, cut from main
    python scripts/factory.py run T02 --pr            # ...and push + open a PR into main
    python scripts/factory.py run T02 --max-rounds 4  # allow more fix rounds

Pipeline per task (each stage is a separate headless Claude session, so the reviewer
never grades its own work):

    plan + implement + test + explain -> verify.py -> independent review -> (loop on failure)
    -> tester release check -> push -> PR into main -> human review and merge

Specs live in docs/BACKLOG.md as `## T<nn> — Title` sections.
Requires: git, the `claude` CLI (logged in or ANTHROPIC_API_KEY set), optionally `gh`.
"""

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKLOG = ROOT / "docs" / "BACKLOG.md"
TASK_HEADER = re.compile(r"^## (T\d+) — (.+)$", re.MULTILINE)
MAX_TURNS_BUILD = 60
MAX_TURNS_REVIEW = 20
BASE = "main"  # work branches start from main and return by pull request (docs/GIT_WORKFLOW.md)


def load_tasks() -> dict[str, tuple[str, str]]:
    """Parse the backlog into {task_id: (title, spec_markdown)}."""
    text = BACKLOG.read_text(encoding="utf-8")
    matches = list(TASK_HEADER.finditer(text))
    tasks: dict[str, tuple[str, str]] = {}
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        body = text[m.end() : end]
        # stop at the next top-level section (e.g. "# Extra mile")
        body = re.split(r"^# ", body, maxsplit=1, flags=re.MULTILINE)[0].strip()
        tasks[m.group(1)] = (m.group(2).strip(), body)
    return tasks


def sh(cmd: list[str], cwd: Path = ROOT, check: bool = True) -> subprocess.CompletedProcess:
    exe = shutil.which(cmd[0])
    if exe is None:
        sys.exit(f"error: '{cmd[0]}' not found on PATH")
    return subprocess.run([exe, *cmd[1:]], cwd=cwd, capture_output=True, text=True, check=check)


def claude(prompt: str, cwd: Path, max_turns: int) -> str:
    """One headless Claude Code session; returns the final text result."""
    proc = sh(
        [
            "claude",
            "-p",
            prompt,
            "--output-format",
            "json",
            "--max-turns",
            str(max_turns),
            "--permission-mode",
            "acceptEdits",
        ],
        cwd=cwd,
        check=False,
    )
    try:
        data = json.loads(proc.stdout)
        return str(data.get("result", ""))
    except json.JSONDecodeError:
        return proc.stdout + proc.stderr


def build_prompt(task_id: str, title: str, spec: str, feedback: str | None) -> str:
    base = f"""You are running the TaskFlow software factory on task {task_id}: {title}.

Follow CLAUDE.md strictly. Work in this order, using the project subagents:
1. `planner` — produce the plan from the spec below.
2. `implementer` — implement the backend part test-first, small conventional commits.
3. `frontend` — if the task touches screens: build them from docs/DESIGN.md with the taskflow-ui
   skill, review its screenshots at 1280 and 390 px, add browser checks.
4. `tester` — add adversarial edge-case tests; real bugs go back to `implementer` or `frontend`.
5. `explainer` — write docs/walkthroughs/{task_id}.md.
Finish only when `python scripts/verify.py` passes.
Update docs/ARCHITECTURE.md if the API or schema changed.

TASK SPEC
{spec}
"""
    if feedback:
        base += (
            f"\nPREVIOUS ROUND FAILED. Fix exactly this, do not redo finished work:\n{feedback}\n"
        )
    return base


def review(task_id: str, worktree: Path) -> tuple[bool, str]:
    prompt = (
        f"Use the `reviewer` subagent to review task {task_id}: run `git diff {BASE}...HEAD` and "
        "`python scripts/verify.py`, apply the checklist, and end with `VERDICT: APPROVE` "
        "or `VERDICT: CHANGES`."
    )
    result = claude(prompt, worktree, MAX_TURNS_REVIEW)
    return "VERDICT: APPROVE" in result, result


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    run_p = sub.add_parser("run")
    run_p.add_argument("task_id")
    run_p.add_argument("--max-rounds", type=int, default=3)
    run_p.add_argument("--pr", action="store_true", help="push the branch and open a PR with gh")
    args = ap.parse_args()

    tasks = load_tasks()
    if args.cmd == "list":
        for tid, (title, _) in tasks.items():
            print(f"{tid}  {title}")
        return 0

    if args.task_id not in tasks:
        sys.exit(f"unknown task {args.task_id}; try `list`")
    title, spec = tasks[args.task_id]

    branch = f"feature/{args.task_id}"
    worktree = ROOT.parent / f"{ROOT.name}-wt-{args.task_id}"
    if not worktree.exists():
        sh(["git", "worktree", "add", "-b", branch, str(worktree), BASE])
        # The tester's browser checks need both Node projects; install once per worktree.
        for project in ("frontend", "e2e"):
            if (worktree / project / "package-lock.json").exists():
                sh(["npm", "ci", "--silent"], cwd=worktree / project)
    print(f"[factory] {args.task_id} in {worktree} on {branch}")

    feedback: str | None = None
    for round_no in range(1, args.max_rounds + 1):
        print(f"[factory] round {round_no}/{args.max_rounds}: build")
        claude(build_prompt(args.task_id, title, spec, feedback), worktree, MAX_TURNS_BUILD)

        gate = sh([sys.executable, "scripts/verify.py"], cwd=worktree, check=False)
        if gate.returncode != 0:
            print("[factory] verify failed, looping")
            feedback = "verify.py failed:\n" + (gate.stdout + gate.stderr)[-3000:]
            continue

        print("[factory] verify ok -> independent review")
        approved, report = review(args.task_id, worktree)
        if approved:
            print(f"[factory] APPROVED. Branch {branch} ready at {worktree}")
            if args.pr:
                # The tester goes through before every push; the pre-push hook enforces it.
                tested = sh([sys.executable, "scripts/tester.py"], cwd=worktree, check=False)
                if tested.returncode != 0:
                    # Read the report for the commit just tested (not the newest-named file).
                    sha = sh(["git", "rev-parse", "HEAD"], cwd=worktree).stdout.strip()
                    report_file = worktree / ".factory" / "test-reports" / f"{sha}.md"
                    report = (
                        report_file.read_text(encoding="utf-8")
                        if report_file.is_file()
                        else tested.stdout + tested.stderr
                    )
                    setup_problems = ("run once:", "already in use", "is not installed")
                    browser_block = report.split("## Browser checks", 1)[-1].split(
                        "## Exploratory"
                    )[0]
                    if any(problem in browser_block for problem in setup_problems):
                        print("[factory] tester can't run here (setup, not code); needs a human:")
                        print(report[-2000:])
                        return 1
                    print("[factory] tester FAILED, looping")
                    feedback = "Tester release check failed:\n" + report[-3000:]
                    continue
                sh(["git", "push", "-u", "origin", branch], cwd=worktree)
                sh(
                    [
                        "gh",
                        "pr",
                        "create",
                        "--fill",
                        "--base",
                        BASE,
                        "--title",
                        f"{args.task_id}: {title}",
                    ],
                    cwd=worktree,
                )
            return 0
        feedback = "Reviewer requested changes:\n" + report[-3000:]

    print(
        f"[factory] gave up after {args.max_rounds} rounds; needs a human. Last feedback:\n"
        f"{feedback}"
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
