# TaskFlow phase 2 system design

Dec 30, 2026 · @Ashutosh · the plan phase 2 is built from; tasks in `docs/BACKLOG.md`, Git rules in `docs/GIT_WORKFLOW.md`

Phase 2 delivers exactly the five required modules plus disciplined Git, on the same five containers, with no new service to run. Anything the scope does not ask for is left out.

## Principles

- **Reuse what exists.** The same layers (route, service, repository, model), the same worker, the same error format, the same freeze rule for on-hold projects.
- **One way to do each thing.** One comments table for tasks and issues. One status list for tasks. One place that decides a project is quiet.
- **Prefer the boring choice.** Plain polling instead of websockets, a Docker volume instead of an object store, a few lines of byte checks instead of a scanning service.
- **Every rule is enforced on the server.** The screen hides buttons, but the API refuses the action either way.
- **Small steps.** Each task is one commit and each milestone one pull request.

## Left out on purpose

These would add code and things to explain without being asked for:

- Real-time push, and email copies of every in-app notification: only the crucial ones email (see the table under “How each feature works”).
- A separate file service (S3 or MinIO) and virus scanning.
- An explicit project member list, or new roles beyond admin and employee.
- Editing comments, issue labels, issue deadlines, a notification settings page.
- A nightly clean-up job for files, and checksums of uploads.
- A heavy secret scanner such as gitleaks: T29 adds one small pre-push scan instead.

## Architecture

![Phase 2 adds one volume and a few tables, still five containers](images/phase2-architecture.png)

Requests flow as they do today. New rules live in the API’s services, new data lives in PostgreSQL, and only uploaded file bytes go to the volume. The worker gains no new job: a notification is one row written in the same transaction as the change that causes it, and the existing 9:00 job writes the reminder ones.

## What we use and why

Only two new libraries come in, `python-multipart` (FastAPI needs it to read uploads) and `@dnd-kit` (drag and drop). Everything else is what the app already uses.

| Need | We use | Why it helps | Not chosen |
| --- | --- | --- | --- |
| Receive a file | FastAPI `UploadFile` with `python-multipart` | The standard way; the file arrives as a stream, so the size limit is enforced while reading | Base64 inside JSON: a third bigger and held fully in memory |
| Store a file | A folder on a Docker volume, files named by a random id | No new container, survives rebuilds, easy to back up, and it is the “file storage” the scope asks for | S3 or MinIO: a sixth container and keys to manage |
| Check the file type | The first bytes of the file (PNG, JPEG, GIF, WebP, PDF), about 20 lines of our own code | A file name or browser type can be faked; the bytes cannot. No library or system package needed | `python-magic`: needs an extra system library in the image |
| Serve a file | An API route that checks permission, sends the stored type and `nosniff` | Every download is permission-checked, and a file can never run as a web page | Letting nginx serve the folder: no permission check |
| Image preview | An `<img>` pointing at that same route | Nothing to generate or store | Thumbnails: an imaging library and more code |
| Drag and drop | `@dnd-kit` | Supports keyboard and touch, small, built for React. The existing Move button stays as a fallback | Native browser drag and drop: no touch or keyboard |
| Card order | An integer `position` per task; a move renumbers the target column in one transaction | Columns are small, so this is simple, always correct, and easy to explain | Fractional ranks: clever and harder to defend |
| Deliver notifications | Rows in PostgreSQL, and the page asks for the unread count every 30 seconds | No new infrastructure; the row is written with the change, so it can never be missing or stale | WebSockets or Redis: long-lived connections and a new moving part |
| Comments and mentions | One `comments` table for tasks and issues; the server matches `@Name` to project members | One table, one set of rules, and the server decides who is notified | A rich-text editor: a large dependency |
| Archive | `archived_at` and `archived_by_id` on `projects` | The project keeps its real status, so restore is just clearing the flag | A new status value: loses “paused” or “completed” |
| Statuses and severities | Same text-with-CHECK pattern as today; one migration replaces the task status CHECK | Consistent with the existing code and tests | Native database enums: hard to change later |
| Who may do what | Services check, routes declare the role, as today | One place to read every rule | Checks in the screens only: easy to bypass |

