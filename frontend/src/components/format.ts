import type { TaskPriority, TaskStatus } from "../api/types";

export const STATUS_LABEL: Record<TaskStatus, string> = {
  todo: "Todo",
  in_progress: "In progress",
  review: "Review",
  completed: "Completed",
};

/** The order work moves through them: filters, status menus and the board's columns. */
export const STATUSES: TaskStatus[] = ["todo", "in_progress", "review", "completed"];

export const PRIORITY_LABEL: Record<TaskPriority, string> = { high: "High", medium: "Medium", low: "Low" };

/** Most pressing first, as the filter lists them. */
export const PRIORITIES: TaskPriority[] = ["high", "medium", "low"];

// Fixed English names, as the server writes them: a browser's locale may say "Sept".
const WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** A moment in the viewer's time: "25 Dec, 17:40", "3 Sep, 09:05". */
export function formatWhen(iso: string): string {
  const at = new Date(iso);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${at.getDate()} ${MONTHS[at.getMonth()]}, ${pad(at.getHours())}:${pad(at.getMinutes())}`;
}

/** A moment as the viewer's calendar day and time, in the same style as `formatDate`:
 *  "Dec 30, 2026 at 14:46". */
export function formatDateTime(iso: string): string {
  const at = new Date(iso);
  const pad = (n: number) => String(n).padStart(2, "0");
  const day = `${at.getFullYear()}-${pad(at.getMonth() + 1)}-${pad(at.getDate())}`;
  return `${formatDate(day)} at ${pad(at.getHours())}:${pad(at.getMinutes())}`;
}

/** "12 Jan 2027" — dates are calendar days, so no time zone conversion. */
export function formatDate(iso: string | null): string {
  if (!iso) return "—";
  return parseDay(iso).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
}

/** A YYYY-MM-DD calendar day as a local Date at midnight. */
export function parseDay(iso: string): Date {
  const [year, month, day] = iso.slice(0, 10).split("-").map(Number);
  return new Date(year, month - 1, day);
}

/** A YYYY-MM-DD date moved by whole days, as YYYY-MM-DD (no time zone involved). */
export function addDays(iso: string, days: number): string {
  const d = parseDay(iso);
  d.setDate(d.getDate() + days);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

/** "Fri 22 Jan", "Thu 2 Sep": exactly as the planner writes a day in its flags and reasons. */
export function dayLabel(iso: string): string {
  const d = parseDay(iso);
  return `${WEEKDAYS[d.getDay()]} ${d.getDate()} ${MONTHS[d.getMonth()]}`;
}

/** Working days (Monday to Friday) in (start, end]: how far `end` runs past `start`, as the planner counts. */
export function workingDaysAfter(start: string, end: string): number {
  const day = parseDay(start);
  const last = parseDay(end);
  let days = 0;
  while (day < last) {
    day.setDate(day.getDate() + 1);
    if (day.getDay() !== 0 && day.getDay() !== 6) days += 1;
  }
  return days;
}

/** "Thursday 24 December": a server date written out for a page heading. */
export function longDate(iso: string): string {
  return parseDay(iso).toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" });
}

/** Today's date in the browser's time zone as YYYY-MM-DD (toISOString would give the UTC date). */
export function localToday(): string {
  const d = new Date();
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

/** Whole days from `from` to `to` (both YYYY-MM-DD); negative when `to` is earlier. */
export function daysBetween(from: string, to: string): number {
  return Math.round((parseDay(to).getTime() - parseDay(from).getTime()) / 86_400_000);
}

/** "3 days left", "Due today", "2 days late" for a deadline compared with today. */
export function daysLeftLabel(deadline: string, today = localToday()): string {
  const days = daysBetween(today, deadline);
  if (days === 0) return "Due today";
  if (days > 0) return `${days} ${days === 1 ? "day" : "days"} left`;
  return `${-days} ${days === -1 ? "day" : "days"} late`;
}

/** A file's size: "512 bytes", "240 KB", "2.4 MB" (1 MB is 1024 KB, as the upload limit counts). */
export function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} ${bytes === 1 ? "byte" : "bytes"}`;
  const kb = Math.round(bytes / 1024);
  return kb < 1024 ? `${kb} KB` : `${Number((bytes / 1024 / 1024).toFixed(1))} MB`;
}

/** Initials for an avatar: first letters of the first and last name. */
export function initials(name: string): string {
  const parts = name.trim().split(/\s+/);
  const letters = parts.length > 1 ? parts[0][0] + parts[parts.length - 1][0] : parts[0].slice(0, 2);
  return letters.toUpperCase();
}
