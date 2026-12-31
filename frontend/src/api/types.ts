// Mirrors the API's response schemas (backend/app/schemas). Keep the two in step.

export type Role = "admin" | "employee";

export type User = {
  id: number;
  name: string;
  email: string;
  role: Role;
  job_role: string | null;
  weekly_capacity_hours: number;
  is_active: boolean;
  has_password: boolean;
  created_at: string;
};

export type UserWithWorkload = User & {
  open_tasks: number;
  open_hours: number;
  overdue_tasks: number;
  /** Open work due by a week from today, overdue included: "this week" against capacity. */
  week_hours: number;
  /** For someone who hasn't set a password: their newest invite email, if any. */
  invite_email: InviteEmail | null;
};

export type InviteEmail = { status: "queued" | "sent" | "failed"; at: string; error: string | null };

/** How a person gets their set-password link: in an email on its way, or a link to copy. */
export type Invite = {
  user: User;
  delivery: "email" | "link";
  invite_url: string | null;
  expires_at: string | null;
  link_hours: number;
};

export type Page<T> = { items: T[]; total: number; limit: number; offset: number };

export type UserInput = {
  name: string;
  email: string;
  role: Role;
  job_role: string | null;
  weekly_capacity_hours: number;
};

export type PersonRef = { id: number; name: string };
/** A task's project; a paused or completed one's tasks are never late and frozen for employees. */
export type ProjectRef = { id: number; name: string; status: ProjectStatus };

export type ProjectStatus = "planning" | "active" | "paused" | "completed";

/** Progress against time elapsed, from the server: see docs/ARCHITECTURE.md. */
export type Health = "on_track" | "at_risk" | "off_track";

export type ProjectStats = {
  total_tasks: number;
  todo: number;
  in_progress: number;
  review: number;
  completed: number;
  overdue: number;
  progress_percent: number;
};

export type Project = {
  id: number;
  name: string;
  description: string | null;
  status: ProjectStatus;
  start_date: string;
  deadline: string;
  /** When it was paused (null unless paused), and the team's date of that, which resume moves dates from. */
  paused_at: string | null;
  paused_on: string | null;
  manager: PersonRef;
  /** When and by whom it was put away (both null unless archived): read-only until restored. */
  archived_at: string | null;
  archived_by: PersonRef | null;
  stats: ProjectStats;
  health: Health;
  /** Share of start-to-deadline gone, from the server's date. */
  time_elapsed_percent: number;
  created_at: string;
  updated_at: string;
};

/** POST /api/projects/{id}/resume: the project, and how far its open dates and deadline moved. */
export type ProjectResumed = { project: Project; moved_working_days: number; moved_tasks: number };

export type ProjectInput = {
  name: string;
  description: string | null;
  start_date: string;
  deadline: string;
  manager_id?: number | null;
};

/** Every status but `completed` is open work. */
export type TaskStatus = "todo" | "in_progress" | "review" | "completed";
export type TaskPriority = "low" | "medium" | "high";

export type Task = {
  id: number;
  project: ProjectRef;
  assignee: PersonRef | null;
  title: string;
  description: string | null;
  job_role: string | null;
  status: TaskStatus;
  priority: TaskPriority;
  estimate_hours: number;
  due_date: string | null;
  /** Days from the team's today to the due date (negative when late); null without a date. */
  due_in_days: number | null;
  is_overdue: boolean;
  /** Why the assignee is stuck; null when the task isn't blocked. */
  blocked_reason: string | null;
  source: "ai" | "manual";
  completed_at: string | null;
  created_at: string;
  updated_at: string;
};

export type TaskInput = {
  title: string;
  description: string | null;
  assignee_id: number | null;
  priority: TaskPriority;
  estimate_hours: number;
  due_date: string | null;
  status?: TaskStatus;
};

/** "attention" is open work first, soonest due first: the default in the app (not the API). */
export type TaskSort = "attention" | "created_at" | "priority" | "due_date";

export type TaskFilters = {
  status: TaskStatus[];
  priority: TaskPriority[];
  assignee_id?: number;
  unassigned?: boolean;
  q?: string;
  overdue?: boolean;
  blocked?: boolean;
  /** Only tasks of projects neither paused nor completed: Home's links set it, to open exactly their count. */
  ongoing?: boolean;
  /** Due on or before this date (YYYY-MM-DD); the workload's "this week" link sets it. */
  due_by?: string;
  sort: TaskSort;
  order?: "asc" | "desc";
  /** 1-based page in the UI; turned into offset/limit for the API. */
  page?: number;
};

/** A card goes to a column: right after another card, on top (null), or to the end of the whole column. */
export type CardMove = { task: Task; status: TaskStatus; afterId: number | null | "end" };

export type TaskGroup = { items: Task[]; total: number };

/** GET /api/me/summary: one person's tasks across projects, grouped by when they are due. */
export type MyWork = {
  today: string;
  counts: { overdue: number; due_today: number; due_next_7_days: number; blocked: number };
  groups: {
    overdue: TaskGroup;
    today: TaskGroup;
    next_7_days: TaskGroup;
    later: TaskGroup;
    /** Open tasks of paused or completed projects: not counted on the strip. */
    on_hold: TaskGroup;
    recently_done: TaskGroup;
  };
};

export type StatusCounts = Record<TaskStatus, number>;

