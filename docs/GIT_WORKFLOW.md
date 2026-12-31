# Git workflow

How TaskFlow's history is made, from phase 2 on. Every rule here is either enforced by a tool
(GitHub branch protection, the pre-push check, the Claude guard) or checked in review.

## Branches

Two kinds of branch, nothing else:

```
main ──●──────────●──────────●──────────●──── always working; releases are tags (v1.0, v2.0)
        \        / \        / \        /
         ●──●──●    ●──●──●    ●──●──●        one short-lived branch per milestone
```

| Branch | Holds | Changes by |
|---|---|---|
| `main` | Finished, tested milestones; always deployable | A pull request from a work branch, merged with a merge commit |
| `feature/<name>` | A new module (`feature/project-archive`) | Commits, one per backlog task (`scripts/factory.py` runs make one `feature/<task>` branch per task) |
| `fix/<name>` | A bug fix (`fix/login-lockout`) | Same |
| `docs/<name>`, `chore/<name>` | Documentation, tooling (`chore/git-workflow`) | Same |

Every branch starts from `main`, comes back to it through one pull request, and is then deleted.
Nothing is ever committed on `main` itself, so `main` only holds work that passed CI, the reviewer
and the tester. A release is a tag on a `main` commit. (A separate `develop` branch was considered
and dropped: with one milestone at a time it adds a second merge for every change and no safety.)

## The life of a change

```bash
git switch main && git pull                    # start from the latest finished work
git switch -c feature/project-archive          # one branch per milestone
# ... T30: write the tests, then the code ...
python scripts/verify.py                       # lint, format, tests, frontend checks
git add -A && git commit -m "feat(projects): T30 archive and restore"
# ... T31 the same way: one commit per task ...
git fetch origin && git rebase origin/main     # catch up before the pull request (see below)
python scripts/tester.py                       # the release check; signs .factory/test-reports/<sha>.md
git push -u origin feature/project-archive     # refused without the tester's PASS
gh pr create --base main                       # description from .github/pull_request_template.md
```

Then: CI runs (backend, frontend, docker), the reviewer reads it, feedback is fixed in **new
commits on the same branch** (never a force-push), and the pull request merges into `main` with
a **merge commit**, so the branch stays visible in `git log --graph`. Before merging, the
changed-file list is checked for anything that isn't project code or docs (scratch files, local
test output, reports, uploads).

### Commit messages

Conventional commits, one per backlog task, the task id in the subject:

```
feat(board): T36 move API with permission checks
fix(test): T28 make the gate pass on Windows
docs(git): T29 workflow guide
```

The body says *why* when the subject can't. A commit never mixes a refactor with a feature.

### Pull requests

The template asks for a **summary**, **how it works** (request → service rule → table) and **test
evidence**: the verify output, the tester report for the pushed commit, the new tests and their edge
cases, and screenshots of changed screens at 1280 and 390 px.

## What protects each branch

| Guard | Where | Stops |
|---|---|---|
| Branch protection | GitHub settings, `main` | Direct pushes, force-pushes, merging with red CI |
| Pre-push check | `.githooks/pre-push` → `scripts/prepush_check.py` | Pushing `main`, pushing a commit the tester hasn't passed, pushing a commit that adds a key or password |
| Claude guard | `.claude/hooks/guard.py` | The same pushes from a Claude session, plus `--no-verify`, `--force`, `reset --hard`, edits to protected files |
| `.gitignore` | repo root | `.env` files and `uploads/` ever being committed |

### Setting up branch protection (once, on GitHub)

Settings → Branches → Add branch ruleset (or "Add rule"):

1. Branch name pattern: `main`.
2. Tick **Require a pull request before merging**.
3. Tick **Require status checks to pass**, and add `backend`, `frontend` and `docker`
   (they appear after CI has run once on a pull request).
4. Leave **Allow force pushes** and **Allow deletions** off.
5. Save.

### The secret scan

