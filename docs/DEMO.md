# The demo

One script through the whole app, phase 2 included: what to show, in order, and what to say at each
step. It doubles as the script for a screen recording, at 1280 px wide with the sidebar open. For a
short version, show steps 1, 4, 6, 8, 10, 11 and 12.

**Before you start**: the app with fresh demo data (`python -m app.cli seed-demo` and
`python -m app.cli seed-sample` on an empty database, or the Docker lines in the README), the
worker running if you will show email or a plan being drafted, and two browser windows, both visible:
one signed in as `meera@example.com` (admin), one private window for `asha@example.com` (employee).
The sample dates are relative to the day it was added, so add it on the day of the demo. For step 11,
have a small PDF ready, and a copy of it renamed so that it ends in .png.

## As the admin

**1. Home.** "This is the admin's home. The brief asked for totals and how tasks are spread across
employees: here are the projects and tasks, the split by status, and tasks by person. Above them is
what needs attention now: overdue, blocked, unassigned, and anyone over capacity this week. Each
number opens what is behind it: a task count opens exactly those tasks." Click *Overdue tasks*.

**2. A filtered list.** "Every filter, search and sort lives in the URL, so a link shows the same
list to anyone. This is the brief's search and filters: status, assignee, keyword, sort by creation
date or priority." Type *login* in the search box; open the sort menu; then empty the search box and
untick *Overdue only*.

**3. Projects.** Open *Projects*. "Each project shows its progress against the calendar: the bar is
work done by estimated hours, the marker is how much of the time has gone, and health comes from
the gap." Open *Website relaunch*.

**4. The board.** Switch to *Board* and drag *Set up analytics events* to *Review*. "It shows at once
and is saved behind it." Reload: it's still there. "If the server refuses, the card goes back and the
page says why. The *Move* button does the same without dragging, and a card's handle works from the
keyboard." Press *High*: only High priority cards stay. "Review is a real status: the work isn't
done, so it doesn't count as progress and can still be late." Press *High* again, then open *Overview* for the
burnup and who holds what.

**5. Add and assign a task.** On *Tasks*, press *Add task*. "Title, who does it, priority, due
date and an estimate. Only active employees can be assigned; a blank title or an estimate over 80
hours is refused, and the form says which field." Save it with Asha assigned.

**6. Plan with AI.** Open *Mobile app beta*, then *Plan with AI*. The sample leaves a plan waiting for
review, so the page shows that plan and not the form it came from. "It started from a description of
the scope; a meeting transcript works too. The model drafts tasks and hours; code assigns people by
role and free time and sets due dates on working days. The names and emails of people in the app are
swapped for stand-ins before anything is sent. Each task says why that person and that date. I can
change anything, untick tasks, and nothing is created until I press *Create*."

**7. Pause.** Back on *Website relaunch* (pausing *Mobile app beta* would discard its sample plan),
press *Pause*; a dialog says what will happen; confirm with *Pause project*. "When a project stops,
its tasks freeze for employees and stop counting as late. Resuming moves every open due date and the
deadline by the working days it was paused." Show the banner; press *Resume*. No working day has
passed, so nothing moves, and the page says so.

## As the employee

**8. The bell and comments.** Switch to Asha's window. Her bell counts what she hasn't read, and within
30 seconds that includes the task from step 5. Open the bell and press that notification: the task
opens with its comments beside it. Type `@`, pick Meera and add a comment. "Mentions reach only the
project's members, and the server decides who. Meera's bell now shows it, with no email: email is for
what can't wait, by one fixed rule." Close the task and press *See all notifications* in the bell:
"The history stays, read and unread, and only she can see it."

**9. My work, and blocked.** Open *My work*. "An employee lands on their own work across projects:
overdue, today, the next 7 days, later. Their lists hold only their own tasks; they can open a
colleague's task in a shared project to read it, and anything in another project is a 404." Move a task
to *In progress*. Then press *Flag blocked* on a High priority task and give a reason. "It shows as
blocked on the admin's Home and rings the manager's bell. Because it is High priority, with email on
they get an email too (in the demo inbox)."

**10. An issue.** Open *Website relaunch*, then *Issues*. "Problems are kept apart from tasks: anyone in
the project can report one, about a task or not." Open *Old blog links lead to a page not found* (it is
closed) and read the activity from the bottom up: raised, given to Ravi, resolved, reopened after a
comment, resolved again, closed. "Who did what, and when; it is never edited." Now open one of Asha's
tasks in this project, press *Raise issue*, give it a title and choose *Critical*. "Whoever raises it
says how bad it is; an admin decides who takes it." Press *Open the issue*. In Meera's window, open the
notification, press *Edit* and assign it to Ravi. Back in Asha's, reload and press *Resolve*. "Only the
moves that make sense are offered, and only to its reporter, its assignee and admins."

**11. Files.** In Asha's window, open *Website relaunch*, then *Overview*, and scroll to *Attachments*.
Press *launch-checklist.pdf*: it downloads. Press *Choose file* and pick the PDF renamed to .png: it is
refused, and the page says why. "The server reads the type from the file's bytes, and the name has to
agree." Pick the PDF under its real name: it joins the list, with *Delete* beside it, which Meera's file
doesn't have. "People delete the files they added; admins can delete any." In Meera's window, open the
task *Design the landing page* and press *landing-page-sketch.png* under *Attachments*: it opens in a
preview. "Everyone in the project can open a task's files; only its assignee and admins add them."

## Back as the admin

**12. Archive.** In Meera's window, open *Projects*, then *Archived*. "A finished project is put away, not
deleted." Open *Intranet refresh*: the banner says who archived it and when, and its tasks are
read-only. Press *Restore*: "It comes back exactly as it was: completed, with the same dates and
tasks." Press *Archive* and confirm to put it back. "While it's archived it is out of the active lists,
the counts and every email, and an employee who opens its link gets 'not found'."

## The code, if asked

**13.** Open the repository. "Routes, services, repositories, models: each rule is in one service
method, each query in one repository method. The database enforces the rules too, as constraints.
There are about nineteen hundred backend tests on PostgreSQL and four hundred browser checks; the API
reference in `docs/API.md` is generated from the app and a test keeps it current. The reasons
behind each choice are in `docs/DECISIONS.md`."

Good places to open: `backend/app/services/tasks.py` (the task rules and who may change what),
`backend/app/repositories/tasks.py` (search, filters and sort in SQL), `backend/app/models/task.py`
(the constraints), and `backend/tests/api/test_tasks.py` (the brief's cases, including a project
with no tasks).
