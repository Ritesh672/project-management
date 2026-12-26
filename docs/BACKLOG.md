# Backlog

Each `## T<nn> — Title` section is a spec the factory can build (`python scripts/factory.py run T01`).
Milestones are vertical slices; each ends in something we can demo. Build them in order.

# M0 Foundation and first deploy

## T01 — Database models and first migration

**Goal:** All five tables exist with the constraints from `docs/ARCHITECTURE.md`, created by Alembic.

**Acceptance criteria**
- Typed SQLAlchemy models: `User`, `Project`, `Task`, `AIPlan`, `Notification`; enums stored as text with CHECK constraints.
- Constraints: lowercase unique email; employees need a job role; capacity 1–60; unique project name ignoring case; deadline ≥ start; `paused_at` set exactly when paused; estimate 0–80; `completed_at` set exactly when completed; unique notification dedupe key.
- Foreign keys: tasks → projects `CASCADE`; tasks → users `SET NULL`; plans → projects `CASCADE`; notifications → tasks `SET NULL`.
- Indexes: `tasks(project_id, status)`, `tasks(assignee_id, status)`, partial index on open tasks' `due_date`, `ai_plans(status)`.
- One hand-checked Alembic migration with a working downgrade; tests run it up, down and up again.
- Tests prove each constraint rejects bad rows.

## T02 — Error handling, request ids, settings

**Goal:** Every error has one JSON shape and every response carries a request id.

**Acceptance criteria**
- Domain errors, FastAPI validation errors and unexpected errors all return `{"error": {"code", "message", "details", "request_id"}}`.
- `X-Request-ID` header on every response; 500s are logged with it and never leak a stack trace.
- Settings validated at start-up; production refuses the default secret key.
- `docker-compose.dev.yml` provides PostgreSQL for tests; CI runs the suite on PostgreSQL.

# M1 Accounts and people

## T03 — Login, logout, current user

**Goal:** People sign in with email and password; the API knows who is calling and what role they have.

**Acceptance criteria**
- `POST /api/auth/login` sets an httpOnly, SameSite=Strict cookie with a signed token (12 h); wrong email, wrong password, no password yet and deactivated accounts all get the same 401.
- `POST /api/auth/logout` clears it; `GET /api/auth/me` returns the user or 401.
- `CurrentUser` and `AdminUser` dependencies; Argon2 hashing; `python -m app.cli create-admin` creates the first admin.

## T04 — People management and invites

**Goal:** Admins add, edit and deactivate people; new people set their own password from a link.

**Acceptance criteria**
- Admin-only `GET/POST /api/users`, `GET/PATCH /api/users/{id}`, `POST /api/users/{id}/invite`.
- Creating a person returns a one-time set-password link (72 h, stored hashed). Email delivery of the link arrives in M6.
- `POST /api/auth/set-password` accepts the link's token once, sets the password and signs the person in.
- People list shows open tasks, open estimated hours and overdue tasks per person.
- Rules: duplicate email → 409; an employee needs a job role → 422; you can't deactivate or demote yourself → 409 (so an active admin always remains); deactivating someone unassigns their open tasks.
- Employees get 403 on every people endpoint.

## T05 — Login and People screens

**Goal:** The browser app has sign-in, set-password and People screens, with routes guarded by role.

# M2 Projects and tasks (the brief)

## T06 — Projects API

**Goal:** Admins create, list, view, edit and delete projects; employees see the projects they have tasks in.

**Acceptance criteria**
- `GET/POST /api/projects`, `GET/PATCH/DELETE /api/projects/{id}`; list and detail include task counts by status, overdue count and progress by estimated hours.
- Name 1–120 characters, unique ignoring case (409); deadline before start → 422; manager must be an active admin → 422.
- Delete cascades tasks and plans (204). Employees: 403 on writes, 404 on projects they have no tasks in.

## T07 — Tasks API with the brief's filters, search and sort

**Goal:** Admins manage tasks; everyone finds tasks fast; employees change the status of their own tasks.

**Acceptance criteria**
- `GET/POST /api/projects/{id}/tasks`, `GET /api/tasks`, `GET/PATCH/DELETE /api/tasks/{id}`.
- Query: `status` (repeatable), `assignee_id`, `unassigned`, `q` (title or description, case-insensitive, `%` and `_` literal), `overdue`, `sort=created_at|priority|due_date`, `order`, `limit`, `offset`; paged results with `total`.
- Priority sorts by meaning; ties broken by id.
- Completing a task records `completed_at`; reopening clears it; an assignee's status change records `last_activity_at`.
- Assignee must be an active employee → else 422. Employees may only change `status`, only on their own tasks.

## T08 — Projects and tasks screens

**Goal:** Projects list, project page with the task table, filters, search, sort, and task forms.

# M3 Look and feel, and My work

The design scope: a calm, minimal app in the spirit of Monday and Notion, built by the `frontend`
agent from `docs/DESIGN.md`. Restyling comes first so every later screen starts from the system.

## T09 — Design system and app shell

**Goal:** the tokens, components and shell from `docs/DESIGN.md`, with the existing screens moved onto them.

- `tokens.css` rewritten to the palette, type scale, spacing, radius and elevation in DESIGN.md;
  IBM Plex Sans self-hosted (`@fontsource/ibm-plex-sans`), icons from `lucide-react`.
