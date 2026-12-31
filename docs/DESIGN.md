# Design system

How TaskFlow looks and behaves. The `frontend` agent builds every screen from this file and the
`taskflow-ui` skill. Values here are the source of truth: `frontend/src/styles/tokens.css` implements
them, and `scripts/check_contrast.py` checks their contrast in the verify gate.

Status: specified in December 2026. T09 (M3) implemented the tokens, components, contrast check and
screenshot script and moved the existing screens onto them; T10 added Tabs and the Board, T11 the
AttentionStrip, DueDate and the Blocked pill with My work. M4 added HealthBadge, StatusBar, the
burnup chart, ChartPanel ("Show as table"), the admin's Home and a project's Overview tab. M11 (T34)
added the bell, the Notifications page and comments on the task panel. M13 (T40) added the Issues tab
and the issue page. M14 (T42) added attachments to the task panel and to a project's Overview.

## Direction: quiet canvas, loud status

TaskFlow is a work tool for a small team: project managers (admins) need to see what's slipping
across projects and rebalance people; employees need their own work in under a minute a day. So the
interface is calm and neutral, and **colour appears only where it means something**. A screen
should read in one glance: red is what needs you now, amber is what's coming, blue is moving,
purple is waiting for a review, green is done. Everything else is ink on paper.

What we took from the tools teams already like, and what we left:

| Tool | What works | What we take | What we leave |
|---|---|---|---|
| Monday | Vivid, solid status labels you can spot from across a room | Solid status pills; status colour shared by tables, boards and charts | Colour on everything: its own users complain that dashboards end up looking like a rainbow |
| Notion | One database, several views; calm, typographic pages | Table and Board views of the same tasks with the same filters; generous whitespace | Fully custom pages: TaskFlow's screens are fixed and opinionated |
| Linear | Dashboards built for one purpose and one audience; bars segmented by status per assignee; project health labels | Purpose-built dashboards per role; workload bars segmented by status; On track / At risk / Off track | Engineering-specific metrics (cycle time, triage) |
| Asana | Project dashboards that fill themselves (completed, overloaded people, burnup); every chart opens the tasks behind it | Auto-built project overview; a burnup chart; "every number is a door" | Custom chart builders: too much for a small team |

## Principles

1. **Colour means one thing.** Each status colour has a single meaning everywhere (below). The UI
   chrome is neutral; the brand colour is only for interaction (primary buttons, links, focus,
   selection). Priority is shown with an icon, not a colour, so the canvas stays quiet.
2. **Lead with attention.** Every home screen opens with the attention strip: overdue, blocked and
   due-this-week counts with the tasks behind them. It's the one loud element on the page.
3. **Every number is a door.** A count, a chart segment or a person's bar opens the task list
   filtered to exactly those tasks.
4. **One list, several views.** A project's tasks are a Table or a Board; both share the URL's
   filters and search. The table sorts; the board keeps the order people give it.
5. **Calm density.** Tables with tabular figures and hairlines; panels without shadows; shadows only
   on things that float (dialogs, menus). No identical card grid: each section is shaped by its content.

## Colour

All values pass WCAG AA (4.5:1 for text, 3:1 for UI and chart marks) on the surface they sit on.

**Neutrals and brand**

| Token | Hex | Use |
|---|---|---|
| `--canvas` | `#f5f6f8` | page background |
| `--surface` | `#ffffff` | panels, tables, dialogs |
| `--sunken` | `#edf0f4` | table header, hover, avatars, inputs' disabled state |
| `--line` | `#e2e6ec` | hairlines and dividers |
| `--line-strong` | `#848ea0` | input borders, chart axes (3.3:1 on panels, 3.05:1 on the page) |
| `--ink` | `#172033` | primary text (16.3:1) |
| `--ink-2` | `#475467` | secondary text (7.7:1) |
| `--ink-3` | `#5f6b7d` | hints, timestamps (5.0:1 on canvas) |
| `--brand` | `#0b6e8c` | primary buttons, links, focus ring, selected nav, unread count and dot (peacock; 5.8:1) |
| `--brand-strong` | `#095a73` | hover/pressed, text on `--brand-soft` |
| `--brand-soft` | `#e3f2f6` | selected rows and nav background |