## Data model

Five new tables, two small changes to existing ones. Every new column that must hold a fixed set of values gets a CHECK constraint, as today. One Alembic migration per milestone, and an applied migration is never edited.

### New tables

| Table | Columns | Notes |
| --- | --- | --- |
| `comments` | id, task\_id, issue\_id, author\_id, body (up to 2,000 characters), created\_at | Exactly one of task\_id and issue\_id is set (CHECK). Created in M11 with task\_id only; M13 adds issue\_id. Mentions are not stored: the server reads `@Name` once, notifies the members named, and the text stays as typed. |
| `user_notifications` | id, recipient\_id, kind, actor\_id, project\_id, task\_id, issue\_id, text, dedupe\_key, read\_at, created\_at | The in-app inbox. `text` is a short sentence saved when the event happens, so history reads the same later. `read_at` empty means unread. `dedupe_key` (unique when set) stops the 9:00 job, run twice, from ringing twice. Index on recipient, read state and date. Separate from the existing email table `notifications`. |
| `issues` | id, project\_id, task\_id, title (200), description, reporter\_id, assignee\_id, severity, status, created\_at, updated\_at, resolved\_at, closed\_at | Severity: critical, high, medium, low. Status: open, in\_progress, resolved, closed. The task must belong to the same project (checked in the service). Index on project and status. |
| `issue_events` | id, issue\_id, actor\_id, kind, from\_value, to\_value, created\_at | The activity history: created, assigned, severity changed, status changed, reopened, linked, commented. One row per change, never edited. |
| `attachments` | id, project\_id, task\_id, filename, content\_type, size\_bytes, storage\_key, uploaded\_by\_id, created\_at | `project_id` is always set; `task_id` only for a task file. `content_type` is what we detected, not what the browser said. `storage_key` is a random id and the only part used in the file path. |

### Changes to existing tables

| Table | Change |
| --- | --- |
| `tasks` | Status CHECK gains `review`. New integer `position`, filled for existing rows in id order within each project and status. Index on project, status and position. |
| `projects` | New `archived_at` and `archived_by_id`; a CHECK says both are set or both are empty. |
| `users` | None for phase 2. A separate login-lockout change, already in progress on your machine and landed as its own branch right after M9, adds failed\_login\_attempts and locked\_until. Deactivating someone keeps their comments and issues, and unassigns their open tasks (as today) and their open issues. |

Files are the one thing outside the database: `uploads/<random id>` on the volume. Deleting a task or project deletes its files after the database commit; a failed file delete is logged and never blocks the user.

## How each feature works

Each feature follows the same path: route, service, repository, table. The service owns every rule, so the screens only show what the API already allows.

### Attachments: upload, view, delete

1. The browser sends the file to `POST /api/tasks/{id}/attachments` or `POST /api/projects/{id}/attachments` as a multipart form. nginx lets up to 12 MB through.
2. The service checks the person may upload there and that the project is not archived or on hold.
3. It reads the stream and stops at 10 MB plus one byte: over the limit is refused with 413.
4. It looks at the first bytes. PNG, JPEG, GIF, WebP and PDF are accepted and the detected type is saved; anything else, including SVG and HTML, is refused with 415; an empty file with 422.
5. It writes `uploads/<random id>` and inserts the row. If the insert fails, the file is removed.
6. The list shows name, type, size, uploader and date. `GET /api/attachments/{id}/file` checks permission again and sends the file with the saved type and `nosniff`: images inline for preview, PDFs as a download. The file name is cleaned before it appears in a header.
7. `DELETE /api/attachments/{id}` removes the row, then the file.

### Kanban board: move a card

1. The browser sends `PATCH /api/tasks/{id}/move` with the new status and the card it now sits after (or none for the top). The page moves the card at once and undoes it with a message if the server refuses.
2. The service checks permission first. Nothing is written if the check fails.
3. It locks the tasks in the target column, places the card, and renumbers that column. A change of column goes through the same status logic the Move button uses today (completed date, blocked reason), and writes the status-change notifications.
4. Assignee and priority filters are query parameters on the same task list, so the board and the table agree. The Move button stays for keyboards and phones.

