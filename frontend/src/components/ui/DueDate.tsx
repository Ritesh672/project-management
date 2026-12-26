import { AlertCircle, Clock } from "lucide-react";

import type { Task } from "../../api/types";
import { formatDate } from "../format";
import { onHold } from "../projectState";

const SOON_DAYS = 3; // "coming up" (amber) is today to 3 days out, per docs/DESIGN.md

type Due = Pick<Task, "due_date" | "due_in_days" | "is_overdue" | "status"> & {
  project?: Pick<Task["project"], "status">;
};

function lateLabel(days: number): string {
  return `${days} ${days === 1 ? "day" : "days"} late`;
}

/**
 * A task's due date in the colour of what it means: red when late, amber when coming up (today
 * to 3 days out), plain otherwise, once done, or while its project is paused or completed (nothing
 * on hold is late or coming up). Words and an icon carry the meaning, not colour
 * alone. `relative` says "2 days late" instead of the date; `prefix` adds "Due" for places with
 * no column heading. Days come from the server (`due_in_days`), so "today" is the team's today.
 */
export function DueDate({
  task,
  relative = false,
  prefix = false,
}: {
  task: Due;
  relative?: boolean;
  prefix?: boolean;
}) {
  const due = prefix ? "Due " : "";
  if (!task.due_date || task.due_in_days === null) {
    return <span className="hint">{relative ? "No due date" : "—"}</span>;
  }
  const date = formatDate(task.due_date);
  const days = task.due_in_days;
  if (task.status === "completed" || days > SOON_DAYS || (task.project && onHold(task.project.status))) {
    return (
      <span className="num">
        {due}
        {date}
      </span>
    );
  }
  if (task.is_overdue) {
    return (
      <span className="due due-late" title={relative ? `Due ${date}` : undefined}>
        <AlertCircle size={14} aria-hidden="true" />
        <span className="num">{relative ? lateLabel(-days) : `${due}${date}`}</span>
        {!relative && <span className="sr-only">, overdue</span>}
      </span>
    );
  }
  const near = days === 0 ? "today" : days === 1 ? "tomorrow" : null;
  const text = near ? (prefix ? `Due ${near}` : near[0].toUpperCase() + near.slice(1)) : `${due}${date}`;
  return (
    <span className="due due-soon" title={near ? `Due ${date}` : undefined}>
      <Clock size={14} aria-hidden="true" />
      <span className="num">{text}</span>
      {!near && <span className="sr-only">, due soon</span>}
    </span>
  );
}