**Status** — the only colours that carry meaning. Each has a solid fill (pills, Monday-style), a
soft fill with darker text (inline badges), and a chart mark.

| Meaning | Used for | Solid (white text) | Soft / text | Chart |
|---|---|---|---|---|
| Not started | Todo, an Open issue | `#5b6678` | `#edf0f4` / `#475467` | `#8a94a6` |
| Moving | In progress (tasks and issues) | `#2e62e8` | `#e7eefe` / `#1f4bc4` | `#2e62e8` |
| Being checked | Review (tasks only) | `#6b2a9c` | `#f0eaf5` / `#5a2285` | `#6b2a9c` |
| Done | Completed, On track, a Resolved issue | `#13854a` | `#e3f5ea` / `#0e6b38` | `#1f9d57` |
| Needs you now | Overdue, Blocked, a Critical issue until it is resolved or closed, Off track, over capacity, errors, Delete buttons, a plan's flags ("N need a look") | `#d4373d` | `#fdebec` / `#b4232a` | `#e5484d` |
| Coming up | Due today or within 3 days, At risk | `#f0a20f` (dark text `#3d2a00`) | `#fdf2dc` / `#875400` | `#c98a00` (`--soon-chart`: `#f0a20f` is 1.9:1 on a sunken track) |

Rules:
- A status colour never appears without its label or icon (colour-blind readers, printouts).
- A Closed issue has no status colour: `--ink-2` on `--surface` with a `--line-strong` edge. It is put
  away, which isn't always a success (it may never have been resolved).
- Chart palettes are checked for colour-blind separation: Done/In progress/Todo and On track/At
  risk/Off track both pass (worst adjacent ΔE 10.1, OKLab×100; target ≥ 8). Amber sits below 3:1 on
  white, so amber marks always carry a visible label.
- Review (T35) is a deep purple, not the usual violet: to people with deuteranopia a violet such as
  `#7c3aed` is nearly the In progress blue (ΔE 0.7). This one stays apart from every other status
  (worst pair 10.6, against Todo for tritanopia; 13.3 against In progress).
- No gradients, no tinted shadows, no decorative colour.

## Type

- **IBM Plex Sans**, self-hosted, weights 400, 500 and 600. One family: its open forms and clear
  figures read well in dense tables, and Plex has a matching Devanagari family if names in Hindi
  ever need it.
- Scale (px / line-height): 12/16 hints · 13/18 table and secondary · 14/20 body · 16/24 section
  titles · 20/28 page titles · 28/32 attention and stat figures.
- `font-variant-numeric: tabular-nums` in tables, counts and chart axes, so columns line up.
- Sentence case everywhere. No all-caps labels, no letter-spaced eyebrows above headings.

## Space, shape, motion

- Spacing on a 4 px grid: 4, 8, 12, 16, 24, 32, 48.
- Radius by role: 6 px controls, 10 px panels and dialogs, full round for pills and avatars.
- Elevation: none on panels (a hairline instead); one overlay shadow for dialogs and menus.
- Motion only answers an action (opening, expanding, saving): 150 ms ease-out. Nothing moves on
  its own. `prefers-reduced-motion` turns transitions off.

## Layout

