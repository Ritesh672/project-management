import { X } from "lucide-react";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import { useMe } from "../api/auth";
import { useChangeStatus } from "../api/tasks";
import { useUser } from "../api/users";
import type { Task, TaskFilters, TaskPriority, TaskStatus, UserWithWorkload } from "../api/types";
import { useDebounced } from "../hooks/useDebounced";
import type { TaskFilterChange } from "../hooks/useTaskFilters";
import { ErrorBanner } from "./Feedback";
import { formatDate, PRIORITIES, STATUS_LABEL, STATUSES } from "./format";
import { frozenLabel, onHold } from "./projectState";
import { Avatar } from "./ui/Avatar";
import { BlockedPill } from "./ui/BlockedPill";
import { DueDate } from "./ui/DueDate";
import { PriorityIcon } from "./ui/PriorityIcon";
import { StatusMenu, StatusPill } from "./ui/StatusPill";

/** The brief's filters, search and sort, and priority. Values come from and go to the URL. */
export function TaskFilterBar({
  filters,
  onChange,
  people,
  sortable = true,
}: {
  filters: TaskFilters;
  onChange: (change: TaskFilterChange) => void;
  people?: UserWithWorkload[];
  /** The board has an order of its own, so it has no Sort. */
  sortable?: boolean;
}) {
  const [search, setSearch] = useState(filters.q ?? "");
  const q = useDebounced(search, 300);
  useEffect(() => {
    // The URL can change without typing (Clear filters, Back/Forward): show what is applied.
    // A change that came from this box's own debounce already matches, so typing isn't lost.
    if ((filters.q ?? "") !== q) setSearch(filters.q ?? "");
  }, [filters.q]); // only an outside change to the applied search should reset the box
  useEffect(() => {
    // Only the debounced text triggers a URL change, not every keystroke.
    if ((filters.q ?? "") !== q) onChange({ q: q || undefined });
  }, [q]); // filters and onChange are new on every render; only the text should trigger this

  const toggleStatus = (status: TaskStatus) =>
    onChange((now) => ({
      status: now.status.includes(status) ? now.status.filter((s) => s !== status) : [...now.status, status],
    }));

  const togglePriority = (priority: TaskPriority) =>
    onChange((now) => ({
      priority: now.priority.includes(priority)
        ? now.priority.filter((p) => p !== priority)
        : [...now.priority, priority],
    }));

  const assigneeValue = filters.unassigned ? "none" : filters.assignee_id ? String(filters.assignee_id) : "";
  // A link can filter by someone the picker doesn't list (deactivated, or now an admin): fetch
  // and show them, so the filter on screen matches the list instead of reading "Anyone".
  const listed = (people ?? []).filter((p) => p.role === "employee" && p.is_active);
  const offList = people && filters.assignee_id && !listed.some((p) => p.id === filters.assignee_id);
  const other = useUser(offList ? filters.assignee_id : undefined).data;

  return (
    <div className="toolbar">
      <input
        type="search"
        maxLength={100}
        placeholder="Search tasks"
        value={search}
        onChange={(e) => setSearch(e.target.value)}
        aria-label="Search tasks"
      />
      <div className="segmented" role="group" aria-label="Status">
        {STATUSES.map((status) => (
          <button
            key={status}
            className={filters.status.includes(status) ? "on" : ""}
            aria-pressed={filters.status.includes(status)}
            onClick={() => toggleStatus(status)}
          >
            {STATUS_LABEL[status]}
          </button>
        ))}
      </div>
      <div className="segmented" role="group" aria-label="Priority">
        {PRIORITIES.map((priority) => (
          <button
            key={priority}
            className={filters.priority.includes(priority) ? "on" : ""}
            aria-pressed={filters.priority.includes(priority)}
            onClick={() => togglePriority(priority)}
          >
            <PriorityIcon priority={priority} showLabel />
          </button>
        ))}
      </div>
      {people && (
        <select
          aria-label="Assignee"
          value={assigneeValue}
          onChange={(e) => {
            const value = e.target.value;
            onChange({
              unassigned: value === "none" || undefined,
              assignee_id: value && value !== "none" ? Number(value) : undefined,
            });
          }}
        >
          <option value="">Anyone</option>
          <option value="none">Unassigned</option>
          {listed.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
          {offList && (
            <option value={filters.assignee_id}>
              {other
                ? `${other.name} (${!other.is_active ? "deactivated" : other.role === "admin" ? "admin" : "employee"})`
                : "Someone else"}
            </option>
          )}
        </select>
      )}
      <label className="checkbox">
        <input
          type="checkbox"
          checked={!!filters.overdue}
          onChange={(e) => onChange({ overdue: e.target.checked || undefined })}
        />
        Overdue only
      </label>
      <label className="checkbox">
        <input
          type="checkbox"
          checked={!!filters.blocked}
          onChange={(e) => onChange({ blocked: e.target.checked || undefined })}
        />
        Blocked only
      </label>
      {filters.due_by && (
        <span className="filter-chip">
          Due by {formatDate(filters.due_by)}
          <button
            type="button"
            className="icon-button"
            aria-label={`Remove the filter: due by ${formatDate(filters.due_by)}`}
            onClick={() => onChange({ due_by: undefined })}
          >
            <X size={14} aria-hidden="true" />
          </button>
        </span>
      )}
      {filters.ongoing && (
        // set by Home's links, whose counts leave out paused and completed projects
        <span className="filter-chip">
          Ongoing projects only
          <button
            type="button"
            className="icon-button"
            aria-label="Remove the filter: ongoing projects only"
            onClick={() => onChange({ ongoing: undefined })}
          >
            <X size={14} aria-hidden="true" />
          </button>
        </span>
      )}
      {sortable && (
        <select
          aria-label="Sort"
          value={filters.sort}
          onChange={(e) => onChange({ sort: e.target.value as TaskFilters["sort"] })}
        >
          <option value="attention">Needs attention first</option>
          <option value="created_at">Newest first</option>
          <option value="priority">Priority</option>
          <option value="due_date">Due date</option>
        </select>
      )}
    </div>
  );
}

/** Everyone can open a task: admins get the edit form, employees a read-only view. In an
 *  archived project (`readOnly`) nobody can change a status. */
export function TaskTable({
  tasks,
  onOpen,
  showProject = false,
  readOnly = false,
}: {
  tasks: Task[];
  onOpen: (task: Task) => void;
  showProject?: boolean;
  readOnly?: boolean;
}) {
  const { data: me } = useMe();
  const isAdmin = me?.role === "admin";
  const changeStatus = useChangeStatus();

  return (
    <>
      <ErrorBanner error={changeStatus.error} />
      <div className="table-wrap">
        <table className="table">
          <thead>
            <tr>
              <th>Task</th>
              {showProject && <th className="hide-sm">Project</th>}
              {isAdmin && <th className="hide-sm">Assignee</th>}
              <th className="hide-sm">Priority</th>
              <th className="hide-sm">Due</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {tasks.map((task) => {
              // an employee's task in a paused or completed project is frozen (the server refuses a change)
              const frozen = !isAdmin && onHold(task.project.status);
              const canMove = !readOnly && (isAdmin || (task.assignee?.id === me?.id && !frozen));
              return (
                <tr key={task.id} className={task.status === "completed" ? "row-done" : ""}>
                  <td>
                    <button className="link-button row-title" onClick={() => onOpen(task)}>
                      {task.title}
                    </button>
                    <div className="row-meta">
                      {task.blocked_reason && <BlockedPill reason={task.blocked_reason} />}
                      {showProject && (
                        <Link className="show-sm" to={`/projects/${task.project.id}`}>
                          {task.project.name}
                        </Link>
                      )}
                      <span className="num">{task.estimate_hours} h</span>
                      {task.job_role && <span>{task.job_role}</span>}
                      <span className="show-sm">
                        <PriorityIcon priority={task.priority} />
                      </span>
                      {task.due_date && (
                        <span className="show-sm">
                          <DueDate task={task} prefix />
                        </span>
                      )}
                    </div>
                  </td>
                  {showProject && (
                    <td className="hide-sm">
                      <Link to={`/projects/${task.project.id}`}>{task.project.name}</Link>
                    </td>
                  )}
                  {isAdmin && (
                    <td className="hide-sm">
                      {task.assignee ? (
                        <span className="person">
                          <Avatar name={task.assignee.name} size="sm" />
                          {task.assignee.name}
                        </span>
                      ) : (
                        <span className="hint">Unassigned</span>
                      )}
                    </td>
                  )}
                  <td className="hide-sm">
                    <PriorityIcon priority={task.priority} />
                  </td>
                  <td className="nowrap hide-sm">
                    <DueDate task={task} />
                  </td>
                  <td>
                    {canMove ? (
                      <StatusMenu
                        status={task.status}
                        title={task.title}
                        onChange={(status) => changeStatus.mutate({ id: task.id, status })}
                      />
                    ) : (
                      <StatusPill status={task.status} />
                    )}
                    {frozen && <div className="frozen-note">{frozenLabel(task.project.status)}</div>}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </>
  );
}
