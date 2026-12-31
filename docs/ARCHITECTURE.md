# Architecture

TaskFlow turns a project's scope into assigned, scheduled tasks, then follows up on deadlines so
nobody has to chase people. This file is the living technical plan; the factory updates it whenever
the API or schema changes.

## Principles every feature must pass
1. **It removes a chore.** Employees should need under a minute a day in the app.
2. **AI proposes, people decide.** The model drafts tasks, code assigns them, an admin approves.
3. **Email only what is crucial.** Everything that concerns a person rings their bell in the app; only
   what can't wait is emailed too.
4. **Lead with what needs attention.** Every screen opens on what is late, blocked or at risk.

## Components

```mermaid
flowchart LR
    B[Browser] -->|HTTPS| N[nginx<br/>React build, /api proxy]
    N --> A[FastAPI API]
    A --> P[(PostgreSQL 16<br/>data + job queue)]
    A --> F[(uploads volume<br/>attached files)]
    W[Worker<br/>same code] --> P
    W -->|HTTPS| O[Hosted model API<br/>Groq free plan, OpenAI-compatible]
    W --> M[SMTP / Mailpit]
```

- The API never waits on the model or the mail server; the worker does slow and scheduled work.
- PostgreSQL is also the job queue: plan requests are rows claimed with `FOR UPDATE SKIP LOCKED`.
- Attached files are on a Docker volume that only the API mounts (M14).
- Only nginx is exposed. The worker (`python -m app.worker`, same image as the API) joined in M5;
  Mailpit, a test inbox for the demo, joined in M6. Only one worker runs (it holds a PostgreSQL advisory lock; a second exits),
  so failing the plans left running when it starts is safe. Its container is healthy while it
  writes a heartbeat every 15 seconds.
- The model is hosted (see *AI model* below), so the VM needs no GPU, only outbound HTTPS.
- nginx adds the usual security headers to every response, errors included (M8): `nosniff`,
  `Referrer-Policy: same-origin`, `X-Frame-Options: DENY`, HSTS on HTTPS, and for the app (not the API
  docs pages, which load Swagger and ReDoc from a CDN) a Content-Security-Policy that allows only its
  own origin. They live in one snippet, with `always`, because a `location` with its own `add_header`
  drops the server's and nginx otherwise skips 4xx and 5xx replies.

## Frontend

React + TypeScript (Vite), React Router and TanStack Query, styled with plain CSS on design tokens.
`docs/DESIGN.md` is the design system (palette, type, components, dashboards, checks) and the
`frontend` agent owns it.

```
src/api/            one fetch wrapper, TanStack Query hooks per resource, one invalidation helper
src/auth/           sign-in guards by role
src/components/ui/  design-system components: StatusPill, PaceBar, StatTile, DataTable, charts…
src/components/     feature components: forms, task table, board
src/pages/          one file per route
src/styles/         tokens.css (the only place colours, sizes and shadows are defined), global.css
```

- Server state lives in TanStack Query; filters, search, sort and page live in the URL.
- Charts are hand-built SVG from the tokens (no chart library); every chart has a table view.
- Quality gates for screens: `scripts/check_contrast.py` in `verify.py`, browser checks in `e2e/`,
  and screenshots at 1280 and 390 px (`e2e/shots.mjs`) reviewed against the UI checklist.

## Backend layering

```
api/routes  →  services  →  repositories  →  models
  (HTTP)       (rules)       (queries)        (tables)
        schemas (Pydantic) at the route boundary
```

| Layer | Owns | Never |
|---|---|---|
| routes | parsing, status codes, access declaration (`CurrentUser`, `AdminUser`) | SQL or business rules |
| services | business rules, role scoping, transactions, domain errors | FastAPI imports, `datetime.now()` |
| repositories | every SQLAlchemy query | business decisions |
| models | tables, constraints, indexes | API knowledge |

Outside the request path: `app/ai/` (the model client, prompts, checks and the allocator),
`app/mail/` (the SMTP mailer, templates and rendering) and `app/worker/` (the loops and schedule
that run plans and send email, calling the same services and repositories).

Where OOP earns its place:

| Concept | Where | Why |
|---|---|---|
| Injected dependencies | services receive a `Session` and a `Clock` | testable, no global state |
| One level of inheritance | `Repository[Model]` base; one repository per table | removes repeated CRUD code |
| Polymorphism | `DomainError` subclasses carry their HTTP status | one handler for every error |
| Value object | `ProjectTaskQuery` / `TaskQuery` | one validated filter object from route to SQL |
| Enums | `Role`, `TaskStatus`, `TaskPriority`, … | no magic strings |

## Data model

```mermaid
erDiagram
    USERS ||--o{ PROJECTS : manages
    USERS |o--o{ PROJECTS : archived
    USERS |o--o{ TASKS : "is assigned (SET NULL)"
    PROJECTS ||--o{ TASKS : "contains (CASCADE)"
    PROJECTS ||--o{ AI_PLANS : "has (CASCADE)"
    USERS ||--o{ NOTIFICATIONS : receives
    TASKS |o--o{ NOTIFICATIONS : "about (SET NULL)"
    TASKS ||--o{ COMMENTS : "has (CASCADE)"
    USERS ||--o{ COMMENTS : writes
    USERS ||--o{ USER_NOTIFICATIONS : "is told"
    USERS |o--o{ USER_NOTIFICATIONS : "caused"
    PROJECTS |o--o{ USER_NOTIFICATIONS : "about (SET NULL)"
    TASKS |o--o{ USER_NOTIFICATIONS : "about (SET NULL)"
    PROJECTS ||--o{ ISSUES : "contains (CASCADE)"
    TASKS |o--o{ ISSUES : "about (SET NULL)"
    USERS ||--o{ ISSUES : reports
    USERS |o--o{ ISSUES : "is assigned (SET NULL)"
    ISSUES ||--o{ ISSUE_EVENTS : "has (CASCADE)"
    USERS ||--o{ ISSUE_EVENTS : did
    ISSUES ||--o{ COMMENTS : "has (CASCADE)"
    ISSUES |o--o{ USER_NOTIFICATIONS : "about (SET NULL)"
    ISSUES |o--o{ NOTIFICATIONS : "about (SET NULL)"
    PROJECTS ||--o{ ATTACHMENTS : "has (CASCADE)"
    TASKS |o--o{ ATTACHMENTS : "has (CASCADE)"
    USERS ||--o{ ATTACHMENTS : uploaded

    USERS {
        int id PK
        string name
        string email UK "lowercase"
        string password_hash "null until set"
        string role "admin | employee"
        string job_role "required for employees"
        int weekly_capacity_hours "1-60"
        bool is_active
        string password_token_hash "SHA-256"
        datetime password_token_expires_at
        int failed_login_attempts "wrong passwords in a row, default 0"
        datetime locked_until "null unless locked"
    }
    PROJECTS {
        int id PK
        string name UK "unique ignoring case"
        text description
        int manager_id FK
        string status "planning | active | paused | completed"
        date start_date
        date deadline ">= start_date"
        datetime paused_at "set iff paused"
        datetime archived_at "set iff archived_by_id is"
        int archived_by_id FK "who archived it"
    }
    TASKS {
        int id PK
        int project_id FK
        int assignee_id FK "nullable"
        string title
        text description
        string job_role
        string status "todo | in_progress | review | completed"
        int position "place in its project and status, from the top"
        string priority "low | medium | high"
        numeric estimate_hours "0 < h <= 80"
        date due_date
        string blocked_reason "set = blocked"
        string source "ai | manual"
        datetime completed_at "set iff completed"
        datetime last_activity_at
    }
    AI_PLANS {
        int id PK
        int project_id FK
        int requested_by_id FK
        string status "queued | running | ready | failed | applied"
        string source "scope | steps | transcript"
        text input_text "scope or transcript; deleted after use"
        jsonb steps "the admin's steps (steps only)"
        int_array team_ids "null = every active employee"
        date meeting_date "transcript only"
        int parts_done
        int parts_total
        string model
        jsonb result
        text error
    }
    NOTIFICATIONS {
        int id PK
        string kind
        int recipient_id FK
        int task_id FK "nullable"
        int issue_id FK "nullable"
        string dedupe_key "unique while queued or sent"
        string status "queued | sent | failed | skipped"
        int attempts
        datetime next_attempt_at
        string error "the server's reply"
        string message_id "groups rows sent in one email"
        datetime sent_at
    }
    COMMENTS {
        int id PK
        int task_id FK "exactly one of task_id"
        int issue_id FK "and issue_id is set"
        int author_id FK
        string body "1-2,000 characters, as typed"
        datetime created_at
    }
    USER_NOTIFICATIONS {
        int id PK
        int recipient_id FK
        string kind "task_assigned | status_changed | task_blocked | due_soon | overdue | late_untouched | mentioned | issue_raised | issue_assigned | issue_status_changed"
        int actor_id FK "nullable: scheduled work has no actor"
        int project_id FK "nullable"
        int task_id FK "nullable"
        int issue_id FK "nullable"
        string text "the sentence, saved when it happened"
        string dedupe_key UK "nullable; scheduled work only"
        datetime read_at "null = unread"
        datetime created_at
    }
    ISSUES {
        int id PK
        int project_id FK
        int task_id FK "nullable, a task of the same project"
        string title
        text description
        int reporter_id FK
        int assignee_id FK "nullable"
        string severity "critical | high | medium | low"
        string status "open | in_progress | resolved | closed"
        datetime resolved_at "set when resolved, kept once closed"
        datetime closed_at "set iff closed"
    }
    ISSUE_EVENTS {
        int id PK
        int issue_id FK
        int actor_id FK
        string kind "created | edited | linked | severity_changed | assigned | status_changed | reopened | commented"
        string from_value "nullable, as it read then"
        string to_value "nullable, as it read then"
        datetime created_at
    }
    ATTACHMENTS {
        int id PK
        int project_id FK "always set"
        int task_id FK "null = on the project itself"
        string filename "shown to people, never used as a path"
        string content_type "image/png | image/jpeg | image/gif | image/webp | application/pdf"
        int size_bytes "> 0"
        string storage_key UK "random; the file's name on disk"
        int uploaded_by_id FK
        datetime created_at
    }
```

