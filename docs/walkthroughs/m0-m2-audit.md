# Walkthrough: the M0–M2 audit

Before M4, two independent reviewers audited everything built so far: one the backend
(data, security, the brief's logic), one the frontend (keyboard, phones, failures, the brief's
screens). Neither audit found a blocker. Each finding was reproduced, turned into a failing
test, fixed and passed through the tester gate. A fresh reviewer then checked the fixes. It found
one blocker that the fixes themselves had introduced (a deadlock, below); that was fixed and
re-reviewed until it approved. This page explains what changed and why.

## Backend

**Unexpected input is a 4xx, never a 500.** PostgreSQL text can't hold a NUL character, so
`?q=a%00b` or a title containing `\u0000` used to reach the database and fail as a 500.
`SafeText` (`app/schemas/common.py`) now rejects NUL on every free-text field, and the search
parameters share one `clean_search` validator, which also trims spaces (`" Alpha "` finds
"Alpha launch"; a blank search is no search). Tests: `tests/api/test_unexpected_input.py`.

**Keyword search matches every word.** "bug signup" and "signup 500" (one word in the title,
one in the description) both find "Fix signup bug". Each word must appear in the title or the
description (`TaskRepository.search`).

**Two rules that could be broken by timing.** Only active employees hold open tasks; only
active admins manage projects. The check ("is this person an active employee?") and the change
("deactivate them") ran in different transactions without locks, so both could succeed: the
reviewer produced a task assigned to a deactivated person with two real sessions.
Now the check reads the person `FOR SHARE` and a change to the person takes `FOR UPDATE` first
(`UserRepository.get_for_share` / `get_for_update`), so one waits for the other. Every path
takes locks in one order, so two requests can't deadlock:
1. the active admins, in id order, when a role or active flag may change;
2. then the person.

The reviewer caught a first version that locked the person first, which deadlocked when two
admins demoted each other at the same moment. A two-thread test now pins this.
M4's allocator will assign many tasks in one transaction, which would have widened the window.
Tests: `tests/services/test_locking.py`. They use two real sessions and a 300 ms lock timeout:
the second session failing with a lock error proves it had to wait.

**One error shape for one rule.** "The deadline can't be before the start date" used to come
back as `validation_error` with field `body` on create and as `business_rule_violation` with
`{"field": "deadline"}` on update, so the form could show neither next to the field. Now:
- create-time rules are field validators, so they name the field (`body.deadline`,
  `body.job_role`);
- domain errors take `field=...` and return the same `[{"field", "message"}]` list, so a taken
  name or email shows next to its field too;
- Pydantic's "Value error, " prefix is dropped.

Tests: `tests/api/test_error_shapes.py`.

**The API description tells the truth.** `/docs` used to describe 422s as FastAPI's
`{"detail": [...]}`. Every router now declares the real `{"error": {...}}` body
(`app/api/responses.py`), signed-in routes document 401, operation ids are the function names
(`list_tasks`), and a project's task list no longer shows a stray `project_id` query parameter
(`ProjectTaskQuery` vs `TaskQuery`). Tests: `tests/api/test_openapi.py`.

**Smaller fixes, each with a test:**
- Deactivating someone cancels their unused invite or reset link, so reactivating them later
  doesn't bring it back.
- Progress rounds down and stays under 100% while any task is open (399.5 of 400 hours used to
  show 100%).
- Settings:
  - `LOG_LEVEL=debug` works;
  - start-up errors never echo input (they used to print the end of the API key);
  - a `.env` containing NUL bytes (PowerShell's `>>` appends UTF-16) is a clear error;
  - `check-llm` names the `.env` it read.
- `backend/constraints.txt` pins exact versions for Docker, CI and local installs, so a build
  on demo day installs what was tested. (The CI change waited for the owner's approval, because
  workflow files are owner-only in this repo.)
- The creation-date sorts are now really tested. Inside one test transaction every row gets
  the same `now()`, so the old tests only exercised the id tie-breaker. The new ones give rows
  times that disagree with id order and check both directions; breaking the sort makes them
  fail (`tests/api/test_sorting.py`).

## Frontend

**Forms work from the keyboard.** The modal is a native `<dialog>` opened with `showModal()`:
- the browser keeps focus inside it and makes the page behind inert;
- focus moves to the first field when it opens, and returns to the button that opened it on
  close;
- Escape and the backdrop close it.

It scrolls when it's taller than the screen, so Save is always reachable on a small phone. The
scrolling happens inside the dialog's body, and only a click outside the dialog's box closes it,
so dragging its scrollbar no longer throws away a half-typed form. The browser checks now show
scrollbars, as on a Windows laptop, because Playwright hides them by default and hid this bug.

**Changing a status doesn't freeze the table.** It used to disable every status control while
one saved and drop keyboard focus. Now the change shows at once (an optimistic update of the
cached lists) and is put back by a refetch if the save fails.

**An outage isn't a sign-out.** If the API can't be reached, the app says "Can't reach
TaskFlow" with Try again, instead of sending a signed-in person to the login page.

**Errors say what's wrong.** A 422 lists the reasons the form doesn't already show next to a
field. A support reference appears only for server faults, not for a wrong password.

**Smaller fixes:**
- Renaming yourself updates the header: one `useInvalidateWork` helper knows what each change
  affects.
- Number fields keep the text as typed, so they can be cleared and "1.5" works.
- Long titles wrap. On phones, tables scroll inside their box and each hides its own less
  important column (the old rule hid the third column of every table, including the overdue
  counts).
- A wrong or deleted project link shows "Project not found" with a way back. Hand-edited
  filters in the URL are ignored rather than failing the list.
- Employees can open a task to read its description.
- Other details:
  - a breadcrumb on the project page;
  - the Overdue card toggles;
  - you can't edit your own access;
  - Copy falls back to select-and-Ctrl+C;
  - text on tinted backgrounds now meets WCAG AA contrast;
  - no copy promises features that aren't built yet.

Browser checks for all of the above: `e2e/specs/05-usability.mjs` (23 checks).

## Not done, on purpose

- **The brief's dashboard** (totals and the distribution across employees) is milestone M5.
  It's the one brief feature still missing, so it should come next or right after M4.
- **Deferred nits**, each harmless today:
  - 405 responses without an `Allow` header;
  - `/api/health` answering 500 instead of 503 when the database is down;
  - unknown fields ignored instead of refused;
  - API timestamps follow the database server's time zone;
  - `.local` email domains refused;
  - an index on `notifications.task_id` (needed in M6);
  - ESLint and frontend unit tests.
