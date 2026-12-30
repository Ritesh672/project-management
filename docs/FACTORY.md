# How the software factory works

```
 docs/BACKLOG.md (specs)  ──►  planner ─► implementer ─► frontend ─► tester ─► explainer
                                    │ (one headless Claude session per task, in a git worktree)
                                    ▼
                            scripts/verify.py  ◄── also a Stop hook: the agent cannot "finish" while red
                                    │ pass
                                    ▼
                         reviewer (separate session, read-only) ── CHANGES ──► back to build (max N rounds)
                                    │ APPROVE
                                    ▼
                         tester release check: scripts/tester.py + exploratory ── FAIL ──► back to build
                                    │ PASS (report for that exact commit)
                                    ▼
                        git push (refused without the PASS)  ──►  PR into develop  ──►  YOU review, merge  ──►  release to main, deploy.sh
```

## The parts

| Part | File | Job |
|---|---|---|
| Rules | `CLAUDE.md` | conventions, layering, definition of done — loaded every session |
| Roles | `.claude/agents/*.md` | planner, implementer (backend), frontend (screens and design), tester, reviewer, explainer, devops — each with limited tools |
| Procedures | `.claude/skills/*` | add-endpoint, write-migration, deploy-nutanix, taskflow-ui (screens), frontend-design (Anthropic's design judgement) — repeatable how-tos |
| Design system | `docs/DESIGN.md` | palette, type, components, dashboards and the screenshot review; `scripts/check_contrast.py` checks the tokens |
| Guardrails | `.claude/hooks/guard.py` | blocks edits to secrets/CI/old migrations and dangerous git/shell commands |
| Gate | `scripts/verify.py` | ruff + pytest (+ frontend typecheck/build); used by humans, the Stop hook, CI, the orchestrator |
| Release check | `scripts/tester.py` + `e2e/` | verify + browser checks on a throwaway copy of the app; writes `.factory/test-reports/<sha>.md` |
| Push gate | `.githooks/pre-push`, `scripts/prepush_check.py`, `guard.py` | no `git push` (and no `--no-verify`) without the tester's PASS for that commit |
| Line | `scripts/factory.py` | worktree → build → verify → independent review → loop → PR |
| Cloud line | `.github/workflows/claude.yml` | label an issue `factory` → PR, without your laptop |
| CI | `.github/workflows/ci.yml` | same gate on every PR, with real PostgreSQL |

## Running it

Interactive (recommended while you learn the code):
```powershell
cd taskflow
claude                      # then: "Take task T01 from docs/BACKLOG.md. Use planner, implementer, tester, explainer."
```

Automated, one task:
```powershell
python scripts/factory.py list
python scripts/factory.py run T01          # builds in ../taskflow-wt-T01 on branch feature/T01, cut from develop
python scripts/factory.py run T01 --pr     # also pushes and opens a PR into develop (needs gh)
```

In GitHub: create an issue from the *Factory task* template and add the label `factory` (repo secret `ANTHROPIC_API_KEY` required).

Windows note: everything here is Python or Node so it runs the same in PowerShell, Linux CI and the Ubuntu VM. Only `deploy/*.sh` are bash, and they run on the VM.

## Rules of operation (this is what makes it trustworthy)

1. **You own the code.** The assessment's review asks you to explain and modify it live. For every PR: read `docs/walkthroughs/<task>.md`, then read the diff, then change one small thing yourself (rename, add a filter) and run the tests. If you can't, the task isn't done.
2. **Small tasks, one PR each.** Big specs make big, unreviewable diffs.
3. **Fix the harness, not the output.** When Claude repeats a mistake, add a rule to `CLAUDE.md`, a check to `verify.py`, or a step to a skill — don't just patch the code.
4. **Never merge red.** CI + reviewer `APPROVE` + tester `PASS` + your own read-through.
   The tester goes through before every push; git itself refuses the push otherwise.
   The gate stops accidents (a forgotten run, a push from the wrong branch, a push to `main`), not a
   determined person: `git push --no-verify` skips hooks by design, which is why the Claude guard refuses
   it, `core.hooksPath` changes, and any write to `.factory/test-reports/` other than `scripts/tester.py`.
5. **Humans hold the keys.** No direct pushes to `main` or `develop`, no secrets in agent reach, deploys are run by you.
   Branches, pull requests and releases are described in `docs/GIT_WORKFLOW.md`.

## Suggested order of play

1. Push this repo to GitHub and set the `ANTHROPIC_API_KEY` secret (only needed for the GitHub factory workflow).
2. Build milestone by milestone, M0 → M8 in `docs/BACKLOG.md`, one branch per milestone. Tasks with
   screens go planner → implementer (API) → frontend (screens) → tester → reviewer.
3. Deploy M0 to the Nutanix VM straight away (`docs/DEPLOY_NUTANIX.md`), then redeploy after each milestone.
4. Read every walkthrough in `docs/walkthroughs/` and make one small change yourself before merging.