- Every table has `created_at` and `updated_at` (UTC); an inbox row has `created_at` and
  `read_at`, and a comment, an issue's event or an attachment, never edited, only `created_at`.
- The bytes of an attachment are the one thing kept outside the database (see *Attachments*).
- `NOTIFICATIONS` is the email outbox (see *Email*); `USER_NOTIFICATIONS` is the in-app inbox behind
  the bell (see *In-app notifications*). Deleting a task or project keeps both histories.
- People are never deleted, only deactivated.
- Only active employees hold open tasks and unfinished issues: deactivating an employee, or making
  them an admin, unassigns their unfinished tasks and issues (finished ones keep their history).
- Only active admins manage projects: demoting or deactivating an admin who still manages projects is a
  409 that names those projects, until they are handed to another admin.
- Only `completed` is finished work. `review` (M12) is open work like `todo` and `in_progress`: it isn't
  progress until it is completed, it counts in health, workload, attention, reminders, escalations and
  the planner's queued hours, it can be blocked, and it goes back to the pool when its assignee
  leaves. The queries ask "is it completed?", never "is it one of these?", so a new open status needs
  only its own column in the counts by status.
- Progress, health, workload and overdue are computed with SQL when asked, never stored.
- The notification dedupe key contains the due date, so moving a due date re-arms its reminders
  (see *Email*).
- A project has at most one plan that is queued, running or ready (a partial unique index), so a
  second click can't spend the free AI quota twice.

## Access

