# TaskFlow

A small project and task manager for a team, built for the junior engineering assessment. Admins
(project managers) create projects, add tasks and assign them to employees; employees see their own
work across projects and move it along. On top of the brief's projects, tasks, search and dashboard,
it keeps work from slipping: a home screen of what needs attention, health and workload at a
glance, an AI planner that drafts tasks from a scope or a meeting transcript, follow-up when
something is late or blocked, and pausing a project without making everything in it late. Phase 2
added what a team does around the tasks: a drag-and-drop board, comments, in-app notifications,
issues, files and an archive.

Python 3.12 and FastAPI, SQLAlchemy and Alembic on PostgreSQL 16, React and TypeScript (Vite), and
pytest and Playwright for tests. It runs as five containers (nginx, the API, the worker,
PostgreSQL and a demo mail inbox), on a laptop or a lab VM.

![Home: what needs attention, the brief's totals, projects by health, workload and tasks by person](docs/screenshots/home.png)

## Contents

- [What it does](#what-it-does)
- [Run it with Docker](#run-it-with-docker)
- [Run it for development](#run-it-for-development)
- [Configure](#configure)
- [How it's built](#how-its-built)
- [Testing](#testing)
- [Screenshots](#screenshots)
- [Known limits](#known-limits)
- [Documentation](#documentation)

## What it does

### The brief, and where each part lives

| The brief asks for | Screen | API |
|---|---|---|
| Create a project and list projects | Projects (New project) | `POST /api/projects`, `GET /api/projects` |
| Open a project to see its details and tasks | Project page: Overview, Tasks, Board | `GET /api/projects/{id}`, `GET /api/projects/{id}/tasks` |
| Update or delete a project | Project page: Edit, Delete | `PATCH /api/projects/{id}`, `DELETE /api/projects/{id}` |
| Create tasks under a project and assign them | Project page: Add task | `POST /api/projects/{id}/tasks` |
| Update task details and status (Todo, In Progress, Completed; and Review, beyond the brief) | Task form; the status menu on every row and card | `PATCH /api/tasks/{id}` |
| View a project's tasks | Project page: Tasks (table) or Board (cards dragged between Todo, In progress, Review and Completed) | `GET /api/projects/{id}/tasks` |
| Filter by status or assignee (and priority) | Filter bar above every task list and the board | `?status=todo&status=in_progress`, `?assignee_id=3`, `?unassigned=true`, `?priority=high` |
| Search by task name or keyword | Search box (title and description, any case) | `?q=login` |
| Sort by creation date or priority | Sort menu (also due date, and "needs attention first") | `?sort=created_at\|priority\|due_date&order=asc\|desc` |
| Total projects and tasks; completed, pending, in progress | Home | `GET /api/dashboard` |
| How tasks are distributed across employees | Home: Tasks by person, Workload this week | `GET /api/dashboard` |

Lists of projects, tasks and people are paged (`limit`, `offset`, `total`), every error has one
JSON shape, and an employee's lists hold only their own tasks and the projects they have tasks in
(anything outside those projects is a 404, so its existence isn't revealed).

### Beyond the brief

- **Two roles.** Admins add people and send them a set-password link (by email, or a link to copy);
  employees change the status of their own tasks and flag them as blocked, with a reason.
- **A drag-and-drop board**: cards move between and within columns by mouse, touch or keyboard and
  stay where they're put for everyone. A move the server refuses goes back, with the reason. An
  employee moves only their own cards; the Move button does the same without dragging.
- **My work** (employees): their tasks across projects, grouped by overdue, today, the next 7 days
  and later (then on hold and recently done), with the counts that need them first.
- **Home's health and workload** (admins): each project on track, at risk or off track from its
  progress against the calendar; each person's open hours this week against their capacity.
- **Plan with AI**: from a scope (or steps you give), or from a meeting transcript (.txt, .vtt, .srt),
  a hosted open-weight model drafts the tasks; code assigns people by role and free time and sets
  due dates on working days; you review and approve. The names and emails of people in the app are
  swapped for stand-ins before anything is sent.
- **Comments**: a project's members can open its tasks, discuss them and call each other in with
  `@Full Name`, which notifies them in the app. Comments sit beside the task when it's opened.
- **Issues**: members raise problems in a project (its Issues tab, or Raise issue on a task) with a
  severity and optionally the task they are about, admins assign them, and each goes from open to in
  progress, resolved and closed, or back, with comments and a full history on its own page.
- **Files**: PNG, JPEG, GIF and WebP images and PDFs on a task or a project (on its Overview), up to
  10 MB each and 20 to a task or project. Images open in a preview, PDFs download. The server decides the type from the bytes, not the name. Everyone in the
  project can open them; employees add them to the project and to their own tasks, and delete the
  ones they added.
- **Follow-up**: in-app notifications (a bell on every screen, with the history on its own page) when
  you are given a task or an issue, its status changes or a comment mentions you; at 9:00 on working
  days, to the assignee two working days before a task is due and once it is overdue, and to the
  manager when it's late and nobody is moving it; and to the manager when a task is blocked or an
  issue is raised.
  Email carries only the crucial ones (High priority tasks, late ones nobody is moving, and Critical
  issues), invites and a Monday report. The notifications work with email off.
- **Pause and resume**: a paused project's tasks freeze for employees and stop counting as late;
  resuming moves open due dates and the deadline by the working days it was paused.
- **Archive and restore**: an archived project leaves the lists, counts and emails and turns
  read-only, with who archived it and when; restoring brings it back exactly as it was.

## Run it with Docker

Needs Docker with Compose. From the repository root:

```bash
cp .env.example .env          # set POSTGRES_PASSWORD and SECRET_KEY; LLM_API_KEY for AI planning
docker compose up --build -d
docker compose exec api python -m app.cli create-admin --name "Your Name" --email you@company.com
```

Then open `http://localhost:8080` (`HTTP_PORT` in `.env`) and sign in. The API's interactive
documentation is at `http://localhost:8080/docs`. `create-admin` asks for the password twice without
showing it; everyone else is invited from the People screen.

**Demo data instead of an empty app**: three people (one admin, two employees) and four projects,
one of them archived, with a few weeks of history: tasks in every status, comments, notifications,
issues, two files and an AI plan waiting for review. The stack runs as production, so the
command needs `--allow-production` and a demo password of your own (10 or more characters, not the
one in this README); set it without it reaching your shell history, then pass it in by name:

```bash
read -rs TASKFLOW_DEMO_PASSWORD; export TASKFLOW_DEMO_PASSWORD   # type it; nothing is shown
docker compose exec -e TASKFLOW_DEMO_PASSWORD api python -m app.cli seed-sample --allow-production
unset TASKFLOW_DEMO_PASSWORD
```

In PowerShell, the first and last lines are:
```powershell
$env:TASKFLOW_DEMO_PASSWORD = [Net.NetworkCredential]::new("", (Read-Host "Demo password" -AsSecureString)).Password
Remove-Item Env:TASKFLOW_DEMO_PASSWORD
```

Sign in as `meera@example.com` (admin), `asha@example.com` or `ravi@example.com` (employees) with
that password. Optional extras: `docker compose exec api python -m app.cli check-llm` tests the AI
key; the Mailpit lines in `.env.example` send every email to a test inbox that delivers nothing. With
email on, the demo data queues three alerts to example.com addresses, so use that inbox for it, not a
real mail server.
Deploying on a VM, with HTTPS: `docs/DEPLOY_NUTANIX.md`.

## Run it for development

Needs Python 3.12, Node 20.19+ or 22.12+ (what Vite 7 needs), and Docker for PostgreSQL. The
backend reads `backend/.env` (create it with at least `APP_BASE_URL=http://localhost:5173`, and
`LLM_API_KEY=` for AI planning); everything else has local defaults.

On **Windows 11** (PowerShell), the first time:

1. Install the tools, one at a time (error 1618 means another installer is still running):
   ```powershell
   winget install -e --id Python.Python.3.12
   winget install -e --id OpenJS.NodeJS.LTS
   winget install -e --id Git.Git
   winget install -e --id Docker.DockerDesktop
   wsl --install
   ```
   Restart, open Docker Desktop once and wait for **Engine running**. In a new Terminal,
   `python --version` should say 3.12 and `node --version` 20.19+ or 22.12+. If `python` opens the
   Microsoft Store, turn off the two "python" entries in **Settings > Apps > Advanced app settings
   > App execution aliases**.
2. Allow the virtual environment's script: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.

Then, in the repository (on Linux or macOS the same, with `source .venv/bin/activate`):

```powershell
docker compose -f docker-compose.dev.yml up -d           # PostgreSQL 16 on port 5433, Mailpit on 8025
cd backend
python -m venv .venv ; .\.venv\Scripts\Activate.ps1
pip install -c constraints.txt -r requirements-dev.txt
alembic upgrade head
python -m app.cli seed-demo                              # demo logins; prints the password
python -m app.cli seed-sample                            # optional: 4 sample projects with history
uvicorn app.main:app --reload                            # the API on :8000, docs at /docs
```

In a second terminal, the app:

```powershell
cd frontend
npm install
npm run dev                                              # http://localhost:5173
```

For AI plans and email, the worker in a third terminal (`backend`, venv active):
`python -m app.worker`. It runs queued plans, sends queued email and runs the 9:00 job (notifications,
with email off too). To see email, add the Mailpit lines from the end of `.env.example` to
`backend/.env`, restart the API and the worker, and open `http://localhost:8025`. `python -m app.cli check-mail you@example.com` sends one
test email; `python -m app.cli check-llm` tests the AI key; `python -m app.cli try-plan --scope
tests/fixtures/scopes/landing_page.txt` drafts a plan with the real model and prints what it cost,
saving nothing.

| Symptom | Fix |
|---|---|
| `check-llm` says "AI planning is off" | `backend/.env` is missing or has no `LLM_API_KEY` |
| `python-dotenv could not parse statement` | a stray line in `.env`, usually a pasted code fence |
| `Activate.ps1 cannot be loaded` | `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` |
| `connection refused` on 5433 | Docker Desktop isn't running; run the `docker compose ... up -d` line again |
| `ModuleNotFoundError` | the venv isn't active, or run the `pip install` line again |
| Port 8000 shows only a message | that's the API; the app is on 5173 |

## Configure

All settings are environment variables. Docker reads the root `.env` (from `.env.example`); a
backend run on your machine reads `backend/.env`. Only the first three matter for a first run.

| Setting | Default | What it does |
|---|---|---|
| `POSTGRES_PASSWORD` | required (Docker) | The database password; Compose builds `DATABASE_URL` from it |
| `SECRET_KEY` | a development key | Signs sessions. Production refuses to start with the default or under 32 characters |
| `APP_BASE_URL` | `http://localhost:5173` | Where people open the app; used in invite links and emails |
| `POSTGRES_USER` | `taskflow` | Database user (Docker) |
| `POSTGRES_DB` | `taskflow` | Database name (Docker) |
| `DATABASE_URL` | local PostgreSQL on 5433 | Set by Compose; for a backend run on your machine |
| `ENVIRONMENT` | `development` | Fixed to `production` in Docker (strict secret, demo seeding only when allowed); `test` for the tests |
| `HTTP_PORT` | `80` (`8080` in `.env.example`) | Host port nginx listens on |
| `COOKIE_SECURE` | `false` | `true` once served over HTTPS, so the session cookie never travels in clear |
| `SESSION_HOURS` | `12` | How long a sign-in lasts |
| `PASSWORD_TOKEN_HOURS` | `72` | How long an invite or reset link works |
| `TEAM_TIMEZONE` | `Asia/Kolkata` | The team's "today": due dates, lateness, the 9:00 jobs |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR` or `CRITICAL` (`WARN` means `WARNING`) |
| `APP_NAME` | `TaskFlow` | The name in the API docs' title |
| `LLM_API_KEY` | empty: AI planning off | The model provider's key (Groq's free plan: no card) |
| `LLM_BASE_URL` | Groq | Any OpenAI-compatible API |
| `LLM_MODEL` | `openai/gpt-oss-120b` | The model that drafts plans |
| `LLM_REASONING_EFFORT` | `low` | For gpt-oss; empty for a model that doesn't take it |
| `LLM_FALLBACK_MODEL` | `qwen/qwen3.8-27b` | Tried when the first is rate-limited or down; empty for none |
| `LLM_FALLBACK_BASE_URL` | the same provider | A fallback at another provider |
| `LLM_FALLBACK_API_KEY` | the same key | Required with another provider: a key is never sent to another host |
| `LLM_TIMEOUT_SECONDS` | `60` | How long to wait for the model |
| `LLM_MAX_OUTPUT_TOKENS` | `3000` | The answer budget per call (free plans cap tokens per minute) |
| `HTTPS_PROXY` | empty | For a lab that reaches the internet only through a proxy (AI calls) |
| `NO_PROXY` | the stack's own hosts | Hosts reached directly, not through that proxy |
| `SMTP_HOST` | empty: email off | Mail server; `mailpit` for the demo inbox |
| `SMTP_PORT` | `587` | With STARTTLS (465 isn't supported) |
| `SMTP_USERNAME` | empty | Mail login, if the server needs one |
| `SMTP_PASSWORD` | empty | Mail password; refused without STARTTLS on a server that isn't local |
| `SMTP_FROM` | empty | The sender address; required with `SMTP_HOST` |
| `SMTP_STARTTLS` | `true` | `false` only for a local server such as Mailpit |
| `SMTP_TIMEOUT_SECONDS` | `10` | How long to wait for the mail server before trying later |
| `TASKFLOW_ENV_FILE` | `backend/.env` | Another settings file for a backend run, or none when empty (shell only) |
| `TASKFLOW_ADMIN_PASSWORD` | asked for | `create-admin` reads it instead of asking (scripts; shell only) |
| `TASKFLOW_DEMO_PASSWORD` | `demo password 1` | The demo accounts' password; on production required, your own (shell only) |

## How it's built

### Structure

```
backend/app/
  api/routes/   HTTP: parse, declare who may call (CurrentUser, AdminUser), return status codes
  services/     the rules: role scoping, transactions, domain errors; no FastAPI, no SQL
  repositories/ every query, one class per table on a small generic base
  models/       tables, constraints and indexes (SQLAlchemy 2, typed)
  schemas/      Pydantic models at the API boundary: what comes in, what goes out
  core/         settings, the clock, errors and the error format, security, working days, stored files
  ai/  mail/  worker/   the model client and planner, the mailer, the background worker
backend/alembic/   migrations, run up, down and up again by the tests
backend/tests/     pytest on PostgreSQL: API, services, models, AI, mail, worker
frontend/src/      React: pages, components, a design-system folder, API hooks (TanStack Query)
e2e/               Playwright browser checks and the screenshot script
deploy/            VM bootstrap (cloud-init), deploy and backup scripts
docs/              architecture, decisions, API reference, design system, backlog, walkthroughs
```

A request goes route → service → repository → model; each layer has one job, so a rule lives in
one service method and a query in one repository method. The services are classes built per
request with the database session and a clock, which is why every rule can be tested with a frozen
"today". The why behind these choices, with where each lives in the code, is in
`docs/DECISIONS.md`; the full design in `docs/ARCHITECTURE.md`.

### Database design

Ten tables. Projects hold tasks; a task may be assigned to one person; a project is managed by
one admin. AI plans belong to a project, notifications are the email outbox and its log,
and user notifications are the in-app inbox. Projects also hold issues, each with its history of
events. A comment belongs to a task or to an issue, and an attachment to a project and perhaps one
of its tasks; the file itself is on disk, not in the database.

```mermaid
erDiagram
    USERS ||--o{ PROJECTS : manages
    USERS |o--o{ TASKS : "is assigned (SET NULL)"
    PROJECTS ||--o{ TASKS : "contains (CASCADE)"
    PROJECTS ||--o{ AI_PLANS : "has (CASCADE)"
    USERS ||--o{ NOTIFICATIONS : receives
    TASKS |o--o{ NOTIFICATIONS : "about (SET NULL)"
    TASKS ||--o{ COMMENTS : "has (CASCADE)"
    USERS ||--o{ COMMENTS : writes
    USERS ||--o{ USER_NOTIFICATIONS : "is told"
    TASKS |o--o{ USER_NOTIFICATIONS : "about (SET NULL)"
    PROJECTS ||--o{ ISSUES : "contains (CASCADE)"
    TASKS |o--o{ ISSUES : "about (SET NULL)"
    USERS |o--o{ ISSUES : "is assigned (SET NULL)"
    ISSUES ||--o{ ISSUE_EVENTS : "has (CASCADE)"
    ISSUES ||--o{ COMMENTS : "has (CASCADE)"
    PROJECTS ||--o{ ATTACHMENTS : "has (CASCADE)"
    TASKS |o--o{ ATTACHMENTS : "has (CASCADE)"
```

The rules live in the database as well as in the code, so no bug or script can store a bad row:

- Statuses, roles and priorities are text with CHECK constraints; `completed_at` is set exactly
  when a task is completed, `paused_at` exactly when a project is paused, and who archived a project
  exactly when it is archived. A comment is on a task or on an issue, never both.
- Emails are unique ignoring case, as are project names; a deadline can't be before the start; an
  estimate is more than 0 and at most 80 hours (the API asks for half hours from 0.5); an employee
  must have a job role; capacity is 1–60 hours a week.
- Deleting a project deletes its tasks, issues, their comments, its plans and its attachments' rows
  (CASCADE); a person is never deleted, only deactivated. Deleting a task leaves its issues, without
  the link (SET NULL).
- Indexes follow the queries: tasks by project and status, by assignee and status, open tasks by
  due date (a partial index), plans by status.
- A project has at most one plan queued, running or ready (a partial unique index), and a
  notification's dedupe key is unique, so a double click or a restarted worker can't do things twice.

Every column, with the reasons: `docs/ARCHITECTURE.md#data-model`.

### API

REST under `/api`, JSON in and out, a session cookie for sign-in. The reference, generated from the
app itself and checked by a test so it can't go stale:

- `docs/API.md`: every endpoint with who may call it, its parameters and body fields with their
  limits, and its responses and error codes;
- `docs/api/openapi.json`: the raw description; Postman imports it (Import, then the file) as a
  ready collection;
- `/docs` (Swagger UI) and `/redoc` on a running server, to try requests in the browser.

Errors always look like `{"error": {"code", "message", "details", "request_id"}}`: 401 not signed
in, 403 not allowed, 404 missing (or not yours), 409 a conflict such as a duplicate name, 413 a file
that is too large, 415 a file of a type not accepted, 422 invalid input with the failing fields in
`details`.

## Testing

| Layer | What it covers | Run |
|---|---|---|
| Unit and API | 1,800+ pytest tests on PostgreSQL, in transactions that are rolled back except where two sessions must meet: every endpoint, role and rule, the database constraints, the migration up, down and up again, locking between requests, the AI planner with a scripted model, email with a fake mail server | `cd backend && python -m pytest -q` |
| The gate | lint, format, all tests, the colour-contrast check, frontend typecheck and build | `python scripts/verify.py` |
| Browser | 400+ Playwright checks: sign-in, invites, projects and tasks, filters and paging, the board, My work, dashboards, AI planning, pause and resume, archive, notifications and comments, dragging cards, issues, files, phone widths | `python scripts/tester.py` |

The edge cases the brief names are tests, for example: a project with no tasks lists an empty page
and counts 0% progress; tasks of a missing project are a 404, not an empty list; invalid task
details (a title that is blank or has nothing visible in it, an estimate out of range or not in half hours, an unknown status or
priority, a malformed date) are a 422, with the failing field named in `details`; a
search for `%` or `_` matches those characters literally; sorting by priority sorts by meaning
(high first), ties newest first.

`python scripts/tester.py` is the release check: it runs the gate, starts a throwaway copy of the
app on its own database, runs the browser checks, takes screenshots and writes a report. `git push`
is refused unless that report says PASS for the commit (`.githooks/pre-push`). One-time setup:
`cd e2e && npm install && npx playwright install chromium`.

## Screenshots

| | |
|---|---|
| ![Projects with progress, health and deadlines](docs/screenshots/projects.png) Projects | ![A project's tasks with the filter bar and status menus](docs/screenshots/project-tasks.png) A project's tasks |
| ![A project's board: four columns of cards with drag handles and Move buttons](docs/screenshots/project-board.png) The board: drag a card or use Move | ![A project's overview: burnup, people, due soon, attachments](docs/screenshots/project-overview.png) A project's overview, with its files |
| ![An issue with its severity, linked task, comments and activity](docs/screenshots/issue.png) An issue and its history | ![The bell open over My work, two notifications unread](docs/screenshots/bell.png) The bell |
| ![An image attached to a task, previewed over the task](docs/screenshots/file-preview.png) A task's file, previewed | ![The Archived list: who archived a project and when](docs/screenshots/projects-archived.png) Archived projects |
| ![Overdue tasks across projects](docs/screenshots/all-tasks-overdue.png) All tasks, overdue only | ![People with their open work](docs/screenshots/people.png) People |
| ![Plan with AI from a meeting transcript](docs/screenshots/plan-from-a-meeting.png) Plan with AI from a meeting | ![Reviewing an AI plan before creating tasks](docs/screenshots/plan-review.png) Reviewing the plan |
| ![An employee's My work](docs/screenshots/my-work.png) My work (employee) | ![My work on a phone](docs/screenshots/my-work-phone.png) ![Home on a phone](docs/screenshots/home-phone.png) My work and Home on a phone |

## Known limits

- One team and one time zone; working days are Monday to Friday, without public holidays.
- Setting a new password doesn't end sessions open elsewhere (they expire within 12 hours);
  deactivating someone does, at once.
- A board column shows its first 100 cards; the rest are in the table. The board doesn't refresh by
  itself: other people's moves show after a reload, a change of your own or coming back to the tab.
- The bell asks for news every 30 seconds, so it can be half a minute late. What people are told is
  one fixed rule, with no settings, and old notifications are never cleaned up.
- Comments can't be edited, only deleted. Commenting on a task at the moment it is deleted can answer
  "Something went wrong"; nothing wrong is saved. Closing a task asks before losing a half-typed
  comment; leaving an issue's page by a link doesn't. Only the project's manager and people with a task
  in it can be mentioned, not other admins.
- Issues are listed per project, not on Home or in My work, and take no files. Someone whose last
  task in a project goes keeps an issue they had there but can no longer open it, until an admin
  reassigns it.
- Files are checked by their first bytes, not scanned for viruses, and a PDF is downloaded, not
  previewed. A crash in the middle of an upload can leave a file on disk that no one can reach.
- Dragging by touch was tested in a simulated phone browser, not on a real phone.
- No two-factor sign-in yet. This and other ideas are listed at the end of `docs/BACKLOG.md`.
- AI planning needs a free Groq key and the worker running; without them the app works, without
  the planner. Planning a long meeting takes about a minute per 10,000 characters.

## Documentation

- `docs/DECISIONS.md`: why it's built this way, where each requirement lives, how to change it
- `docs/DEMO.md`: one demo from sign-in to archive, which doubles as a recording script
- `docs/ARCHITECTURE.md`: the full design: data model, access, API, AI planning, notifications, email
- `docs/API.md` and `docs/api/openapi.json`: the generated API reference
- `docs/DESIGN.md`: the design system (colours, type, components, checks)
- `docs/DEPLOY_NUTANIX.md`: deploying on a VM with HTTPS and the demo inbox
- `docs/GIT_WORKFLOW.md`: branches, pull requests and how a change reaches `main`
- `docs/PHASE2_DESIGN.md`: the design phase 2 was built from
- `docs/BACKLOG.md` and `docs/walkthroughs/`: what each milestone built, in plain words
- `docs/FACTORY.md`: how it was built, with a Claude "software factory" (plan, tests first, build,
  review, test) and the gates every change passed

| Milestone | What it built |
|---|---|
| M0 | Schema, migrations, the error format, HTTPS-ready deploy |
| M1 | Sign-in, two roles, invite links, the People screen |
| M2 | The brief: projects, tasks, statuses, filters, search, sort |
| M3 to M5 | The look, My work, dashboards, AI planning |
| M6 | Email: invites, the 9:00 follow-up, blocked alerts, the Monday report |
| M7 | Pause, resume, complete and reopen |
| M8 | Hardening (security headers, dependency audits, demo data on a server) and these documents |
| M9 | The Git workflow: work branches, pull requests into `main`, a secret scan before each push |
| M10 | Archive and restore |
| M11 | Comments with mentions, and in-app notifications |
| M12 | The Review status and the drag-and-drop board |
| M13 | Issues with their history |
| M14 | Files on tasks and projects |
| M15 | Phase 2's demo data and documents |
