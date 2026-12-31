# Decisions

Why TaskFlow is built the way it is, what each choice costs, and where it lives in the code. *What*
is built is in `docs/ARCHITECTURE.md` and the milestone walkthroughs in `docs/walkthroughs/`; this
page keeps the reasons, so the two don't repeat each other.

## Where each requirement lives

Paths are from `backend/app/` for the backend, `frontend/src/` for the app, and `backend/tests/`
and `e2e/specs/` for tests.

| The brief | Screen | Endpoint | Rules and queries | Tests |
|---|---|---|---|---|
| Create and list projects | `pages/ProjectsPage.tsx`, `components/ProjectForm.tsx` | `POST`, `GET /api/projects` | `ProjectService.create`, `.list`; `ProjectRepository.find`, `.name_taken` | `api/test_projects.py`; `02-projects-and-tasks.mjs` |
| A project's details and tasks | `pages/ProjectPage.tsx` (Overview, Tasks, Board) | `GET /api/projects/{id}`, `GET /api/projects/{id}/tasks` | `ProjectService.get`; `TaskService.search_project`; `ProjectRepository.counts` | `api/test_projects.py`, `api/test_tasks.py`; `07-board.mjs` |
| Update or delete a project | `components/ProjectForm.tsx`; Delete on the project page | `PATCH`, `DELETE /api/projects/{id}` | `ProjectService.update`, `.delete` (tasks and plans go by CASCADE) | `api/test_projects.py` |
| Create a task and assign it | `components/TaskForm.tsx` | `POST /api/projects/{id}/tasks` | `TaskService.create`, `._ensure_assignable` (an active employee) | `api/test_tasks.py` |
| Update a task; Todo, In Progress, Completed (and Review) | `components/TaskForm.tsx`; the status menu in `components/ui/StatusPill.tsx` | `PATCH /api/tasks/{id}` | `TaskService.update` (employees: status and the blocked flag of their own tasks) | `api/test_tasks.py`; `02-projects-and-tasks.mjs` |
| Filter by status or assignee; search; sort | `TaskFilterBar` in `components/TaskTable.tsx`; `hooks/useTaskFilters.ts` keeps them in the URL | the task list's query parameters | `ProjectTaskQuery` and `TaskQuery` in `schemas/tasks.py`; `TaskRepository.search` | `api/test_tasks.py` (`TestTaskQuery`), `api/test_sorting.py`; `03-paging-and-filters.mjs` |
| Totals, tasks by status, tasks across employees | `pages/HomePage.tsx` | `GET /api/dashboard` | `DashboardService.home`; `DashboardRepository.task_totals`, `.people` | `api/test_dashboard.py`, `api/test_workload.py`; `09-dashboards.mjs` |

## The stack

**FastAPI, SQLAlchemy 2, Alembic, PostgreSQL; React with TypeScript.** The brief prefers Python,
FastAPI, React and PostgreSQL, and each earns its place here: FastAPI validates every input from
type hints and publishes the OpenAPI description the API reference is built from; SQLAlchemy 2's
typed models and Alembic's migrations keep the schema in code and under review; PostgreSQL enforces
the rules as constraints, does the counting for the dashboards, holds row locks between requests,
and doubles as the job queue, so there is no Redis or broker to run. TypeScript catches a renamed
field at build time. *Cost:* more moving parts than SQLite and a single file, paid back by the
constraints and locks the rules depend on. *Where:* `backend/requirements.txt`, with exact versions
in `backend/constraints.txt`; `frontend/package.json`.

**No UI kit or chart library.** Plain CSS on design tokens and hand-drawn SVG charts keep the
bundle small and every screen consistent, and each chart has a table view for screen readers.
*Cost:* more code for charts. *Where:* `frontend/src/styles/tokens.css`, `frontend/src/components/ui/`,
the rules in `docs/DESIGN.md`.

## Layers, and where OOP helps

A request goes route → service → repository → model (`backend/app/api/routes/`, `services/`,
`repositories/`, `models/`). Routes only parse, declare who may call (`CurrentUser`, `AdminUser`
in `api/deps.py`) and return status codes; services hold every rule and never import FastAPI;
repositories hold every query and decide nothing. So a rule is in one method, can be tested
without HTTP, and a query can be tuned without touching a rule. Classes are used where they make
the code clearer, not everywhere:

- **Services are classes built per request** with the session and a clock (`ProjectService(db,
  clock)`), so nothing is global and a test passes a frozen clock: "today" is a parameter, never
  `datetime.now()`. `core/clock.py` has `Clock`; the tests' `FrozenClock` is in `backend/tests/fakes.py`.
- **One generic repository base** (`repositories/base.py`, `Repository[ModelT]`) gives each table's
  repository `get`, `add` and `delete`, so they hold only their own queries.
- **Errors are a small class hierarchy** (`core/errors.py`): `NotFoundError`, `ConflictError`,
  `PermissionDeniedError` and the rest each carry their HTTP status and code, so a service raises
  what went wrong and one handler turns it into the one error shape. Services never pick status codes.
- **Value objects for queries**: `TaskQuery` validates the filters once at the edge and travels to
  the repository as one object, instead of eight loose arguments.
- **Interfaces at the edges**: the model client is a `Protocol` (`ai/client.py`, `ModelClient`) and
  the mailer one class (`mail/mailer.py`), so the tests swap in a scripted model and a fake mail
  server and nothing reaches the network.
- **Enums, not strings** (`models/enums.py`): roles, statuses and priorities, stored as text with
  CHECK constraints.

*Cost:* more files than a single `main.py`; each has one job, and the walkthroughs say where to look.

## The database

The rules are in the database as well as in the code (`backend/app/models/`, the first migration in
`backend/alembic/versions/`): CHECK constraints for statuses, ranges and "completed_at exactly when
completed"; unique indexes that ignore case for emails and project names; foreign keys that say
what happens on delete (a project's tasks go with it; a person is only ever deactivated, and a
task's assignee is set to null rather than the task deleted). A bug, a script or two requests
racing can't store a bad row. *Cost:* each rule is written twice, once as a friendly message in a
service and once as a constraint; `backend/tests/models/test_constraints.py` proves the second half.

**Nothing derived is stored.** Progress, health, overdue counts and workload are computed with SQL
when asked (`repositories/projects.py` `counts`, `repositories/dashboards.py`), so they can't go
stale. Indexes follow those queries: tasks by project and status, by assignee and status, and a
partial index on open tasks' due dates. *Cost:* a few more milliseconds per page, nothing at a team's
scale.

**Review is open work.** A task waiting for review isn't done: it can come back. So it isn't counted as
progress, it can still be late or blocked, and it still fills its assignee's week and gets the
follow-up emails; only Completed ends all that. A late task left in review reaches the manager after
two working days like any other, which is the point: someone has to review it. *Cost:* the assignee
is reminded about a task that may be waiting for somebody else. *Where:* `OPEN` in
`repositories/tasks.py` (not completed), `StatusCounts` in `schemas/dashboards.py`,
`backend/tests/api/test_review_status.py`.

**Text enums and integer ids.** Enums stored as text with a CHECK are readable in the database and
cheap to extend with a migration; ids are integers, validated as 1 to the database's limit at the
API (`schemas/common.py`, `Id`), so an absurd id is a 422 rather than a database error.

## The API and errors

REST under `/api`, resources as nouns, paged lists (`limit`, `offset`, `total`). One error shape for
everything, `{"error": {"code", "message", "details", "request_id"}}`, from one place
(`core/errors.py`, `register_error_handlers`), so the app has one way to show an error: 401 not
signed in, 403 not allowed, 404 missing, 409 a conflict such as a taken name, 422 invalid input
with each failing field in `details` (the forms show it beside the field). A task outside their
projects is a 404 for an employee, not a 403, so its existence isn't revealed. The API reference is generated
from the app (`api/reference.py`, `docs/API.md`), with who may call each operation read from its
dependencies (`api/openapi.py`), and a test fails when it falls behind.

## Sign-in and passwords

A signed token in an httpOnly, SameSite=Strict cookie, 12 hours (`api/routes/auth.py`,
`core/security.py`): JavaScript can't read it and other sites can't send it, so there is no token in
browser storage and no CSRF token to manage. Passwords are hashed with Argon2id. A new person gets
a set-password link whose token is stored only as a hash and travels after `#` in the URL, so it
never reaches a server log. Every request reloads the user, so deactivating someone ends their
access at once. *Cost:* setting a new password doesn't end other open sessions (they expire within
12 hours). Five failed sign-ins in a row lock an account for 15 minutes, and nginx allows 10
login requests a minute per client IP (burst 5, then 429), so guessing a password is slow. *Cost:*
anyone who knows an email address can lock that account for 15 minutes; the per-IP limit narrows
this but doesn't remove it. A locked account gets the same "Wrong email or password." as any other
failure, so the lockout reveals nothing about which accounts exist. The slow password check runs
before any row lock, so sign-ins to one account don't queue up in a way that times out differently
from an unknown email; only an account with failures to count or clear does one extra small write,
a difference far smaller than the password check's own variation.