```
┌──────────────┬───────────────────────────────────────────────────────┐
│ ◆ TaskFlow   │ Home                                  [Search]  [+ New]│
│              ├───────────────────────────────────────────────────────┤
│ ⌂ Home       │ ATTENTION STRIP  3 overdue · 1 blocked · 7 due this week│
│ ☑ My work    │ (counts in status colour, the tasks beneath)            │
│ ▦ Projects   │                                                       │
│ ☺ People     │ Totals: 6 projects  64 tasks  22 todo  18 in progress  │
│              │                                                       │
│ Projects     │ ┌ Projects ─────────────────┐ ┌ Workload this week ──┐ │
│  Website     │ │ Website  ▓▓▓▓▓░|░ 62%  ⚠  │ │ Asha ▓▓▓▓░░ 32/40 h   │ │
│  Mobile app  │ │ Mobile   ▓▓▓░░|░░ 40%  ✓  │ │ Ravi ▓▓▓▓▓▓▓ 46/40 h ! │ │
│              │ └───────────────────────────┘ └──────────────────────┘ │
│ Meera (admin)│                                                       │
└──────────────┴───────────────────────────────────────────────────────┘
```

- **Sidebar** (240 px, collapses to icons under 1024 px, becomes a drawer under 720 px): Home
  (admins), My work (employees), Projects, Tasks and People (admins), then the projects the person works on (hidden
  in the icon-only sidebar, where names can't fit). Controls are `--control-height` (36 px) on
  desktop and `--touch-target` (40 px) on phones; the phone bar is `--mobile-bar-height`.
  The bell sits at the top of the sidebar beside the app's name (under the mark when only icons
  show) and at the right of the phone bar, so every screen has it without a bar of its own.
- **Content** is left-aligned on a 12-column grid, max width 1280 px. Page title row: title on the
  left, the page's single primary action on the right.
- **Phones (390 px)** are a supported layout: tables keep their key columns and scroll inside their
  box; the board becomes one column per status, swiped. Tabs drop their icons, so a project's four fit.

## Screens

