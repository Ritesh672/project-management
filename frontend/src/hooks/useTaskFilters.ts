import { useSearchParams } from "react-router-dom";

import type { TaskFilters, TaskPriority, TaskSort, TaskStatus } from "../api/types";
import { PRIORITIES, STATUSES } from "../components/format";

const SORTS: TaskSort[] = ["attention", "created_at", "priority", "due_date"];
const DEFAULT_SORT: TaskSort = "attention"; // what needs doing next; left out of the URL
const MAX_PAGE = 100_000; // a hand-edited ?page=2e17 falls back to page 1

/** Every filter off (sort and view are kept): one list, so "Clear filters" can't miss one. */
export const NO_FILTERS: Partial<TaskFilters> = {
  status: [],
  priority: [],
  q: undefined,
  overdue: undefined,
  blocked: undefined,
  due_by: undefined,
  assignee_id: undefined,
  unassigned: undefined,
  ongoing: undefined,
};

/** Whether any filter is on, for "no tasks match these filters" versus "no tasks yet". */
export function isFiltered(filters: TaskFilters): boolean {
  return Object.keys(NO_FILTERS).some((key) => {
    const value = filters[key as keyof TaskFilters];
    return Array.isArray(value) ? value.length > 0 : Boolean(value);
  });
}

/** Some filters to set, or a function of the ones on now, for a choice that adds to them. */
export type TaskFilterChange = Partial<TaskFilters> | ((now: TaskFilters) => Partial<TaskFilters>);

/** Tasks (the table) is the default and stays out of the URL, so filter links keep working. */
export type ProjectView = "overview" | "table" | "board" | "issues";

/** The address bar now, not at the last render: a second quick click can come before the page has
 *  caught up with the first, and would undo it. */
const paramsNow = () => new URLSearchParams(window.location.search);

/** A hand-edited link can hold anything: unknown values are dropped rather than sent to the API. */
function read(params: URLSearchParams): TaskFilters {
  const sort = params.get("sort") as TaskSort | null;
  const assignee = Number(params.get("assignee_id"));
  const page = Number(params.get("page"));
  return {
    status: params.getAll("status").filter((s): s is TaskStatus => STATUSES.includes(s as TaskStatus)),
    priority: params.getAll("priority").filter((p): p is TaskPriority => PRIORITIES.includes(p as TaskPriority)),
    assignee_id: Number.isSafeInteger(assignee) && assignee > 0 ? assignee : undefined,
    unassigned: params.get("unassigned") === "true" || undefined,
    q: params.get("q") ?? undefined,
    overdue: params.get("overdue") === "true" || undefined,
    blocked: params.get("blocked") === "true" || undefined,
    ongoing: params.get("ongoing") === "true" || undefined,
    due_by: /^\d{4}-\d{2}-\d{2}$/.test(params.get("due_by") ?? "") ? params.get("due_by")! : undefined,
    sort: sort && SORTS.includes(sort) ? sort : DEFAULT_SORT,
    page: Number.isSafeInteger(page) && page > 1 && page <= MAX_PAGE ? page : 1,
  };
}

/**
 * Task filters live in the URL query string, so a filtered view can be bookmarked or sent as a
 * link, and Back/refresh keep it. This hook is the only place that reads or writes them; the
 * view (table or board) sits beside them and is kept when a filter changes.
 */
export function useTaskFilters(): [TaskFilters, (change: TaskFilterChange, view?: ProjectView) => void] {
  const [params, setParams] = useSearchParams();

  /** Changing a filter, search or sort starts again from page 1; `view` switches view as well. */
  const update = (change: TaskFilterChange, nextView?: ProjectView) => {
    const now = read(paramsNow());
    const merged = { ...now, page: 1, ...(typeof change === "function" ? change(now) : change) };
    const out = new URLSearchParams();
    const view = nextView ?? paramsNow().get("view");
    if (view === "board" || view === "overview") out.set("view", view);
    merged.status.forEach((s) => out.append("status", s));
    merged.priority.forEach((p) => out.append("priority", p));
    if (merged.assignee_id) out.set("assignee_id", String(merged.assignee_id));
    if (merged.unassigned) out.set("unassigned", "true");
    if (merged.q) out.set("q", merged.q);
    if (merged.overdue) out.set("overdue", "true");
    if (merged.blocked) out.set("blocked", "true");
    if (merged.ongoing) out.set("ongoing", "true");
    if (merged.due_by) out.set("due_by", merged.due_by);
    if (merged.sort !== DEFAULT_SORT) out.set("sort", merged.sort);
    if (merged.page && merged.page > 1 && view !== "board") out.set("page", String(merged.page));
    setParams(out, { replace: true });
  };

  return [read(params), update];
}

/** Overview, table, board or issues, in the URL (`?view=board`) next to the filters of the task views.
 *  Issues have filters of their own (useIssueFilters), so going there or back starts without any. */
export function useProjectView(): [ProjectView, (view: ProjectView) => void] {
  const [params, setParams] = useSearchParams();
  const raw = params.get("view");
  const view: ProjectView = raw === "board" || raw === "overview" || raw === "issues" ? raw : "table";
  const setView = (next: ProjectView) => {
    const now = paramsNow();
    const out = next === "issues" || now.get("view") === "issues" ? new URLSearchParams() : now;
    out.delete("page"); // the board has no pages, and the table starts again at the top
    if (next === "table") out.delete("view");
    else out.set("view", next);
    setParams(out); // a new history entry: Back returns to the other view
  };
  return [view, setView];
}