### Project archive and restore

1. An admin presses Archive. `POST /api/projects/{id}/archive` stores who and when, and the project leaves the default list.
2. The existing “is this project quiet” check also treats archived as quiet, so counts, My work, reminders and emails already ignore it. No screen has its own rule.
3. In an archived project, creating tasks, issues, comments or uploads returns 409. Existing tasks are kept, read-only, and visible in the Archived view.
4. `POST /api/projects/{id}/restore` clears the flag. The project returns with the status it had.

### Which events ring the bell, and which also email

A fixed rule, with no settings page. An event is *crucial*, and also sends an email, when it is about a High priority task, a Critical issue, or a late task nobody has touched. Low and Medium are both normal.

| Event | To | Bell | Email |
| --- | --- | --- | --- |
| Invite and set-password link | The new person | No | Yes: they can't sign in yet |
| Task assigned or reassigned | The new assignee | Yes | No |
| Task status changed | Manager and assignee | Yes | No |
| Mention in a comment | The members named | Yes | No |
| Due soon (from two working days before) | Assignee | Yes, once per due date | High priority only |
| Overdue | Assignee | Yes, once per due date | High priority only |
| Late and untouched for two working days | Manager | Yes, once per due date | Yes, any priority |
| Task flagged as blocked | Manager | Yes | High priority only |
| Issue raised or assigned (M13) | Manager, assignee | Yes | Critical severity only |
| Issue status changed (M13) | Reporter and assignee | Yes | No |
| Monday report | Managers | No | Yes: once a week |

The bell works with email off. Nobody is notified of their own action. Applying an AI plan rings each person once, with the number of tasks they got.

### Notifications and comments

1. When a change happens (assignment, status change, comment with a mention, issue raised or assigned), the service inserts `user_notifications` rows in the same transaction. The person who made the change is never notified.
2. A comment is checked for `@Name`. Only people who are members of that project are matched; anyone else is ignored.
3. The header bell asks `GET /api/notifications/unread-count` every 30 seconds. The Notifications page lists the history, newest first, with unread rows marked.
4. `POST /api/notifications/{id}/read` and `POST /api/notifications/read-all` set `read_at`. Every query filters on the signed-in user, so someone else’s id returns 404.

### Issues

1. A member or admin raises an issue with a title, description and severity, and optionally a task from the same project. The service writes the issue, a “created” event, and notifications to the project manager and to the assignee if one is set.
2. Status moves are checked against a fixed list; any other jump is refused with 409. Each accepted move writes an activity event and notifies the reporter and assignee.
3. Comments use the shared comments table and also add a “commented” event.
4. Deactivating a person unassigns their open issues, as it already does for tasks.

| From | Allowed next status |
| --- | --- |
| Open | In Progress, Resolved, Closed |
| In Progress | Open, Resolved, Closed |
| Resolved | Closed, Open (reopen) |
| Closed | Open (reopen) |

## Who can do what

A project member is an employee with at least one task in the project (today’s rule); admins can act in every project. An employee who is not a member gets 404, as if the project did not exist. These rules are checked in the services before anything is written.

| Action | Admin | Member | Notes |
| --- | --- | --- | --- |
| See a project, its tasks, issues and files | Yes | Yes | Not archived: employees never see archived projects. A member can open any task of the project; their lists and counts still show only their own. |
| Archive or restore a project | Yes | No |  |
| Move a card or change task status | Any task | Own tasks | Employees only while the project is ongoing. |
| Write a task comment, mention someone | Yes | Yes | The mention only reaches project members. |
| Raise an issue | Yes | Yes | The linked task must be in the same project. |
| Set an issue’s severity or assignee | Yes | No |  |
| Change an issue’s status, reopen | Yes | Reporter and assignee | Moves follow the status table. |
| Upload a project file | Yes | Yes |  |
| Upload a task file | Yes | The task’s assignee |  |
| Delete a file | Any | Own uploads |  |
| Read notifications, mark read | Own only | Own only | Someone else’s id returns 404. |

