# TaskFlow API reference

Generated from the app's own OpenAPI description by `python -m app.cli export-api` (in `backend/`);
don't edit it by hand. A running server shows the same description interactively at `/docs`
(Swagger UI) and `/redoc`. [`docs/api/openapi.json`](api/openapi.json) is the raw file: Postman
imports it (Import, then the file) as a ready collection.

Projects, tasks, people, AI planning and deadline follow-up.

**Signing in.** `POST /api/auth/login` sets an httpOnly session cookie (12 hours); send it with
every other request. Each operation says who may call it:

| Access | Who |
|---|---|
| public | anyone |
| signed in | any signed-in person; employees see and change only their own tasks and projects |
| admin | admins only; anyone else gets 403 |

**Errors.** Every error has one shape, whatever its status: `{"error": {"code", "message",
"details", "request_id"}}` (see [ErrorResponse](#errorresponse)). `details` lists the fields
that failed validation (422); `request_id` matches the `X-Request-ID` header and the server's log.

## Contents

- [health](#health): 1 endpoint
- [auth](#auth): 4 endpoints
- [people](#people): 5 endpoints
- [projects](#projects): 13 endpoints
- [tasks](#tasks): 7 endpoints
- [issues](#issues): 6 endpoints
- [comments](#comments): 5 endpoints
- [attachments](#attachments): 6 endpoints
- [me](#me): 1 endpoint
- [notifications](#notifications): 4 endpoints
- [dashboard](#dashboard): 1 endpoint
- [ai plans](#ai-plans): 7 endpoints
- [Schemas](#schemas)

## health

### `GET /api/health`

**Health check (includes a database ping)** · **Access:** public

Return ok when the API is up and the database answers.

Responses:

| Status | Meaning | Body |
|---|---|---|
| 200 | Successful Response | object of string |

## auth

### `POST /api/auth/login`

**Sign in** · **Access:** public

Check the credentials and start a session.

Body (application/json, [LoginRequest](#loginrequest)):

| Field | Type | Required | Notes |
|---|---|---|---|
| `email` | email | yes |  |
| `password` | string | yes | 1–200 characters |

Responses:

| Status | Meaning | Body |
|---|---|---|
| 200 | Successful Response | [UserRead](#userread) |
| 401 | Wrong email or password | [ErrorResponse](#errorresponse) |
| 422 | Invalid input | [ErrorResponse](#errorresponse) |

### `POST /api/auth/logout`

**Sign out** · **Access:** signed in

End the session by clearing the cookie.

Responses:

| Status | Meaning | Body |
|---|---|---|
| 204 | Successful Response | — |
| 401 | Not signed in, or the session expired | [ErrorResponse](#errorresponse) |
| 422 | Invalid input | [ErrorResponse](#errorresponse) |

### `GET /api/auth/me`

**The signed-in user** · **Access:** signed in

Who is signed in; the frontend calls this on load.

Responses:

| Status | Meaning | Body |
|---|---|---|
| 200 | Successful Response | [UserRead](#userread) |
| 401 | Not signed in, or the session expired | [ErrorResponse](#errorresponse) |
| 422 | Invalid input | [ErrorResponse](#errorresponse) |

### `POST /api/auth/set-password`

**Set a password from an invite or reset link** · **Access:** public

Use the link once, set the password and sign the person in (one step fewer for them).

Body (application/json, [SetPasswordRequest](#setpasswordrequest)):

| Field | Type | Required | Notes |
|---|---|---|---|
| `token` | string | yes | 16–200 characters |
| `password` | string | yes | 10–200 characters |

Responses:

| Status | Meaning | Body |
|---|---|---|
| 200 | Successful Response | [UserRead](#userread) |
| 400 | The link is invalid, used or expired | [ErrorResponse](#errorresponse) |
| 422 | Invalid input | [ErrorResponse](#errorresponse) |

## people

### `GET /api/users`

**People** · **Access:** admin

Everyone, with open tasks, open estimated hours and overdue tasks.

Query parameters:

| Name | Type | Required | Notes |
|---|---|---|---|
| `limit` | integer | no | 1–100; default `50`; Page size, 1–100 |
| `offset` | integer | no | at least 0; default `0`; How many items to skip |
| `q` | string or null | no | at most 100 characters; Name or email |
| `role` | [Role](#role) or null | no |  |
| `include_inactive` | boolean | no | default `false` |

Responses:

| Status | Meaning | Body |
|---|---|---|
| 200 | Successful Response | [Page_UserWithWorkload_](#page_userwithworkload_) |
| 401 | Not signed in | [ErrorResponse](#errorresponse) |
| 403 | Admins only | [ErrorResponse](#errorresponse) |
| 422 | Invalid input | [ErrorResponse](#errorresponse) |

### `POST /api/users`

**Add a person** · **Access:** admin

Create the account. Their invite is emailed (`delivery: email`), or with email off the one-time link they use to set a password is returned to copy (`delivery: link`).

Body (application/json, [UserCreate](#usercreate)):

| Field | Type | Required | Notes |
|---|---|---|---|
| `name` | string | yes | 1–100 characters |
| `email` | email | yes |  |
| `role` | [Role](#role) | no | default `"employee"` |
| `job_role` | string or null | no | 1–80 characters |
| `weekly_capacity_hours` | integer | no | 1–60; default `40` |

Responses:

| Status | Meaning | Body |
|---|---|---|
| 201 | Successful Response | [InviteRead](#inviteread) |
| 401 | Not signed in | [ErrorResponse](#errorresponse) |
| 403 | Admins only | [ErrorResponse](#errorresponse) |
| 409 | Email already used | [ErrorResponse](#errorresponse) |
| 422 | Invalid input | [ErrorResponse](#errorresponse) |

### `GET /api/users/{user_id}`

**One person** · **Access:** admin

One person with their workload.

Path parameters:

| Name | Type | Required | Notes |
|---|---|---|---|
| `user_id` | integer | yes | Record id |

Responses:

| Status | Meaning | Body |
|---|---|---|
| 200 | Successful Response | [UserWithWorkload](#userwithworkload) |
| 401 | Not signed in | [ErrorResponse](#errorresponse) |
| 403 | Admins only | [ErrorResponse](#errorresponse) |
| 404 | No such person | [ErrorResponse](#errorresponse) |
| 422 | Invalid input | [ErrorResponse](#errorresponse) |

### `PATCH /api/users/{user_id}`

**Edit, change role or deactivate** · **Access:** admin

Partial update. Deactivating someone unassigns their unfinished tasks and issues.

Path parameters:

| Name | Type | Required | Notes |
|---|---|---|---|
| `user_id` | integer | yes | Record id |

Body (application/json, [UserUpdate](#userupdate)):

| Field | Type | Required | Notes |
|---|---|---|---|
| `name` | string or null | no | 1–100 characters |
| `email` | email or null | no |  |
| `role` | [Role](#role) or null | no |  |
| `job_role` | string or null | no | 1–80 characters |
| `weekly_capacity_hours` | integer or null | no | 1–60 |
| `is_active` | boolean or null | no |  |

Responses:

| Status | Meaning | Body |
|---|---|---|
| 200 | Successful Response | [UserRead](#userread) |
| 401 | Not signed in | [ErrorResponse](#errorresponse) |
| 403 | Admins only | [ErrorResponse](#errorresponse) |
| 404 | No such person | [ErrorResponse](#errorresponse) |
| 409 | Email used, or a change to your own account that isn't allowed | [ErrorResponse](#errorresponse) |
| 422 | Invalid input | [ErrorResponse](#errorresponse) |

### `POST /api/users/{user_id}/invite`

**New invite or reset link** · **Access:** admin

A lost invite (emailed again, or a link to copy) or a forgotten password (always a link to copy); the previous link stops working.

Path parameters:

| Name | Type | Required | Notes |
|---|---|---|---|
| `user_id` | integer | yes | Record id |

Body (application/json, [InviteRequest](#inviterequest) or null):

Responses:

| Status | Meaning | Body |
|---|---|---|
| 200 | Successful Response | [InviteRead](#inviteread) |
| 401 | Not signed in | [ErrorResponse](#errorresponse) |
| 403 | Admins only | [ErrorResponse](#errorresponse) |
| 404 | No such person | [ErrorResponse](#errorresponse) |
| 409 | The person is deactivated | [ErrorResponse](#errorresponse) |
| 422 | Email asked for where it can't be used | [ErrorResponse](#errorresponse) |

## projects

### `GET /api/projects`

**Projects** · **Access:** signed in

Newest first, with task counts and progress; archived projects only with `archived=true`. Employees see projects they have tasks in, and never archived ones.

Query parameters:

| Name | Type | Required | Notes |
|---|---|---|---|
| `limit` | integer | no | 1–100; default `50`; Page size, 1–100 |
| `offset` | integer | no | at least 0; default `0`; How many items to skip |
| `q` | string or null | no | at most 120 characters; Part of the name |
| `status` | [ProjectStatus](#projectstatus) or null | no |  |
| `archived` | boolean | no | default `false`; Only archived projects, most recently archived first |

Responses:

| Status | Meaning | Body |
|---|---|---|
| 200 | Successful Response | [Page_ProjectRead_](#page_projectread_) |
| 401 | Not signed in, or the session expired | [ErrorResponse](#errorresponse) |
| 422 | Invalid input | [ErrorResponse](#errorresponse) |

### `POST /api/projects`

**Create a project** · **Access:** admin

The creating admin manages it unless another active admin is named.

Body (application/json, [ProjectCreate](#projectcreate)):

| Field | Type | Required | Notes |
|---|---|---|---|
| `name` | string | yes | 1–120 characters |
| `description` | string or null | no | at most 2000 characters |
| `start_date` | date | yes |  |
| `deadline` | date | yes |  |
| `manager_id` | integer or null | no |  |

Responses:

| Status | Meaning | Body |
|---|---|---|
| 201 | Successful Response | [ProjectRead](#projectread) |
| 401 | Not signed in, or the session expired | [ErrorResponse](#errorresponse) |
| 403 | Admins only | [ErrorResponse](#errorresponse) |
| 409 | Name already used | [ErrorResponse](#errorresponse) |
| 422 | Invalid input | [ErrorResponse](#errorresponse) |

### `GET /api/projects/{project_id}`

**One project** · **Access:** signed in

Details with task counts and progress.

Path parameters:

| Name | Type | Required | Notes |
|---|---|---|---|
| `project_id` | integer | yes | Record id |

Responses:

| Status | Meaning | Body |
|---|---|---|
| 200 | Successful Response | [ProjectRead](#projectread) |
| 401 | Not signed in, or the session expired | [ErrorResponse](#errorresponse) |
| 404 | No such project, or not one of yours | [ErrorResponse](#errorresponse) |
| 422 | Invalid input | [ErrorResponse](#errorresponse) |

### `PATCH /api/projects/{project_id}`

**Edit a project** · **Access:** admin

Partial update of name, description, dates or manager. On an archived project only `manager_id`, sent alone, may change, so an admin who leaves can hand it over.

Path parameters:

| Name | Type | Required | Notes |
|---|---|---|---|
| `project_id` | integer | yes | Record id |

Body (application/json, [ProjectUpdate](#projectupdate)):

| Field | Type | Required | Notes |
|---|---|---|---|
| `name` | string or null | no | 1–120 characters |
| `description` | string or null | no | at most 2000 characters |
| `start_date` | date or null | no |  |
| `deadline` | date or null | no |  |
| `manager_id` | integer or null | no |  |

Responses:

| Status | Meaning | Body |
|---|---|---|
| 200 | Successful Response | [ProjectRead](#projectread) |
| 401 | Not signed in, or the session expired | [ErrorResponse](#errorresponse) |
| 403 | Admins only | [ErrorResponse](#errorresponse) |
| 404 | No such project, or not one of yours | [ErrorResponse](#errorresponse) |
| 409 | Name already used, or archived (then only a new manager may be set) | [ErrorResponse](#errorresponse) |
| 422 | Invalid input | [ErrorResponse](#errorresponse) |

### `DELETE /api/projects/{project_id}`

**Delete a project and its tasks** · **Access:** admin

Deletes its tasks, AI plans and files too; the UI confirms with the task count first.

Path parameters:

| Name | Type | Required | Notes |
|---|---|---|---|
| `project_id` | integer | yes | Record id |

Responses:

| Status | Meaning | Body |
|---|---|---|
| 204 | Successful Response | — |
| 401 | Not signed in, or the session expired | [ErrorResponse](#errorresponse) |
| 403 | Admins only | [ErrorResponse](#errorresponse) |
| 404 | No such project, or not one of yours | [ErrorResponse](#errorresponse) |
| 422 | Invalid input | [ErrorResponse](#errorresponse) |

### `GET /api/projects/{project_id}/members`

**A project's members** · **Access:** signed in

Its manager and the active people with a task in it, by name: who a comment can mention.

Path parameters:

| Name | Type | Required | Notes |
|---|---|---|---|
| `project_id` | integer | yes | Record id |

Responses:

| Status | Meaning | Body |
|---|---|---|
| 200 | Successful Response | list of [PersonRef](#personref) |
| 401 | Not signed in, or the session expired | [ErrorResponse](#errorresponse) |
| 404 | No such project, or not one of yours | [ErrorResponse](#errorresponse) |
| 422 | Invalid input | [ErrorResponse](#errorresponse) |

### `GET /api/projects/{project_id}/overview`

**Project overview** · **Access:** signed in

Health, people by status, completed work over time (burnup) and what's due this week. Employees see the same view of their own tasks.

Path parameters:

| Name | Type | Required | Notes |
|---|---|---|---|
| `project_id` | integer | yes | Record id |

Responses:

| Status | Meaning | Body |
|---|---|---|
| 200 | Successful Response | [ProjectOverview](#projectoverview) |
| 401 | Not signed in, or the session expired | [ErrorResponse](#errorresponse) |
| 404 | No such project, or not one of yours | [ErrorResponse](#errorresponse) |
| 422 | Invalid input | [ErrorResponse](#errorresponse) |

### `POST /api/projects/{project_id}/pause`

**Pause a project** · **Access:** admin

Planning or active becomes paused: its tasks freeze for employees, nothing in it counts as late or as this week's work, and no emails go out about it.

Path parameters:

| Name | Type | Required | Notes |
|---|---|---|---|
| `project_id` | integer | yes | Record id |

Responses:

| Status | Meaning | Body |
|---|---|---|
| 200 | Successful Response | [ProjectRead](#projectread) |
| 401 | Not signed in, or the session expired | [ErrorResponse](#errorresponse) |
| 403 | Admins only | [ErrorResponse](#errorresponse) |
| 404 | No such project, or not one of yours | [ErrorResponse](#errorresponse) |
| 409 | Not allowed from its current state | [ErrorResponse](#errorresponse) |
| 422 | Invalid input | [ErrorResponse](#errorresponse) |

### `POST /api/projects/{project_id}/resume`

**Resume a paused project** · **Access:** admin

Paused becomes active. Open due dates and the deadline move later by the working days it was paused (from the day it was paused up to, not including, today).

Path parameters:

| Name | Type | Required | Notes |
|---|---|---|---|
| `project_id` | integer | yes | Record id |

Responses:

| Status | Meaning | Body |
|---|---|---|
| 200 | Successful Response | [ProjectResumed](#projectresumed) |
| 401 | Not signed in, or the session expired | [ErrorResponse](#errorresponse) |
| 403 | Admins only | [ErrorResponse](#errorresponse) |
| 404 | No such project, or not one of yours | [ErrorResponse](#errorresponse) |
| 409 | Not allowed from its current state | [ErrorResponse](#errorresponse) |
| 422 | Invalid input | [ErrorResponse](#errorresponse) |

### `POST /api/projects/{project_id}/complete`

**Complete a project** · **Access:** admin

Planning, active or paused becomes completed. Open tasks stay as they are; it can be reopened.

Path parameters:

| Name | Type | Required | Notes |
|---|---|---|---|
| `project_id` | integer | yes | Record id |

Responses:

| Status | Meaning | Body |
|---|---|---|
| 200 | Successful Response | [ProjectRead](#projectread) |
| 401 | Not signed in, or the session expired | [ErrorResponse](#errorresponse) |
| 403 | Admins only | [ErrorResponse](#errorresponse) |
| 404 | No such project, or not one of yours | [ErrorResponse](#errorresponse) |
| 409 | Not allowed from its current state | [ErrorResponse](#errorresponse) |
| 422 | Invalid input | [ErrorResponse](#errorresponse) |

### `POST /api/projects/{project_id}/reopen`

**Reopen a completed project** · **Access:** admin

Completed becomes active.

Path parameters:

| Name | Type | Required | Notes |
|---|---|---|---|
| `project_id` | integer | yes | Record id |

Responses:

| Status | Meaning | Body |
|---|---|---|
| 200 | Successful Response | [ProjectRead](#projectread) |
| 401 | Not signed in, or the session expired | [ErrorResponse](#errorresponse) |
| 403 | Admins only | [ErrorResponse](#errorresponse) |
| 404 | No such project, or not one of yours | [ErrorResponse](#errorresponse) |
| 409 | Not allowed from its current state | [ErrorResponse](#errorresponse) |
| 422 | Invalid input | [ErrorResponse](#errorresponse) |

### `POST /api/projects/{project_id}/archive`

**Archive a project** · **Access:** admin

Put a project away with who and when; it keeps its status. Until restored it leaves the lists and every count, gets no emails, is read-only for everyone and is 404 to employees. Its open AI plan is discarded.

Path parameters:

| Name | Type | Required | Notes |
|---|---|---|---|
| `project_id` | integer | yes | Record id |

Responses:

| Status | Meaning | Body |
|---|---|---|
| 200 | Successful Response | [ProjectRead](#projectread) |
| 401 | Not signed in, or the session expired | [ErrorResponse](#errorresponse) |
| 403 | Admins only | [ErrorResponse](#errorresponse) |
| 404 | No such project, or not one of yours | [ErrorResponse](#errorresponse) |
| 409 | Not allowed from its current state | [ErrorResponse](#errorresponse) |
| 422 | Invalid input | [ErrorResponse](#errorresponse) |

### `POST /api/projects/{project_id}/restore`

**Restore an archived project** · **Access:** admin

Back exactly as it was: same status and dates, nothing moves.

Path parameters:

| Name | Type | Required | Notes |
|---|---|---|---|
| `project_id` | integer | yes | Record id |

Responses:

| Status | Meaning | Body |
|---|---|---|
| 200 | Successful Response | [ProjectRead](#projectread) |
| 401 | Not signed in, or the session expired | [ErrorResponse](#errorresponse) |
| 403 | Admins only | [ErrorResponse](#errorresponse) |
| 404 | No such project, or not one of yours | [ErrorResponse](#errorresponse) |
| 409 | Not allowed from its current state | [ErrorResponse](#errorresponse) |
| 422 | Invalid input | [ErrorResponse](#errorresponse) |

## tasks

### `GET /api/projects/{project_id}/tasks`

**A project's tasks** · **Access:** signed in

404 for a missing project; an empty page for a project with no tasks.

Path parameters:

| Name | Type | Required | Notes |
|---|---|---|---|
| `project_id` | integer | yes | Record id |

Query parameters:

| Name | Type | Required | Notes |
|---|---|---|---|
| `status` | list of [TaskStatus](#taskstatus) | no | Repeat for several |
| `priority` | list of [TaskPriority](#taskpriority) | no | Repeat for several |
| `assignee_id` | integer or null | no |  |
| `unassigned` | boolean | no | default `false` |
| `q` | string or null | no | at most 100 characters; Words to find in the title or description |
| `overdue` | boolean | no | default `false` |
| `blocked` | boolean | no | default `false`; Only open tasks flagged as blocked |
| `ongoing` | boolean | no | default `false`; Only tasks of ongoing projects: not archived, paused or completed |
| `due_by` | date or null | no | Only tasks due on or before this date (undated ones excluded) |
| `sort` | [TaskSort](#tasksort) | no | default `"created_at"` |
| `order` | [SortOrder](#sortorder) or null | no |  |
| `limit` | integer | no | 1–100; default `50` |
| `offset` | integer | no | at least 0; default `0` |

Responses:

| Status | Meaning | Body |
|---|---|---|
| 200 | Successful Response | [Page_TaskRead_](#page_taskread_) |
| 401 | Not signed in, or the session expired | [ErrorResponse](#errorresponse) |
| 404 | No such task or project, or not a project of yours | [ErrorResponse](#errorresponse) |
| 422 | Invalid input | [ErrorResponse](#errorresponse) |

### `POST /api/projects/{project_id}/tasks`

**Add a task to a project** · **Access:** admin

The assignee, if given, must be an active employee.

Path parameters:

| Name | Type | Required | Notes |
|---|---|---|---|
| `project_id` | integer | yes | Record id |

Body (application/json, [TaskCreate](#taskcreate)):

| Field | Type | Required | Notes |
|---|---|---|---|
| `title` | string | yes | 1–200 characters |
| `description` | string or null | no | at most 5000 characters |
| `job_role` | string or null | no | 1–80 characters |
| `assignee_id` | integer or null | no |  |
| `status` | [TaskStatus](#taskstatus) | no | default `"todo"` |
| `priority` | [TaskPriority](#taskpriority) | no | default `"medium"` |
| `estimate_hours` | number | no | 0.5–80; in steps of 0.5; default `4`; Estimated hours, 0.5 to 80 |
| `due_date` | date or null | no |  |

Responses:

| Status | Meaning | Body |
|---|---|---|
| 201 | Successful Response | [TaskRead](#taskread) |
| 401 | Not signed in, or the session expired | [ErrorResponse](#errorresponse) |
| 403 | Admins only | [ErrorResponse](#errorresponse) |
| 404 | No such task or project, or not a project of yours | [ErrorResponse](#errorresponse) |
| 409 | The project is archived | [ErrorResponse](#errorresponse) |
| 422 | Invalid input | [ErrorResponse](#errorresponse) |

### `GET /api/tasks`

**Tasks across projects** · **Access:** signed in

Every task for admins (filter with `project_id`); an employee's own tasks for employees.

Query parameters:

| Name | Type | Required | Notes |
|---|---|---|---|
| `status` | list of [TaskStatus](#taskstatus) | no | Repeat for several |
| `priority` | list of [TaskPriority](#taskpriority) | no | Repeat for several |
| `assignee_id` | integer or null | no |  |
| `unassigned` | boolean | no | default `false` |
| `q` | string or null | no | at most 100 characters; Words to find in the title or description |
| `overdue` | boolean | no | default `false` |
| `blocked` | boolean | no | default `false`; Only open tasks flagged as blocked |
| `ongoing` | boolean | no | default `false`; Only tasks of ongoing projects: not archived, paused or completed |
| `due_by` | date or null | no | Only tasks due on or before this date (undated ones excluded) |
| `sort` | [TaskSort](#tasksort) | no | default `"created_at"` |
| `order` | [SortOrder](#sortorder) or null | no |  |
| `limit` | integer | no | 1–100; default `50` |
| `offset` | integer | no | at least 0; default `0` |
| `project_id` | integer or null | no |  |

Responses:

| Status | Meaning | Body |
|---|---|---|
| 200 | Successful Response | [Page_TaskRead_](#page_taskread_) |
| 401 | Not signed in, or the session expired | [ErrorResponse](#errorresponse) |
| 422 | Invalid input | [ErrorResponse](#errorresponse) |

### `GET /api/tasks/{task_id}`

**One task** · **Access:** signed in

Admins see any task; employees any of a project they are a member of.

Path parameters:

| Name | Type | Required | Notes |
|---|---|---|---|
| `task_id` | integer | yes | Record id |

Responses:

| Status | Meaning | Body |
|---|---|---|
| 200 | Successful Response | [TaskRead](#taskread) |
| 401 | Not signed in, or the session expired | [ErrorResponse](#errorresponse) |
| 404 | No such task or project, or not a project of yours | [ErrorResponse](#errorresponse) |
| 422 | Invalid input | [ErrorResponse](#errorresponse) |

### `PATCH /api/tasks/{task_id}`

**Edit a task or change its status** · **Access:** signed in

Completing a task records when; reopening clears it.

Path parameters:

| Name | Type | Required | Notes |
|---|---|---|---|
| `task_id` | integer | yes | Record id |

Body (application/json, [TaskUpdate](#taskupdate)):

| Field | Type | Required | Notes |
|---|---|---|---|
| `title` | string or null | no | 1–200 characters |
| `description` | string or null | no | at most 5000 characters |
| `job_role` | string or null | no | 1–80 characters |
| `assignee_id` | integer or null | no |  |
| `status` | [TaskStatus](#taskstatus) or null | no |  |
| `priority` | [TaskPriority](#taskpriority) or null | no |  |
| `estimate_hours` | number or null | no | 0.5–80; in steps of 0.5 |
| `due_date` | date or null | no |  |
| `blocked_reason` | string or null | no | 1–200 characters |

Responses:

| Status | Meaning | Body |
|---|---|---|
| 200 | Successful Response | [TaskRead](#taskread) |
| 401 | Not signed in, or the session expired | [ErrorResponse](#errorresponse) |
| 403 | Employees: only the status and blocked flag of their own tasks | [ErrorResponse](#errorresponse) |
| 404 | No such task or project, or not a project of yours | [ErrorResponse](#errorresponse) |
| 409 | The project is archived, or paused or completed (employees) | [ErrorResponse](#errorresponse) |
| 422 | Invalid input | [ErrorResponse](#errorresponse) |

### `DELETE /api/tasks/{task_id}`

**Delete a task** · **Access:** admin

Remove one task, with its comments and files.

Path parameters:

| Name | Type | Required | Notes |
|---|---|---|---|
| `task_id` | integer | yes | Record id |

Responses:

| Status | Meaning | Body |
|---|---|---|
| 204 | Successful Response | — |
| 401 | Not signed in, or the session expired | [ErrorResponse](#errorresponse) |
| 403 | Admins only | [ErrorResponse](#errorresponse) |
| 404 | No such task or project, or not a project of yours | [ErrorResponse](#errorresponse) |
| 409 | The project is archived | [ErrorResponse](#errorresponse) |
| 422 | Invalid input | [ErrorResponse](#errorresponse) |

### `PATCH /api/tasks/{task_id}/move`

**Move a card on the board** · **Access:** signed in

The card goes to the `status` column, right after `after_id` or, when null, at the top. A change of column changes the status, as an edit does; moving it to where it already is changes nothing.

Path parameters:

| Name | Type | Required | Notes |
|---|---|---|---|
| `task_id` | integer | yes | Record id |

Body (application/json, [TaskMove](#taskmove)):

| Field | Type | Required | Notes |
|---|---|---|---|
| `status` | [TaskStatus](#taskstatus) | yes |  |
| `after_id` | integer or null | yes | The task it follows in that column; null for the top of the column |

Responses:

| Status | Meaning | Body |
|---|---|---|
| 200 | Successful Response | [TaskRead](#taskread) |
| 401 | Not signed in, or the session expired | [ErrorResponse](#errorresponse) |
| 403 | Employees may only move their own cards | [ErrorResponse](#errorresponse) |
| 404 | No such task, or not in a project of yours | [ErrorResponse](#errorresponse) |
| 409 | `after_id` is no longer in that column; or the project is archived, or paused or completed (employees) | [ErrorResponse](#errorresponse) |
| 422 | Invalid input | [ErrorResponse](#errorresponse) |

## issues

### `GET /api/projects/{project_id}/issues`

**A project's issues** · **Access:** signed in

Newest first. Members see every issue of the project, not only their own.

Path parameters:

| Name | Type | Required | Notes |
|---|---|---|---|
| `project_id` | integer | yes | Record id |

Query parameters:

| Name | Type | Required | Notes |
|---|---|---|---|
| `status` | list of [IssueStatus](#issuestatus) | no | Repeat for several |
| `severity` | list of [IssueSeverity](#issueseverity) | no | Repeat for several |
| `assignee_id` | integer or null | no |  |
| `unassigned` | boolean | no | default `false` |
| `limit` | integer | no | 1–100; default `50` |
| `offset` | integer | no | at least 0; default `0` |

Responses:

| Status | Meaning | Body |
|---|---|---|
| 200 | Successful Response | [Page_IssueRead_](#page_issueread_) |
| 401 | Not signed in, or the session expired | [ErrorResponse](#errorresponse) |
| 404 | No such project, or not one of yours | [ErrorResponse](#errorresponse) |
| 422 | Invalid input | [ErrorResponse](#errorresponse) |

### `POST /api/projects/{project_id}/issues`

**Raise an issue** · **Access:** signed in

It starts open. The linked task, if any, must be in the same project; the assignee an active employee with a task in it.

Path parameters:

| Name | Type | Required | Notes |
|---|---|---|---|
| `project_id` | integer | yes | Record id |

Body (application/json, [IssueCreate](#issuecreate)):

| Field | Type | Required | Notes |
|---|---|---|---|
| `title` | string | yes | 1–200 characters |
| `description` | string or null | no | at most 5000 characters |
| `severity` | [IssueSeverity](#issueseverity) | no | default `"medium"` |
| `task_id` | integer or null | no |  |
| `assignee_id` | integer or null | no |  |

Responses:

| Status | Meaning | Body |
|---|---|---|
| 201 | Successful Response | [IssueRead](#issueread) |
| 401 | Not signed in, or the session expired | [ErrorResponse](#errorresponse) |
| 403 | An assignee sent by an employee | [ErrorResponse](#errorresponse) |
| 404 | No such project, or not one of yours | [ErrorResponse](#errorresponse) |
| 409 | The project is archived, or paused or completed (employees) | [ErrorResponse](#errorresponse) |
| 422 | Invalid input | [ErrorResponse](#errorresponse) |

### `GET /api/issues/{issue_id}`

**One issue** · **Access:** signed in

Admins see any issue; employees those of projects they are a member of.

Path parameters:

| Name | Type | Required | Notes |
|---|---|---|---|
| `issue_id` | integer | yes | Record id |

Responses:

| Status | Meaning | Body |
|---|---|---|
| 200 | Successful Response | [IssueRead](#issueread) |
| 401 | Not signed in, or the session expired | [ErrorResponse](#errorresponse) |
| 404 | No such issue, or not in a project of yours | [ErrorResponse](#errorresponse) |
| 422 | Invalid input | [ErrorResponse](#errorresponse) |

### `PATCH /api/issues/{issue_id}`

**Edit an issue** · **Access:** signed in

Partial update; only admins change the severity or the assignee.

Path parameters:

| Name | Type | Required | Notes |
|---|---|---|---|
| `issue_id` | integer | yes | Record id |

Body (application/json, [IssueUpdate](#issueupdate)):

| Field | Type | Required | Notes |
|---|---|---|---|
| `title` | string or null | no | 1–200 characters |
| `description` | string or null | no | at most 5000 characters |
| `severity` | [IssueSeverity](#issueseverity) or null | no |  |
| `task_id` | integer or null | no |  |
| `assignee_id` | integer or null | no |  |

Responses:

| Status | Meaning | Body |
|---|---|---|
| 200 | Successful Response | [IssueRead](#issueread) |
| 401 | Not signed in, or the session expired | [ErrorResponse](#errorresponse) |
| 403 | Employees: only the title, description and task of an issue they raised | [ErrorResponse](#errorresponse) |
| 404 | No such issue, or not in a project of yours | [ErrorResponse](#errorresponse) |
| 409 | The project is archived, or paused or completed (employees) | [ErrorResponse](#errorresponse) |
| 422 | Invalid input | [ErrorResponse](#errorresponse) |

### `POST /api/issues/{issue_id}/status`

**Move an issue to another status** · **Access:** signed in

Only to one of its `next_statuses`. A resolved or closed issue moved to open is reopened.

Path parameters:

| Name | Type | Required | Notes |
|---|---|---|---|
| `issue_id` | integer | yes | Record id |

Body (application/json, [IssueStatusChange](#issuestatuschange)):

| Field | Type | Required | Notes |
|---|---|---|---|
| `status` | [IssueStatus](#issuestatus) | yes |  |

Responses:

| Status | Meaning | Body |
|---|---|---|
| 200 | Successful Response | [IssueRead](#issueread) |
| 401 | Not signed in, or the session expired | [ErrorResponse](#errorresponse) |
| 403 | Employees: only the reporter and the assignee | [ErrorResponse](#errorresponse) |
| 404 | No such issue, or not in a project of yours | [ErrorResponse](#errorresponse) |
| 409 | Not one of its `next_statuses`. The project is archived, or paused or completed (employees) | [ErrorResponse](#errorresponse) |
| 422 | Invalid input | [ErrorResponse](#errorresponse) |

### `GET /api/issues/{issue_id}/activity`

**An issue's history** · **Access:** signed in

One row per change, newest first.

Path parameters:

| Name | Type | Required | Notes |
|---|---|---|---|
| `issue_id` | integer | yes | Record id |

Query parameters:

| Name | Type | Required | Notes |
|---|---|---|---|
| `limit` | integer | no | 1–100; default `50`; Page size, 1–100 |
| `offset` | integer | no | at least 0; default `0`; How many items to skip |

Responses:

| Status | Meaning | Body |
|---|---|---|
| 200 | Successful Response | [Page_IssueEventRead_](#page_issueeventread_) |
| 401 | Not signed in, or the session expired | [ErrorResponse](#errorresponse) |
| 404 | No such issue, or not in a project of yours | [ErrorResponse](#errorresponse) |
| 422 | Invalid input | [ErrorResponse](#errorresponse) |

## comments

### `GET /api/tasks/{task_id}/comments`

**A task's comments** · **Access:** signed in

Newest first.

Path parameters:

| Name | Type | Required | Notes |
|---|---|---|---|
| `task_id` | integer | yes | Record id |

Query parameters:

| Name | Type | Required | Notes |
|---|---|---|---|
| `limit` | integer | no | 1–100; default `50`; Page size, 1–100 |
| `offset` | integer | no | at least 0; default `0`; How many items to skip |

Responses:

| Status | Meaning | Body |
|---|---|---|
| 200 | Successful Response | [Page_CommentRead_](#page_commentread_) |
| 401 | Not signed in, or the session expired | [ErrorResponse](#errorresponse) |
| 404 | No such task, or not in a project of yours | [ErrorResponse](#errorresponse) |
| 422 | Invalid input | [ErrorResponse](#errorresponse) |

### `POST /api/tasks/{task_id}/comments`

**Comment on a task** · **Access:** signed in

`@Full Name` notifies that member of the project in the app; other names are plain text.

Path parameters:

| Name | Type | Required | Notes |
|---|---|---|---|
| `task_id` | integer | yes | Record id |

Body (application/json, [CommentCreate](#commentcreate)):

| Field | Type | Required | Notes |
|---|---|---|---|
| `body` | string | yes | 1–2000 characters; Plain text; `@Full Name` mentions a project member |

Responses:

| Status | Meaning | Body |
|---|---|---|
| 201 | Successful Response | [CommentRead](#commentread) |
| 401 | Not signed in, or the session expired | [ErrorResponse](#errorresponse) |
| 404 | No such task, or not in a project of yours | [ErrorResponse](#errorresponse) |
| 409 | The project is archived, or paused or completed (employees) | [ErrorResponse](#errorresponse) |
| 422 | Invalid input | [ErrorResponse](#errorresponse) |

### `GET /api/issues/{issue_id}/comments`

**An issue's comments** · **Access:** signed in

Newest first.

Path parameters:

| Name | Type | Required | Notes |
|---|---|---|---|
| `issue_id` | integer | yes | Record id |

Query parameters:

| Name | Type | Required | Notes |
|---|---|---|---|
| `limit` | integer | no | 1–100; default `50`; Page size, 1–100 |
| `offset` | integer | no | at least 0; default `0`; How many items to skip |

Responses:

| Status | Meaning | Body |
|---|---|---|
| 200 | Successful Response | [Page_CommentRead_](#page_commentread_) |
| 401 | Not signed in, or the session expired | [ErrorResponse](#errorresponse) |
| 404 | No such issue, or not in a project of yours | [ErrorResponse](#errorresponse) |
| 422 | Invalid input | [ErrorResponse](#errorresponse) |

### `POST /api/issues/{issue_id}/comments`

**Comment on an issue** · **Access:** signed in

As on a task; the issue's activity also says that someone commented.

Path parameters:

| Name | Type | Required | Notes |
|---|---|---|---|
| `issue_id` | integer | yes | Record id |

Body (application/json, [CommentCreate](#commentcreate)):

| Field | Type | Required | Notes |
|---|---|---|---|
| `body` | string | yes | 1–2000 characters; Plain text; `@Full Name` mentions a project member |

Responses:

| Status | Meaning | Body |
|---|---|---|
| 201 | Successful Response | [CommentRead](#commentread) |
| 401 | Not signed in, or the session expired | [ErrorResponse](#errorresponse) |
| 404 | No such issue, or not in a project of yours | [ErrorResponse](#errorresponse) |
| 409 | The project is archived, or paused or completed (employees) | [ErrorResponse](#errorresponse) |
| 422 | Invalid input | [ErrorResponse](#errorresponse) |

### `DELETE /api/comments/{comment_id}`

**Delete a comment** · **Access:** signed in

Your own, on a task or an issue; admins may delete any.

Path parameters:

| Name | Type | Required | Notes |
|---|---|---|---|
| `comment_id` | integer | yes | Record id |

Responses:

| Status | Meaning | Body |
|---|---|---|
| 204 | Successful Response | — |
| 401 | Not signed in, or the session expired | [ErrorResponse](#errorresponse) |
| 403 | Someone else's comment (employees) | [ErrorResponse](#errorresponse) |
| 404 | No such comment, or not in a project of yours | [ErrorResponse](#errorresponse) |
| 409 | The project is archived, or paused or completed (employees) | [ErrorResponse](#errorresponse) |
| 422 | Invalid input | [ErrorResponse](#errorresponse) |

## attachments

### `GET /api/tasks/{task_id}/attachments`

**A task's files** · **Access:** signed in

Newest first, at most 20.

Path parameters:

| Name | Type | Required | Notes |
|---|---|---|---|
| `task_id` | integer | yes | Record id |

Responses:

| Status | Meaning | Body |
|---|---|---|
| 200 | Successful Response | list of [AttachmentRead](#attachmentread) |
| 401 | Not signed in, or the session expired | [ErrorResponse](#errorresponse) |
| 404 | No such task, or not in a project of yours | [ErrorResponse](#errorresponse) |
| 422 | Invalid input | [ErrorResponse](#errorresponse) |

### `POST /api/tasks/{task_id}/attachments`

**Add a file to a task** · **Access:** signed in

The type is read from the bytes, and the name's extension must match it.

Path parameters:

| Name | Type | Required | Notes |
|---|---|---|---|
| `task_id` | integer | yes | Record id |

Body (multipart/form-data, [Body_add_task_file](#body_add_task_file)):

| Field | Type | Required | Notes |
|---|---|---|---|
| `file` | binary | yes | A PNG, JPEG, GIF or WebP image or a PDF, up to 10 MB |

Responses:

| Status | Meaning | Body |
|---|---|---|
| 201 | Successful Response | [AttachmentRead](#attachmentread) |
| 401 | Not signed in, or the session expired | [ErrorResponse](#errorresponse) |
| 403 | Employees may only add files to their own tasks | [ErrorResponse](#errorresponse) |
| 404 | No such task, or not in a project of yours | [ErrorResponse](#errorresponse) |
| 409 | It already has 20 files; or the project is archived, or paused or completed (employees) | [ErrorResponse](#errorresponse) |
| 413 | Over 10 MB | [ErrorResponse](#errorresponse) |
| 415 | Not a PNG, JPEG, GIF or WebP image or a PDF, or its name says something else | [ErrorResponse](#errorresponse) |
| 422 | Invalid input | [ErrorResponse](#errorresponse) |

### `GET /api/projects/{project_id}/attachments`

**A project's own files** · **Access:** signed in

Newest first, at most 20; its tasks' files are listed with each task.

Path parameters:

| Name | Type | Required | Notes |
|---|---|---|---|
| `project_id` | integer | yes | Record id |

Responses:

| Status | Meaning | Body |
|---|---|---|
| 200 | Successful Response | list of [AttachmentRead](#attachmentread) |
| 401 | Not signed in, or the session expired | [ErrorResponse](#errorresponse) |
| 404 | No such project, or not one of yours | [ErrorResponse](#errorresponse) |
| 422 | Invalid input | [ErrorResponse](#errorresponse) |

### `POST /api/projects/{project_id}/attachments`

**Add a file to a project** · **Access:** signed in

As on a task, but any member may.

Path parameters:

| Name | Type | Required | Notes |
|---|---|---|---|
| `project_id` | integer | yes | Record id |

Body (multipart/form-data, [Body_add_project_file](#body_add_project_file)):

| Field | Type | Required | Notes |
|---|---|---|---|
| `file` | binary | yes | A PNG, JPEG, GIF or WebP image or a PDF, up to 10 MB |

Responses:

| Status | Meaning | Body |
|---|---|---|
| 201 | Successful Response | [AttachmentRead](#attachmentread) |
| 401 | Not signed in, or the session expired | [ErrorResponse](#errorresponse) |
| 404 | No such project, or not one of yours | [ErrorResponse](#errorresponse) |
| 409 | It already has 20 files; or the project is archived, or paused or completed (employees) | [ErrorResponse](#errorresponse) |
| 413 | Over 10 MB | [ErrorResponse](#errorresponse) |
| 415 | Not a PNG, JPEG, GIF or WebP image or a PDF, or its name says something else | [ErrorResponse](#errorresponse) |
| 422 | Invalid input | [ErrorResponse](#errorresponse) |

### `GET /api/attachments/{attachment_id}/file`

**Open or download a file** · **Access:** signed in

Images are sent to be shown in the page, PDFs as a download.

Path parameters:

| Name | Type | Required | Notes |
|---|---|---|---|
| `attachment_id` | integer | yes | Record id |

Responses:

| Status | Meaning | Body |
|---|---|---|
| 200 | The file, with the type found when it was uploaded | binary |
| 401 | Not signed in, or the session expired | [ErrorResponse](#errorresponse) |
| 404 | No such file, or not in a project of yours | [ErrorResponse](#errorresponse) |
| 422 | Invalid input | [ErrorResponse](#errorresponse) |

### `DELETE /api/attachments/{attachment_id}`

**Delete a file** · **Access:** signed in

One you uploaded; admins may delete any.

Path parameters:

| Name | Type | Required | Notes |
|---|---|---|---|
| `attachment_id` | integer | yes | Record id |

Responses:

| Status | Meaning | Body |
|---|---|---|
| 204 | Successful Response | — |
| 401 | Not signed in, or the session expired | [ErrorResponse](#errorresponse) |
| 403 | Someone else's file (employees) | [ErrorResponse](#errorresponse) |
| 404 | No such file, or not in a project of yours | [ErrorResponse](#errorresponse) |
| 409 | The project is archived, or paused or completed (employees) | [ErrorResponse](#errorresponse) |
| 422 | Invalid input | [ErrorResponse](#errorresponse) |

## me

### `GET /api/me/summary`

**My work** · **Access:** signed in

Your tasks across projects: overdue, due today, the next 7 days, later, recently done.

Responses:

| Status | Meaning | Body |
|---|---|---|
| 200 | Successful Response | [MyWorkSummary](#myworksummary) |
| 401 | Not signed in, or the session expired | [ErrorResponse](#errorresponse) |
| 422 | Invalid input | [ErrorResponse](#errorresponse) |

## notifications

### `GET /api/notifications`

**Your notifications** · **Access:** signed in

What you were told, newest first.

Query parameters:

| Name | Type | Required | Notes |
|---|---|---|---|
| `unread` | boolean | no | default `false`; Only the ones you haven't read |
| `limit` | integer | no | 1–100; default `50`; Page size, 1–100 |
| `offset` | integer | no | at least 0; default `0`; How many items to skip |

Responses:

| Status | Meaning | Body |
|---|---|---|
| 200 | Successful Response | [Page_NotificationRead_](#page_notificationread_) |
| 401 | Not signed in, or the session expired | [ErrorResponse](#errorresponse) |
| 422 | Invalid input | [ErrorResponse](#errorresponse) |

### `GET /api/notifications/unread-count`

**How many you haven't read** · **Access:** signed in

The number on the bell; the app asks every 30 seconds.

Responses:

| Status | Meaning | Body |
|---|---|---|
| 200 | Successful Response | [UnreadCount](#unreadcount) |
| 401 | Not signed in, or the session expired | [ErrorResponse](#errorresponse) |
| 422 | Invalid input | [ErrorResponse](#errorresponse) |

### `POST /api/notifications/{notification_id}/read`

**Mark one read** · **Access:** signed in

Marking it again changes nothing.

Path parameters:

| Name | Type | Required | Notes |
|---|---|---|---|
| `notification_id` | integer | yes | Record id |

Responses:

| Status | Meaning | Body |
|---|---|---|
| 204 | Successful Response | — |
| 401 | Not signed in, or the session expired | [ErrorResponse](#errorresponse) |
| 404 | No such notification, or not yours | [ErrorResponse](#errorresponse) |
| 422 | Invalid input | [ErrorResponse](#errorresponse) |

### `POST /api/notifications/read-all`

**Mark all your notifications read** · **Access:** signed in

Other people's are untouched.

Responses:

| Status | Meaning | Body |
|---|---|---|
| 204 | Successful Response | — |
| 401 | Not signed in, or the session expired | [ErrorResponse](#errorresponse) |
| 422 | Invalid input | [ErrorResponse](#errorresponse) |

## dashboard

### `GET /api/dashboard`

**Admin dashboard** · **Access:** admin

The brief's totals and the distribution of tasks across people, plus what needs attention, projects by health and this week's workload.

Responses:

| Status | Meaning | Body |
|---|---|---|
| 200 | Successful Response | [Dashboard](#dashboard) |
| 401 | Not signed in, or the session expired | [ErrorResponse](#errorresponse) |
| 403 | Admins only | [ErrorResponse](#errorresponse) |
| 422 | Invalid input | [ErrorResponse](#errorresponse) |

## ai plans

### `POST /api/projects/{project_id}/plans`

**Ask for a plan** · **Access:** admin

Queue a plan from a scope (the AI decides the steps, or the admin gives them) or from a meeting transcript. One open plan per project.

Path parameters:

| Name | Type | Required | Notes |
|---|---|---|---|
| `project_id` | integer | yes | Record id |

Body (application/json, [PlanCreate](#plancreate)):

| Field | Type | Required | Notes |
|---|---|---|---|
| `source` | [PlanSource](#plansource) | yes |  |
| `text` | string | yes | at least 1 characters |
| `steps` | list of string or null | no | at most 12 items |
| `meeting_date` | date or null | no |  |
| `team_ids` | list of integer or null | no | at most 500 items; at least 1 items |

Responses:

| Status | Meaning | Body |
|---|---|---|
| 202 | Successful Response | [PlanRead](#planread) |
| 401 | Not signed in, or the session expired | [ErrorResponse](#errorresponse) |
| 403 | Admins only | [ErrorResponse](#errorresponse) |
| 404 | No such plan or project | [ErrorResponse](#errorresponse) |
| 409 | The project has a plan in progress (its id in details), or is paused or completed | [ErrorResponse](#errorresponse) |
| 422 | Invalid input, or a rule it breaks | [ErrorResponse](#errorresponse) |
| 503 | AI planning isn't set up (no key) | [ErrorResponse](#errorresponse) |

### `GET /api/projects/{project_id}/plans`

**A project's plans** · **Access:** admin

Newest first: the screen looks for one queued, running or ready.

Path parameters:

| Name | Type | Required | Notes |
|---|---|---|---|
| `project_id` | integer | yes | Record id |

Responses:

| Status | Meaning | Body |
|---|---|---|
| 200 | Successful Response | list of [PlanRead](#planread) |
| 401 | Not signed in, or the session expired | [ErrorResponse](#errorresponse) |
| 403 | Admins only | [ErrorResponse](#errorresponse) |
| 404 | No such plan or project | [ErrorResponse](#errorresponse) |
| 422 | Invalid input | [ErrorResponse](#errorresponse) |

### `GET /api/plans/{plan_id}`

**One plan** · **Access:** admin

Status, progress and, once ready, the draft: steps, tasks with person, due date, reason and flags, and how far past the deadline it runs.

Path parameters:

| Name | Type | Required | Notes |
|---|---|---|---|
| `plan_id` | integer | yes | Record id |

Responses:

| Status | Meaning | Body |
|---|---|---|
| 200 | Successful Response | [PlanRead](#planread) |
| 401 | Not signed in, or the session expired | [ErrorResponse](#errorresponse) |
| 403 | Admins only | [ErrorResponse](#errorresponse) |
| 404 | No such plan or project | [ErrorResponse](#errorresponse) |
| 422 | Invalid input | [ErrorResponse](#errorresponse) |

### `DELETE /api/plans/{plan_id}`

**Discard a plan** · **Access:** admin

Discard a plan and its text (not once its tasks were created).

Path parameters:

| Name | Type | Required | Notes |
|---|---|---|---|
| `plan_id` | integer | yes | Record id |

Responses:

| Status | Meaning | Body |
|---|---|---|
| 204 | Successful Response | — |
| 401 | Not signed in, or the session expired | [ErrorResponse](#errorresponse) |
| 403 | Admins only | [ErrorResponse](#errorresponse) |
| 404 | No such plan or project | [ErrorResponse](#errorresponse) |
| 409 | Not in a state that allows this | [ErrorResponse](#errorresponse) |
| 422 | Invalid input | [ErrorResponse](#errorresponse) |

### `POST /api/plans/{plan_id}/allocate`

**Re-plan dates** · **Access:** admin

Save the admin's edits and place the draft again on the project and team as they are now. People and dates the admin changed are kept.

Path parameters:

| Name | Type | Required | Notes |
|---|---|---|---|
| `plan_id` | integer | yes | Record id |

Body (application/json, [DraftEdits](#draftedits)):

| Field | Type | Required | Notes |
|---|---|---|---|
| `tasks` | list of [DraftTaskEdit](#drafttaskedit) | yes | at most 40 items |

Responses:

| Status | Meaning | Body |
|---|---|---|
| 200 | Successful Response | [PlanRead](#planread) |
| 401 | Not signed in, or the session expired | [ErrorResponse](#errorresponse) |
| 403 | Admins only | [ErrorResponse](#errorresponse) |
| 404 | No such plan or project | [ErrorResponse](#errorresponse) |
| 409 | Not in a state that allows this | [ErrorResponse](#errorresponse) |
| 422 | Invalid input, or a rule it breaks | [ErrorResponse](#errorresponse) |

### `POST /api/plans/{plan_id}/apply`

**Create the tasks** · **Access:** admin

Create the ticked tasks as edited, all or none. The plan's text is deleted.

Path parameters:

| Name | Type | Required | Notes |
|---|---|---|---|
| `plan_id` | integer | yes | Record id |

Body (application/json, [DraftEdits](#draftedits)):

| Field | Type | Required | Notes |
|---|---|---|---|
| `tasks` | list of [DraftTaskEdit](#drafttaskedit) | yes | at most 40 items |

Responses:

| Status | Meaning | Body |
|---|---|---|
| 201 | Successful Response | [PlanApplied](#planapplied) |
| 401 | Not signed in, or the session expired | [ErrorResponse](#errorresponse) |
| 403 | Admins only | [ErrorResponse](#errorresponse) |
| 404 | No such plan or project | [ErrorResponse](#errorresponse) |
| 409 | Not in a state that allows this | [ErrorResponse](#errorresponse) |
| 422 | Invalid input, or a rule it breaks | [ErrorResponse](#errorresponse) |

### `POST /api/plans/{plan_id}/retry`

**Try again** · **Access:** admin

Queue a failed plan again with its stored text.

Path parameters:

| Name | Type | Required | Notes |
|---|---|---|---|
| `plan_id` | integer | yes | Record id |

Responses:

| Status | Meaning | Body |
|---|---|---|
| 202 | Successful Response | [PlanRead](#planread) |
| 401 | Not signed in, or the session expired | [ErrorResponse](#errorresponse) |
| 403 | Admins only | [ErrorResponse](#errorresponse) |
| 404 | No such plan or project | [ErrorResponse](#errorresponse) |
| 409 | Not in a state that allows this | [ErrorResponse](#errorresponse) |
| 422 | Invalid input | [ErrorResponse](#errorresponse) |
| 503 | No key | [ErrorResponse](#errorresponse) |

## Schemas

### AttachmentRead

A file as the API lists it; its bytes come from `GET /api/attachments/{id}/file`.

| Field | Type | Required | Notes |
|---|---|---|---|
| `id` | integer | yes |  |
| `filename` | string | yes |  |
| `content_type` | [FileType](#filetype) | yes |  |
| `size_bytes` | integer | yes |  |
| `uploaded_by` | [PersonRef](#personref) | yes |  |
| `created_at` | date-time | yes |  |

### Attention

What needs an admin now, across every project.

| Field | Type | Required | Notes |
|---|---|---|---|
| `overdue` | integer | yes | Open tasks past their due date |
| `blocked` | integer | yes | Open tasks their assignee has flagged as blocked |
| `unassigned` | integer | yes | Open tasks with nobody on them |
| `over_capacity` | integer | yes | People with more hours due this week than they have |

### Body_add_project_file

| Field | Type | Required | Notes |
|---|---|---|---|
| `file` | binary | yes | A PNG, JPEG, GIF or WebP image or a PDF, up to 10 MB |

### Body_add_task_file

| Field | Type | Required | Notes |
|---|---|---|---|
| `file` | binary | yes | A PNG, JPEG, GIF or WebP image or a PDF, up to 10 MB |

### BurnupPoint

One day: the hours of work on the project so far, and the hours done.

| Field | Type | Required | Notes |
|---|---|---|---|
| `date` | date | yes |  |
| `scope_hours` | number | yes | Estimates of the tasks created by the end of the day |
| `completed_hours` | number | yes | Estimates of the tasks completed by then |

### CommentCreate

A new comment on a task or an issue.

| Field | Type | Required | Notes |
|---|---|---|---|
| `body` | string | yes | 1–2000 characters; Plain text; `@Full Name` mentions a project member |

### CommentRead

A comment as the API shows it.

| Field | Type | Required | Notes |
|---|---|---|---|
| `id` | integer | yes |  |
| `author` | [PersonRef](#personref) | yes |  |
| `body` | string | yes |  |
| `created_at` | date-time | yes |  |

### Dashboard

Everything on the admin's Home, worked out with a handful of grouped queries.

| Field | Type | Required | Notes |
|---|---|---|---|
| `today` | date | yes |  |
| `totals` | [Totals](#totals) | yes |  |
| `attention` | [Attention](#attention) | yes |  |
| `projects` | list of [ProjectHealthRow](#projecthealthrow) | yes | The first 50 projects not completed: off track first, then at risk, then on track (all of them are sorted, then cut) |
| `projects_total` | integer | yes | How many projects are not completed, in all |
| `people` | list of [PersonLoad](#personload) | yes | Active employees, most loaded against their capacity first; then anyone else who holds tasks (deactivated, or now an admin), so every task is in a row |
| `unassigned` | [StatusCounts](#statuscounts) | yes | Tasks with nobody on them, by status |

### DraftEdits

Every task of the draft, edited: for Re-plan dates and for Create tasks.

| Field | Type | Required | Notes |
|---|---|---|---|
| `tasks` | list of [DraftTaskEdit](#drafttaskedit) | yes | at most 40 items |

### DraftFlag

Something on a task or step for the admin to look at.

| Field | Type | Required | Notes |
|---|---|---|---|
| `code` | string | yes |  |
| `message` | string | yes |  |
| `task_id` | integer or null | no |  |

### DraftStep

| Field | Type | Required | Notes |
|---|---|---|---|
| `name` | string | yes |  |
| `flags` | list of [DraftFlag](#draftflag) | no | default `[]` |

### DraftTask

A drafted task as the review shows it. Sources say where the person and date came from: `allocator`, `admin` (edited on the review) or `meeting` (said in it).

| Field | Type | Required | Notes |
|---|---|---|---|
| `step` | integer | yes |  |
| `title` | string | yes |  |
| `description` | string | yes |  |
| `job_role` | string | yes |  |
| `estimate_hours` | number | yes |  |
| `priority` | [TaskPriority](#taskpriority) | yes |  |
| `include` | boolean | yes |  |
| `flags` | list of [DraftFlag](#draftflag) | no | default `[]` |
| `assignee_id` | integer or null | no |  |
| `assignee_source` | string or null | no |  |
| `due_date` | date or null | no |  |
| `due_source` | string or null | no |  |
| `reason` | string or null | no |  |
| `quote` | string or null | no |  |
| `quote_time` | string or null | no |  |
| `candidates` | list of integer or null | no |  |
| `after` | list of integer | no | default `[]` |

### DraftTaskEdit

One task as the admin left it on the review, in the draft's order.

| Field | Type | Required | Notes |
|---|---|---|---|
| `title` | string | yes | 1–200 characters |
| `description` | string | no | at most 5000 characters; default `""` |
| `job_role` | string | yes | 1–80 characters |
| `estimate_hours` | number | yes | 0.5–80; in steps of 0.5; Estimated hours, 0.5 to 80 |
| `priority` | [TaskPriority](#taskpriority) | yes |  |
| `include` | boolean | yes |  |
| `assignee_id` | integer or null | no |  |
| `due_date` | date or null | no |  |

### ErrorBody

What went wrong, in words a person can read, and how to quote it to support.

| Field | Type | Required | Notes |
|---|---|---|---|
| `code` | string | yes |  |
| `message` | string | yes |  |
| `details` | any | no |  |
| `request_id` | string or null | no |  |

### ErrorResponse

`{"error": {...}}`: the one shape of every 4xx and 5xx answer.

| Field | Type | Required | Notes |
|---|---|---|---|
| `error` | [ErrorBody](#errorbody) | yes |  |

### FileType

What can be attached, as MIME types; told from a file's bytes (`file_checks.py`).

One of: `image/png`, `image/jpeg`, `image/gif`, `image/webp`, `application/pdf`.

### Health

How a project is doing: progress against time elapsed. Worked out when read, not stored.

One of: `on_track`, `at_risk`, `off_track`.

### InviteEmailRead

A pending person's newest invite email: waiting, sent, or failed and why.

| Field | Type | Required | Notes |
|---|---|---|---|
| `status` | one of `queued`, `sent`, `failed` | yes |  |
| `at` | date-time | yes | When it was queued, sent or given up on |
| `error` | string or null | yes | The mail server's reply or the reason, if it failed |

### InviteRead

How the person gets their one-time set-password link: in an email on its way (`email`), or a link to copy and send them (`link`).

| Field | Type | Required | Notes |
|---|---|---|---|
| `user` | [UserRead](#userread) | yes |  |
| `delivery` | one of `email`, `link` | yes |  |
| `invite_url` | string or null | yes | The link to copy; null when it is emailed |
| `expires_at` | date-time or null | yes | When the copied link expires; null when emailed |
| `link_hours` | integer | yes | How long a link works after it is made |

### InviteRequest

How to get the person their set-password link.

| Field | Type | Required | Notes |
|---|---|---|---|
| `send` | one of `email`, `link` or null | no | email (only for someone without a password, with email on) or a link to copy; left out: email when it can, else a link |

### IssueCreate

A new issue in a project. Only admins may send `assignee_id`.

| Field | Type | Required | Notes |
|---|---|---|---|
| `title` | string | yes | 1–200 characters |
| `description` | string or null | no | at most 5000 characters |
| `severity` | [IssueSeverity](#issueseverity) | no | default `"medium"` |
| `task_id` | integer or null | no |  |
| `assignee_id` | integer or null | no |  |

### IssueEventKind

What can happen to an issue; one row of its history each.

One of: `created`, `edited`, `linked`, `severity_changed`, `assigned`, `status_changed`, `reopened`, `commented`.

### IssueEventRead

One line of an issue's history. The values are as they read then: a status or severity, a person's name, or a task's title; null for none, and for kinds that have no value.

| Field | Type | Required | Notes |
|---|---|---|---|
| `id` | integer | yes |  |
| `kind` | [IssueEventKind](#issueeventkind) | yes |  |
| `actor` | [PersonRef](#personref) | yes |  |
| `from_value` | string or null | yes |  |
| `to_value` | string or null | yes |  |
| `created_at` | date-time | yes |  |

### IssueRead

An issue as the API shows it.

| Field | Type | Required | Notes |
|---|---|---|---|
| `id` | integer | yes |  |
| `project` | [ProjectRef](#projectref) | yes |  |
| `task` | [TaskRef](#taskref) or null | yes | The task it is about, if any |
| `title` | string | yes |  |
| `description` | string or null | yes |  |
| `reporter` | [PersonRef](#personref) | yes |  |
| `assignee` | [PersonRef](#personref) or null | yes |  |
| `severity` | [IssueSeverity](#issueseverity) | yes |  |
| `status` | [IssueStatus](#issuestatus) | yes |  |
| `next_statuses` | list of [IssueStatus](#issuestatus) | yes | Where it can move from here, for whoever may move it |
| `resolved_at` | date-time or null | yes | Kept once closed; cleared by reopening |
| `closed_at` | date-time or null | yes |  |
| `created_at` | date-time | yes |  |
| `updated_at` | date-time | yes |  |

### IssueSeverity

How bad an issue is, worst first.

One of: `critical`, `high`, `medium`, `low`.

### IssueStatus

Where an issue stands. Which move is allowed from which: `app/services/issues.py`.

One of: `open`, `in_progress`, `resolved`, `closed`.

### IssueStatusChange

Where to move an issue; only the statuses in its `next_statuses` are allowed.

| Field | Type | Required | Notes |
|---|---|---|---|
| `status` | [IssueStatus](#issuestatus) | yes |  |

### IssueUpdate

Partial update. Admins may send any field; the reporter `title`, `description` and `task_id`. The status changes through its own endpoint. Sending `task_id: null` removes the link, `assignee_id: null` leaves the issue with nobody.

| Field | Type | Required | Notes |
|---|---|---|---|
| `title` | string or null | no | 1–200 characters |
| `description` | string or null | no | at most 5000 characters |
| `severity` | [IssueSeverity](#issueseverity) or null | no |  |
| `task_id` | integer or null | no |  |
| `assignee_id` | integer or null | no |  |

### LoginRequest

Email and password. Any password length is accepted here: the check is the hash.

| Field | Type | Required | Notes |
|---|---|---|---|
| `email` | email | yes |  |
| `password` | string | yes | 1–200 characters |

### MyWorkCounts

The numbers on the attention strip.

| Field | Type | Required | Notes |
|---|---|---|---|
| `overdue` | integer | yes |  |
| `due_today` | integer | yes |  |
| `due_next_7_days` | integer | yes | Due tomorrow through a week from today |
| `blocked` | integer | yes | Open tasks flagged as blocked, whatever their due date |

### MyWorkGroups

Every open task is in exactly one of overdue, today, next 7 days, later and on hold.

| Field | Type | Required | Notes |
|---|---|---|---|
| `overdue` | [TaskGroup](#taskgroup) | yes | Most overdue first, then highest priority |
| `today` | [TaskGroup](#taskgroup) | yes | Highest priority first |
| `next_7_days` | [TaskGroup](#taskgroup) | yes | Soonest first, then highest priority |
| `later` | [TaskGroup](#taskgroup) | yes | Soonest first; tasks with no due date last |
| `on_hold` | [TaskGroup](#taskgroup) | yes | Open tasks of paused or completed projects, soonest due first; not counted |
| `recently_done` | [TaskGroup](#taskgroup) | yes | Completed in the last 7 days, newest first |

### MyWorkSummary

What needs the signed-in person, across every project they work on.

| Field | Type | Required | Notes |
|---|---|---|---|
| `today` | date | yes | The team's today, which the groups are based on |
| `counts` | [MyWorkCounts](#myworkcounts) | yes |  |
| `groups` | [MyWorkGroups](#myworkgroups) | yes |  |

### NotificationRead

One thing you were told. The text was saved when it happened; the ids are for linking, and opening one checks access as usual. Nothing about the project, task or issue as it is now is here, because you may no longer be able to see it.

| Field | Type | Required | Notes |
|---|---|---|---|
| `id` | integer | yes |  |
| `kind` | [UserNotificationKind](#usernotificationkind) | yes |  |
| `text` | string | yes |  |
| `actor` | [PersonRef](#personref) or null | yes |  |
| `project_id` | integer or null | yes |  |
| `task_id` | integer or null | yes |  |
| `issue_id` | integer or null | yes |  |
| `read_at` | date-time or null | yes |  |
| `created_at` | date-time | yes |  |

### OverviewPerson

Someone with tasks on the project.

| Field | Type | Required | Notes |
|---|---|---|---|
| `todo` | integer | yes |  |
| `in_progress` | integer | yes |  |
| `review` | integer | yes |  |
| `completed` | integer | yes |  |
| `id` | integer | yes |  |
| `name` | string | yes |  |
| `overdue` | integer | yes |  |

### Page_CommentRead_

| Field | Type | Required | Notes |
|---|---|---|---|
| `items` | list of [CommentRead](#commentread) | yes |  |
| `total` | integer | yes |  |
| `limit` | integer | yes |  |
| `offset` | integer | yes |  |

### Page_IssueEventRead_

| Field | Type | Required | Notes |
|---|---|---|---|
| `items` | list of [IssueEventRead](#issueeventread) | yes |  |
| `total` | integer | yes |  |
| `limit` | integer | yes |  |
| `offset` | integer | yes |  |

### Page_IssueRead_

| Field | Type | Required | Notes |
|---|---|---|---|
| `items` | list of [IssueRead](#issueread) | yes |  |
| `total` | integer | yes |  |
| `limit` | integer | yes |  |
| `offset` | integer | yes |  |

### Page_NotificationRead_

| Field | Type | Required | Notes |
|---|---|---|---|
| `items` | list of [NotificationRead](#notificationread) | yes |  |
| `total` | integer | yes |  |
| `limit` | integer | yes |  |
| `offset` | integer | yes |  |

### Page_ProjectRead_

| Field | Type | Required | Notes |
|---|---|---|---|
| `items` | list of [ProjectRead](#projectread) | yes |  |
| `total` | integer | yes |  |
| `limit` | integer | yes |  |
| `offset` | integer | yes |  |

### Page_TaskRead_

| Field | Type | Required | Notes |
|---|---|---|---|
| `items` | list of [TaskRead](#taskread) | yes |  |
| `total` | integer | yes |  |
| `limit` | integer | yes |  |
| `offset` | integer | yes |  |

### Page_UserWithWorkload_

| Field | Type | Required | Notes |
|---|---|---|---|
| `items` | list of [UserWithWorkload](#userwithworkload) | yes |  |
| `total` | integer | yes |  |
| `limit` | integer | yes |  |
| `offset` | integer | yes |  |

### PersonLoad

One person: this week's hours against capacity, and their tasks by status.

| Field | Type | Required | Notes |
|---|---|---|---|
| `todo` | integer | yes |  |
| `in_progress` | integer | yes |  |
| `review` | integer | yes |  |
| `completed` | integer | yes |  |
| `id` | integer | yes |  |
| `name` | string | yes |  |
| `job_role` | string or null | yes |  |
| `is_active` | boolean | yes |  |
| `is_employee` | boolean | yes | False for an admin who held tasks before |
| `weekly_capacity_hours` | integer | yes |  |
| `week_hours` | number | yes | Open work due by a week from today, overdue included |
| `overdue` | integer | yes |  |

### PersonRef

Just enough of a person to show their name.

| Field | Type | Required | Notes |
|---|---|---|---|
| `id` | integer | yes |  |
| `name` | string | yes |  |

### PlanApplied

What Create tasks made.

| Field | Type | Required | Notes |
|---|---|---|---|
| `created` | integer | yes |  |
| `task_ids` | list of integer | yes |  |

### PlanCall

One model call's cost: counts only.

| Field | Type | Required | Notes |
|---|---|---|---|
| `model` | string or null | no |  |
| `seconds` | number or null | no |  |
| `prompt_tokens` | integer or null | no |  |
| `answer_tokens` | integer or null | no |  |
| `finish_reason` | string or null | no |  |
| `usable` | boolean or null | no |  |

### PlanCreate

Ask for a plan: from a scope (`scope`: the AI decides the steps; `steps`: the admin gives them) or from a meeting transcript (`transcript`). Each rule names its own field.

| Field | Type | Required | Notes |
|---|---|---|---|
| `source` | [PlanSource](#plansource) | yes |  |
| `text` | string | yes | at least 1 characters |
| `steps` | list of string or null | no | at most 12 items |
| `meeting_date` | date or null | no |  |
| `team_ids` | list of integer or null | no | at most 500 items; at least 1 items |

### PlanDraft

| Field | Type | Required | Notes |
|---|---|---|---|
| `steps` | list of [DraftStep](#draftstep) | yes |  |
| `tasks` | list of [DraftTask](#drafttask) | yes |  |
| `notes` | list of string | no | default `[]` |
| `first_day` | date or null | no |  |
| `ends_on` | date or null | no |  |
| `overrun_working_days` | integer | no | default `0` |

### PlanError

Why a plan failed; the screen shows a sentence for each (`app/ai/plan_errors.py`).

One of: `invalid_answer`, `ai_quota`, `ai_unavailable`, `worker_restarted`, `internal_error`.

### PlanRead

A plan request and, once ready, its draft. The scope or transcript itself is never sent back; `has_text` says whether Try again can reuse it.

| Field | Type | Required | Notes |
|---|---|---|---|
| `id` | integer | yes |  |
| `project_id` | integer | yes |  |
| `status` | [PlanStatus](#planstatus) | yes |  |
| `source` | [PlanSource](#plansource) | yes |  |
| `steps` | list of string or null | yes |  |
| `team_ids` | list of integer or null | yes |  |
| `meeting_date` | date or null | yes |  |
| `parts_done` | integer | yes |  |
| `parts_total` | integer | yes |  |
| `model` | string or null | yes |  |
| `error` | [PlanError](#planerror) or null | yes |  |
| `error_message` | string or null | yes |  |
| `has_text` | boolean | yes |  |
| `draft` | [PlanDraft](#plandraft) or null | yes |  |
| `calls` | list of [PlanCall](#plancall) | yes |  |
| `created_at` | date-time | yes |  |
| `started_at` | date-time or null | yes |  |
| `finished_at` | date-time or null | yes |  |

### PlanSource

The three ways into AI planning.

One of: `scope`, `steps`, `transcript`.

### PlanStatus

Lifecycle of an AI plan request in the worker queue.

One of: `queued`, `running`, `ready`, `failed`, `applied`.

### ProjectCreate

A new project. The manager defaults to the admin creating it.

| Field | Type | Required | Notes |
|---|---|---|---|
| `name` | string | yes | 1–120 characters |
| `description` | string or null | no | at most 2000 characters |
| `start_date` | date | yes |  |
| `deadline` | date | yes |  |
| `manager_id` | integer or null | no |  |

### ProjectHealthRow

A project as the dashboard lists it: how it's doing and what's open.

| Field | Type | Required | Notes |
|---|---|---|---|
| `id` | integer | yes |  |
| `name` | string | yes |  |
| `status` | [ProjectStatus](#projectstatus) | yes |  |
| `deadline` | date | yes |  |
| `health` | [Health](#health) | yes |  |
| `progress_percent` | integer | yes |  |
| `time_elapsed_percent` | integer | yes |  |
| `open_tasks` | integer | yes |  |
| `overdue` | integer | yes |  |

### ProjectOverview

A project's own dashboard. Employees get the same view of just their own tasks.

| Field | Type | Required | Notes |
|---|---|---|---|
| `project` | [ProjectRead](#projectread) | yes |  |
| `people` | list of [OverviewPerson](#overviewperson) | yes | By name |
| `unassigned` | [StatusCounts](#statuscounts) | yes |  |
| `burnup` | list of [BurnupPoint](#burnuppoint) | yes | One point per day from the start to today; empty before the start |
| `due_soon` | list of [TaskRead](#taskread) | yes | Open tasks due today to a week out, at most 10 |
| `due_soon_total` | integer | yes | How many tasks are due in that time, in all |

### ProjectRead

A project with its manager and task counts.

| Field | Type | Required | Notes |
|---|---|---|---|
| `id` | integer | yes |  |
| `name` | string | yes |  |
| `description` | string or null | yes |  |
| `status` | [ProjectStatus](#projectstatus) | yes |  |
| `start_date` | date | yes |  |
| `deadline` | date | yes |  |
| `paused_at` | date-time or null | yes | When it was paused; null unless paused |
| `paused_on` | date or null | yes | The team's date it was paused on, which resume moves dates from |
| `manager` | [PersonRef](#personref) | yes |  |
| `archived_at` | date-time or null | yes | When it was archived; null unless archived |
| `archived_by` | [PersonRef](#personref) or null | yes | Who archived it; null unless archived |
| `stats` | [ProjectStats](#projectstats) | yes |  |
| `health` | [Health](#health) | yes | Progress against time elapsed; see docs/ARCHITECTURE.md |
| `time_elapsed_percent` | integer | yes | Share of start-to-deadline gone, from the server's date |
| `created_at` | date-time | yes |  |
| `updated_at` | date-time | yes |  |

### ProjectRef

Just enough of a project to show and link it, and its state: a task of a paused or completed project is never late, and its employee can't change it.

| Field | Type | Required | Notes |
|---|---|---|---|
| `id` | integer | yes |  |
| `name` | string | yes |  |
| `status` | [ProjectStatus](#projectstatus) | yes |  |

### ProjectResumed

A resumed project, and how far its open due dates and deadline moved.

| Field | Type | Required | Notes |
|---|---|---|---|
| `project` | [ProjectRead](#projectread) | yes |  |
| `moved_working_days` | integer | yes | Working days from the day it was paused up to, not including, today |
| `moved_tasks` | integer | yes | Open tasks with a due date, each moved that far |

### ProjectStats

Counts computed from the project's tasks when asked, never stored.

| Field | Type | Required | Notes |
|---|---|---|---|
| `total_tasks` | integer | yes |  |
| `todo` | integer | yes |  |
| `in_progress` | integer | yes |  |
| `review` | integer | yes |  |
| `completed` | integer | yes |  |
| `overdue` | integer | yes |  |
| `progress_percent` | integer | yes |  |

### ProjectStatus

Lifecycle of a project.

One of: `planning`, `active`, `paused`, `completed`.

### ProjectUpdate

Fields an admin may change; the status changes through pause, resume, complete and reopen.

| Field | Type | Required | Notes |
|---|---|---|---|
| `name` | string or null | no | 1–120 characters |
| `description` | string or null | no | at most 2000 characters |
| `start_date` | date or null | no |  |
| `deadline` | date or null | no |  |
| `manager_id` | integer or null | no |  |

### Role

What a person may do in the app.

One of: `admin`, `employee`.

### SetPasswordRequest

The token from an invite or reset link, and the new password (10+ characters).

| Field | Type | Required | Notes |
|---|---|---|---|
| `token` | string | yes | 16–200 characters |
| `password` | string | yes | 10–200 characters |

### SortOrder

Sort direction.

One of: `asc`, `desc`.

### StatusCounts

Tasks by status. Everything but completed is open work.

| Field | Type | Required | Notes |
|---|---|---|---|
| `todo` | integer | yes |  |
| `in_progress` | integer | yes |  |
| `review` | integer | yes |  |
| `completed` | integer | yes |  |

### TaskCreate

A new task in a project (admins only).

| Field | Type | Required | Notes |
|---|---|---|---|
| `title` | string | yes | 1–200 characters |
| `description` | string or null | no | at most 5000 characters |
| `job_role` | string or null | no | 1–80 characters |
| `assignee_id` | integer or null | no |  |
| `status` | [TaskStatus](#taskstatus) | no | default `"todo"` |
| `priority` | [TaskPriority](#taskpriority) | no | default `"medium"` |
| `estimate_hours` | number | no | 0.5–80; in steps of 0.5; default `4`; Estimated hours, 0.5 to 80 |
| `due_date` | date or null | no |  |

### TaskGroup

The first tasks of a group (at most 50) and how many there are in all.

| Field | Type | Required | Notes |
|---|---|---|---|
| `items` | list of [TaskRead](#taskread) | yes |  |
| `total` | integer | yes |  |

### TaskMove

Where a card goes on its project's board: a column, and the card right above it there.

| Field | Type | Required | Notes |
|---|---|---|---|
| `status` | [TaskStatus](#taskstatus) | yes |  |
| `after_id` | integer or null | yes | The task it follows in that column; null for the top of the column |

### TaskPriority

Task priority; sorted by meaning, not alphabetically.

One of: `low`, `medium`, `high`.

### TaskRead

A task as the API shows it; `is_overdue` uses the team's "today".

| Field | Type | Required | Notes |
|---|---|---|---|
| `id` | integer | yes |  |
| `project` | [ProjectRef](#projectref) | yes |  |
| `assignee` | [PersonRef](#personref) or null | yes |  |
| `title` | string | yes |  |
| `description` | string or null | yes |  |
| `job_role` | string or null | yes |  |
| `status` | [TaskStatus](#taskstatus) | yes |  |
| `position` | integer | yes | Place in its board column from the top; only the order counts, gaps are normal |
| `priority` | [TaskPriority](#taskpriority) | yes |  |
| `estimate_hours` | number | yes |  |
| `due_date` | date or null | yes |  |
| `due_in_days` | integer or null | yes | Days from the team's today to the due date; negative when late |
| `is_overdue` | boolean | yes |  |
| `blocked_reason` | string or null | yes | Why the assignee is stuck; null when not |
| `source` | [TaskSource](#tasksource) | yes |  |
| `completed_at` | date-time or null | yes |  |
| `created_at` | date-time | yes |  |
| `updated_at` | date-time | yes |  |

### TaskRef

Just enough of a task to show and link it.

| Field | Type | Required | Notes |
|---|---|---|---|
| `id` | integer | yes |  |
| `title` | string | yes |  |

### TaskSort

What a task list can be sorted by.

One of: `created_at`, `priority`, `due_date`, `attention`, `position`.

### TaskSource

Who created a task.

One of: `ai`, `manual`.

### TaskStatus

The brief's three statuses, and Review before Completed. Only Completed is finished work: everything else is open.

One of: `todo`, `in_progress`, `review`, `completed`.

### TaskUpdate

Partial update. Admins may send any field; employees `status` and `blocked_reason`. Sending `assignee_id: null` unassigns the task, `due_date: null` clears the date and `blocked_reason: null` clears the blocked flag. Completing a task clears the flag too.

| Field | Type | Required | Notes |
|---|---|---|---|
| `title` | string or null | no | 1–200 characters |
| `description` | string or null | no | at most 5000 characters |
| `job_role` | string or null | no | 1–80 characters |
| `assignee_id` | integer or null | no |  |
| `status` | [TaskStatus](#taskstatus) or null | no |  |
| `priority` | [TaskPriority](#taskpriority) or null | no |  |
| `estimate_hours` | number or null | no | 0.5–80; in steps of 0.5 |
| `due_date` | date or null | no |  |
| `blocked_reason` | string or null | no | 1–200 characters |

### Totals

The brief's totals: projects, tasks, and tasks by status.

| Field | Type | Required | Notes |
|---|---|---|---|
| `todo` | integer | yes |  |
| `in_progress` | integer | yes |  |
| `review` | integer | yes |  |
| `completed` | integer | yes |  |
| `projects` | integer | yes |  |
| `tasks` | integer | yes |  |

### UnreadCount

The number on the bell.

| Field | Type | Required | Notes |
|---|---|---|---|
| `unread` | integer | yes |  |

### UserCreate

A new person; they set their own password from the invite link.

| Field | Type | Required | Notes |
|---|---|---|---|
| `name` | string | yes | 1–100 characters |
| `email` | email | yes |  |
| `role` | [Role](#role) | no | default `"employee"` |
| `job_role` | string or null | no | 1–80 characters |
| `weekly_capacity_hours` | integer | no | 1–60; default `40` |

### UserNotificationKind

Every kind of in-app notification: what the bell can say (not emails).

One of: `task_assigned`, `status_changed`, `task_blocked`, `due_soon`, `overdue`, `late_untouched`, `mentioned`, `issue_raised`, `issue_assigned`, `issue_status_changed`.

### UserRead

A person as the API shows them; never includes hashes or tokens.

| Field | Type | Required | Notes |
|---|---|---|---|
| `id` | integer | yes |  |
| `name` | string | yes |  |
| `email` | string | yes |  |
| `role` | [Role](#role) | yes |  |
| `job_role` | string or null | yes |  |
| `weekly_capacity_hours` | integer | yes |  |
| `is_active` | boolean | yes |  |
| `has_password` | boolean | yes |  |
| `created_at` | date-time | yes |  |

### UserUpdate

Fields an admin may change; anything left out stays as it is.

| Field | Type | Required | Notes |
|---|---|---|---|
| `name` | string or null | no | 1–100 characters |
| `email` | email or null | no |  |
| `role` | [Role](#role) or null | no |  |
| `job_role` | string or null | no | 1–80 characters |
| `weekly_capacity_hours` | integer or null | no | 1–60 |
| `is_active` | boolean or null | no |  |

### UserWithWorkload

A person plus how loaded they are right now.

| Field | Type | Required | Notes |
|---|---|---|---|
| `id` | integer | yes |  |
| `name` | string | yes |  |
| `email` | string | yes |  |
| `role` | [Role](#role) | yes |  |
| `job_role` | string or null | yes |  |
| `weekly_capacity_hours` | integer | yes |  |
| `is_active` | boolean | yes |  |
| `has_password` | boolean | yes |  |
| `created_at` | date-time | yes |  |
| `open_tasks` | integer | yes |  |
| `open_hours` | number | yes |  |
| `overdue_tasks` | integer | yes |  |
| `week_hours` | number | yes | Open work due by a week from today, overdue included |
| `invite_email` | [InviteEmailRead](#inviteemailread) or null | no | For someone who hasn't set a password: their newest invite email, if any |
