# A five-minute demo

What to show, in order, and what to say at each step. It doubles as the script for a screen
recording: about 30 seconds a step, at 1280 px wide, with the sidebar open.

**Before you start**: the app with fresh demo data (`python -m app.cli seed-demo` and
`python -m app.cli seed-sample` on an empty database, or the Docker lines in the README), the
worker running if you will show a plan being drafted, and two browser windows: one signed in as
`meera@example.com` (admin), one private window for `asha@example.com` (employee). The sample dates
are relative to today, so the "late" and "due soon" numbers are always current.

## As the admin

**1. Home.** "This is the admin's home. The brief asked for totals and how tasks are spread across
employees: here are the projects and tasks, the split by status, and tasks by person. Above them is
what needs attention now: overdue, blocked, unassigned, and anyone over capacity this week. Each
number is a link to exactly those tasks." Click *Overdue tasks*.

**2. A filtered list.** "Every filter, search and sort lives in the URL, so a link shows the same
list to anyone. This is the brief's search and filters: status, assignee, keyword, sort by creation
date or priority." Type *login* in the search box; open the sort menu; clear the filters.

**3. Projects.** Open *Projects*. "Each project shows its progress against the calendar: the bar is
work done by estimated hours, the marker is how much of the time has gone, and health comes from
the gap." Open *Website relaunch*.

**4. A project.** "Its details and its tasks, as a table or a board. Status changes in one click."
Change a task's status from the menu; switch to *Board* and drag a card to *Review*. "It shows at
once and is saved behind it: after a reload it's still there. If the server refuses, it goes back
and says why." Press *High*: all four columns narrow. Switch to *Overview* for the burnup and who
holds what.

**5. Add and assign a task.** Back on *Tasks*, press *Add task*. "Title, who does it, priority, due
date and an estimate. Only active employees can be assigned; a blank title or an estimate over 80
hours is refused, and the form says which field." Save it with Asha assigned.

**6. Plan with AI.** Open *Mobile app beta*, then *Plan with AI*. "An admin can describe the scope,
or upload a meeting transcript. The model drafts tasks and hours; code assigns people by role and
free time and sets due dates on working days. Names never reach the model." The sample leaves a
plan waiting for review: "Each task says why that person and that date. I can change anything,
untick tasks, and nothing is created until I press *Create*."

**7. Pause.** Back on *Website relaunch* (pausing *Mobile app beta* would discard its sample plan),
press *Pause*. "When a project stops, its tasks freeze for employees
and stop counting as late. Resuming moves every open due date and the deadline by the working days
it was paused." Show the banner; press *Resume*.

## As the employee

**8. The bell and My work.** Switch to Asha's window: her bell shows the task assigned in step 5
(within 30 seconds, or on returning to the window). Open it and press the notification: the task
opens with its comments beside it. Type `@`, pick Meera and add a comment. "Mentions reach only the
project's members, and the server decides who. Meera's bell now shows it, with no email: those are
kept for what can't wait." Close it and open *My work*. "An employee lands on their own work across
projects: overdue, today, the next 7 days, later. Their lists hold only their own tasks; they can
open a colleague's task in a shared project to read it, and anything in another project is a 404."
Move a task to *In progress*.

**9. Blocked.** Press *Flag blocked* on a High priority task, give a reason. "The task shows as blocked on the
admin's Home, and the manager is notified. Because it is High priority, with email on they get an
email too (in the demo inbox)."

**10. An issue.** Open one of Asha's tasks in *Website relaunch*, press *Raise issue*, give it a
title and choose *Critical*. "Anyone in the project can report a problem, about a task or not.
Whoever raises it says how bad it is; an admin decides who takes it." Press *Open the issue*. In Meera's window, open the notification,
press *Edit* and assign it to Ravi. Back in Asha's, reload and press *Resolve*. "Only the moves that
make sense are offered, and only to its reporter, its assignee and admins. The activity says who did
what and when." The project's *Issues* tab lists them all, with filters in the URL.

## The code, if asked

**11.** Open the repository. "Routes, services, repositories, models: each rule is in one service
method, each query in one repository method. The database enforces the rules too, as constraints.
There are about a thousand backend tests on PostgreSQL and two hundred browser checks; the API
reference in `docs/API.md` is generated from the app and a test keeps it current. The reasons
behind each choice are in `docs/DECISIONS.md`."

Good places to open: `backend/app/services/tasks.py` (the task rules and who may change what),
`backend/app/repositories/tasks.py` (search, filters and sort in SQL), `backend/app/models/task.py`
(the constraints), and `backend/tests/api/test_tasks.py` (the brief's cases, including a project
with no tasks).