A paused or completed project is read-only for employees, with admins still able to act. An archived project is read-only for everyone until an admin restores it.

## Milestones and scope

Seven milestones, M9 to M15, built in this order: Git first so every change is a proper pull request; archive next because it settles the read-only rule the others follow; notifications and comments before the board and issues because both send notifications; attachments last because they carry the most operations risk and nothing depends on them. Tasks continue the backlog numbering from T28, and each task is one commit.

Each milestone ends the way M0 to M8 did: the verify gate, an independent review, the tester PASS, then your approval before anything is pushed.

### M9 Git foundation

Branch `chore/git-workflow`. Size: small.

- **In scope:** make sure `main` holds the finished M8 work (merge it by pull request if it does not) and tag v1.0; fix the two backend tests that fail on Windows so the gate is green before any feature work; update the pull request template (summary, how it works, test evidence); make the factory script, push guard and pre-push check use `feature/…` branches into `main`; point the hooks in `.claude/settings.json` at `$CLAUDE_PROJECT_DIR` so they work from any folder; add a small pre-push secret scan with a test; ignore `uploads/` in Git; write `docs/GIT_WORKFLOW.md`.
- **Left out:** a heavy scanner such as gitleaks.
- **Tasks:** T28 baseline: `main` holds M8, tag v1.0, green gate. T29 workflow files, hook paths, secret scan and guide.
- **Done when:** the full gate passes, a pull request into `main` runs CI, `main` refuses direct pushes (your GitHub settings), and the guide explains each Git skill.

### M10 Project archive and restore

Branch `feature/project-archive`. Size: small.

- **In scope:** archive columns and migration; archive and restore endpoints (admin only); active and archived lists; the existing quiet-project rule extended; 409 on new tasks; Archive and Restore buttons, an Archived view, and a banner on an archived project.
- **Left out:** automatic archiving, bulk archive.
- **Tasks:** T30 backend and tests. T31 screens and a browser spec.
- **Done when:** archive then restore returns the project exactly as it was; archived work disappears from counts and My work; the new-task button is gone and the API refuses.

### M11 Comments and notifications

Branch `feature/notifications`. Size: large.

- **In scope:** task comments (add, list, delete your own) with `@Name` mentions; the inbox table; notifications for assignment, reassignment, status change and mention; list, unread count, mark one and mark all read; the header bell, a Notifications page, a Mention button in the comment box.
- **Also in scope:** the 9:00 job writes bell notifications for due soon, overdue and late tasks, and emails only the crucial ones; any project member can open a task of the project and comment on it (changing it stays with its assignee and admins).
- **Left out:** issue notifications (M13 adds them using what this builds), a settings page.
- **Tasks:** T32 comments. T33 inbox, event hooks, API and own-only tests. T34 screens.
- **Done when:** assigning a task lights the assignee’s bell within 30 seconds; nobody can read another person’s notifications; Mark all read clears the badge.

### M12 Kanban board

Branch `feature/kanban-board`. Size: large.

- **In scope:** Review status everywhere (dashboards, progress, My work, AI plans, emails); the `position` column; the move API with permission checks; drag and drop; filters by assignee and priority; the Move button kept.
- **Left out:** swimlanes, limits per column, renaming columns.
- **Tasks:** T35 Review status through the app. T36 position and move API. T37 drag-and-drop board and browser spec.
- **Done when:** a dragged card stays put after reload; an employee cannot move someone else’s card; filters change all four columns.

### M13 Issue management

Branch `feature/issue-management`. Size: large.

- **In scope:** the two issue tables; raise, assign, change severity, move status, reopen; comments on issues; the activity history; notifications for raised, assigned and status change; an Issues tab, an issue page, and a Raise issue button on a task.
- **Left out:** labels, due dates, time limits, attachments on issues (the scope puts files on projects and tasks).
- **Tasks:** T38 tables and status rules. T39 API, comments and notifications. T40 screens.
- **Done when:** one issue goes through raise, assign, in progress, resolved, closed and reopen with a full activity trail and the right people notified.

### M14 Attachments

Branch `feature/attachments`. Size: medium.

