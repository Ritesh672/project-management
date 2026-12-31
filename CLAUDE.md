# TaskFlow — project planning and follow-up for small teams

Admins (project managers) turn a project's scope into assigned, scheduled tasks with help from a
hosted open-weight AI model; employees see and update their own work; deadline follow-up runs by itself.
Built for a junior engineering assessment: reviewers judge **system design, code quality, tests,
and whether the author can explain every decision**. Optimise for clarity over cleverness.

Full plan: `docs/ARCHITECTURE.md`. Work queue: `docs/BACKLOG.md`.

## Stack
- Backend: Python 3.12, FastAPI, SQLAlchemy 2.x (typed ORM), Alembic, Pydantic v2
- Database: PostgreSQL 16 everywhere, including tests (no SQLite)
- Auth: Argon2 password hashes (argon2-cffi), signed JWT in an httpOnly cookie (PyJWT)
- Background work: one `worker` process (same code base) with APScheduler — arrives in M5
- AI: hosted open-weight model (Groq free plan, `openai/gpt-oss-120b`, fallback `qwen/qwen3.8-27b`) via
  `app/ai/client.py`; tests never call it (httpx.MockTransport / a fake client). Check a key: `python -m app.cli check-llm`
- Email: smtplib + Jinja2 templates through an outbox (`notifications`) the worker sends; Mailpit for
  the demo; off while `SMTP_HOST` is empty. Check a server: `python -m app.cli check-mail you@example.com`
  (says whether the email went, or prints the server's reply when it didn't)
- Frontend: React + TypeScript (Vite), React Router, TanStack Query, plain CSS on design tokens
  (`docs/DESIGN.md`), IBM Plex Sans, lucide icons; charts are hand-built SVG
- Deploy: Docker Compose on an Ubuntu VM on Nutanix, by hand with `deploy/deploy.sh` (no CD)

## Commands (repo root; same on Windows PowerShell and Linux)
- Test database: `docker compose -f docker-compose.dev.yml up -d` (PostgreSQL on port 5433, Mailpit inbox on 8025)
- Verify everything: `python scripts/verify.py` · backend only: `python scripts/verify.py --quick`
- Before every push: the `tester` agent runs `python scripts/tester.py` (verify + browser checks in `e2e/`
  on a throwaway database) and signs `.factory/test-reports/<sha>.md`. `git push` is refused without its PASS.
- Demo people (not in production): `cd backend && python -m app.cli seed-demo` · AI key: `python -m app.cli check-llm`
- Backend tests: `cd backend && python -m pytest -q`
- Migrations: `cd backend && alembic upgrade head` · new one: `alembic revision --autogenerate -m "msg"`
- Run API: `cd backend && uvicorn app.main:app --reload` · first admin: `python -m app.cli create-admin`
- Run the worker (AI plans, email): `cd backend && python -m app.worker` · health: `python -m app.worker healthcheck`
- Try a plan with the real model (saves nothing): `python -m app.cli try-plan --scope tests/fixtures/scopes/landing_page.txt`
- Run frontend: `cd frontend && npm run dev`
- Full stack: `docker compose up --build`

## Architecture rules (backend)
Strict layering, dependencies point downward only:

`api/routes` → `services` → `repositories` → `models`

- **routes**: HTTP only. Declare the access they need (`CurrentUser` or `AdminUser` from `api/deps.py`),
  validate with a schema, call one service method, return a schema. No SQL, no business rules.
- **services**: business rules, role scoping and transactions. Raise domain errors from
  `app/core/errors.py`. Never import FastAPI. Get "now" from the injected `Clock`, never `datetime.now()`.
- **repositories**: every SQLAlchemy query. One class per aggregate, built on `Repository[Model]`.
- **models**: tables, constraints, indexes. Enums are `StrEnum`, stored as text with a CHECK.
- **schemas**: Pydantic `XCreate` / `XUpdate` / `XRead`, separate from ORM models.
- Errors map to HTTP in one place (`app/core/errors.py`); every error body is
  `{"error": {"code", "message", "details", "request_id"}}`.
- Slow or scheduled work (model calls, email) never runs inside a request: it goes to the worker. An
  email is a `notifications` row queued in the same transaction as the change that causes it.
