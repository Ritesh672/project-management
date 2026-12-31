import { withStatus } from "../api/tasks";
import type { CardMove, Task, TaskStatus } from "../api/types";
import { STATUS_LABEL, STATUSES } from "./format";

/** What a column shows, and how many cards it has in all (it shows the first 100). */
export type Column = { tasks: Task[]; total: number };
/** The board's columns: only those on screen that have loaded. */
export type Columns = Partial<Record<TaskStatus, Column>>;
/** A place on the board: a column, and the card right above (null: the top; "end": the last one). */
export type Place = Pick<CardMove, "status" | "afterId">;

/**
 * The columns with the card in its new place. The one rule for a card being dragged, one carried
 * with the keyboard and one being saved. The card needn't be in any column: they reload one by
 * one after a save, and the one it left can answer before the one it joined. A column that isn't
 * on screen, or whose end isn't, takes the card out of sight.
 */
export function applyMove(columns: Columns, { task, status, afterId }: CardMove): Columns {
  const next: Columns = {};
  for (const s of STATUSES) {
    const column = columns[s];
    if (!column) continue;
    const tasks = column.tasks.filter((t) => t.id !== task.id);
    const total = column.total - (column.tasks.length - tasks.length);
    if (s === status) {
      const index = afterId === "end" ? tasks.length : tasks.findIndex((t) => t.id === afterId) + 1;
      const outOfSight = afterId === "end" && total > tasks.length;
      if (!outOfSight) tasks.splice(index, 0, withStatus(task, status));
      next[s] = { tasks, total: total + 1 };
    } else {
      next[s] = { tasks, total };
    }
  }
  return next;
}

/** Where a card is. */
export function placeOf(columns: Columns, taskId: number): (Place & { index: number }) | null {
  for (const status of STATUSES) {
    const tasks = columns[status]?.tasks ?? [];
    const index = tasks.findIndex((t) => t.id === taskId);
    if (index >= 0) return { status, index, afterId: tasks[index - 1]?.id ?? null };
  }
  return null;
}

/** "Review, 2 of 4": where a card is, in words. */
export function describePlace(columns: Columns, taskId: number): string {
  const place = placeOf(columns, taskId);
  return place ? `${STATUS_LABEL[place.status]}, ${place.index + 1} of ${columns[place.status]?.total}` : "";
}

/** The place right above the card `before`, or at the column's end (null). */
export function placeBefore(columns: Columns, taskId: number, status: TaskStatus, before: number | null): Place {
  const others = (columns[status]?.tasks ?? []).filter((t) => t.id !== taskId);
  const index = before === null ? others.length : others.findIndex((t) => t.id === before);
  return { status, afterId: others[index - 1]?.id ?? null };
}

/** Where an arrow key takes a card: one place up or down, or level with it in the next column. */
export function stepFrom(columns: Columns, taskId: number, key: string): Place | null {
  const from = placeOf(columns, taskId);
  if (!from) return null;
  const { status, index } = from;
  const tasks = columns[status]?.tasks ?? [];
  if (key === "ArrowUp") return index > 0 ? { status, afterId: tasks[index - 2]?.id ?? null } : null;
  if (key === "ArrowDown") return index < tasks.length - 1 ? { status, afterId: tasks[index + 1].id } : null;
  const loaded = STATUSES.filter((s) => columns[s]);
  const target = loaded[loaded.indexOf(status) + (key === "ArrowRight" ? 1 : -1)];
  if (!target) return null;
  const next = columns[target]?.tasks ?? [];
  return { status: target, afterId: next[Math.min(index, next.length) - 1]?.id ?? null };
}