## Two requests at once

Rules that depend on someone's current state (only active employees hold open tasks; only active
admins manage projects; a paused project's tasks are frozen) are checked in one request and could
be broken by another in between. They are serialised with row locks in a fixed order, so requests
wait for each other instead of interleaving or deadlocking: `TaskService._ensure_assignable` and
`ProjectService._ensure_manager` share-lock the person; pause and resume lock the project
(`ProjectRepository.get_for_update`), and so does any change that places a card on the board.
Two-session tests prove each pair waits: `backend/tests/services/test_locking.py` and
`backend/tests/services/test_board_locking.py`. *Cost:* a little waiting under contention, which a team
never notices.

**One order for everyone**: the project, then people, then tasks, and an issue last; several rows of
one kind in id order. Two requests that need the same rows then ask for them in the same order, so one
waits and neither holds what the other needs. Phase 2 made this worth writing down, because a move, an
issue and a new notification each touch several kinds of row. The full list, with the reasons, is under
*Lock order* in `docs/ARCHITECTURE.md`. *Cost:* every new feature that locks has to follow it, and only
review and the two-session tests check that. The 9:00 job, which works across projects, leaves one
rare deadlock, described there: at worst that day's reminders are lost.

An issue is also locked itself before its state is read (`IssueRepository.get_for_change`), because
its history must say what really happened: of two people moving it at once, the second is judged on
the first one's result and gets a 409 if the move no longer makes sense, rather than a second event
from a status it had already left. Any change, an edit too, also gets a 409 ("This issue changed a
moment ago") when the issue was handed to someone else while it waited: people are locked before
issues, so the assignee was checked first and is no longer the right person.
`backend/tests/services/test_issue_locking.py` shows it.

## Archive

**Archived is a flag beside the status, not a fifth status** (`archived_at` and `archived_by_id` in
`models/project.py`, both set or both empty by a CHECK). Restoring clears the flag and the project is
what it was: paused with its pause date, or completed. As a status it would have overwritten that, and
restoring would need a copy of the old one. *Cost:* every query about active work has to leave archived
projects out as well as look at the status; `Project.ongoing` and `Project.archived` hold that rule for
all of them. *Where:* `ProjectService.archive` and `.restore`, `backend/tests/api/test_archive.py`.

**Nothing moves on restore.** Resuming a paused project moves its dates, because a pause is planned
time. An archive isn't, so a due date that passed meanwhile shows as late. *Cost:* restoring an old
project can bring back a list of late tasks. The next 9:00 run reminds their assignees, and the manager
hears that nobody is moving them after two working days, as after a pause; but nobody is told again
about a due date they were already told about.

## Card order on the board

Each task has an integer `position` in its column (`models/task.py`), and a move renumbers the
target column (`TaskRepository.renumber`). Columns hold tens of cards, so rewriting one is a single
statement, the result is always 1, 2, 3, and anyone can read it in the database. Fractional
ranks would write one row per move, but run out of room between neighbours and need a clean-up job.
The browser sends the card above, not a number: numbers go stale when someone else moves a card,
while "after this one" still means what the person saw, and is a 409 when that card has left.

A move locks the whole project, not just the column. *Cost:* two people moving cards on one board
take turns: a move took about 30 ms in a column of 100 cards and about 100 ms in one of 500, measured
on a development laptop. In exchange there is one lock to reason about, an empty column is safe, and
moves in opposite directions can't deadlock. An edit takes the same lock whenever it sends a status,
even the one the task already has: whether it changes is only certain once the lock is held. That is
the status menu and the Move button; the task form sends no status, so its edits run side by side.
Cards nobody placed go to the end of their column (`TaskService._set_status`).

**Two migrations for one milestone.** The plan was one each, but Review and card order are separate
commits, each complete with its own schema, and a committed migration is never edited: so
`b61f0c7a2e94` adds the status and `e4a8d25c9b13` the position. Notifications (M11) started from the
same parent, so when the two met Alembic had two heads and `upgrade head` was ambiguous: the merge
revision `c5d92e7a1f46` joins them. It changes nothing itself, and a database that had either branch
first gets the other one's migrations. Issues (M13) also started from M11, so `f27b6c04d9ae` joins them
in the same way. *Cost:* more files to read. *One exception to the rule:*
`b61f0c7a2e94` was edited after its commit, because it made `alembic heads`, `history` and `merge`
crash. It had never been pushed, had only run on throwaway test databases, and its SQL didn't change.

## Slow work: the worker and the queue

The API never waits on the AI model or a mail server. A plan request is a row; the worker
(`app/worker/`, the same code and image as the API) claims it with `FOR UPDATE SKIP LOCKED`, drafts
the plan and saves it; email is an outbox table (`notifications`) the worker sends from, with a
unique dedupe key so a restart never sends twice. Only one worker runs (it holds a PostgreSQL
advisory lock). *Cost:* one more process; in exchange, no message broker, and a crash loses
nothing: a queued row is still there.

## AI planning

**Hosted, open-weight, free.** The VM has no GPU, so the model runs at Groq (`openai/gpt-oss-120b`,
with `qwen/qwen3.8-27b` as a fallback on its own free quota), behind an OpenAI-compatible client
that works with any such provider (`ai/client.py`).

**The model drafts; code decides.** The model only proposes tasks, roles and hours; who does what
and when is computed (`ai/allocator.py`: by job role, free time against weekly capacity and working
days), every answer is checked (`ai/checks.py`), and the admin reviews and approves before anything
is created. A model can't assign the wrong person or invent a date.

**What is kept from the model.** The full names, unique first names and emails of people in the app
are swapped for stand-ins before anything is sent (`ai/redact.py`, `Redactor`) and put back after; the
text of a scope or transcript is deleted once the plan is applied, and never logged. *Cost:* it isn't
complete. Surnames on their own, nicknames and first names in capitals are sent as written, and so is
anyone who isn't in the app, such as a client named in a meeting. The free plan's rate limits also mean
a long meeting takes about a minute per 10,000 characters (`ai/pacer.py` keeps under them).

## Email follow-up

Reminders, escalations, blocked alerts and the Monday report are composed by
`services/notifications.py` and sent by the worker (`worker/sender.py`) through `mail/mailer.py`.
Each row has a dedupe key, unique while it is queued or sent, so nothing is sent twice; a
reminder's and an escalation's key include the due date, so moving a date re-arms them. Reminders and
blocked alerts are emailed only for High priority tasks (see *In-app notifications*). Email is off until
`SMTP_HOST` is set, and the 9:00 job still rings the bells; for a demo, Mailpit catches everything and
delivers nothing.

## Comments and mentions

**Members can open every task of their project.** A mention must never lead to "not found", and a
team can't discuss work it can't see, so a project's members can open its tasks, read-only unless a
task is theirs. Lists and counts didn't change: an employee's screens still show only their own work.
Outsiders still get a 404; a member who tries to change a colleague's task gets a 403, because its
existence is no longer a secret. *Cost:* colleagues can read each other's task details, such as why
one is blocked.

**The server decides who is mentioned** (`services/mentions.py`), from the text and the project's
members, rather than trusting a list of ids from the browser. Two members with the same name are both
told: a needless notification costs less than a missed one. *Cost:* a mistyped name notifies nobody.

**Plain text, no editing.** No editor library, nothing to sanitise, and a reply always follows what
was really said. A wrong comment is deleted and written again.

**One table for both.** A comment is on a task or on an issue, exactly one, enforced by a CHECK
(`models/comment.py`), and `services/comments.py` handles both. Two tables would mean two copies of
the mention, delete and read-only rules. *Cost:* two nullable links instead of one required one.

## Issues

**Separate from tasks** (`models/issue.py`), not a kind of task. A task is planned work that only admins
create, with an estimate, a due date and a place on the board, and it counts towards progress and
workload. An issue is a problem anyone in the project may report, with a severity, a reporter, its own
statuses and a history. One table would have needed exceptions in every count and rule. An issue may
point to the task it is about, and outlives it. *Cost:* fixing an issue doesn't fill anyone's week or
move the progress bar; if it is real work, an admin adds a task for it.

**One table of moves** (`NEXT_STATUSES` in `services/issues.py`). It is the only place that says what
can follow what, and the API sends each issue its own row of it (`next_statuses`), so the screens
offer the right moves without a copy that could drift.

**Every change is a row** (`issue_events`), written with the change and never edited, holding the
values as they read at the time. The question "who closed this, and when" has an answer even after
someone is renamed or a task deleted. *Cost:* the old text of a reworded title or description isn't
kept, only that it was edited; and once the task an issue was raised about is deleted, the history doesn't
say which it was.

**The reporter rates it once, admins after that.** Whoever finds a problem knows how bad it looks,
so they choose the severity when raising it, and a Critical one emails the manager at once. Changing
it later, or giving it to someone, is planning, which admins do. *Cost:* an employee can raise a false
alarm; an admin lowers it, and an email still waiting is dropped.

**The assignee must have a task in the project.** Access comes from tasks alone, as everywhere else,
so an issue given to anyone else would be a notification leading to "not found". *Cost:* to bring in
someone new, an admin gives them a task there first.

## Files

**Bytes on a volume, rows in the database.** A file is stored in one folder under a random name
(`core/storage.py`), which on the server is a Docker volume only the API mounts, so files survive a
rebuild. Its row holds the name people see, the type, the size and who added it
(`models/attachment.py`). In the database, files would make every dump and restore bigger; a storage
service would be one more thing to run. The name a person gave is never used as a path, so it can't lead
out of the folder. *Cost:* a backup is two files that belong together, the database first
(`deploy/backup.sh`), and a row and a file can't be saved in one transaction. The row is the truth: the
file is written first and removed if the row isn't saved, so what a crash leaves is a file nobody can
reach, not a row without one (`services/attachments.py`; the one rare exception is under
*Attachments* in `docs/ARCHITECTURE.md`).

**The type is read from the bytes** (`services/file_checks.py`). A name and a browser's word can say
anything, so the first 12 bytes decide between PNG, JPEG, GIF, WebP and PDF, everything else is refused,
and the name must have the ending that goes with it. SVG and HTML are left out because they can hold
scripts, and a file is always sent with the type found and `nosniff`, so a browser never runs one as a
page. *Cost:* this shows what a file claims to be, not that it is harmless: there is no virus scan.

**Sign-in is checked after the upload is read.** FastAPI reads a form before it runs a route's access
check, so someone not signed in is refused only once their file has arrived. Checking first would mean
reading the form by hand, and describing it by hand in the API reference. Nothing of theirs is kept:
it is stored only after every check. *Cost:* the 10 MB limit applies only after that point, so
the size of the whole request is nginx's to limit: 12 MB (`frontend/nginx/locations.conf`).

## In-app notifications

**A bell for everything, email for the crucial.** A daily reminder per task by email becomes noise,
and noise gets filtered, including the one that mattered. So every event rings the bell, and only a
High priority task (due soon, overdue or blocked), a Critical issue or a late task nobody is moving also emails. One
function decides (`is_crucial` in `services/notifications.py`), when the email is queued and again
just before it is sent, so a task lowered from High in between isn't emailed. It is a fixed rule with
no settings page: one thing to explain, and nothing to configure wrongly. *Cost:* someone who never
opens the app misses the normal ones.

**Rows written with the change.** Assignments and status changes insert `user_notifications` rows in
the transaction that makes the change (`services/inbox.py`), so there is never a notification about
something that didn't happen, or a change nobody heard of. The sentence is saved, not rebuilt, so
history survives renames and deletions and can't reveal what a person may no longer see. *Cost:* an
old row can use an old name.

**Polling, not a live connection.** The app asks for the unread count every 30 seconds: one indexed
count. WebSockets would need long-lived connections through nginx and a way to pass events between
processes. *Cost:* the bell can be half a minute late, which doesn't matter for this work.

**Separate from the email outbox.** `notifications` is a queue with attempts, retries and server
replies; an inbox row has a reader and a read time. One table for both would leave half its columns
empty in every row.

## Testing

PostgreSQL in every test, never SQLite, because the constraints, locks and SQL counting are the
thing being tested; each test runs in a transaction that is rolled back, so tests are independent
and fast; only those that need two sessions at once commit, and clean up after themselves. Tests are written before the code they test. The clock, the model and the mail server are
faked; the browser checks drive the real app. One gate (`scripts/verify.py`) runs for people, the
factory and CI alike. More in `docs/ARCHITECTURE.md#testing-strategy`.

## How to make common changes

Each recipe starts with the failing test.

**A new task field** (say, a `labels` text field):
1. Test: in `backend/tests/api/test_tasks.py`, create a task with the field and read it back; a
   value too long is a 422.
2. Migration: `cd backend && alembic revision -m "task labels"`, add the column (and any CHECK) by
   hand, with its downgrade; `alembic upgrade head`.
3. Model: the column in `backend/app/models/task.py`.
4. Schemas: the field in `TaskCreate`, `TaskUpdate` and `TaskRead` in `backend/app/schemas/tasks.py`,
   with its limits.
5. Service: nothing, unless the field has a rule (then `TaskService.create` and `.update`).
6. App: the type in `frontend/src/api/types.ts`, the input in `frontend/src/components/TaskForm.tsx`.
7. `python -m app.cli export-api`, then `python scripts/verify.py`.

**A new task filter** (say, by who created it, AI or a person):
1. Test: in `TestTaskQuery` in `backend/tests/api/test_tasks.py`, `?source=ai` returns only those.
2. Query: the field in `ProjectTaskQuery` (`backend/app/schemas/tasks.py`) and the route's
   parameter in `backend/app/api/routes/tasks.py`.
3. Repository: the `where` in `TaskRepository.search` (`backend/app/repositories/tasks.py`).
4. App: the filter in `frontend/src/hooks/useTaskFilters.ts` (so it lives in the URL) and its
   control in `TaskFilterBar` (`frontend/src/components/TaskTable.tsx`).
5. Export the API reference; run the gate.

**A new rule on a project's state** (say, no new tasks in a completed project):
1. Test: in `backend/tests/api/test_tasks.py`, adding a task to a completed project is a 409 with a
   message saying why; adding one to an active project still works.
2. Service: the check in `TaskService.create`, raising `ConflictError` with that message. If another
   request could change the state in between, lock the project first (as `TaskService.update`
   does with `ProjectRepository.get_for_share`).
3. App: nothing changes; the form already shows the server's message. Hide the button if it should
   not be offered.

## Debugging

- **Every error carries a request id**, in the JSON and the `X-Request-ID` header; nginx passes its
  own id on to the API, so what the browser shows matches the API's log. An unexpected error is logged once,
  with that id and the stack trace; the user sees "Something went wrong. Quote the request id if it
  persists." and the id.
- **Logs**: `docker compose logs api` and `docker compose logs worker` (or the terminals when run
  locally); `LOG_LEVEL=DEBUG` for more. The worker logs ids and counts, never a transcript or an
  email address.
- **Reproduce first**: write the failing test for the bug (an API test with the request that
  failed), watch it fail, fix, watch it pass. `python -m pytest -q -k <name>` runs one test;
  `-x --pdb` stops in the debugger at the first failure.
- **The app**: the browser's network tab shows each `/api` call and its error body; TanStack Query
  refetches after every change, so a stale screen points at a missing invalidation in
  `frontend/src/api/invalidate.ts`.