/** GET /api/dashboard (admins): the admin's Home. */
export type Dashboard = {
  today: string;
  totals: StatusCounts & { projects: number; tasks: number };
  attention: { overdue: number; blocked: number; unassigned: number; over_capacity: number };
  projects: {
    id: number;
    name: string;
    status: ProjectStatus;
    deadline: string;
    health: Health;
    progress_percent: number;
    time_elapsed_percent: number;
    open_tasks: number;
    overdue: number;
  }[];
  /** How many projects are open in all; `projects` holds the 50 furthest behind. */
  projects_total: number;
  people: (StatusCounts & {
    id: number;
    name: string;
    job_role: string | null;
    /** false for someone deactivated, who still holds completed tasks */
    is_active: boolean;
    /** false for an admin who held tasks before becoming one */
    is_employee: boolean;
    weekly_capacity_hours: number;
    week_hours: number;
    overdue: number;
  })[];
  unassigned: StatusCounts;
};

export type BurnupPoint = { date: string; scope_hours: number; completed_hours: number };

/** GET /api/projects/{id}/overview: a project's own dashboard (employees: their part). */
export type ProjectOverview = {
  project: Project;
  people: (StatusCounts & { id: number; name: string; overdue: number })[];
  unassigned: StatusCounts;
  burnup: BurnupPoint[];
  due_soon: Task[];
  due_soon_total: number;
};

// ---------- issues ----------

export type IssueSeverity = "critical" | "high" | "medium" | "low";
export type IssueStatus = "open" | "in_progress" | "resolved" | "closed";
/** Just enough of a task to show and link it. */
export type TaskRef = { id: number; title: string };

export type Issue = {
  id: number;
  project: ProjectRef;
  task: TaskRef | null;
  title: string;
  description: string | null;
  reporter: PersonRef;
  assignee: PersonRef | null;
  severity: IssueSeverity;
  status: IssueStatus;
  /** Where it can go from here, for whoever may move it: it says nothing about who that is. */
  next_statuses: IssueStatus[];
  /** Kept once closed; cleared by reopening. */
  resolved_at: string | null;
  closed_at: string | null;
  created_at: string;
  updated_at: string;
};

export type IssueInput = {
  title: string;
  description: string | null;
  severity: IssueSeverity;
  task_id: number | null;
  /** Admins only. */
  assignee_id: number | null;
};

export type IssueFilters = {
  status: IssueStatus[];
  severity: IssueSeverity[];
  assignee_id?: number;
  unassigned?: boolean;
  /** 1-based page in the UI; turned into offset/limit for the API. */
  page?: number;
};

export type IssueEventKind =
  | "created"
  | "edited"
  | "linked"
  | "severity_changed"
  | "assigned"
  | "status_changed"
  | "reopened"
  | "commented";

/** One line of an issue's history. The values are as they read then: a status or severity, a
 *  person's name or a task's title. */
export type IssueEvent = {
  id: number;
  kind: IssueEventKind;
  actor: PersonRef;
  from_value: string | null;
  to_value: string | null;
  created_at: string;
};

// ---------- notifications and comments ----------

export type NotificationKind =
  | "task_assigned"
  | "status_changed"
  | "task_blocked"
  | "due_soon"
  | "overdue"
  | "late_untouched"
  | "mentioned"
  | "issue_raised"
  | "issue_assigned"
  | "issue_status_changed";

/** One thing the person was told. `text` is a whole sentence, saved when it happened. */
export type Notification = {
  id: number;
  kind: NotificationKind;
  text: string;
  /** Who caused it; null for the daily reminders. */
  actor: PersonRef | null;
  /** Null once the project or task has been deleted (or, for a whole AI plan, no single task). */
  project_id: number | null;
  task_id: number | null;
  /** Set when it's about an issue, a mention in one's comments included. */
  issue_id: number | null;
  read_at: string | null;
  created_at: string;
};

export type Comment = { id: number; author: PersonRef; body: string; created_at: string };

// ---------- AI plans ----------

export type PlanStatus = "queued" | "running" | "ready" | "failed" | "applied";
export type PlanSource = "scope" | "steps" | "transcript";
export type Source = "allocator" | "admin" | "meeting" | null;

export type DraftFlag = { code: string; message: string; task_id?: number | null };

export type DraftTask = {
  step: number;
  title: string;
  description: string;
  job_role: string;
  estimate_hours: number;
  priority: TaskPriority;
  include: boolean;
  flags: DraftFlag[];
  assignee_id: number | null;
  assignee_source: Source;
  due_date: string | null;
  due_source: Source;
  reason: string | null;
  quote: string | null;
  quote_time: string | null;
  candidates: number[] | null;
  after: number[]; // indexes of the tasks it waits for (a meeting said so)
};

export type PlanDraft = {
  steps: { name: string; flags: DraftFlag[] }[];
  tasks: DraftTask[];
  notes: string[];
  first_day: string | null;
  ends_on: string | null;
  overrun_working_days: number;
};

export type Plan = {
  id: number;
  project_id: number;
  status: PlanStatus;
  source: PlanSource;
  steps: string[] | null;
  team_ids: number[] | null;
  meeting_date: string | null;
  parts_done: number;
  parts_total: number;
  model: string | null;
  error: string | null;
  error_message: string | null;
  has_text: boolean;
  draft: PlanDraft | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
};

export type PlanInput = {
  source: PlanSource;
  text: string;
  steps?: string[] | null;
  meeting_date?: string | null;
  team_ids?: number[] | null;
};

/** One task as the admin leaves it on the review, in the draft's order. */
export type DraftTaskEdit = Pick<
  DraftTask,
  "title" | "description" | "job_role" | "estimate_hours" | "priority" | "include" | "assignee_id" | "due_date"
>;