- The model only drafts tasks (and, from a meeting, points to what was said). People and dates are
  chosen or checked by deterministic code (`app/ai/allocator.py`, `app/ai/checks.py`). Full names, unique
  first names and emails of people in the app are swapped for stand-ins before anything is sent
  (`app/ai/redact.py`).
- OOP only where it earns its keep. No interfaces with a single implementation.

## Frontend rules
- `docs/DESIGN.md` is the design system; the `frontend` agent builds every screen with the
  `taskflow-ui` skill (procedure) and the `frontend-design` skill (judgement).
- Colours, spacing, type, radius and shadows come only from `frontend/src/styles/tokens.css`.
  Status colours mean one thing each and never decorate.
- Every home screen leads with what needs attention; every number opens the tasks behind it.
- Server data through TanStack Query hooks in `src/api/`; filters in the URL; one invalidation helper.
- Every screen covers loading, empty, error, long text and the employee view, works with the keyboard
  and at 390 px, and passes `scripts/check_contrast.py`.

## Security rules
- Every route except `/api/health`, `/api/auth/login`, `/api/auth/set-password` and `GET /` (a static
  pointer to the app and the docs, no data) requires a signed-in user.
- Admin-only actions use `AdminUser` and return 403 to employees.
- Employees' data is scoped inside services: a record they may not see returns 404, never 403.
  Members may open any task of their project; only its assignee and admins change it.
- Never log or return password hashes or raw tokens. One-time tokens are stored hashed (SHA-256).
- Secrets only from environment (`app/core/config.py`); `.env.example` documents every variable.

## Testing rules
- Every feature ships with tests in the same change: happy path plus missing record (404),
  invalid input (422), forbidden for employees (403/404), empty collections, duplicates, boundaries.
- Tests run on PostgreSQL inside a transaction that is rolled back after each test.
- Time is a dependency: use `FrozenClock` in tests. The model and the mailer are faked; tests never use the network.
- A bug fix starts with a failing test.

## Git rules
Full guide: `docs/GIT_WORKFLOW.md`.
- Two kinds of branch only: `main` (always working; releases tagged `v1.0`, `v2.0`) and short-lived
  work branches. `main` changes only through pull requests; never commit to or push it directly;
  never force-push.
- Every change starts from `main` on `feature/…`, `fix/…`, `docs/…` or `chore/…`, one branch per
  milestone. One commit per backlog task, conventional messages
  (`feat(board): T36 move API with permission checks`, `test(...)`, `docs(...)`, `chore(...)`).
- Each branch is pushed and opened as one pull request into `main`, using the PR template
  (summary, how it works, test evidence). It merges with a merge commit once CI, the reviewer and
  the tester have passed. The owner has allowed Claude to push work branches and merge their pull
  requests itself; before merging, check the diff holds only project files (no scratch files,
  local test output, reports or uploads).
- No Claude attribution anywhere: no `Co-Authored-By: Claude` trailer in commits and no
  "Generated with Claude Code" line in pull requests.
- No secrets and no uploaded files in the repo: `.env*` and `uploads/` are ignored, and the
  pre-push check refuses commits that add a key or password.

## Definition of done
1. `python scripts/verify.py` passes.
2. New behaviour is covered by tests, including the edge cases above.
3. `docs/ARCHITECTURE.md` updated if the API or schema changed; a migration exists for schema changes.
4. `docs/walkthroughs/<milestone>.md` explains the change in plain English (use the `explainer` agent).
5. Reviewer agent verdict is `APPROVE`.
6. Before the push: tester agent verdict is `PASS` for the exact commit (`python scripts/tester.py`
   plus exploratory checks of the changed screens). New user-facing flows get a browser check in `e2e/specs/`.
7. Screen changes: screenshots at 1280 and 390 px (`node e2e/shots.mjs`) reviewed against
   `.claude/skills/taskflow-ui/review-checklist.md` by the frontend agent, the reviewer and the tester.

## Do not
- Edit `.env*`, `.claude/settings.json`, `.github/workflows/*` or applied migrations (hooks block this).
- Push with `--no-verify`, or push a commit the tester hasn't passed (hooks block this).
- Add a dependency without a one-line justification in the PR.
- Add features outside the task spec — the plan was cut deliberately; ideas go to "Later" in `docs/BACKLOG.md`.
- Leave TODOs, commented-out code or print debugging.