- **In scope:** the storage module; byte-based type check and size limit; upload, list, download and delete API; a Choose file button, the file list with preview and delete; the uploads volume; the nginx limit; backup of the files; files removed with their task or project.
- **Left out:** thumbnails, virus scanning, a drag-and-drop upload zone, file versions, a clean-up job.
- **Tasks:** T41 storage, validation and API. T42 screens. T43 volume, nginx, backup and delete-with-parent.
- **Done when:** bad files are refused by the server (tests prove each case); a good image previews and a PDF downloads; a backup includes the files.

### M15 Wrap-up and release

Branch `docs/phase-2`. Size: small.

- **In scope:** demo data with a few issues, comments and notifications; README, DECISIONS, DEMO and API reference updated; screenshots; tag v2.0 on `main`, deploy to the VM with `deploy.sh`; the Git evidence pack.
- **Tasks:** T44 docs and demo data. T45 release, deploy and evidence.
- **Done when:** the demo runs end to end on the VM and the evidence pack is complete.

## Git workflow and evidence

Git is graded on its own, so each milestone is a feature branch and one pull request, and the history is written to be read.

- **Branches.** Two kinds only: `main`, protected and always working, and short-lived work branches. Work starts from `main` on `feature/…`, `fix/…`, `docs/…` or `chore/…`. (A `develop` branch was planned and dropped to keep the model simple to run and explain.)
- **Commits.** One small commit per task, in the style already used, for example `feat(board): T36 move API with permission checks`. No commit mixes a refactor with a feature.
- **Pull requests.** One per milestone into `main`, with a description from the template: summary, how it works, and test evidence (the verify output, the tester report for that commit, screenshots for screens). CI must pass; review feedback is fixed in new commits; the merge is a merge commit so the branch stays visible.
- **Releases.** A tag on `main`: v1.0 now, v2.0 at the end.
- **Secrets and files.** `.env` is already ignored and `uploads/` is added. The pre-push check does not scan for keys today, so T29 adds a small scan (gsk\_, SECRET\_KEY=, SMTP\_PASSWORD= and private keys) with a test that a planted fake key is caught. A search of the history for those patterns found nothing committed.
- **Who pushes.** The real repository, its GitHub remote and the newest work are on your computer, so the Claude Code session there makes the commits, pushes and pull requests, and asks you before every push. This document is the plan it follows.

### The skills you can show, each from real work

| Skill | Where it happens |
| --- | --- |
| Branch and switch | Every milestone. |
| Rebase or merge from `main` | Before each pull request. |
| Resolve a merge conflict | M11 and M12 are started from the same `main` commit on purpose. Both change the task status code and add a migration with the same parent, so the second merge has a code conflict and a two-heads migration conflict to resolve. |
| Revert safely | A wrong commit on `main` is undone with `git revert` in its own pull request. If none happens by itself, a throwaway `practice/` branch shows it and is deleted. |
| Cherry-pick | A small fix two branches need, such as the `uploads/` ignore rule, is cherry-picked instead of merging a whole branch. |
| Review another developer’s PR | You review a friend’s small pull request and they review one of yours. The factory reviewer agent also comments on every PR, but it is not a second person. |

### Needs your approval before M9

These are protected files, so nothing changes until you approve: `scripts/factory.py` (cuts from `main`, names branches `factory/<task>`), `.claude/hooks/guard.py` and `scripts/prepush_check.py` (both protect only `main`), `.claude/settings.json` (its hooks use relative paths and fail when a session does not start in the repo root), `CLAUDE.md` and `.github/workflows/ci.yml`. On GitHub you set branch protection on `main`: pull request required, the three CI checks required, no force pushes. The exact clicks come in M9.

## Tests, risks and assumptions

The app starts phase 2 with about 1,050 backend tests and 11 browser specs; two backend tests fail on Windows today and M9 fixes them. Tests are written before the code in each task, and the existing suite must stay green.

### Tests that must exist