- App shell: sidebar by role (Home, My work, Projects, People, the person's projects), collapsing at
  1024 px and becoming a drawer at 720 px; page title row with one primary action.
- `components/ui/`: StatusPill, PriorityIcon, PaceBar, StatTile, CapacityBar, Avatar, PageHeader,
  Pager, Dialog; table, segmented-control, empty-state and skeleton styles. HealthBadge and
  AttentionStrip arrive with the data they show (T11, T12), Tabs with the board (T10).
- Login, Set password, Projects, Project and People restyled on the system; no behaviour changes.
- `scripts/check_contrast.py` checks the token pairings in DESIGN.md (WCAG AA) and runs in `verify.py`.
- `e2e/shots.mjs` captures the main screens as admin and employee at 1280 × 800 and 390 × 800 into
  `.factory/screenshots/<sha>/`; the tester runs it.
- Acceptance: every existing browser check passes; contrast check passes; screenshots reviewed
  against the UI checklist; the owner signs off the shell before the other screens are restyled.

## T10 — Project views: Tasks table and Board

**Goal:** a project's tasks as a Table or a Board, Notion-style, sharing the URL's filters.

- Project page tabs: Tasks and Board (Overview arrives in T14). Board: a column per status with a
  count; cards show title, assignee initials, priority icon, due date (red when overdue); the card's
  menu changes status. No drag-and-drop (stays in Later).
- Default task order: overdue first, then by due date (the brief's sorts still selectable).
- Status as a solid StatusPill in the table; priority as an icon; due today/this week highlighted.
- Browser checks: switch views, change status from a card, filters kept across views.

## T11 — My work and the blocked flag

**Goal:** the employee's home screen, leading with what needs them.

- `GET /api/me/summary`: counts for overdue, due today, due in the next 7 days, blocked; tasks
  grouped Overdue / Today / Next 7 days / Later / Recently done, across projects. ("This week" is
  the next 7 days, as in T12's workload rule, so it means the same on a Saturday as on a Monday.)
- Attention strip; one-click status; flag blocked with a reason (and clear it); blocked shows as a
  red pill everywhere the task appears.
- Employees land on My work; admins keep Projects until Home arrives in T13.

# M4 Dashboards

Built before AI planning: the brief's dashboard is the one required feature still missing.

## T12 — Dashboard and health API

**Goal:** the numbers behind every dashboard, computed in one service.

- Health per project from progress against time elapsed: On track, At risk (behind by more than
  10 points), Off track (behind by more than 25 points, or past the deadline with open work).
- Workload this week: estimate hours of open tasks due in the next 7 days (and overdue) against
  weekly capacity, per person.
- Project responses carry `time_elapsed_percent` (from the server's Clock, the same one health
  uses), and PaceBar shows it instead of working it out from the browser's date.
- `GET /api/dashboard` (admin): the brief's totals (projects, tasks, todo, in progress, completed),
  the distribution of tasks across employees by status (plus Unassigned), attention counts, projects
  with health and pace, workload this week.
- Employees get 403; numbers are computed with GROUP BY, never row by row.

## T13 — Admin Home dashboard

**Goal:** the admin's home screen, in the spirit of Monday and Linear dashboards.

- Attention strip across projects; the brief's totals as StatTiles; projects table with PaceBar and
  HealthBadge (worst first); workload this week by person (hours against capacity); tasks by person
  by status (the brief's distribution across employees) as its own chart: hours and task counts on
  one bar would mix units.
- Every number and bar segment opens the filtered task list; "Show as table" for each chart. The
  lists they open live on a new admin page, Tasks (every task across projects, plus a Blocked only
  filter), since a dashboard spans projects.
- Admins land on Home.
- `seed-sample` adds three sample projects with a few weeks of history (created and completed on
  past days, which the API can't do), so the dashboards show something real on a fresh install.

## T14 — Project overview dashboard

**Goal:** each project's own dashboard, Asana-style, filling itself in.

- `GET /api/projects/{id}/overview`: health, pace, status breakdown, tasks by person and status,
  completed estimate hours per day since the start (from `completed_at`) against total scope,
  tasks due in the next 7 days.
- Overview tab first on the project page: people on the project, Burnup, due-soon list; the
  summary above the tabs gains the HealthBadge. Tasks stays the default view (the tab with no
  `view` in the URL), so filter links into a project keep working; Home's project rows open the
  Overview. Employees see their own tasks' numbers, as on the rest of the page.
- People page uses the workload-this-week rule from T12.

# M5 AI planning

Plan with AI has two tabs and three ways in: from a scope (the AI decides the steps, or the admin
gives them) and from a meeting transcript. One pipeline serves them all: the model drafts, code
checks, the allocator assigns, the admin approves. The design is in `docs/ARCHITECTURE.md`, AI
planning.

## T15 — Worker and plan queue

**Goal:** plans run in the background, one model call at a time, within the free limits.

- Worker container (same image, `python -m app.worker`) with APScheduler (adds `apscheduler`). It
  claims `ai_plans` rows with `FOR UPDATE SKIP LOCKED`; on start it marks plans left running as
  failed (`worker_restarted`).
- Migration: `source`, `input_text` (renamed from `scope_text`, nullable), `steps`, `team_ids`,
  `meeting_date`, `parts_done`, `parts_total`; at most one queued, running or ready plan per
  project (partial unique index; the IntegrityError from two clicks at once is a 409).
- `app/ai/client.py` learns to call one chosen model with an answer budget per call, and to tell a per-minute 429 (wait for
  `retry-after`, same model) from a daily-limit 429 (fallback for the rest of the plan). Calls are
  spaced one a minute per model; both daily limits used up fails the plan with `ai_quota`.
- Limits are constants in `app/ai/limits.py`. Daily clean-up deletes input text 7 days after a plan
  was made. M6 adds its email jobs to the same scheduler.

## T16 — Model client and plan schema

**Goal:** one answer format for every way in, checked by code.

- Schema: tasks with the number of their step (steps too when the AI decides them); the meeting
  fields (`owner`, `due_said`, `due_date`, `quote`) only from a meeting; job role as an enum of the
  team's roles. Three prompts: scope, given steps, one part of a transcript.
- `app/ai/redact.py` for scope and steps: names and emails of people in the app to stand-ins, and
  back again in the answer.
- `app/ai/checks.py`: roles, estimates, the task cap, step numbers, tasks that look like ones
  already on the project. One retry with the validation errors only (about 500 tokens at most);
  fake client for tests.
- Measure 3 real scopes and 2 real transcripts on gpt-oss (reasoning on) and on the fallback,
  logging `usage.prompt_tokens` and `finish_reason`; lower the part size or the caps if answers come
  back cut off.

## T17 — Allocator

**Goal:** who does what and by when, decided by plain code.

- `app/ai/allocator.py`, a pure function, as in ARCHITECTURE: job role and earliest finish, working
  days, the work people already have, steps in order, people named in a meeting, the team the
  admin picked, a reason per task, deadline overrun.
- `allocate_draft` places a stored draft, keeping what the admin set or the meeting said; the
  `POST /api/plans/{id}/allocate` route that calls it (Re-plan dates) lands with the other plan
  routes in T18.
- Table-driven tests: ties, no one with the role, a step waiting on the one before, a date said in
  a meeting that the person can't make, overrun, a part-time person (low capacity).

## T18 — Plan with AI: ask, review, approve

**Goal:** the admin asks, reviews and approves on one screen.

- API: `POST /api/projects/{id}/plans` with the input rules from ARCHITECTURE,
  `GET /api/projects/{id}/plans`, `GET /api/plans/{id}`, `POST /api/plans/{id}/allocate`,
  `POST /api/plans/{id}/apply`, `POST /api/plans/{id}/retry`, `DELETE /api/plans/{id}`. Applying locks the plan, then the chosen people, checks every row with
  the rules for creating a task by hand, and creates all of them or none.
- Screen by the `frontend` agent, sketch signed off first (`docs/DESIGN.md`, Plan with AI): the
  From a scope tab with "AI decides the steps" or "I'll give the steps"; the team picker; progress
  while it runs; the review grouped by step with person, reason, due date and flags, every field
  editable, Re-plan dates, Create N tasks; the empty and failed states. The From a meeting tab
  came with T19.
- Without a key the screen says AI planning is off and links to adding tasks by hand.
- Model bake-off notes in `docs/walkthroughs/M5.md` (pending a real key; see T16).
- Built: `seed-sample` adds a plan waiting for review on "Mobile app beta" for the demo and the
  browser checks (`e2e/specs/10-plans.mjs`), since the tester runs without an AI key.

## T19 — Plans from meeting transcripts

**Goal:** the tasks agreed in a meeting, each with the words that show it was agreed.

- `app/ai/transcript.py`: one normaliser for pasted text and .txt, .vtt and .srt files (read in the
  browser): `[hh:mm:ss] Speaker: text` turns; up to 300,000 characters in, 100,000 after; splitting
  into overlapping parts and merging them.
- Stand-ins for transcripts, with group stand-ins for shared first names (the allocator picks
  among those people; the review marks it to confirm).
- Checks: quotes found by words with their line and time, dates kept only when backed by the
  transcript, repeats from overlapping parts merged, owners pinned, the 40-task cap, no tasks found.
- The From a meeting tab: upload or paste, the meeting date, the transcript (editable),
  the team; quotes and their times on the review.
- The transcript is deleted when the plan is applied or discarded; quotes stay in task descriptions.
- Test transcripts written for the tests in `backend/tests/fixtures/transcripts/`: a kickoff (which
  also has a nickname no one has, "RK"), a weekly sync with only updates (no tasks), two people with
  the same first name, a real Teams export shape (`teams_export.vtt`: GUID cue ids, one sentence
  split over two cues), and a fake-model answer with a made-up quote (`made_up_quote.json`), which
  must be flagged.
- Built: `app/ai/meeting.py` (the part loop and the checks) and `app/ai/asking.py` (one ask with
  one retry, shared with scopes); the API stores the tidied transcript and refuses one with no talk
  in it; the From a meeting tab with Upload a transcript; browser checks for the tab, the file, the
  off message, quotes on the review and the empty meeting.

# M6 Emails

The design is in `docs/ARCHITECTURE.md`, *Email (M6)*.

## T20 — Mailer, outbox, Mailpit and invites by email

**Goal:** the app can send email reliably without a request ever waiting on the mail server, and a
new person gets their invite by email.

- Settings `SMTP_HOST` (empty: email off), `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD` (a secret),
  `SMTP_FROM`, `SMTP_STARTTLS`, with the rules refusing credentials without STARTTLS on a host that
  isn't local and a host without `SMTP_FROM`; documented in `.env.example` (empty host, and the Mailpit lines to uncomment for a
  demo). Compose passes `SMTP_HOST: ${SMTP_HOST:-}` and runs Mailpit with its page on
  `127.0.0.1:8025`; `docker-compose.dev.yml` runs it for local work (SMTP on `localhost:1025`).
  `docs/DEPLOY_NUTANIX.md`: the SSH tunnel to see the demo inbox, the settings for a real server,
  and that SMTP doesn't go through an HTTPS proxy (a proxied lab needs outbound SMTP opened).
- Migration: `notifications` gets `queued` and `skipped` statuses, `attempts`, `next_attempt_at`,
  `message_id`, `created_at` without a server default (set from the Clock), the dedupe key unique
  only among `queued` and `sent` rows (a partial unique index in place of the column's constraint),
  and a partial index of queued rows by `next_attempt_at`.
- `app/repositories/notifications.py`: queue (`ON CONFLICT DO NOTHING`), lease, record outcomes,
  skip a person's queued invites, newest invite per person.
- `app/services/notifications.py`: queue helpers that do nothing while email is off, and the
  send-time check (T20: invites; T21 adds the rest).
- `app/mail/`: the `Mailer` over `smtplib` (one connection per pass, timeouts, certificate-checked
  STARTTLS, outcomes classified as in ARCHITECTURE), Jinja2 templates and rendering (header values
  cleaned). `app/worker/sender.py`: the loop thread (lease, check, send, record), started only when
  email is on.
- Invites as in ARCHITECTURE: queued by Add person and New invite; the link made by the sender under
  the person's row lock; Copy a link instead, Reset link and deactivation skip queued invites;
  `send` on `/invite`; `delivery`, `invite_url`, `expires_at`, `link_hours` in the answer; and
  `invite_email` on people without a password. One public helper makes set-password links for both
  the API and the sender.
- Screen: the "Invite on its way" dialog with Copy a link instead; the invite state on the People
  list (`docs/DESIGN.md`, *Invites by email*).
- `python -m app.cli check-mail <address>`: one test email, sent at once, with the server's reply.
- The tester pins email on with an address nothing listens on and runs no worker, so invites stay
  queued; the people spec gets its link through Copy a link instead; `seed-sample` adds one invited
  person whose email was sent and one whose email failed, for the People states. The email-off
  answers are API tests.
- Tests: the fake SMTP class (no network, any reply code); queueing once, and again once the earlier
  row was skipped or failed; the lease (a recipient never split, a row with its attempts used up)
  and retry times with `FrozenClock`; outcomes never touching a row no longer queued; the loop
  finishing its email on stop; permanent, temporary and settings failures; a pass that loses its connection;
  a template that fails; 24-hour expiry; header values with line breaks; copy before and after the
  send each leaving exactly the copied link working; two queued invites sending one email;
  deactivation before the send; Reset link with email on; the token made only at send time, only
  its hash stored; both API answers; browser checks for both dialogs and the People states.
- Dependency: `jinja2` (templates with HTML escaping; MarkupSafe is already pinned).

## T21 — Daily follow-up, blocked alerts and the Monday report

**Goal:** deadlines follow themselves up: people hear about their work before it is late, managers
about late work nobody is moving and about blocked tasks, and once a week how their projects stand.

- One 9:00 job (Monday to Friday, `TEAM_TIMEZONE`, `coalesce`, no misfire limit) queuing, in one
  transaction, reminders and escalations by the rules in ARCHITECTURE and, on Mondays, the reports;
  one follow-up email per person per day; working days shared with the allocator (moved to
  `app/core/workdays.py`); run on worker start when it is a working day past 9:00.
- `TaskService`: queues a blocked alert when a flag is set on a task that wasn't blocked (to the
  manager, unless they set it; not in paused or completed projects), and sets `last_activity_at` to
  the time of the reassignment when a task gets a new assignee.
- The send-time checks for reminders, escalations, alerts and reports, and staleness.
- The report built from the existing health and count queries.
- Templates for the follow-up, the alert and the report (`docs/DESIGN.md`, *Emails*).
- Tests: each rule's edges with `FrozenClock` (the reminder window over a weekend, escalation's two
  working days, unassigned late tasks, paused and completed projects, moved due dates and
  reassignment, completed tasks), one follow-up per person per day across two runs and a restart,
  a follow-up skipped as stale on Monday, or still queued from Monday when Tuesday's job runs,
  queued again on Tuesday while it still holds,
  the job's single transaction, blocked alerts on the transition only and never for the manager's
  own flag, a rolled-back change queuing nothing, stale rows skipped, the report's numbers against
  the dashboard's, the start-up catch-up, and the rendered emails (subject, both parts, links). The
  seed queues the demo's blocked alert itself (it sets the flag directly), and sample tasks trigger
  each email for the demo in Mailpit.
- Built: `NotificationService.queue_daily` and `queue_blocked_alert`, the send-time checks per kind,
  `app/core/workdays.py`, the 9:00 job and its catch-up in `app/worker/main.py`, four templates.

# M6.1 Fixes from live testing

Found by testing the running app as an admin and an employee on 25 Dec 2026, including two plans from
the same kickoff transcript.

## T22 — Meeting plans: task order, unclaimed work, spoken durations, the deadline

**Goal:** A plan from a meeting puts work in the order the meeting set and keeps work no one was
named for; the prompts tell the model how long a spoken "day" is; and nothing says "within the
deadline" or "on track" while a date runs past the deadline. Every fix starts with a failing test.
Dependencies stored on tasks stay in "Later": `after` only orders a plan's dates and isn't kept once
the tasks are created.

**Acceptance criteria**
- Order, from the model: each meeting task has `after`, the numbers (counting that part's tasks from
  1) of the tasks that must be finished first when the meeting says so ("once the upload API is
  done", "once everything is in"). A missing `after` (a fallback model without strict mode) reads as
  `[]` with no retry; anything but a list of whole numbers is sent back like any schema error.
- Order, checked by code: numbers become indexes into the kept tasks, links added in meeting order.
  A number for a task merged as a twin across parts means the task kept, and a kept task takes the
  links of all its twins, once each. A number that points nowhere, at the task itself or at a task cut
  by the 40-task cap is dropped. A link that would close a loop is dropped, with the note "1 order
  between tasks went round in a circle and was dropped." A part only sees its own tasks, so order
  across parts isn't found. The stored draft task has `after` (indexes, `[]` when none; read as `[]`
  in drafts stored before this change).
- The allocator, within each step, repeats: of the ticked tasks not yet placed whose ticked
  prerequisites in this step are all placed, place the one with the earliest allowed start (the
  step's first day or the working day after its latest prerequisite is done, whichever is later; a
  prerequisite is done on its due date or its finish, whichever is later); ties go to pinned, then high priority, then longest, then index.
  Why soonest first: each person's calendar only moves forward, so booking a task that must wait
  would waste that person's free days before it. Without `after` every task can start on the step's
  first day, so a draft is placed exactly as before. A prerequisite that is unticked, in a later step,
  or has neither a person nor a date holds nothing back; when a loop leaves no task ready, links to
  tasks not yet placed are ignored. A fixed date the order makes impossible gets the existing "can't
  be done by this date" flag. Known limit: a prerequisite left unticked because it looks like a task
  already on the project holds nothing back.
- The review shows "Waits for: <title>" under a task, from the current titles of its ticked
  prerequisites ("A and B", or "A, B and 4 more" past two, so a row stays one line). Re-plan dates
  keeps `after`; the admin can't edit it (unticking a task frees what waits for it).
- Unclaimed work: the meeting prompt asks for work the meeting said must be done even if no one took
  it on (owner null), and still not for ideas turned down or put off, updates or questions. Code flags
  such a task `nobody_took_it`, "No one was named for this in the meeting; the planner chose", when its
  owner is null, blank or a word that names no one ("we", "you", "team", "someone"...; "can you do
  it?" asks someone, but code can't tell who), and its quote was found. "I" or "me" doesn't trigger it (the speaker took it on), nor does a task whose quote wasn't
  found. The task stays ticked.
- Spoken durations: the three system prompts (from a scope with or without steps, and from a meeting)
  tell the model that a working day is 8 hours, half a day 4 and a week 40. Requests still fit the
  token budget tests.
- Deadline flag: `after_deadline` becomes the allocator's, worked out on every placement for each
  ticked task due after the project's deadline: "Due after the deadline (Fri 22 Jan)", the date being
  the project deadline. The meeting check stops setting it.
- Deadline on the review: `PlanPage` passes the project deadline to the review. The review shows one
  live mark per row in that wording (a `dayLabel` helper in `format.ts` writes "Fri 22 Jan" like the
  allocator's `day_label`), from the row's tick, due date and the deadline (the server's
  `after_deadline` flag isn't shown), and "N need a look" counts it. The summary line is the server's
  until a date-affecting edit marks the dates out of date; from then until Re-plan dates it is worked
  out from the ticked rows' latest due date ("N tasks ticked" alone when none has a date), counting Monday-to-Friday days past the deadline with a
  `workingDaysAfter` helper in `format.ts` that mirrors `working_days_after`. Create stays allowed
  with late dates: the admin decides.
- Project health: an open task due after its project's deadline (`Task.due_date > Project.deadline`,
  a join in the grouped counts; `ProjectCounts` gains `after_deadline`) makes the project at least at
  risk; this supersedes T12's rule. The project pages, the dashboard and the Monday report read that
  one health; employees get it from their own tasks.
- Tests: the allocator's order (a chain, two prerequisites, an unticked, unplaced or undated
  prerequisite, a later date set for a prerequisite, the loop guard, a later step, soonest first, no
  change without `after`); the meeting mapping (part-local numbers in answer order, twins with links on
  either copy, the cap, links to itself, nowhere and round a circle); unclaimed work (null, "we", "I",
  unfound quote, a name not matched); the prompts; the flag set and cleared by Re-plan dates and never
  on an unticked task; health with a task past the deadline (unit; API for an admin and an employee);
  `after` in the draft the API returns, old drafts included; a browser check that a date past the
  deadline marks the row and the summary at once.

## T23 — Small fixes: short and long text messages, word breaks, the invite's expiry

**Goal:** Messages people can act on, and no words split in two. Every fix starts with a failing
test.

**Acceptance criteria**
- Every API field: text too short says "This can't be blank." when the minimum is 1 (it is empty once
  trimmed) and "At least N characters." otherwise (a password, a token); text too long says "At most
  N characters.", with thousands separators ("At most 6,000 characters.").
- The blocked-reason form refuses spaces-only text in the browser with "This can't be blank.", and
  clears an earlier message as soon as the person types.
- Table cells break only between words (`overflow-wrap: break-word`), except the first column (a
  task's title, a person's name and email), which may still break anywhere so a long unbroken title
  can't push the other columns out of view. A project called "allocent" is never "allocen t".
- The invite dialog gives the expiry like the rest of the app ("28 Dec, 23:21", `formatWhen`), not
  the browser's locale string.
- Tests: the messages (API: a blank title, a short password, a too-long field); browser checks that the
  blocked form refuses spaces and clears its message, that a task's project link sits on one line
  while the 136-character title still fits the table, and that the invite's expiry reads like
  "28 Dec, 23:21" (no "/", no AM or PM); screenshots of Tasks, My work and the invite dialog at 1280
  and 390 px.

# M7 Pause and resume

Admins can pause a project, resume it, complete it and reopen it. The status column, `paused_at`
(set exactly when paused) and quiet emails for paused and completed projects already exist (M0,
M6); M7 adds the actions and what follows from them. No migration.

## T24 — Pause, resume, complete, reopen: the rules

**Goal:** A paused project stands still: its tasks are frozen for employees, nothing in it counts as
late or as this week's work, and resuming moves its open due dates and its deadline later by the
working days it was paused, so a pause never turns into lateness. Every rule starts with a failing
test.

**Acceptance criteria**
- Actions, for admins (403 for employees, 404 for no such project), each answering the project as
  `GET` does:
  - `POST /api/projects/{id}/pause`: planning or active becomes paused, `paused_at` now;
  - `POST /api/projects/{id}/resume`: paused becomes active and dates move (below); the answer is
    `{project, moved_working_days, moved_tasks}`;
  - `POST /api/projects/{id}/complete`: planning, active or paused becomes completed (`paused_at`
    cleared, nothing moves); open tasks stay as they are;
  - `POST /api/projects/{id}/reopen`: completed becomes active; nothing moves, so a deadline that
    passed while it was completed makes it off track until an admin edits the deadline.
  Any other move is 409 saying what to do ("This project is already paused.", "This project is
  completed. Reopen it first.", "This project isn't paused.", "This project isn't completed.",
  "This project is already completed."). Each action locks the project row (`FOR UPDATE`, read
  fresh) and checks the status inside the lock, so two clicks can't both act: two resumes move dates
  once. Resume always returns a project to active (no code path creates planning projects today).
- Resume moves dates by N, the working days from the day it was paused (the team's date of
  `paused_at`) up to but not including today: paused and resumed on the same day moves nothing;
  paused on a Friday and resumed on the Monday moves one day. Each open task with a due date gets
  `add_working_days(due, N)`, and so does the project deadline. Completed tasks, tasks with no date
  and the start date stay. Known limit: a task an admin adds or re-dates during the pause moves too.
- Grace after a freeze: resume and reopen set `last_activity_at` to now on the project's open,
  assigned tasks, so an escalation waits two working days, as for a task that just reached someone.
  A late unassigned task escalates again the next morning (its moved date is a new event): no one
  owns it, so the manager hears at once, as before the pause.
- An open AI plan (queued, running or ready) is discarded by pause and by complete, as Discard does
  (a running draft stops at its next model call). Applying a plan share-locks the project row, so a
  pause can't land between the check and the new tasks.
- Frozen: while a project is paused or completed, an employee's change to one of its tasks (status
  or blocked flag) is 409: "This project is paused, so its tasks can't change until an admin resumes
  it." or "This project is completed, so its tasks can't change unless an admin reopens it." The
  update share-locks the project row (`FOR SHARE`, read fresh), so a pause can't land between the
  check and the change. Admins can still edit, add and delete its tasks.
- Ongoing work: one rule, `Project.ongoing` (neither paused nor completed, the rule the follow-up
  emails already use), decides what counts. Only ongoing work:
  - is late: `is_overdue`, a project's `overdue` count, overdue on People and Home, Home's overdue
    tile, the "Overdue only" filter, and the project overview's overdue by person;
  - is this week's work: `week_hours` and over capacity on People and Home; the hours already queued
    that the AI planner sees also leave it out, on purpose (a plan made during a pause can overbook
    someone once it resumes, as paused work no longer counts toward workload);
  - is on My work's attention strip (overdue, due today, next 7 days, blocked) and in its overdue,
    today, next 7 days and later groups; a new group, `on_hold`, holds the open tasks of paused and
    completed projects (soonest due first);
  - counts on Home's "Blocked" and "Open and unassigned" tiles, and in the Monday report's "blocked"
    and "due in the next 7 days" (a paused project is still listed there, as "Paused");
  - comes first in "Needs attention first" (`ATTENTION_ORDER`): ongoing open work, then open work on
    hold, then completed.
  Counts by status (todo, in progress, completed) and open-task totals still count every task.
- Every number opens the tasks behind it: the task list takes `ongoing=true` (the same rule), and
  Home's blocked, unassigned and workload links use it, so each count equals its list's total with a
  paused project present.
- Home's project list: each row has `status`; paused projects come after ongoing ones (then by
  health as now). Health while paused is worked out as of the day it was paused: time elapsed stops,
  so a paused project doesn't drift off track.
- Responses: a project has `paused_at` and `paused_on` (the team's date it was paused, which the
  dates move from); a task's `project` has the project's `status`.
- Already in place and kept: no emails about paused or completed projects (M6); no AI plan created
  for a paused or completed project (M5).
- Tests: every action and every refused move, for admin and employee; two resumes at once move dates
  once (two sessions); N for the same day, across a weekend, over weeks and from a UTC evening that is
  Saturday in the team's zone; what moves and what doesn't; the grace after resume and reopen; the
  open plan discarded; employees frozen and admins not, in both states; each count above with a
  paused project beside an ongoing one, and each Home count against its list's total; the report's
  counts; the order; health frozen while paused; the `on_hold` group; `paused_at`, `paused_on` and
  `project.status` in responses.

## T25 — Pause, resume, complete, reopen: the screens

**Goal:** Admins pause, resume, complete and reopen from the project page, and everyone can see that
a project is on hold and why nothing in it is late.

**Acceptance criteria**
- Project page, for admins: an ongoing project shows Plan with AI, Pause, Complete, Edit and Delete;
  a paused one Resume, Complete, Edit and Delete; a completed one Reopen, Edit and Delete. Pause and
  Complete open a dialog that says what will happen (Complete names how many tasks are still open;
  both say when an open AI plan will be discarded). Resume and Reopen act at once, then a notice says
  what happened: "Resumed. 4 due dates and the deadline moved 3 working days later.", "Resumed. The
  deadline moved 3 working days later." (no dated tasks), "Resumed. No working days were lost while it
  was paused.", or "Reopened.".
- Banners, for everyone on the project page, from the server's `paused_on`: paused, "Paused since Thu
  24 Dec. Employees can't change its tasks, no reminders go out and nothing counts as late. Resuming
  moves open due dates and the deadline later by the working days it was paused."; completed,
  "Completed. Its tasks are frozen for employees and no reminders go out. Reopen it to carry on."
- Wherever a project's health shows (project page, Projects, Home), a paused or completed project
  shows "Paused" or "Completed" instead, in a neutral style; Home lists paused projects after the
  rest, and its browser check knows the "Paused" rank. The project page's days-left line and the
  Projects list's deadline never say "late" for a paused or completed project; they say "Paused" or
  "Completed".
- The overview of a paused or completed project shows "On hold: dates move when it resumes." in
  place of its "Due in the next 7 days" list.
- A task of a paused or completed project, on Tasks, the board, My work and task details: its due date is plain (never late or due soon); for its employee the status can't
  be changed and "Flag blocked" isn't offered, and a "Paused" or "Project completed" label says why.
- My work: an "On hold" group after "Later", closed by default like "Later".
- Home's blocked, unassigned and workload links add `ongoing=true`.
- Tests: a new browser spec, on projects of its own (it never leaves a seeded project paused or
  completed, which later specs and screenshots use): each action with its dialog or notice, the
  banners, dates moving on resume, an employee's frozen task on My work and on the board, the On hold
  group, and Paused shown on Projects and Home; at 1280 and 390 px.

# M8 Hardening and submission

The brief asks for a repository link, a README that installs, configures and runs the app, a short
explanation of its structure and database design (an ER diagram is welcome), API details or
generated API docs, and screenshots or a short recording. The review then walks through the code
and may ask for a fix or a small change. M8 makes the app safe to show on the lab VM (T26), writes
what a reviewer reads (T27), and ends with the owner's release step. No migration, no new feature.

## T26 — Hardening: dependencies, demo data on the server, security headers, generated API docs

**Goal:** The lab VM can show believable data without a published password, every response carries
the usual security headers, no dependency has a known vulnerability, and the API reference lives in
the repo and can't go stale.

**Acceptance criteria**
- Dependencies: Vite 7 and `@vitejs/plugin-react` 5 (Vite 5's dev server has published advisories,
  among them path traversal and cross-origin requests to the dev server). `npm audit` in `frontend`
  (dev dependencies included) and in `e2e`, and `pip-audit -r constraints.txt` in `backend` (the
  exact versions the image and CI install, dev tools included), report nothing. The README names the
  Node version Vite 7 needs (20.19+ or 22.12+).
- Demo data on a production server: `seed-demo` and `seed-sample` still refuse when
  `ENVIRONMENT=production`, unless given `--allow-production` *and* a `TASKFLOW_DEMO_PASSWORD` of 10
  or more characters that isn't the published default; then they run as elsewhere and print which
  password to use (never the password itself). `seed-sample` with `--allow-production` also refuses
  when the database holds any project that isn't one of the samples, so a real deployment never gets
  fake projects by mistake. Each refusal says what to do in one line.
  - The Docker command passes the password into the container without it reaching shell history or
    a file: on Linux `read -rs TASKFLOW_DEMO_PASSWORD; export TASKFLOW_DEMO_PASSWORD`, on Windows
    `$env:TASKFLOW_DEMO_PASSWORD = Read-Host "Demo password"`, then `docker compose exec -e
    TASKFLOW_DEMO_PASSWORD api python -m app.cli seed-sample --allow-production` (`-e NAME` with no
    value passes the variable on). The same lines go in the README and `docs/DEPLOY_NUTANIX.md`,
    which also keeps `create-admin` for real use and points the demo at the demo inbox (the sample
    data queues a blocked alert to an example.com address). Docker can't run in the factory, so
    these lines are checked by reading `docker-compose.yml`, and the owner runs them once on the VM.
- Security headers from nginx on every response, errors included (`add_header ... always`, or 4xx
  and 5xx replies would carry none): `X-Content-Type-Options: nosniff`, `Referrer-Policy:
  same-origin`, `X-Frame-Options: DENY`, plus `server_tokens off`. The app (not `/docs`, `/redoc` or
  `/openapi.json`, whose Swagger and ReDoc pages load from a CDN) also gets a Content-Security-Policy:
  `default-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'; object-src
  'none'` (the build has no inline scripts or `data:` URLs, and React sets styles through the DOM).
  - The headers sit in one snippet included by every `location` that needs them, because a
    `location` with its own `add_header` drops the server's. HSTS comes through the same snippet as
    `$hsts`, which each server block sets: empty in `http.conf` (nginx sends no header with an empty
    value), `max-age=31536000` in the 443 server of `https.conf`. `frontend/Dockerfile` copies the
    snippet into the image beside `taskflow-locations.conf`.
- Generated API reference: `python -m app.cli export-api` writes `docs/api/openapi.json` (for
  Swagger, ReDoc or a Postman import) and `docs/API.md`: for each group, each endpoint's method and
  path, who may call it, what it does, its query and path parameters, its body fields (type,
  required, limits) and its responses with their error codes.
  - "Who may call it" comes from each route's dependencies (`AdminUser`, `CurrentUser`, or neither)
    and is written into the OpenAPI as `x-access` (`admin`, `signed in`, `public`), so the live
    `/openapi.json` and both files agree.
  - The export is deterministic: built from the app with default settings (not this machine's
    environment), no database, keys sorted.
  - The hand-written API table in `docs/ARCHITECTURE.md` stays as the short version, checked by the
    same test: its routes and access match the app's.

**Tests**
- CLI: each refusal (production without the flag; with it but no password, a short one or the
  default; `seed-sample` beside a project that isn't a sample) and the allowed run, which adds the
  people and projects once and says so without printing the password.
- `docs/API.md` and `docs/api/openapi.json` match a fresh export (the failure names the command that
  refreshes them); every `/api` route has an `x-access`; the ARCHITECTURE table lists the same
  routes with the same access.
- nginx, statically (CI has no nginx): every `location` in `frontend/nginx/*.conf` includes the
  headers snippet (a location with no `add_header` of its own would otherwise send none once HSTS
  leaves the server block), every `add_header` anywhere says `always`, and both server files set
  `$hsts`.
- nginx, for real, recorded in the walkthrough: a local nginx (`api` resolving to 127.0.0.1) passes
  `nginx -t` with `http.conf` and with `https.conf` (a throwaway self-signed certificate); `curl -I`
  shows the headers on the app, a 200 and a 401 and 404 from the API, nginx's own 502 when the API is
  down, and no CSP on `/docs`; HSTS only over HTTPS. Then the browser checks run once against the
  production build behind that nginx with no Content-Security-Policy violation in the console.
- The full gate and the tester as usual (the browser checks run on Vite 7).

## T27 — Submission: README, decisions, demo script, screenshots

**Goal:** A reviewer can install, configure and run TaskFlow from the README alone, see what it does
without running it, and find why it is built the way it is; the owner can demo it in five minutes.

**Acceptance criteria**
- README, in the order a reviewer needs it:
  - what TaskFlow is, in one paragraph, with one screenshot;
  - the brief's features, each with where it lives (screen and endpoint), then what goes beyond the
    brief (My work, Home's health and workload, AI planning from a scope or a meeting, email
    follow-up, pause and resume), one line each;
  - install and run: with Docker (`create-admin`, or demo data with T26's lines); for development on
    Windows, and on Linux or macOS;
  - configure: a table of every setting (name, required or default, what it does);
  - how it's built: the folders and layers in a few lines, the database design (the five tables,
    how they relate, the constraints that matter) with a short ER diagram and a link to the full one,
    the API (`docs/API.md`, `/docs`, `docs/api/openapi.json`, importing into Postman), and testing
    (what each layer covers, the edge cases the brief names such as a project with no tasks, how to
    run each);
  - screenshots; known limits and what's next; the docs index.
  The milestone table says every milestone is done.
- `docs/DECISIONS.md`, linking to `docs/ARCHITECTURE.md` and the walkthroughs for *what* is built and
  keeping only *why*, the trade-offs and where each lives in the code:
  - each brief requirement → its screen → its endpoint → the service and repository → its tests;
  - the decisions: the stack, the layers and where OOP helps (services, repositories, the domain
    errors, the clock, the model and mail clients), constraints in the database, the error format,
    sessions and passwords, locking, the worker and the queue in PostgreSQL, the hosted model and what
    it never sees, the email outbox;
  - how to make common changes, each with its files in order and the test to write first: a new task
    field end to end, a new task filter, a new rule on a project's state;
  - debugging: the request id in every error and log line, where the logs are, reproducing a bug
    with a failing test first.
- `docs/DEMO.md`: a five-minute demo in order, with what to show and say at each step, as admin and
  as employee; it doubles as the script for a screen recording.
- `docs/screenshots/`: about ten screenshots from fresh demo data, desktop and phone, taken by
  `DOCS=1 node shots.mjs` (the script copies its chosen set there). The sample dates are relative to
  today, so the set is regenerated in the same commit as the README text that describes it.
- `docs/ARCHITECTURE.md`: "Workflows still to build" goes (everything is built).

**Tests**
- A docs test over `README.md`, `docs/DECISIONS.md` and `docs/DEMO.md`:
  - Paths: backticked text counts as a path when it has a `/` or a file extension (a dot and 1–5
    letters or digits at the end, so `app.main` and `example.com` don't count) and no space, `<`, `*`
    or `=`, and doesn't start with `/` or `http`; a backslash reads as `/`. Model ids such as
    `openai/gpt-oss-120b` are allowlisted. Each must exist from the
    repo root, or from `backend/`, `frontend/` or `e2e/` (commands run there), apart from a short
    allowlist of files made at run time (`.env`, `backend/.env`, `.venv`). A made-up path fails.
  - Settings: the README's table and `.env.example` each name every setting the app reads: the
    `Settings` fields, the names `backend/app` reads with `os.environ`, and the `${NAME}` variables in
    `docker-compose*.yml`.
- The gate and the tester as usual.

## Release (the owner, after T27)

With the owner's go-ahead, since it reaches GitHub and the reviewers:
- a secrets scan of the whole history before the link is shared (`git log -p --all` searched for
  `gsk_`, `SECRET_KEY=`, `SMTP_PASSWORD=` and private keys; gitleaks if it can be installed), and a
  check that `.factory/` and every `.env` stay untracked;
- `main` brought up to date through pull requests (no direct pushes), then a `v1.0` tag;
- the reviewers given access (or the repository made public), and the link sent with the brief.

---

# Later
Ideas that did not pass the "removes a chore" test for v1: comments, attachments, time tracking,
task dependencies, Kanban drag-and-drop, account lockout, two-factor login, continuous deployment,
dark mode, custom dashboards, timeline (Gantt) view.

After v1, for email: an email log screen for admins (Mailpit shows the demo's; the People list shows
invite failures), per-person email settings, public holidays in the working-day calendar, a task
link that opens the task itself (links go to its project or My work).

After v1, for AI planning: Word (.docx) transcripts (pasting the text works today); a meeting
recording instead of its transcript (Groq's free Whisper
allows about two hours of audio a day); status changes and blocked flags suggested from a weekly
sync; reading meetings straight from Zoom, Teams or Meet (each needs its own app approval; an
exported transcript gives the same result today).