| Screen | Who | Leads with | Then |
|---|---|---|---|
| Home | admin | attention strip across all projects | the brief's totals; projects with health; workload and distribution across people |
| My work | employee | their overdue, blocked, due today, next 7 days | groups: Overdue, Today, Next 7 days, Later (folded when there's something sooner), Recently done (folded); one-click status; flag blocked with a reason |
| Projects | everyone | projects at risk first | name, pace bar, health, overdue count, deadline, manager |
| Project · Overview | everyone (own tasks for employees) | health and pace (the summary above every tab) | completed over time (burnup), people on the project by status, due in the next 7 days, the project's own attachments |
| Tasks | admin | whatever the link asked for | every task across projects, the same filters as a project plus Blocked only; where the dashboard's numbers lead |
| Project · Tasks / Board | everyone | the table: overdue first by default; the board: the order people gave the cards | table or board by status, the same filters |
| People | admin | people over capacity this week | workload bar against capacity, status split, overdue |
| Notifications | everyone | what they were told, newest first, with unread ones marked | All / Unread (`?unread=true`), 25 to a page, Mark all read |
| Project · Issues | everyone (every issue of the project) | the newest first, with severity and status | filters for status, severity and assignee; Raise issue |
| Issue (`/issues/12`) | everyone in the project | its status and the moves this person may make | severity, assignee, linked task and dates; the description; comments beside the activity |
| Project · Plan with AI | admin | the two ways in, as tabs: From a scope, From a meeting | progress while it runs; then the draft by step, each task with person, reason, due date and flags; Create N tasks |

### Issues (T40)

```
 Overview  Tasks  Board  Issues                                        [ Raise issue ]
 [Open|In progress|Resolved|Closed]  [Critical|High|Medium|Low]  [Anyone v]
 Issue                                     Severity       Assignee         Status
 Sign-up form loses what was typed         (!) Critical   AR Asha Rao      (In progress)
 Raised by Ravi Kumar, Dec 30, 2026 at 14:46   About "Build the login API"

 Issues in Website relaunch
 Sign-up form loses what was typed                                             [ Edit ]
 Raised by Ravi Kumar on Dec 30, 2026 at 14:46
 +-----------------------------------------------------------------------------------+
 | (In progress)   [ Back to open ] [ Resolve ] [ Close issue ]                       |
 | Severity (!) Critical   Assignee AR Asha Rao   Linked task Build the login API     |
 | Leave the form open for half an hour, then ...                                     |
 +-----------------------------------------------------------------------------------+
 +- Comments ----------------------------------+ +- Activity -------------------------+
 | the box, then the comments                  | | o Ravi Kumar moved it from ...      |
 +---------------------------------------------+ +------------------------------------+
```

- The tab is `?view=issues`, with its filters beside it in the URL (`status` and `severity` repeat;
  `assignee_id` or `unassigned=true`; `page`). Tasks and issues don't share filters, so going between
  them starts without any.
- Buttons say what they do and come from the issue's `next_statuses`: Start work, Resolve, Close
  issue, Reopen, Back to open. Only its reporter, its assignee and admins get them; others read
  who can change it. After a move focus goes to the status, since the buttons change with it.
- Edit is a dialog, so a severity or an assignee is never saved by an arrow key (see StatusPill): the
  reporter changes the title, description and linked task, admins also the severity and assignee.
  Only what the person changed is sent, so a colleague's change made meanwhile isn't undone.
- Raising asks for the severity; only admins see an assignee, chosen from the people with a task in
  the project. From a task (beside Delete or Flag blocked) the form opens over it with the task
  linked, and the task then says "Issue raised." with a link.
- Where the server would refuse, one sentence replaces the controls: archived (everyone), paused or
  completed (employees). A change that came too late gets a neutral note and the issue as it now
  stands; an issue that can't be opened says so with a way back. Neither is an error.
- Known difference: the task panel asks before a comment that wasn't added is lost, the issue page
  doesn't. It is a page, left by any link or by Back, and the app's router (`BrowserRouter`) can't
  hold a navigation; asking there would mean changing the router.

### Plan with AI (built in T18 and T19)

Only the selected tab's form shows; both are drawn here.

```
Website relaunch  ›  Plan with AI
 [ From a scope ]  [ From a meeting ]

 From a scope                         From a meeting
 What should it deliver?              Upload a transcript (.txt .vtt .srt) or paste it
 [                          ]         Meeting date [11 Jan 2027]
 Steps  (•) AI decides the steps      The transcript (cut small talk or anything
        ( ) I'll give the steps       private)  [                                   ]
        [1 Design   ] [+ step]        Team  Everyone (7) ▾
 Team   Everyone (7) ▾                [ Find the tasks ]
 [ Draft the plan ]

 Review
 9 tasks, ends Fri 22 Jan, 2 working days before the deadline         2 need a look
 Design
 [x] Landing page wireframes  Asha Rao ▾  Thu 14 Jan  6 h  Said in the meeting (12:04)
     "Asha will do the wireframes by Thursday"
 [x] Staging keys            Ravi Kumar ▾  Fri 15 Jan  2 h  ? One of 2 named Ravi: confirm
 [ ] Fix the Safari login     Meera S ▾     Mon 18 Jan  3 h  ⚠ Looks like "Login fails on Safari"
 [ Re-plan dates ]                                    [ Discard ]  [ Create 8 tasks ]
```

- The draft is grouped by step. Every field is editable in place; after changing a person or an
  estimate the dates are marked as out of date until Re-plan dates, which keeps the people and dates
  the admin set and saves the draft.
- Flags carry an icon and words, never colour alone. A task left out by default (quote not found,
  looks like an existing task) is unticked and says why on its row; their count sits by the heading
  as "N need a look". When a name several people share was said, the row shows who the allocator
  chose among them and asks the admin to confirm.
- The transcript box says what happens to it before sending: timing lines are tidied and the
  names of people in the app swapped for stand-ins; everything else goes as written.
- From a meeting, as built: an Upload a transcript button (the file is read in the browser into
  the box, where it can be edited; another kind of file, or one over 300,000 characters, is refused
  with what to do instead), the transcript box with its note and character count, the meeting date
  (today by default, never later), who can be assigned, and Find the tasks. A ready plan from a
  meeting with nothing agreed says "No agreed tasks found in this meeting".
- Built as drawn, with two changes: the two ways in are tabs in one panel (both forms stay
  mounted, so a pasted transcript survives a look at the other tab), and a task's description,
  job role and priority sit behind its
  Details toggle, so a row stays one line on a laptop. On a phone a row stacks: title, then
  person, then date and hours. The actions bar sticks to the bottom of the window.
- Flags use the warning icon in `--attention-text` with the message in `--ink-2`, so a draft full
  of notes doesn't read as an alarm; "N need a look" sits by the heading. The reason line is
  hidden when a flag already says the same thing.
- Order and the deadline (M6.1): a task that waits for others says "Waits for: A and B" (or "A, B and
  4 more") in the reason line's style. A ticked task dated after the project deadline shows "Due
  after the deadline (Fri 22 Jan)" as a flag, worked out from the row as it is edited, and counts
  toward "N need a look"; after an edit that affects dates the summary line is worked out from the
  rows too, until Re-plan dates.
- Notices: `.banner-done` (`--done-text` on `--done-soft`) after Create, `.banner-info`
  (`--brand-strong` on `--brand-soft`) on the project page while a plan is drafting or waiting.
- A quote shows under its task in the secondary text style with its time, so the admin can check it
  without opening the transcript.
- While it runs: progress ("Reading part 2 of 5") and a note that the admin can leave the page; the
  project page then shows "Plan ready to review". Failed: the reason in a sentence and Try again (the same plan, queued again with its stored text);
  once the text has been deleted (after 7 days), Start a new plan instead.
  Nothing found: "No agreed tasks found in this meeting" with Discard. No AI key: AI planning is off,
  with a link to adding tasks by hand.

### Invites by email (T20)

- With email on, Add person and New invite (for someone who hasn't set a password) end in a short
  dialog: "Invite on its way to asha@example.com. The link in it works once and expires 72 hours
  after it's sent." (the hours from the answer's `link_hours`) with Done and Copy a link instead,
  which shows the link dialog of today with one more line: "The emailed link no longer works."
  With email off, and always for Reset link, the link dialog as now.
- On the People list a person who hasn't set a password shows their invite email under their name
  in the secondary text style: "Invite queued", "Invite emailed 25 Dec, 17:40", or, in
  `--attention-text` with the warning icon, "Invite email failed: <reason>" next to New invite.
  Nothing when there is no email (email off, or a link was copied instead). Words and an icon,
  never colour alone.

### Emails (T20–T21)

One column, at most 600 px, system fonts, the brand colour only on links and the one button (inline
styles with hex values copied from the tokens: mail clients don't read CSS variables, and the
templates are outside the tokens check). Every email has a plain-text part that reads the same. The
subject says what to do or what changed ("2 tasks due by Friday", "Blocked: Fix the Safari login");
the first line says why the person is getting it; each task is one line (title, project, due date,
and for an escalation who has it and since when it hasn't moved); the footer says why they get it
("You get this because tasks in Website relaunch are assigned to you" / "because you manage
Website relaunch"). No tracking pixels, no images, no marketing.

## Components

Built in `frontend/src/components/ui/`, styled only with tokens.

- **StatusPill**: solid pill with label. For people allowed to change it, the pill is a button that
  opens the other statuses as pills beneath it (`StatusMenu`; arrow keys go between them, Enter picks,
  Escape closes). Not a native select: Chrome on Windows saves a select's value on the first arrow key.
- **HealthBadge**: icon + label (On track ✓, At risk ⚠, Off track ✕), soft fill. A paused or
  completed project shows "Paused" (pause icon) or "Completed" (check icon) in its place, neutral
  (`--sunken` fill, `--ink-2` text): on hold is a state, not an alarm (M7).
- **PriorityIcon**: three bars, filled by priority; label on hover and for screen readers.
- **PaceBar**: the signature component. A progress fill with a marker for how much of the project's
  time has passed; the gap between them is the health story. Fill colour follows health, and is
  neutral grey (`--ink-3`) while the project is paused or completed (M7).
- **AttentionStrip**: the loud row on home screens; each count is a button that narrows the page to
  the tasks behind it (kept in the URL). A count above zero takes its meaning's soft fill: red for
  overdue and blocked, amber for due today. Counts that are only information (the next 7 days) stay
  neutral, and zero is always quiet.
- **DueDate**: red with an icon when late ("2 days late" where there's room), amber with a clock from
  today to 3 days out ("Today", "Tomorrow"), plain otherwise, once done, or while its project is
  paused or completed. Days come from the server.
- **On hold** (M7): a paused or completed project's page opens with a neutral banner saying what
  that means; its tasks carry a small neutral "Paused" or "Project completed" label where an
  employee would otherwise change them. Pause and Complete confirm in a Dialog that says what will
  happen; Resume and Reopen act at once and a notice says what changed.
- **Archived** (T31): an admin archives a project from its page (Archive, between Edit and Delete)
  after a Dialog that says what happens: it leaves the lists, Home's counts and every email, turns
  read-only, nothing is deleted, and it can be restored. The page stays put and shows a neutral
  `.banner-hold` banner with who archived it and when, and Restore (focus moves to it, so the undo
  is one key away); Restore puts focus back on Archive and a notice says "Restored.". While
  archived the page hides everything the server would refuse (Plan with AI, Pause/Resume/Complete/
  Reopen, Edit, Add task, status menus, Move, the task form: tasks open read-only) and keeps
  Delete and a secondary Change manager (a dialog with only the manager, active admins, so an admin
  who leaves can hand the project over; it stays archived); health and the pace fill read
  "Archived" in neutral grey. "Archived" is never a status colour. The archive time reads like the
  page's dates, with the year ("Dec 30, 2026 at 14:46"). Projects has an Active / Archived switch
  (admins only, `?archived=true` in the URL; switching shows the skeleton, never the other list's
  rows); the Archived list shows who archived each project and when, latest first, and opens the
  project.
- **Bell** (T34): a button with the unread count on `--brand` (something to open, not an alarm, so
  never red; "99+" past 99), refreshed every 30 seconds and on coming back to the tab. It opens the
  latest ten in a floating panel, with Mark all read and See all notifications; Escape, tabbing out
  or a click elsewhere closes it.
- **NotificationList** (T34), in the bell and on the Notifications page: a neutral icon by kind, the
  sentence and when (a kind the page doesn't know gets a bell); an unread one is in medium weight with a
  brand dot, and "Unread" for screen readers. The row is a link that marks itself read and opens the
  issue, the task over its project (`?task=12`, dropped from the URL once open), or the project. With
  both deleted there is no link, only Mark read. A task that no longer opens gets a neutral note and a
  way back, not an error.
- **Task panel** (T34): a 920 px dialog with the task on the left (the admin's form, or read-only
  details) and its comments on the right; stacked on phones. An employee opening a colleague's task
  sees who has it and "Only Ravi Kumar or an admin can change this task.", with no Flag blocked.
  Opening it never focuses the comment box, and closing it with a comment typed but not added asks first.
- **Comments** (T34; on issues too since T40): the box, then comments newest first, ten at a time with
  Show older comments. Text is shown as written, never as HTML, and mentions aren't highlighted: only
  the server knows whom a comment told. Delete is on your own (admins: on any) and asks first. Where the
  server would refuse, a sentence replaces the box and Delete: archived (everyone), paused or completed
  (employees).
- **Attachments** (T42), under a task in its panel and last on a project's Overview: Choose file, what
  it takes, then the files newest first, each with a neutral icon, name, type, size, who added it and
  when. An image's name opens a preview (a Dialog; the image comes straight from the server, never
  larger than it is), a PDF's downloads it.
  - *Who.* Choose file is for a task's assignee and admins, and for every member on the project;
    Delete for who added the file and admins, and it asks first. Otherwise a sentence says why there
    is no button (not theirs, paused, completed, archived, or 20 files already) and the list stays.
  - *Uploading.* The button and a line say so, and it takes no second file meanwhile. Focus stays on
    it, or goes to the heading once the 20th file takes it away. Too large and empty are refused in
    the browser; every other refusal, of a delete too, is the server's own sentence after the file's
    name, in a red banner above the list until the next file is added or deleted or the list closes.
    Files are deleted one at a time. Closing the task during an upload asks first; the upload carries
    on, and opening the task again within five minutes shows a refusal, once.
  - Choose file is a real file input inside a label that looks like a button, so the keyboard and
    screen readers get the browser's own control.
- **IssueStatusPill** and **SeverityBadge** (T40): the status as a solid pill in the colours above;
  the severity as bars and a word, like priority. Critical has its own icon, and is red only while
  the issue is open or in progress.
- **Activity** (T40): an issue's history, newest first, one sentence a line ("Meera Rao assigned it to
  Asha Rao") with a neutral icon and the time, twenty at a time with Show older activity.
- **Mention list** (T34): typing `@`, or Mention, lists the project's other members under the box.
  Focus stays in the box; Up and Down move, Enter or a click writes `@Full Name`, Escape closes only
  the list, and a live region says how many match. People who share a name are one entry, since the
  server tells them all.
- **Blocked pill**: solid red with a no-entry icon wherever a blocked task appears; the reason is
  read out with it and shown in full on My work and in the task.
- **StatTile**: number + label, a link; no icons-in-circles, no gradient.
- **DataTable**: sticky header on `--sunken`, hairline rows, tabular figures, row hover, key columns
  kept on phones.
- **Board** (T37): four columns by status, in the order work moves, on sunken lanes. A heading counts
  the whole column under the filters. Cards show title, the Blocked pill, assignee initials,
  priority and due date, and keep the order people give them.
  - *Dragging.* A card someone may move has a six-dot handle, and can be dragged by the mouse from
    anywhere on it, or on a phone by holding a finger on it for a quarter second (a swipe still
    scrolls). A copy follows the pointer with the overlay shadow while the card itself, faded, shows
    where it will land. Beside the board, or with Escape, it goes back. Lists that reload meanwhile
    wait for the drop.
  - *Keyboard.* On the handle, Space or Enter picks the card up (a brand ring), the arrow keys carry
    it one place or one column at a time, Space or Enter drops it, Escape or leaving puts it back.
    Focus stays on the card, and each step is said: "Review, 2 of 4".
  - *Saving.* A drop, or a choice from Move, shows at once. They are saved one after another, in the
    order they were made, so the last one wins. A refused one goes back with a red banner that says why,
    offline too, and the board then reloads. Each refusal has its own banner, until the next card is
    picked up or sent with Move.
  - *Move* on each card opens the other statuses as pills (arrow keys go between them, Escape
    closes) and puts the card at the end of that column. Focus follows it to the new column, or stays
    on the old one if a filter hides the new one, and the move is announced once saved.
  - No handle and no Move on a colleague's card, for an employee while the project is paused or
    completed, or for anyone in an archived project.
  - A filtered board places a card after the one seen above it; at the top, it goes to the top of the
    whole column. A column over 100 cards shows the first 100, says so, and links to the table.
  - Columns are at least 200 px wide, then the board scrolls sideways in its own box; on phones the
    columns swipe, one at a time. With reduced motion a dropped card doesn't glide into place.
- **Filter bar**: search, status, priority (icons with their words; pick several), assignee (admins),
  Overdue only, Blocked only and, for tables, sort. The table and the board share it through the URL.
- **Avatar**: initials on `--sunken` (neutral, so people don't compete with status colours).
- **Dialog** (native `<dialog>`), **Tabs**, **SegmentedControl**, **EmptyState**, **Skeleton**
  (loading placeholders that match the final layout), **ErrorBanner**.
- **Charts** (hand-built: HTML bars, an SVG line chart): StatusBar (one stacked bar, counts on the
  segments, each segment a link except on phones, where a segment can be narrower than a finger and
  the row's name link and "Show as table" are the doors; segments have no minimum width, so lengths
  stay honest), workload (per person, this week's hours against capacity, using
  CapacityBar), tasks by person (a StatusBar per person, lengths comparable), Burnup (completed
  estimate hours vs total scope, by day, with the runway to the deadline). Hours and task counts
  are never mixed on one bar: workload is in hours, the split across people in tasks.

## Charts

- Pick the form by the job: a single number is a stat tile; part of a whole is one stacked bar;
  per person is horizontal bars; over time is a line. No pies with more than three parts, no 3D,
  never two y-axes.
- Status colours as above, in a fixed order (Done, Review, In progress, Todo). Stacked bars use the solid
  fills (they carry white counts) and the burnup the solid lines; the colour-blind check on Done,
  In progress and Todo passes (worst pair 18.3 ΔE for deuteranopia; 5.9 for the rare tritanopia, Todo against In
  progress, so every segment also carries its count, a 2 px gap and the legend). Todo is deliberately
  neutral (not started), so the check flags its low chroma by design; a segment's count is written
  on it (a count too narrow to read is hidden; the hover title, the bar's label and "Show as table"
  keep it); a legend whenever there are two or more series.
- 2 px surface gap between stacked segments; 4 px rounded data ends; gridlines in `--line`.
- Hover shows a tooltip; clicking a mark opens its tasks; every chart has a "Show as table" toggle.

## Accessibility floor

- WCAG AA contrast, checked from `tokens.css` by `scripts/check_contrast.py` in `verify.py`.
- Everything works with the keyboard; focus is a 2 px `--brand` ring with a 2 px offset.
- Touch targets at least 40 px on phones; nothing scrolls sideways at 390 px.
- Status is never colour alone; charts have a table view; reduced motion respected.

## Words

Sentence case; plain verbs; a button says what happens ("Add task", not "Submit"); the same action
keeps its name through a flow; errors say what happened and what to do; empty states say what to
do first. No internal jargon (milestone names, "escalation") in the UI.

## Dependencies

| Package | Why |
|---|---|
| `@fontsource/ibm-plex-sans` | self-hosted font files: the lab VM may not reach Google Fonts, and no third-party request per page |
| `lucide-react` | consistent, accessible icons; only the icons used are bundled |
| `@dnd-kit/core` | dragging by mouse and touch, scrolling at the edges and the card that follows the pointer; the browser's own drag and drop doesn't work with touch |

No CSS framework, component library or chart library: tokens plus about twenty small components are
less code to explain than a framework's configuration, and the charts are small enough to draw.

## Not in v1

Dark mode (the tokens are ready for it), custom dashboards, timeline (Gantt) view, an email log
screen and per-person email settings (Later in `docs/BACKLOG.md`).

## How new screens are made

1. The frontend agent sketches a new layout (wireframe or a screenshot of a rough build) and the
   owner signs it off before it's polished.
2. It builds with tokens only, covers loading, empty, error, long text and one/many states.
3. It screenshots every changed screen at 1280 × 800 and 390 × 800 (`e2e/shots.mjs`) and reviews
   them against the checklist in `.claude/skills/taskflow-ui/review-checklist.md`.
4. The reviewer and tester look at the same screenshots before APPROVE and PASS.

## Sources

Design research, December 2026:
- Monday community requests on status colours and rainbow dashboards (community.monday.com).
- Linear: dashboards best practices, Insights (bars segmented by status per assignee), project
  progress graphs (linear.app/now/dashboards-best-practices, linear.app/docs/insights).
- Notion: projects and tasks views (notion.com/help/guides/getting-started-with-projects-and-tasks).
- Asana: project dashboards and reporting (asana.com/resources/dashboards, asana.com/product/reporting).
- Chart method and colour checks: Anthropic's data-visualization guidance (status palettes,
  colour-blind separation, chart anatomy).