Before a push, `scripts/prepush_check.py` reads every added line in the commits no remote has yet
and refuses the push if one looks like a secret: a Groq key (`gsk_` and about 50 characters), a
private key block, or a real value after `SECRET_KEY`, `SMTP_PASSWORD`, `LLM_API_KEY` or
`POSTGRES_PASSWORD` and an equals sign. Placeholders (`...`, `${VAR}`, `<...>`, empty) and the short
fakes in the tests pass. It is a safety net, not a scanner: it reads `NAME=value` lines only (not
YAML or JSON), sees no merge-commit diffs, and also flags a long non-secret value, for example
`change-me-in-production` set as `SECRET_KEY`. It prints the file and line, never the secret. Tests:
`backend/tests/test_factory_gate.py`.

If it fires: move the value to an environment variable, rewrite the unpushed commit
(`git commit --amend`, or `git reset --soft` to the last pushed commit and commit again), and, if
the value was ever real, rotate it. A secret that reached GitHub counts as leaked even after it is
removed.

## The skills, and where each one happens in this project

### Create and switch branches
Every milestone: `git switch main`, `git switch -c feature/<name>`. `git branch -a` lists them,
`git log --oneline --graph --all` shows how they relate.

### Rebase or merge from `main`
Before opening a pull request, the branch catches up with `main`:

- **Rebase** (`git rebase origin/main`) replays the branch's commits on top of the latest
  `main`. History stays a straight line and each commit still passes on its own. Used on a
  branch nobody else has pulled, before its first push.
- **Merge** (`git merge origin/main`) adds one commit that joins the two lines. Nothing is
  rewritten, so it is the safe choice once the branch is pushed and others may have it.

This project rebases before the first push and merges after it, so a pushed branch is never
rewritten (and the guard refuses force-pushes anyway).

### Resolve a merge conflict
M11 (notifications) and M12 (Kanban board) start from the same `main` commit on purpose. Both
change the task status code and both add an Alembic migration whose parent is the same revision.
When the second one catches up with `main`:

1. `git merge origin/main` stops on the files both sides changed. `git status` lists them.
2. In each file, the `<<<<<<<` / `=======` / `>>>>>>>` blocks show our side and theirs. Keep both
   behaviours (for example the Review status *and* the notification call), never just one side.
3. Alembic now has two heads (`alembic heads` shows both). The fix is a new merge revision,
   `alembic merge -m "merge notifications and board" <head1> <head2>`, never editing either migration.
4. Run the whole suite; `git add` the files and `git commit` to finish the merge.

### Revert safely
`git revert <sha>` adds a new commit that undoes `<sha>`. On a shared branch like `main` this is
the only safe undo: `git reset` would rewrite history other people already have. The revert goes
through its own pull request like any change. If no real mistake happens during the phase, a
throwaway `practice/revert` branch demonstrates it and is then deleted, never merged.

### Cherry-pick
`git cherry-pick <sha>` copies one commit onto the current branch. Used when two branches both need
a small fix (for example the `uploads/` ignore rule) and merging the whole other branch would bring
unfinished work with it. The copy gets a new sha, so the same change exists twice in history;
that is the cost, and why it is kept for small, self-contained commits.

### Review a pull request
On GitHub, under "Files changed": comment on specific lines, say what is wrong and what you would
expect instead ("this query runs once per task; can it load them in one go?"), and end with
**Approve** or **Request changes**. The factory reviewer agent comments on every pull request too,
but it is not a second person: one pull request is reviewed by a colleague, and the owner reviews
one of theirs.

## Releases

1. The last milestone's pull request is merged into `main` and CI is green.
2. Tag that commit: `git tag -a v2.0 -m "TaskFlow phase 2"` and `git push origin v2.0`.
3. On the VM, take a snapshot and a backup, then deploy that tag by name: `./deploy/deploy.sh v2.0`
   (`docs/DEPLOY_NUTANIX.md`, *Update and roll back*: the first update, from v1.0, takes a few lines
   more).

`v1.0` marks phase 1 (M0 to M8) with the M9 Git foundation: the merge of pull request #1, the
first commit on `main` to pass the full gate on Windows and in CI.