| Action | Admin | Employee |
|---|---|---|
| See projects, task lists, people | all | projects they are a member of, not archived ones; only their own tasks |
| Open a task, read its comments | any | any task of those projects |
| Create/edit/delete/pause projects, plan with AI | yes | no (403) |
| Archive and restore projects | yes | no (403) |
| Create, edit, reassign, delete tasks | yes | no (403) |
| Change status, flag blocked | any task | own tasks only (a colleague's: 403) |
| Move a card on the board | any card | own cards only (a colleague's: 403) |
| Comment on a task, mention members | any task | any task of those projects, while ongoing |
| Delete a comment | any | own only (a colleague's: 403), while the project is ongoing |
| See a project's issues and their history, comment on them | any | any issue of those projects (writing while ongoing) |
| Raise an issue, choosing its severity | yes | in those projects, while ongoing |
| Assign an issue, or change its severity later | yes | no (403) |
| Edit an issue's title, description or linked task | any issue | issues they raised, while ongoing |
| Change an issue's status, reopen it | any issue | issues they raised or have, while ongoing |
| See and open the files of a task or project | any | those of those projects |
| Add a file to a task | any task | own tasks only (a colleague's: 403), while the project is ongoing |
| Add a file to a project | any | those projects, while ongoing |
| Delete a file | any | own uploads only (403), while the project is ongoing |
| Manage people | yes | no (403) |
| Read notifications, mark them read | own only (404) | own only (404) |

**Members** of a project are its manager and the active people with a task in it, finished ones
included. `IS_MEMBER` in `app/repositories/projects.py` is the one definition, used for access, for
mentions and for `GET /api/projects/{id}/members`. Admins need no membership.

A member can open any task of the project, read-only unless it is theirs, so a mention never leads to
"not found"; anything outside their projects is a 404, so its existence is not revealed. Being able
to open a task doesn't list it: an employee's lists, My work, project counts and overview still hold
only their own tasks, where admins get the whole project.

Login sets a signed JWT in an httpOnly, SameSite=Strict cookie (12 h). Passwords use Argon2id.
Set-password links carry their one-time token after `#`, so it never reaches server access logs; only
its SHA-256 hash is stored. Known limitation: setting a new password doesn't end sessions already open
on other devices (they expire within 12 h); deactivating someone ends their access at once, because
every request reloads the user, and cancels any unused set-password link.

Five wrong passwords in a row lock an account for 15 minutes (`users.failed_login_attempts`,
`users.locked_until`); a locked account gets the same "Wrong email or password." as any other failure,
and a correct sign-in or a new password from a one-time link clears it. The password check runs
without a lock; only a change to the count locks the user row, and re-reads it, so two failures at
once both count. nginx also allows 10 login requests a minute per client IP (burst 5), then answers
429 in the API's JSON error shape.

**Rules that depend on a person's current state.** Only active employees hold open tasks and
unfinished issues; only active admins manage projects. The check and the change run in different
requests, so they are serialised with row locks rather than trusted to timing:
- assigning someone (`TaskService._ensure_assignable`, `IssueService._can_hold`) or naming a manager
  (`ProjectService._ensure_manager`) reads that person `FOR SHARE` until commit;
- changing a person (`UserService.update`) locks first the active admins, in id order, when role or
  active flag may change, then the person, then the tasks and the issues it unassigns, each in id
  order. All the people are locked `FOR NO KEY UPDATE`, which still excludes every check above but
  not a row that merely refers to a person: a task change holds its assignee while it writes the
  manager's notification, so waiting there would deadlock with that assignee's deactivation;
- a new email address is the exception. It is a unique value, so PostgreSQL makes saving it wait for
  such rows too. One edit can change the address and deactivate the person, so the person is saved
  before their tasks and issues are locked, and waits holding none of them.

**Lock order.** Every request takes what it needs of this list, in this order, so two requests wait
for each other instead of deadlocking (the 9:00 job has one rare exception, below):
1. the project, then its AI plan;
2. people: the active admins in id order, then the person assigned, reopened to or changed, then
   those a new row will only refer to;
3. tasks, in id order;
4. issues, in id order.

What each step means:
- *Projects.* The project comes first in every change to its tasks and issues. An edit that places no
  card, and every change to an issue or a comment, share-locks it, so such changes run side by side.
  Whatever adds to or reorders a board column (a new task, a plan's tasks, an edit that sends a
  status, a move) locks it exclusively, as pause and archive do, so a board changes one card at a
  time. Locking the column's rows alone wouldn't do: an empty column has none, and two cards moved
  into it would both be first. It also means a move holds one lock for both its columns, so moves in
  opposite directions can't deadlock.
- *Files.* Adding or deleting a file takes the project exclusively and locks nothing else itself. A
  project's own files have no other row to lock, and a task delete share-locks the project, so this one
  lock keeps the limit of 20, and a delete, an archive or a pause, from interleaving with an upload.
  It is taken only once the bytes are on disk, for a count and an insert. The row refers to the
  uploader and the task (`FOR KEY SHARE`). Neither a deactivation nor an edit makes it wait for those,
  except a change of the uploader's email, which takes no project or task the upload could hold up.
- *Read again.* The task is read again once the project is locked, and the permission checked again, so
  a request that waited acts on the task as it is now. An issue is locked itself before its state is
  read (`IssueRepository.get_for_change`), because its project is only share-locked: of two
  simultaneous changes the second is judged on what the first did. A change needs to know the
  assignee, a person, before it may lock the issue: it holds the one it saw, and if the issue has
  been handed to someone else by the time it is locked, answers 409 "This issue changed a moment
  ago".
- *Several tasks at once.* Whatever writes several tasks locks them all, in id order, before it writes
  the first: a move (its card and the column it renumbers), resume, reopen and restore, deleting a
  project, and deactivating someone or making them an admin. Deleting a project then locks its
  issues, and deleting a task the issues about it, which the database would otherwise delete or
  unlink in whatever order it finds them. The deactivation is why the project's lock isn't
  enough: it unassigns their tasks, and then their issues, in every project without locking one. A
  move checks its card's person before it locks any card, because people come before tasks.
- *Rows that refer to others.* A new inbox or email row counts too: it holds the project, people, task
  and issue it refers to (lightly, `FOR KEY SHARE`: against being deleted, not against being
  changed). So a move tells the manager and the assignee before it locks its cards. An issue's events
  say what was really changed, so they can only be written once it is locked: a change to one first
  holds, the same way, the people it may name (who does it, the manager, the reporter and the
  assignee), and the task it is being linked to.
- *The 9:00 job* writes about many projects' tasks in one transaction, so it first holds what its rows
  will refer to, `FOR KEY SHARE` and in id order: every ongoing project, then, of those projects, the
  tasks to write about. It doesn't touch issues.
  - Whatever takes a project exclusively (a project delete, pause, archive, a new task, a move, adding
    or deleting a file) and the
    delete of one of those tasks wait until the job commits: about half a second with 200 tasks to
    write about, two to three with 1,000 (on a development laptop). Edits that place no card don't.
  - If one of them came first, the job waits for it, then leaves out what is gone or on hold.
  - Nothing else locks two projects, and whoever locks several tasks holds their project first or, as
    a deactivation does, only changes them, which `FOR KEY SHARE` lets through. That is also why the
    job may hold tasks before the people its rows refer to: nobody who holds a person waits for it.
  - One rare deadlock is left. After the bells, the job marks unsent reminders from earlier days as out
    of date. Suppose such a reminder's task is no longer due and someone deletes it, while its assignee
    is being deactivated and the job still has an email to queue for that person, whose bell rang on an
    earlier run. Then PostgreSQL cancels one of the three: most likely the delete, which works on
    retry; at worst the job, which loses that day's run. (Were the task still due, or the bell new, the
    job would already hold the task or the person, and the other two would simply wait.)
- *How strong.* The locks on tasks and issues are `FOR NO KEY UPDATE`, so a bell, an email or a comment
  being written about one doesn't wait for the change, or the change for it. What is deleted is locked
  `FOR UPDATE`, as a `DELETE` itself does: a task, or a project's tasks and issues. The issues that a
  deleted task only leaves behind are changed, so theirs is `FOR NO KEY UPDATE`.

Tested with two real sessions in `tests/services/test_locking.py`, `test_board_locking.py`,
`test_issue_locking.py` and `test_attachment_locking.py`.

**Demo data.** `seed-demo` (the three demo people) and `seed-sample` (four projects, one
archived, with a few weeks of history: tasks in every status, comments, notifications, issues and
two attachments) are for development, tests and demos. The history (`app/seed_history.py`) goes
through the services at past times; the tasks, and the times an issue was made and last changed, are
written directly. `seed-sample` runs in one transaction and removes its files if it fails, so it
leaves all of it or nothing, and it adds the history only with new projects: beside samples from an
earlier version it says that it didn't. On a production server they refuse, unless run
with `--allow-production` and a `TASKFLOW_DEMO_PASSWORD` of 10 or more characters that isn't the
published default (M8): so the lab VM can be demoed, but never with accounts whose password is in
the README. `seed-sample` there also refuses beside any project that isn't a sample, so a real
deployment never gets fake projects by mistake.

## API

`python -m app.cli export-api` writes the generated reference, `docs/API.md` and
`docs/api/openapi.json`, from the app's own OpenAPI, where each operation's `x-access` (admin, signed
in, public) comes from its dependencies. A test fails when the files are out of date, or when this
table's routes or access differ from the app's (M8). The table is the short version.

| Method and path | Access | Purpose | Errors |
|---|---|---|---|
| `GET /` | public | a pointer to the app, `/docs` and `/api/health` (static text, no data) | — |
| `GET /api/health` | public | API and database check | — |
| `POST /api/auth/login` | public | sign in, sets the session cookie | 401, 422, 429 (nginx) |
| `POST /api/auth/logout` | signed in | clears the cookie | — |
| `GET /api/auth/me` | signed in | the current user | 401 |
| `POST /api/auth/set-password` | public | use an invite/reset token once, signs in | 400, 422 |
| `GET /api/users` | admin | people with workload | 403 |
| `POST /api/users` | admin | add a person; queues their invite email, or returns the set-password link when email is off | 403, 409, 422 |
| `GET /api/users/{id}` | admin | one person with workload | 403, 404 |
| `PATCH /api/users/{id}` | admin | edit, change role, deactivate | 403, 404, 409, 422 |
| `POST /api/users/{id}/invite` | admin | new invite emailed, or a link to copy (`"send": "link"`; always for a reset or with email off) | 403, 404, 409, 422 |
| `GET /api/projects` | signed in | projects with counts and progress; `?archived=true` lists archived ones (admins) | 401, 422 |
| `POST /api/projects` | admin | create | 403, 409, 422 |
| `GET /api/projects/{id}` | signed in | details with counts (employees: 404 when archived) | 404 |
| `PATCH /api/projects/{id}` | admin | edit (409 when archived, except handing it to a new manager) | 403, 404, 409, 422 |
| `DELETE /api/projects/{id}` | admin | delete with its tasks and files | 403, 404 |
| `POST /api/projects/{id}/pause` | admin | pause (planning or active) | 403, 404, 409 |
| `POST /api/projects/{id}/resume` | admin | resume; moves open due dates and the deadline by the days paused | 403, 404, 409 |
| `POST /api/projects/{id}/complete` | admin | complete (planning, active or paused) | 403, 404, 409 |
| `POST /api/projects/{id}/reopen` | admin | reopen a completed project | 403, 404, 409 |
| `POST /api/projects/{id}/archive` | admin | archive with who and when; keeps its status | 403, 404, 409 |
| `POST /api/projects/{id}/restore` | admin | restore an archived project as it was | 403, 404, 409 |
| `GET /api/projects/{id}/tasks` | signed in | a project's tasks (task query) | 404, 422 |
| `POST /api/projects/{id}/tasks` | admin | create a task (409 when archived) | 403, 404, 409, 422 |
| `GET /api/tasks` | signed in | all tasks (admin) or own tasks (employee), not archived projects' | 422 |
| `GET /api/tasks/{id}` | signed in | one task (employees: any of a project they are a member of) | 404 |
| `PATCH /api/tasks/{id}` | signed in | admin: any field; employee: status and blocked flag of own task, not in a paused or completed project; nobody in an archived one | 403, 404, 409, 422 |
| `PATCH /api/tasks/{id}/move` | signed in | put a card in a board column, after another card or on top (employee: own cards) | 403, 404, 409, 422 |
| `DELETE /api/tasks/{id}` | admin | delete a task and its files (409 when archived) | 403, 404, 409 |
| `GET /api/tasks/{id}/comments` | signed in | a task's comments, newest first | 401, 404, 422 |
| `POST /api/tasks/{id}/comments` | signed in | comment on a task; `@Full Name` notifies that member | 401, 404, 409, 422 |
| `GET /api/projects/{id}/issues` | signed in | a project's issues, newest first (issue query) | 401, 404, 422 |
| `POST /api/projects/{id}/issues` | signed in | raise an issue (`assignee_id`: admins only) | 401, 403, 404, 409, 422 |
| `GET /api/issues/{id}` | signed in | one issue | 401, 404 |
| `PATCH /api/issues/{id}` | signed in | admin: any field; reporter: title, description, task | 401, 403, 404, 409, 422 |
| `POST /api/issues/{id}/status` | signed in | move it to one of its `next_statuses` (reporter, assignee, admins) | 401, 403, 404, 409, 422 |
| `GET /api/issues/{id}/activity` | signed in | its history, newest first | 401, 404, 422 |
| `GET /api/issues/{id}/comments` | signed in | an issue's comments, newest first | 401, 404, 422 |
| `POST /api/issues/{id}/comments` | signed in | comment on an issue; `@Full Name` notifies that member | 401, 404, 409, 422 |
| `DELETE /api/comments/{id}` | signed in | delete your own comment, on a task or an issue (admins any) | 401, 403, 404, 409 |
| `GET /api/tasks/{id}/attachments` | signed in | a task's files, newest first (a plain list, at most 20) | 401, 404, 422 |
| `POST /api/tasks/{id}/attachments` | signed in | add a file (multipart field `file`) to a task (employees: their own) | 401, 403, 404, 409, 413, 415, 422 |
| `GET /api/projects/{id}/attachments` | signed in | a project's own files, not its tasks' | 401, 404, 422 |
| `POST /api/projects/{id}/attachments` | signed in | add a file to a project | 401, 404, 409, 413, 415, 422 |
| `GET /api/attachments/{id}/file` | signed in | the file itself: images inline, PDFs as a download | 401, 404, 422 |
| `DELETE /api/attachments/{id}` | signed in | delete a file you uploaded (admins any) | 401, 403, 404, 409, 422 |
| `GET /api/projects/{id}/members` | signed in | who a comment can mention: ids and names, by name | 401, 404 |
| `GET /api/me/summary` | signed in | My work: your tasks grouped by when they're due, and the counts for the attention strip | 401 |
| `GET /api/notifications` | signed in | your in-app notifications, newest first; `?unread=true` for unread ones | 401, 422 |
| `GET /api/notifications/unread-count` | signed in | the number on the bell | 401 |
| `POST /api/notifications/{id}/read` | signed in | mark one of yours read (again changes nothing) | 401, 404, 422 |
| `POST /api/notifications/read-all` | signed in | mark all of yours read | 401 |
| `GET /api/dashboard` | admin | Home: the brief's totals, attention counts, projects by health, people's workload and tasks by status | 403 |
| `POST /api/projects/{id}/plans` | admin | Ask for a plan (from a scope, given steps or a transcript); 202, the worker drafts it | 403, 404, 409, 422, 503 |
| `GET /api/projects/{id}/plans` | admin | The project's plans, newest first | 403, 404 |
| `GET /api/plans/{id}` | admin | Status, progress and the draft: steps, tasks with person, due date, reason and flags | 403, 404 |
| `POST /api/plans/{id}/allocate` | admin | Re-plan dates with the admin's edits; saves the draft | 403, 404, 409, 422 |
| `POST /api/plans/{id}/apply` | admin | Create the ticked tasks as edited, all or none | 403, 404, 409, 422 |
| `POST /api/plans/{id}/retry` | admin | Try again: queue a failed plan with its stored text | 403, 404, 409, 503 |
| `DELETE /api/plans/{id}` | admin | Discard a plan and its text (not once applied) | 403, 404, 409 |
| `GET /api/projects/{id}/overview` | signed in | a project's dashboard: people by status, burnup, due this week (employees: their part) | 404 |

Task query: `status` and `priority` (repeatable), `assignee_id`, `unassigned`, `q`, `overdue`,
`blocked=true` (open tasks flagged as blocked), `ongoing=true` (tasks of ongoing projects: not
archived, paused or completed), `due_by=YYYY-MM-DD` (due on or before; undated ones excluded), `sort=created_at|priority|due_date|attention|position`, `order=asc|desc`, `limit` (1–100), `offset`, and
`project_id` (only on `/api/tasks`; the project route takes it from the path). `/api/tasks` leaves
out archived projects' tasks unless an admin names the project with `project_id`. `q` matches tasks that
contain every word, each in the title or the description. Without `order`, sorts run newest first,
highest priority first, and soonest due first; undated tasks always come last. `attention` (the
app's default) has one fixed order, so `order` is refused with it: open tasks of ongoing projects,
then open tasks of paused or completed ones, then completed tasks; within each, soonest due (overdue
first, undated last), then highest priority. `position` is the board's order, fixed too: Todo, In
progress, Review, Completed, each from top to bottom (it means something within one project).

Issue query: `status` and `severity` (each repeatable), `assignee_id` or `unassigned=true`, `limit`
(1–100), `offset`; always newest first.

Each task carries `is_overdue` and `due_in_days`, both worked out from the team's today on the
server, so no client guesses the date in its own time zone.

**Blocked flag.** `blocked_reason` (1–200 characters, `null` clears it) says why the assignee is
stuck. Employees may set it on their own tasks, as they may the status; completing a task clears
it, and a completed task can't be flagged (422). Flagging a task rings its project manager's bell,
and emails them when the task is High priority (see *In-app notifications* and *Email*).

**Board** (M12). A column is a project's tasks in one status, ordered by `tasks.position` from 1 at the
top. Only the order counts: a card that leaves makes a gap, and the next move into that column closes
it. `PATCH /api/tasks/{id}/move` takes `{"status", "after_id"}`: the column, and the card it goes
right after, or `null` for the top (both are required, so the top is never assumed).
- Checked in this order, before anything is written: the card is visible (404), the actor may move it
  (403 for a colleague's), the project takes changes (409 when archived, or for employees when paused
  or completed), the place exists. A card can't follow itself (422). An `after_id` that is in another
  column or project, or deleted, is a 409 with one message for all: the board on screen is out of
  date.
- A change of column goes through the same method as an edit's change of status
  (`TaskService._apply`): completion time, blocked flag, last activity, and work reopened for someone
  who left, and the bells of *In-app notifications*, so the manager and the assignee hear of a drag
  as they do of an edit. Reordering within a column isn't activity, so it doesn't put off an
  escalation, and it tells nobody.
- The target column is renumbered in one statement. Neighbours that shift keep their `updated_at`.
  Moving a card to where it already is writes nothing.
- A card nobody placed goes to the end of its column: a new task, a plan's tasks (in the plan's
  order), and a task whose status changes through the ordinary edit. An edit that keeps the status
  keeps the place.
- An employee's list holds only their own cards, so theirs are ordered among cards they don't see:
  "after" means right after that card, and the top is the top of the whole column. The same goes for
  a filtered board.

**Health** (every project response, `health` and `time_elapsed_percent`). Progress is the share of
estimated hours completed; time elapsed runs from 0 on the start date to 100 on the deadline, from
the server's date (`app/services/health.py`). Off track: past the deadline with open work, or more
than 25 points behind. At risk: more than 10 points behind, or an open task due after the
deadline (the plan itself runs late). On track otherwise. A paused project's health is worked out
as of the day it was paused: its time stops. A project with no
tasks has no progress, so it shows as behind once its time starts to pass: nothing is planned.
Employees get health from their own tasks, as with every other number they see.

**Workload this week** (`week_hours` on people and on the dashboard): estimate hours of open tasks
in ongoing projects (see *Pause, resume, complete*) due by a week from today, overdue included,
against `weekly_capacity_hours`. The People list puts those over capacity first.

**Pause, resume, complete** (M7). A project moves between four states:

| From | Pause | Resume | Complete | Reopen |
|---|---|---|---|---|
| planning, active | paused | 409 | completed | 409 |
| paused | 409 | active, dates move | completed | 409 |
| completed | 409 | 409 | 409 | active |

Each action locks the project row and checks its state inside the lock. Resume moves each open
task's due date, and the deadline, later by N working days: the working days from `paused_on` (the
team's date of `paused_at`) up to but not including today (same day: none; Friday to Monday: one);
reopen moves nothing. Resume and reopen restart the two-day grace before an escalation
(`last_activity_at` = now on open, assigned tasks). Pause and complete discard an open AI plan, and
applying a plan locks the project first. While a project is paused or completed, employees can't
change its tasks (409, checked with the project row locked); admins can. One rule,
`Project.ongoing` (a hybrid property: not archived, and neither paused nor completed), decides what counts: only
ongoing work is late (`is_overdue` and every overdue count), counts as this week's work
(`week_hours`, over capacity, the planner's queued hours), sits on My work's attention strip, counts
on Home's blocked and unassigned tiles and in the Monday report's blocked and due-soon numbers, and
comes first in "needs attention first". Counts by status still count every task. The task list's
`ongoing=true` filter is the same rule, so Home's counts open exactly their tasks. Home lists paused
projects after ongoing ones; a paused project's health is as of `paused_on`.

**Archive and restore** (M10). Archiving is a flag beside the status (`archived_at`,
`archived_by_id`, both set or both empty by a CHECK), not a fifth status, so a project keeps
whatever state it was in and restore just clears the flag: same status, `paused_at` and dates.
Nothing moves on restore, not even due dates that passed meanwhile (unlike resume: an archived
project is put away, not paused, so a deadline that passed shows). Both actions lock the project
row; archiving twice, or restoring a project that isn't archived, is a 409. Archive discards an
open AI plan, as pause does; restore restarts the two-day grace before an escalation, as resume
does. `Project.ongoing` is false for an archived project, so everything above that follows it
(late, this week's work, attention, emails) skips its work. Counts by status and the task list
leave archived work out too (`~Project.archived`, `NOT_ARCHIVED` in `app/repositories/tasks.py`):
Home's totals and people, the People list's open work, My work's every group (`on_hold` and
`recently_done` included) and `/api/tasks`, so every number still matches the list it opens. An
archived project is read-only for everyone: creating, changing or deleting its tasks, editing it,
pausing, resuming, completing or reopening it, and asking for, applying or retrying a plan are a
409 ("This project is archived. Restore it first."), checked with the project row locked so an archive
can't land between check and change. Employees get 404 for the project and everything in it
(visibility before state). Admins still read it (`GET /api/projects?archived=true`, most recently
archived first, with who and when), and may delete it. One edit stays open: a `PATCH` whose only
field is `manager_id` hands an archived project to another active admin (status and who and when
archived unchanged), so an admin who manages one can still be demoted or deactivated after the
handover; any other field, alone or with it, is a 409. Deactivating an employee, or making them an
admin, unassigns their open tasks in archived projects too: the one write that reaches an archived
project's tasks, so no open task is left with someone who can no longer hold it.

**Dashboard** (`GET /api/dashboard`, admins). The brief's totals; attention counts (overdue,
blocked, open and unassigned, people over capacity); projects not completed, ongoing before paused,
then off track first and furthest behind first within a health; active employees with tasks by status and this week's hours,
most loaded first, then anyone else who still holds tasks (deactivated, or since made an admin) so
every task is in a row; and an unassigned row. Every open project is sorted by health, and the 50
furthest behind come back with `projects_total`; managers load in one query. Six queries in all
(five grouped, one for managers); a test with ten more projects, each with its own manager, and ten
more people caps the statement count, so they cost nothing extra.

**Project overview** (`GET /api/projects/{id}/overview`). People with tasks by status, and the
unassigned tasks; a burnup with one point per day from the start to today: scope is the estimates
of tasks created by the end of that day, completed the estimates of tasks completed by then, both
on the team's calendar (work created or finished before the start counts on the start day); and
open tasks due today to a week out (the first 10, with `due_soon_total`). Employees see the same
of their own tasks.

**My work** (`GET /api/me/summary`). Every open task is in exactly one group: overdue, today, the
next 7 days (tomorrow to a week from today), or later (including no due date), or `on_hold` when its
project is paused or completed (soonest due first); `recently_done` holds
tasks completed in the last 7 days. Each group returns its first 50 tasks and its total (one query
per group, the total from a window count); the counts drive the attention strip, with `blocked`
across the ongoing groups. Admins hold no open tasks, so theirs is empty apart from any work they finished
before becoming an admin.

Searches (`q` on tasks, projects and people) are trimmed, and a blank one means no search.

Input rules shared by every endpoint: ids are 1 to 2,147,483,647 (the column range), estimates are
0.5 to 80 hours in half-hour steps, and in a PATCH a missing field is left alone while `null` is only
accepted for fields that can be empty (assignee, due date, description, job role). Text can't
contain a NUL character (PostgreSQL can't store one): it is a 422, never a 500.

Every error: `{"error": {"code", "message", "details", "request_id"}}` — 400 bad token,
401 not signed in, 403 admin only, 404 missing or not yours, 409 duplicate or invalid state, 413 file too
large, 415 file type not accepted, 422 invalid input.
A unique-name or email race between two requests is still a 409, never a 500.

When an error is about particular fields, `details` is a list of `{"field", "message"}`, whichever
code it has:
- `validation_error`: the body didn't validate. The field is its path, such as `body.deadline`.
  Messages are written for people: text that is empty once trimmed is "This can't be blank.", text
  under another minimum "At least 10 characters.", text that is too long "At most 6,000
  characters.", and a validator's own rule reads as it wrote it.
- `business_rule_violation`: a rule needed the stored record, such as the deadline on a partial
  update. The field is its name, such as `deadline`.
- `conflict` with a field: for example, a taken name or email.

Clients match on the last part of the field, so the message can show next to the input. `/docs`
documents this body (`app/api/responses.py`), and operation ids are the route function names.

## AI model

| | Choice | Why |
|---|---|---|
| Model | `openai/gpt-oss-120b` (open weights, Apache 2.0) | strongest open model on a no-card free plan; strict JSON-schema output |
| Host | Groq free plan, `https://api.groq.com/openai/v1` | the VM can't run a model; no card; Groq's services agreement bars training on API inputs and outputs |
| Fallback | `qwen/qwen3.8-27b` on the same key | each model has its own free quota, so a rate limit on one doesn't stop planning |
| Code | `app/ai/client.py`, any OpenAI-compatible URL | switching provider or model is settings only: `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY`, and `LLM_REASONING_EFFORT` (empty for a model without reasoning) |

Rejected (December 2026): Cerebras (now needs a card, trial credit expires), OpenRouter free models
(50 requests a day without a purchase), Google AI Studio and Mistral free tiers (prompts may be used
for training), Ollama on the VM (no GPU or memory for a useful model).

Budget: Groq's free plan gives each model 8,000 tokens a minute, 10 requests a minute, 100 requests
a day and 200,000 tokens a day. A request whose prompt plus answer budget is over 8,000 tokens is
refused outright, however calls are spaced, so every request is sized to at most 7,000, and a
retry's validation errors are capped at about 500 tokens. The client takes an answer budget per call. A plan
from a scope is one call: the scope is at most 6,000 characters, the answer budget 3,000 tokens
(`LLM_MAX_OUTPUT_TOKENS`) and the plan at most 30 tasks. gpt-oss spends part of the answer budget
thinking, so T16 measures real plans (`usage.prompt_tokens`, `finish_reason`) on both models and
lowers the caps if answers come back cut off. A transcript is read in parts (see AI planning). The
pacing, part size and retention limits are constants in `app/ai/limits.py`, not settings. A
fallback at another provider needs its own key: the Groq key never leaves for another host. Without
a key, `POST /plans` answers 503 `ai_unavailable` and the screen offers manual entry.
`python -m app.cli check-llm` tests every configured model; `python -m app.cli try-plan --scope
<file>` (or `--transcript <file> --meeting-date <day>`) drafts a plan with the real model for a
made-up project and prints each call's token counts, saving nothing.

The full names, unique first names and emails of people in the app are swapped for stand-ins in
everything sent to the model (scope, steps and transcript), and the team goes as job roles. Anything else in a transcript (a
client's name, a figure) is sent as written, so the admin sees the text first and can cut parts.

## AI planning (M5)

"Plan with AI" on a project page (admins; projects in planning or active) has two tabs and three
ways in:

| Way in | The admin gives | The model returns |
|---|---|---|
| From a scope, AI decides the steps | what the project must deliver | 2–6 steps in order, and tasks that each name their step |
| From a scope, I give the steps | the scope and 1–12 steps in order | tasks that each name one of those steps |
| From a meeting | a transcript, pasted or read from a .txt, .vtt or .srt export, and the meeting date | the tasks agreed in the meeting, each with a quote |

Every way in also takes the team: the people the allocator may choose from (every active employee
unless the admin picks some). After that it is one pipeline: the model drafts, code checks, the
allocator assigns, the admin approves. Nothing is created before the admin approves.

**Input rules** (422 naming the field): `source` is `scope`, `steps` or `transcript`; `steps` is
required for `steps` and refused otherwise, `meeting_date` required for `transcript` and refused
otherwise. `text` is 1–6,000 characters from a scope. A transcript may arrive as up to 300,000
characters (a raw .vtt carries cue numbers and timing lines) and must be at most 100,000 once
normalised (about two hours of talk); the normalised text is what is stored and sent. Steps are 1–12, each 1–80 characters, none blank, no two the
same ignoring case; `meeting_date` is today or earlier; `team_ids`, when given, is not empty and holds
only active employees. A project that already has a plan queued, running or ready gets a 409 naming
that plan (two clicks at once end the same way, from the unique index), as does a paused,
completed or archived project.

**Preparing the text** (`app/ai/transcript.py`, `app/ai/redact.py`):
- A transcript is normalised the same way whether pasted or read from a file: cue identifiers (a
  number, or any text on the line before a timing line, such as Teams' `<guid>/32-0`), timing
  lines and `<v Name>` tags go, and each turn becomes `[hh:mm:ss] Speaker: text` (the time when the
  export has one), consecutive cues from one speaker joined. This also saves tokens. Inside a VTT or
  SRT cue the speaker comes only from a `<v Name>` tag or a "Name: " prefix, so talk that ends in a
  clock time ("meet again at 10:30") is never read as a header; outside cues a "Name 0:05" header or
  "[0:05] Name: text" counts only when the name looks like one (each word starting with a capital
  or in a script without case); a header also needs talk without its own speaker after it, a time
  that doesn't go back, and a speaker already seen, a blank line before it or a time within five
  minutes of the last turn; its speaker holds until a blank line. NOTE, STYLE and REGION
  blocks are skipped only after a WEBVTT header.
- Stand-ins (`app/ai/redact.py`): for every person in the app (active or not, admins included),
  the email (ignoring case, in a first pass), the full name (ignoring case; with and without a
  title such as Dr) and the first name (matching case, titles skipped, when no one else has it)
  become `[[P3]]`, longest names first. A name several people share, first or full, becomes a
  group stand-in such as `[[G1]]`. Text and names are compared in Unicode NFC, and a match joined
  to a combining mark (a Devanagari vowel sign) is part of a longer word and left alone. Any run of
  `[[` already in the text is broken up first, so a stand-in can only come from the app. The map
  from stand-in to person id is kept in `result` (ids, never names). Scope and steps go through
  the same redactor. Not caught: surnames on their own, nicknames, first names in capitals, and an
  email followed straight away by a hyphen; a
  first name that starts a sentence is replaced even where it's an ordinary word ("Will this
  ship?").

**One answer format.** Tasks have a title, description, job role, estimate in hours and priority.
From a scope the model returns `{"steps": [...], "tasks": [...]}` (steps only when it decides them),
each task with the number of its step, and code builds the steps. Meeting tasks also have `owner` (a
stand-in, a name as said, or null), `due_said` (the words that set a date, or null), `due_date` and
`quote` (words copied from the transcript) and `after` (the numbers, from 1 in that answer, of
the tasks that must be finished first, when the meeting says so); code puts them in one step, "From
the meeting on <date>". The job role is a JSON-schema enum of the team's roles. Code maps stand-ins back to names in
titles, descriptions and quotes. An answer that doesn't fit is asked for once more: the same request
plus the validation errors, never the earlier answer.

The stored draft (`result`, version 1): `steps` (each with its flags), `tasks` (step index, title,
description, job role, estimate, priority, `include` for the review's tick, flags), `notes` about
what code fixed, `stand_ins` (stand-in to person id, never names) and `calls` (model, seconds and
token counts and finish reason per call, and whether its answer was usable). Each task also has
`assignee_id`, `due_date`, their sources and a `reason` (meeting tasks also `quote`, `quote_time`,
`pin_reason` and, for a shared first name, `candidates`; every task has `after`, the indexes of the
tasks it waits for, `[]` when none and read as `[]` in older drafts), and the draft has `first_day`,
`ends_on` and `overrun_working_days`. A plan that fails after two unusable answers keeps
`{"calls": [...]}` in `result`, for measuring.

A failed plan's `error` is one of `invalid_answer` (didn't fit twice), `ai_quota` (both daily limits
used), `ai_unavailable`, `worker_restarted`, `internal_error` (a bug; logged with where it
happened, never with the input), each with a sentence for the screen (`app/ai/plan_errors.py`). Try again
(`POST /api/plans/{id}/retry`) queues the same plan again with its stored text, so the admin doesn't
need the text at hand, and clears `error`, `result`, `parts_done` and `model`. It is a 409 when the plan hasn't
failed, another plan for the project is open, the text has been deleted, or the project is paused,
completed or archived.

**Checks in code.** The model suggests and code verifies, so a wrong answer is flagged, not trusted:
- Roles: compared after case-folding and collapsing spaces, the same way the enum was built.
- Sizes: estimates are rounded to half hours within 0.5–80. From a scope, at most 30 tasks. From a
  meeting, at most 40 after merging: the first 40 in meeting order are kept, and the review says how
  many more were found.
- Given steps: a task naming a step that doesn't exist is dropped with a note; a step left with no
  tasks is flagged, not a failure.
- Owners (meetings): a person's stand-in anywhere in `owner`, in any case, pins the task to them
  ("Dr [[P1]]"; without brackets only as the whole owner, "P1" or "Dr P1", so "G20 summit" names
  no one; with two people named, the first, flagged "check who"); someone who
  volunteers ("I'll do it") is the owner, as the prompt says; a job role that doesn't match is only
  a note. An admin's or deactivated person's stand-in is flagged and the allocator decides. A group
  stand-in lets the allocator choose only among the active employees with that first name (flagged
  if there are none), and the review marks the choice for the admin to confirm; choosing someone
  settles it (clearing the person leaves it to confirm). Someone pinned who isn't in the team
  the admin picked is still assigned, with a note. A name the redactor didn't know (a nickname, a
  client) comes back as said and is flagged "not matched"; a stand-in the model made up is skipped
  for a real one named after it, and anything else that looks like a stand-in (`[[...]]`, "P2
  and P1") is flagged "not matched" without being shown. "I", "we", "team" and the like are not names.
  Work the meeting said must be done that no one took on comes with no owner; when the owner is
  null, blank or names no one ("we", "you", "team") and the quote was found, it is flagged "No one was named
  for this in the meeting; the planner chose" (not for "I", who took it on) and stays ticked.
- Order (meetings): `after` numbers are mapped to the draft's tasks. A twin merged across parts
  counts as the task kept, which takes the links of all its twins; a number that points nowhere, at
  the task itself or at a task cut by the cap is dropped; links are added in meeting order and one
  that would close a loop is dropped with a note. A part only sees its own tasks, so order across
  parts isn't found. A missing `after` reads as `[]`.
- Quotes (meetings): at least 4 words. Compared on words only (lowercase, no punctuation, filler
  such as "um", "uh" and "you know" dropped), across line breaks, and accepted when the stretch of
  transcript with the same number of words that matches best has a difflib similarity of 0.9 or
  more, so a small slip doesn't fail a real task. Code finds the quote's line and time.
  A task whose quote isn't there is flagged and left out unless the admin ticks it.
- Dates (meetings): the prompt gives the meeting date and the 14 days after it with their weekdays,
  and the model works out the date. Code keeps it only if `due_said` is found in the transcript by the same word comparison (without
  the 4-word minimum) and
  the date is within six months after the meeting; otherwise the task has no date and a flag. A date
  already past is flagged; one after the deadline is flagged by the allocator, like any other date.
- Duplicates: a meeting task found in two overlapping parts has its quote on the same line of the
  transcript and a title that looks the same (the 60% rule below), and is kept once with a note;
  two different tasks agreed in one sentence both stay. In every plan, a task whose title shares at least 60% of its words with a task already
  on the project (shared words ÷ distinct words in both titles, lowercase, common words dropped) is
  flagged with that task's title and left out unless ticked.
- Nothing found (a meeting of updates only): the plan is ready with no tasks, and the screen says no
  agreed tasks were found.

**Long transcripts.** The worker splits a transcript into parts of up to 10,000 characters, on turn
boundaries, each starting with up to 1,000 characters from the end of the one before (whole turns,
or the end of a long turn from a word start) so an action item isn't cut in two; a turn too long to
fit beside that overlap is first cut on spaces. A prompt is estimated at one token per 3 characters
(speaker labels, times and mixed-language speech are denser than prose), so a part (about 3,300
tokens), the instructions, calendar and schema (up to about 1,600 with 12 long role names), the most
a retry adds and a 2,000-token answer budget come to at most 7,000 (a test checks it); a team with
more or longer role names gets smaller parts, worked out from its own request, so every call still
fits. Calls are
spaced one a minute per model. A per-minute 429 waits for `retry-after` and tries the same model
again, up to three times; a suggested wait over 90 seconds counts as the daily limit. A daily-limit 429 (Groq's message names the limit) or a 5xx moves to the fallback for the rest
of the plan; when both daily limits are used up, the plan fails with `ai_quota`, keeping the token
counts of the parts already read. `model` lists every
model that answered. Before each part the worker reads the plan again and stops if it was discarded.
`parts_done` and `parts_total` drive "Reading part 2 of 5". An hour of talk (about 50,000 characters)
is six parts, about six minutes; 200,000 tokens a day is about five hour-long meetings per model.
On start, the worker marks plans left running as failed (`worker_restarted`).

**Allocator** (`app/ai/allocator.py`, a pure function: no database, no clock of its own):
- Inputs: the steps and tasks, the team (job role, weekly capacity, hours already in their open
  tasks), the first working day (the team's today or the start date, whichever is later), the
  deadline.
- Working days are Monday to Friday; a person's day holds their weekly capacity ÷ 5. Their open
  tasks fill their days first.
- Steps run in order: a step's tasks start the working day after the previous step's last task
  ends. A task with `after` also starts no earlier than the working day after each ticked
  prerequisite is done (its due date or its finish, whichever is later); one unticked, in a later
  step, or with neither person nor date doesn't hold it back. Within a step the allocator repeats:
  of the tasks whose prerequisites in the step are placed, place the one that can start soonest, then
  pinned, high priority, longest. Soonest first because a person's calendar only moves forward:
  booking a task that must wait first would waste their free days before it. Without `after` every
  task can start on the step's first day, so the order is as before; when a loop leaves nothing ready,
  links to tasks not yet placed are ignored.
- An unpinned task goes to the team member with its job role who would finish it soonest; ties go
  to whoever has fewer hours in this plan, then the lower id. Its due date is the day it would
  finish. A date said in a meeting stays, flagged if that person can't finish by then.
- A ticked task due after the project deadline is flagged "Due after the deadline (Fri 22 Jan)"; the
  flag is worked out again on every placement. The review (given the deadline by the page) shows
  "Waits for: <title>" from the ticked prerequisites in `after`, and one live deadline mark per row
  from its tick and date in place of that flag; its summary is the server's until a date-affecting
  edit, then worked out from the ticked rows' latest date until Re-plan dates. Create stays allowed
  with late dates.
- No one with the role: unassigned and flagged.
- Each task gets a reason, such as "Said in the meeting (12:04)" or "Frontend developer free
  soonest: done Wed 13 Jan, 6 h already queued".
- A plan that ends after the deadline shows by how many working days.
- Only the team the admin picked is chosen by role. Someone outside it takes part only when pinned
  (named in a meeting, or chosen by the admin), and a kept person who can no longer be assigned
  is dropped with a flag.
- Each task records where its person and date came from (`assignee_source`, `due_source`:
  `allocator`, `admin` or `meeting`). Re-plan dates (`POST /api/plans/{id}/allocate`) reruns it
  on the project and team as they are now, keeps what came from the admin or the meeting, decides
  the rest again, and saves the edited draft (`allocate_draft`).

**Approve or discard.** `POST /api/plans/{id}/apply` takes the admin's final list (the ticked tasks,
as edited; an empty list is a 422). It locks the plan row `FOR UPDATE`, then the chosen people
`FOR SHARE` in id order, and checks every row with the rules for creating a task by hand (an
assignee must still be an active employee, and so on). Failing rows come back together as one 422
`business_rule_violation` naming each (`tasks.3.assignee_id`), and nothing is created. Otherwise the
tasks are created in one transaction with `source = ai`, a meeting task's description ending with
`From the meeting on 11 Jan 2027 (12:04): "…"`, and the plan becomes applied. It is a 409 if the
plan isn't ready or the project is paused, completed or archived. `DELETE /api/plans/{id}` removes a plan in
any state but applied, and its input text with it.

**Privacy.**
- Admins only, on every plan endpoint.
- The browser reads an uploaded file itself; the admin sees the text, can cut parts, and only then
  sends it.
- The input text (scope or transcript) is deleted when the plan is applied or discarded, or by the
  worker 7 days after the plan was made. The quotes stay, in the result and in task descriptions.
- Logs never contain input text or model answers, only ids, counts and timings.

**Endpoints**: the plan rows of the API table above. A person or date the admin changed on the
review becomes theirs (`admin`) and is kept by Re-plan dates; clearing it hands it back to the
allocator. `seed-sample` adds a plan waiting for review on "Mobile app beta" (a fixed draft put
through the real checks and allocator, no model call), for the demo and the browser checks.

## Comments (M11)

Whoever may open a task, or an issue (M13), may read its comments and add one
(`app/services/comments.py`): one service, one table and one set of rules for both. Comments are
plain text, never edited; you delete your own, admins any. When a project is paused or completed they
are read-only for employees, and when it is archived for everyone, deleting included (409). Someone
who leaves keeps their comments; deleting a task deletes its comments. Their text is never logged.
A comment on an issue also adds a `commented` event to its history, which says who and when but not
what, and stays if the comment is deleted. A closed issue can still be discussed.

**Mentions** are matched once, on the server, when the comment is added (`app/services/mentions.py`):
- `@` and a member's full name, ignoring case and extra spaces. A first name alone isn't a mention;
  the picker writes the full name.
- The longest name wins (`@Asha Rao` isn't a member called Asha), and the name must end where the
  word does: `@Asha Rao's` counts, `@Asha Raoul` and `@Asha Rao-Smith` don't, and neither does the
  `@` of an email address.
- Members who share a name are all told, since the text can't tell them apart.
- Each person hears once per comment, never the author, and anyone who isn't a member is plain text.

A mention rings the bell in the same transaction, linked to the task or the issue, and never emails. The notification doesn't quote the
comment, so deleting a comment removes what it said.

## Issues (M13)

A problem in a project that needs following up, raised by whoever hit it. `IssueService`
(`app/services/issues.py`) holds every rule.

**Status.** One table, `NEXT_STATUSES`; any other move, the status it already has included, is a 409:

| From | Allowed next |
|---|---|
| open | in_progress, resolved, closed |
| in_progress | open, resolved, closed |
| resolved | closed, open (reopen) |
| closed | open (reopen) |

`resolved_at` is set on resolving and kept when a resolved issue is closed; an issue closed without
being resolved has none. `closed_at` is set exactly while closed. Back to open clears both. Two
CHECKs enforce it.

**History.** Every change writes one `issue_events` row per thing changed, in the same transaction
and under the issue's lock, so the row says what was really replaced. Raising is one `created` event
whatever it sets; an edit of several fields is one event each (title and description together are one
`edited`, without the old text); saving the same value writes nothing. Values are saved as they read
then (a status or severity, a person's name, a task's title), so the history survives renames and
deletions.

**Who may do what** (the table under *Access*). The whole project sees every issue, whoever has it.
Whoever raises an issue says how severe it is; after that only admins change the severity, and only
admins assign, when raising too (an employee who sends an `assignee_id` gets a 403). The reporter may
also reword it and change its linked task: they know what they meant. The assignee can move it but
not rewrite it. As everywhere, an outsider gets 404, a member who may not do something 403, and a
project on hold 409 (paused and completed for employees, archived for everyone).

**Who may hold one.** The assignee is an active employee, as for a task, and a member of the project,
because nobody else could open the issue (422 otherwise; only a new assignee is checked). Someone who
is deactivated or made an admin gives back their open and in-progress issues, each with an `assigned`
event, and notifies nobody, as with tasks; resolved and closed ones keep who dealt with them. If such
an issue is reopened, it goes to nobody unless that person could still be given it.

**Losing access.** Membership comes only from tasks, so someone whose last task in the project is
deleted or reassigned can no longer open its issues, their own included. An unfinished issue stays
with them until an admin gives it to someone else, and they are told nothing more about it: a
notification must not lead to "not found".

**Deletions.** An issue outlives the task it is linked to: the problem may still be there, so only the
link is cleared. Its history still names the task if the link was made in an edit (the `linked`
event), but not if the issue was raised about it: `created` says only that it was raised. Deleting the
project deletes its issues, their history and their comments. Issues themselves are closed, never
deleted.

## Attachments (M14)

Images (PNG, JPEG, GIF, WebP) and PDFs on a task or on a project itself (`app/services/attachments.py`).
The row is in PostgreSQL; the bytes are in one folder, `backend/uploads`, in a file named by a random
key (`app/core/storage.py`). The name a person gave is only shown, never used as a path.

**What is accepted** (`app/services/file_checks.py`), checked in this order:
- *The name:* 1 to 255 characters once trimmed, without `/`, `\` or a control character (422). A
  browser that sends a whole Windows path (`C:\folder\x.png`) is read as sending its last part.
- *The bytes:* an empty file is a 422. The first 12 bytes decide the type, whatever the browser says;
  anything but the five types, SVG and HTML included, is a 415.
- *The two together:* the last extension must be the type's, in any case (415). So a PDF named `.png`
  and `photo.png.exe` are refused, and `Screenshot 10.36.57.png` is fine.
- *The size:* at most 10 MB, counted while the file is written, which stops one byte over (413).
- *The number:* 20 on a task and 20 on the project itself (409).

**Who may do what** is in the table under *Access*. A file is as visible as its project. Someone who
leaves keeps their name on their files, and admins can remove them. Paused and completed projects stop
employees adding and deleting, an archived project everyone (409).

**Adding one.** Whether it may be added is checked first without a lock, so most refusals cost nothing.
The bytes are then written, and only then is the project locked (*Lock order*) and everything about who,
where and how many checked again, before the row is saved. An upload that waited for its task's delete is
a 404.

**The row is the truth.** A file is written before its row is saved, and removed if anything fails; a
file is deleted after its row is, and if that fails it is only logged. So:
- a crash in between can leave a file no row names. Nobody can reach it, and there is no clean-up job;
- the opposite, a row without its file, takes a database connection lost at the very moment of the commit:
  the app sees a failure and removes the file, though PostgreSQL may have saved the row. This is
  accepted. The file then answers 404, and the row can be deleted like any other.

**Sending one.** `GET /api/attachments/{id}/file` checks access again each time, and sends the stored type
with `X-Content-Type-Options: nosniff`, so a file never runs as a web page; images `inline`, PDFs as a
download; the name percent-encoded when it needs to be; and `Cache-Control: private, no-store`, so
nothing stays on a shared computer. Bytes that are missing are a 404. Two rare answers are accepted: a
file deleted in the instant between that check and its opening is a 500 (a retry gets the 404), and an
invalid `Range` header gets Starlette's plain-text 400 or 416, not the usual error body.

**Deleting a task or a project** deletes its files too, a project's tasks' files included. The keys are
read once the project is locked, so a file whose upload came first is among them and one that comes
later finds nothing to be on; the bytes go after the delete is saved.

**A request without a session** is refused only after its form has been read: FastAPI reads a form before
it runs the route's access check. So nginx is what stops a huge request: it lets 12 MB through to `/api/`
(a 10 MB file and the form around it) and answers more with the API's own 413.

**On the server** the folder is the `uploads` volume, so files survive a rebuild. A new volume belongs to
`appuser`, who runs the API, because the image has the folder under that name. `deploy/backup.sh`
archives it after it dumps the database: a file added in between is spare, and one deleted in between may
be missing from that backup, where its row answers 404. Restoring both is in `docs/DEPLOY_NUTANIX.md`.

## In-app notifications (M11)

`user_notifications` is what the bell shows. `InboxService` (`app/services/inbox.py`) inserts the
rows in the same transaction as the change, so a refused or rolled-back change tells nobody.

| Event | Told | Email too |
|---|---|---|
| Task created with an assignee, or reassigned | the new assignee | no |
| Task status changed: the status menu, an edit, or a card moved to another column | the project's manager and the assignee | no |
| AI plan applied | each assignee once, with how many tasks they got | no |
| Mentioned in a comment | the members named | no |
| Task flagged as blocked | the project's manager | High priority |
| Issue raised | the project's manager, and the assignee if it has one | Critical severity |
| Issue assigned or reassigned | the new assignee | Critical severity |
| Issue made Critical later | the project's manager and the assignee: email only, no second bell | Critical severity |
| Issue status changed | the reporter and the assignee, if they can still open it | no |
| Due soon (today to the second working day after) | the assignee | High priority |
| Overdue | the assignee | High priority |
| Late and untouched for two working days | the project's manager | any priority |

What is *crucial*, and so emails too, is a fixed rule in one function (`is_crucial` in
`app/services/notifications.py`): a High priority task or a Critical issue. A late task nobody is
moving is crucial whatever its priority. The bell works with email off.

- Nobody is told of their own action, and inactive people are told nothing: one method (`_ring`)
  applies both rules to every event. If one edit reassigns a task and moves it, the new assignee
  hears only that it is theirs.
- Assignments, status changes, mentions and everything about issues are told whatever state the
  project is in: a person did something, so the people concerned hear of it. Blocked flags and the 9:00 events are only told in ongoing
  projects.
- The due soon, overdue and late rows of the table are written by the 9:00 job, which runs with email on
  or off (how it avoids a clash with a project delete: *Lock order*). `dedupe_key`
  (`<kind>:task:<id>:<due date>:<person id>`, unique) rings each once per task, person and due date:
  a second run adds nothing, and moving the date or handing the task (or the project) to someone else
  rings again. The emails' one-a-day rule doesn't hold bells back.
- `text` is saved whole when the event happens (it fits the longest names and titles) and the API
  returns it with the actor and the project, task and issue ids for a link, never anything read from
  the project, task or issue as it is now. Opening the link checks access as always, so an archived project, or
  one they are no longer a member of, is a 404 to an employee and the row has told them nothing new.
- Every query names the signed-in person as the recipient; someone else's id is a 404.
- The app asks for the unread count every 30 seconds (the index on recipient, read state and date
  answers it).

## Email (M6)

Email is for what can't wait (principle 3); the rest only rings the bell (since M11, *In-app
notifications* above). Five kinds: an **invite** (set your password), the **daily follow-up** (to an
assignee: your High priority tasks due soon or overdue; to a manager: late tasks nobody is moving,
at any priority), a **blocked alert** (a High priority task in your project is stuck), an **issue
alert** (a Critical issue was raised in your project or given to you) and the **Monday report** (how your projects stand). Nothing is emailed for assignments, status changes, or a forgotten
password (Reset link stays a link the admin copies).

**Off until configured.** `SMTP_HOST` empty (the default, also in `docker-compose.yml`) means email
is off: no email is queued or sent, and an invite shows its link to copy, as before M6. The 9:00 job
still runs, for the bells. With email on, the worker sends through `SMTP_HOST:SMTP_PORT` from `SMTP_FROM` (required
then: the app refuses to start without it, like its other settings rules); with
`SMTP_STARTTLS=true` it upgrades the connection and checks the server's certificate
(`ssl.create_default_context()`), and `SMTP_USERNAME`/`SMTP_PASSWORD` (a secret, never printed) are
refused without STARTTLS unless the host is local, as the AI key's URL rule does. Implicit TLS on
port 465 is not supported (port 587 with STARTTLS is). Docker Compose also runs Mailpit, a test
inbox that catches every email and delivers none: `SMTP_HOST=mailpit` turns it on for a demo, and
its page is bound to `127.0.0.1:8025` (reached through an SSH tunnel, never published: it holds
live set-password links). `python -m app.cli check-mail you@example.com` sends one test email at
once and says whether it went, or prints the server's reply when it didn't.

**The outbox.** `notifications` is both the queue and the log. Whoever decides an email is due
inserts a row in the same transaction as the change that causes it (the API) or as the job's
decisions (the worker), and the worker sends it. So a request never waits on the mail server, a
rolled-back change queues nothing, and a crash loses nothing.
- A row is one thing to tell one person: `kind`, `recipient_id`, `task_id` or `issue_id` (or neither), and a
  `dedupe_key` that is unique among rows `queued` or `sent` (a partial unique index; the insert's
  `ON CONFLICT ... WHERE status IN ('queued', 'sent') DO NOTHING` uses the same predicate), so the
  start-up catch-up and the 9:00 trigger, or any second run, queue an event once. A row that ended
  `skipped` or `failed` frees its key: the next run decides that event again from scratch, which
  re-checks every rule, so a follow-up lost to a mail-server outage or a manager handover is sent
  the next working day if it still holds. `created_at` comes from the Clock.

| Kind | Dedupe key | Queued by |
|---|---|---|
| `invite` | `invite:user:<id>:<random>` | the API: Add person, New invite |
| `reminder` | `reminder:task:<id>:<due date>:<assignee id>` when due soon, `overdue:task:…` (the same ids) once late | the 9:00 job |
| `escalation` | `escalation:task:<id>:<due date>:<manager id>` | the 9:00 job |
| `blocked_alert` | `blocked:task:<id>:<random>` | the API, when a High priority task becomes blocked, or a blocked task becomes High priority |
| `issue_alert` | `issue:issue:<id>:<random>` | the API, when a Critical issue is raised or assigned, or an issue becomes Critical |
| `weekly_report` | `weekly:user:<id>:<ISO year-week>` | the 9:00 job on Mondays |

- Status: `queued`, then `sent`, `failed` (gave up) or `skipped` (nothing left to say when its turn
  came). Only a `queued` row is ever changed: recording an outcome touches a row only while it is
  still `queued`, and nothing sets a row back to `queued`. `attempts`, `next_attempt_at`, `error` (the server's reply or the reason,
  at most 300 characters, never the email) and `sent_at` record what happened; `message_id` (the
  email's Message-ID) groups the rows sent together.
- **The sender** is a loop thread in the worker (every 10 seconds, like the plan queue's, so a long
  AI plan never holds up an invite). On SIGTERM it finishes the email in hand, records it and is
  joined before the worker exits, so a deploy doesn't send an email twice. Each pass:
  1. *Lease*, one short transaction: take due queued rows (`next_attempt_at` at or before the
     Clock's now) `FOR UPDATE SKIP LOCKED`, recipient by recipient until 50 rows (a recipient is
     never split, and the first is taken whole even past 50), add one to `attempts`, push
     `next_attempt_at` to the next retry time, commit. A worker that dies mid-send finds the rows
     due again then; a row leased with its attempts already used up (the worker died during its
     last try) is marked `failed` there and then.
  2. *Check*, per row, against the data as it is now (`NotificationService`): the row's rule must
     still hold, or the row is `skipped` with the reason. Reminder: open, still assigned to the
     recipient, still High priority, due by the end of the window or late (it is worded as it stands
     now); escalation: open, still late and still unmoved, recipient still
     the manager; blocked alert: still blocked and High priority, recipient still the manager; issue alert: open or in
     progress, still Critical, recipient still the manager or the assignee and able to open it; report: recipient still
     an active admin with a project to report; and for all, the recipient active and the project
     ongoing (not paused, completed or archived). A reminder or escalation not sent on the team date it was queued
     is stale and skipped; an invite, alert or report not sent within 24 hours of being queued is
     `failed` ("not sent within a day: check the mail settings").
  3. *Send*, one email per recipient and kind (a person's reminders together, a manager's
     escalations together, alerts of one kind claimed in the same pass together; invites and reports one
     each), over one SMTP connection, each email's outcome recorded in its own transaction. A
     template that fails to render marks only its rows `failed` and the pass goes on; every value
     put in a header has line breaks and tabs collapsed.
- **Failures.** A 5xx reply to RCPT TO or after DATA is about that address or that message: its
  rows are `failed` at once. A 4xx there is temporary: tried again 1, 5 and 15 minutes later, then
  `failed`. Not being able to connect, log in or be accepted as the sender is about the settings,
  not the email: the whole pass waits 5 minutes without using up attempts (the lease's one is given
  back), and the worker logs one line saying to run `check-mail` (rows still expire as above). If the connection drops mid-pass,
  the emails not yet sent count as temporary failures. Delivery is at least once: a crash between
  the server's acceptance and the commit sends that one email again. A row whose check itself fails
(a database error, say) is tried again later and doesn't stop the pass.
- Emails are rendered from Jinja2 templates in `app/mail/templates/` (an HTML part with escaping on
  and inline styles carrying a copy of the token colours, since mail clients don't read CSS
  variables; and a plain-text part), with links to `APP_BASE_URL`. Logs carry row ids, kinds and
  counts, never addresses, subjects or bodies.
- Layers: `app/repositories/notifications.py` (queue, lease, record), `app/services/notifications.py`
  (who gets what: queue helpers that do nothing while email is off, the 9:00 rules, the send-time
  check), `app/mail/` (the `Mailer` over `smtplib`, templates, rendering) and `app/worker/sender.py`
  (the loop that ties them together).

**Invites.** Email is for people who haven't set a password; Reset link (the same endpoint, for
someone who has) always returns a link to copy.
- With email on, Add person and New invite queue an invite and answer `delivery: "email"`. The
  set-password link is made by the worker when it sends: in a short transaction that locks the
  person's row (as edits do), it checks that the person is active, still has no password, the row
  is still queued and is their newest invite, writes the token's hash and commits, and only then
  talks to the mail server. No usable token is ever stored or logged. The link expires
  `PASSWORD_TOKEN_HOURS` after it is made.
- If Copy a link instead lands while that invite is being sent, the row is already `skipped` when
  the sender records the outcome, so it stays `skipped` (the email went out, with a link that no
  longer works, which is what the dialog says) and the People list shows no invite email.
- Issuing a link any other way (Copy a link instead, New invite again, Reset link) or deactivating
  the person marks their queued invite rows `skipped` in the same locked transaction, so exactly the
  newest link works: copying before the email goes means no email; copying after means the emailed
  link stops working, as the dialog says. Queueing an invite clears any link already made, so a
  link copied earlier stops working at once, not when the email goes.
- Changing the address of someone who hasn't set a password clears their link (it may have gone
  to a mistyped address) and, with email on, queues a fresh invite to the new one.
- An address with non-ASCII letters before the @ can't be sent without SMTPUTF8: its invite fails
  with a reason saying to copy a link instead (an internationalised domain is sent in its ASCII
  form).
- `POST /api/users/{id}/invite` takes `{"send": "email" | "link"}` (default: `email` when email is on
  and the person has no password, else `link`; `email` for someone with a password, or with email
  off, is a 422 on `send`). `POST /api/users` and `/invite` answer
  `{user, delivery: "email" | "link", invite_url, expires_at, link_hours}`: the URL and its expiry
  for a link, `null` for an email, with `link_hours` for the dialog's wording.
- `GET /api/users` gives each person without a password `invite_email`: their newest invite row
  unless it was skipped, as `{status, at, error}` (`at`: queued at, sent at, or failed at), else
  `null`.

**The daily follow-up** (Monday to Friday at 9:00 in `TEAM_TIMEZONE`, the allocator's working days,
`app/core/workdays.py`). One job, one transaction, so the sender never sees half of a person's rows.
It rings the bells first; the rest of this section is its emails, only with email on. It marks
reminders and escalations still `queued` from an earlier team date as `skipped` (stale; their keys
free), then decides, so a worker that was down overnight doesn't push them back another day.
It looks at open tasks in ongoing projects (not paused, completed or archived):
- *Reminder*, to the assignee, of High priority tasks: due between today and the second working day after it (a task due
  Friday is mentioned on Wednesday; one given a closer date, on the next run). Once per due date and
  assignee, so moving the date or reassigning the task re-arms it. Then once more when it is
  overdue, under its own key. Both go in one email, overdue first, each with its own wording. The
  email has its own key, apart from the bell's, so a task raised to High after its bell rang still
  emails at the next run; one lowered before the email goes is skipped.
- *Escalation*, to the project manager: overdue, and either unassigned or untouched by its assignee
  since before the start of the second working day before today. Untouched means
  `last_activity_at`: the assignee's last status change (sending it to review is one) or flag, set to
  the time of the reassignment when the task is given to someone new; else when the task was made.
  Once per due date and manager, so handing the project over re-arms it. (The manager id joined the
  key in M11: a task already escalated under the older key is emailed once more after that
  deployment.)
- **One follow-up email per person per day.** Assignees are employees and managers are admins, so a
  person gets reminders or escalations, never both, in one email (if someone ever were both, the
  reminders go first and the escalation the next working day). The job skips anyone who already
  has a reminder or escalation row created on today's team date, whatever its status; what they
  miss is still due tomorrow, so a run after a restart never sends a second follow-up. Invites,
  blocked alerts and the Monday report are outside this rule: on a Monday a manager can get the
  follow-up and the report.

**Blocked alerts.** When a task in an ongoing project (not paused, completed or archived) goes from not
blocked to blocked, `TaskService` rings the project manager's bell in the same transaction, unless the
manager set the flag, and queues an email too if the task is High priority. It goes out within about 10 seconds; changing the reason while
still blocked sends nothing new, and a task unblocked before its turn is skipped. A task that is
already blocked and then raised to High priority emails the manager too, with no second bell, unless
the manager raised it. A new alert replaces one for the same task that hasn't gone out (`skipped`), so
an email never lists a task twice.

**Issue alerts.** Raising a Critical issue emails the project manager and the assignee, assigning one
emails the new assignee, and changing the severity to Critical emails both, as raising a blocked task
to High does; never the person who did it, only while the issue is open or in progress and the
project ongoing, and once per change. A newer alert to the same person about the same issue replaces
one that hasn't gone out. The email names the issue, its project, who raised it and who has it, not
its description, and links to `/issues/<id>`. Reopening is a status change, so it never emails.

**The Monday report** (the 9:00 job on Mondays, after the follow-up), to each active admin who
manages a project that is neither completed nor archived. For each such project: health, progress against time
elapsed, tasks completed in the last 7 days, overdue, blocked and due in the next 7 days, with a
link; paused projects are listed as paused (and not counted as off track in the subject). One per
admin per ISO week. Health, progress, time elapsed and overdue come from the same queries as the
dashboard; blocked and due in the next 7 days use the dashboard's definitions (and its `WEEK_DAYS`).

The links in the escalation and blocked emails open the project's task list filtered to its late
or blocked tasks (`?view=table&overdue=true`, `&blocked=true`); reminders link to My work.

**Missed runs.** The 9:00 job is always scheduled, with email on or off. It runs with `coalesce` and no misfire limit, like the input cleanup.
Jobs live in the worker's memory, so one that was down at 9:00 missed it: on start, the worker runs
today's job if it is a working day past 9:00, which the dedupe keys and the one-email-a-day rule make
safe however often it restarts.

## Testing strategy
- PostgreSQL for every test; each test runs inside a transaction that is rolled back.
- The migration is run up, down and up again at the start of every test session.
- `FrozenClock` fixes "today"; the model and mailer are faked (a fake SMTP class records what
  would have been sent, and can answer with any reply code).
- Ordering tests give rows explicit `created_at` values that disagree with id order, because inside
  one transaction every row would get the same `now()`.
- Lock tests use two real sessions with committed rows (cleaned up afterwards) and a short lock
  timeout, or two threads, to show that requests wait for each other instead of interleaving.
- `python scripts/verify.py` is the one gate for people, the Claude hook and CI.