| Feature | Proof |
| --- | --- |
| Notifications | Each event notifies the right people and never the actor. A second user cannot list, count or mark the first user’s notifications. A rolled-back change leaves no row. |
| Board | Status and position survive a reload. Moving someone else’s card, moving in a frozen or archived project, and an unknown status are refused before any write. Existing screens treat Review as open work. One browser spec drags a card. |
| Archive | Archive then restore keeps the old status. Archived work leaves counts, My work and emails. Creating a task, issue, comment or upload returns 409. Employees get 404. |
| Attachments | Accepted: real PNG, JPEG, GIF, WebP, PDF. Refused: a PDF named `.png`, an image named `.pdf`, SVG, HTML, an empty file, one byte over the limit, a name with `../`, a double extension. Permissions on upload, download and delete. Deleting a task removes its files. |
| Issues | Every allowed and refused status move. A task from another project is refused. One activity event per change. Notifications reach the right people. |

Every pull request attaches the verify output, the tester report for its commit, and screenshots of new screens, plus a short “how it works” you can say aloud.

### Risks

| Risk | Answer |
| --- | --- |
| Review status touches many screens | Its own task (T35), tests first, and a search for every place statuses are listed before changing any. |
| Uploads are the biggest security surface | Bytes decide the type, files are served only through the permission-checked route, SVG and HTML are refused, every bad case has a test. |
| Files fill the disk or vanish on rebuild | The volume survives rebuilds, the backup includes it, and the 10 MB limit bounds growth. |
| Two branches conflict, as planned | Rebase early, resolve on the branch, let the full suite prove it, and merge the two migration heads with a new migration, never by editing an applied one. |
| Drag-and-drop browser tests are flaky | Test the move API thoroughly; keep one reliable browser drag plus the keyboard path. |

### Assumptions I made so the design stays simple

Tell me if any is wrong; each is easy to change before M9.

1. Review is a real status on every task, not a board-only column.
2. A project member is the manager or anyone with a task in the project; there is no separate member list.
3. Only admins archive and restore, and archived tasks are kept read-only.
4. Files live on a Docker volume, up to 10 MB, as PNG, JPEG, GIF, WebP or PDF.
5. Only crucial in-app notifications also send email: a High priority task, a Critical issue, or a late and untouched task. The rule is fixed; there is no settings page.
6. The two new libraries (`python-multipart`, `@dnd-kit`) are acceptable.
7. A friend can review one of your pull requests and open one for you to review.

## Decisions made in review

Settled after this document was approved, before M9 began:

1. **Paused vs archived.** A paused or completed project blocks employees only; admins can still act,
   uploads included. An archived project blocks everyone until an admin restores it. (Attachments
   step 2 follows this general rule.)
2. **Comments in two steps.** M11 creates `comments.task_id` as required. M13's migration makes it
   optional, adds `issue_id`, and adds the exactly-one CHECK.
3. **Migrations.** One per milestone, except the merge revision that joins the two Alembic heads in
   M12 (the planned conflict).
4. **Attachments, settled before M14.**
   - **Names.** The last extension must match the type found in the bytes, so a PDF named `.png` and
     `photo.png.exe` are refused with 415. Extra dots are fine: `Screenshot 10.36.57.png` is an
     ordinary name. A name holding `/`, `\` or a control character is refused with 422.
   - **Limit.** 20 files on a task and 20 on the project itself; the next one is refused with 409. With
     10 MB a file, this bounds the disk one task can use. It is one constant.
   - **Sign-in comes after the upload is read.** FastAPI reads a form before it runs the route's
     access check, so nginx's 12 MB limit is what stops a huge request from someone not signed in.
     nginx answers it with the API's own error shape.
   - **Files and rows.** The row is the truth. A file is written before its row is committed and removed
     if that fails; it is deleted only after the row's deletion is committed. A crash in between can
     leave a file nobody can reach. A row without its file is possible only if the database connection
     is lost at the very moment of the commit; it answers 404 and can be deleted.
   - **Backup order.** The database is dumped before the files are archived, so a file added in between
     is spare. A file deleted in between can be missing from that backup; its row then answers 404.
   - **Build order.** T41, T43, then T42. The screens were written alongside, against the agreed API,
     and committed last, on finished storage.
