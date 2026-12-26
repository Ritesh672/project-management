import { AlertTriangle, ChevronDown, RefreshCw } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";

import { ApiError, type FieldError } from "../api/client";
import { useApplyPlan, useDiscardPlan, useReplan } from "../api/plans";
import type { DraftTask, DraftTaskEdit, Plan, PlanDraft, TaskPriority, UserWithWorkload } from "../api/types";
import { ErrorBanner } from "./Feedback";
import { dayLabel, formatDate, workingDaysAfter } from "./format";

const toEdit = (task: DraftTask): DraftTaskEdit => ({
  title: task.title,
  description: task.description,
  job_role: task.job_role,
  estimate_hours: task.estimate_hours,
  priority: task.priority,
  include: task.include,
  assignee_id: task.assignee_id,
  due_date: task.due_date,
});

/** "5 tasks ticked, ends 22 Jan 2027, within the deadline" (or "2 working days past the deadline"). */
function summary(ticked: number, endsOn: string | null, late: number, deadline: string): string {
  const tasks = `${ticked} ${ticked === 1 ? "task" : "tasks"} ticked`;
  if (!endsOn) return tasks;
  const when =
    late > 0
      ? `, ${late} working ${late === 1 ? "day" : "days"} past the deadline`
      : endsOn > deadline
        ? ", after the deadline"
        : ", within the deadline";
  return `${tasks}, ends ${formatDate(endsOn)}${when}`;
}

/** The summary from the rows as edited, before Re-plan dates: the latest ticked due date. */
function editedSummary(rows: DraftTaskEdit[], ticked: number, deadline: string): string {
  const dates = rows.filter((r) => r.include && r.due_date).map((r) => r.due_date as string);
  const endsOn = dates.length ? dates.reduce((a, b) => (a > b ? a : b)) : null;
  const late = endsOn && endsOn > deadline ? workingDaysAfter(deadline, endsOn) : 0;
  return summary(ticked, endsOn, late, deadline);
}

/** A ticked task's date past the project deadline, worked out from the row so it shows at once. */
const pastDeadline = (row: DraftTaskEdit, deadline: string) =>
  row.include && row.due_date !== null && row.due_date > deadline;

/** "Build the API", "Build the API and Write the FAQ", "Build the API, Write the FAQ and 3 more". */
function waitsForLabel(titles: string[]): string {
  if (titles.length <= 2) return titles.join(" and ");
  return `${titles[0]}, ${titles[1]} and ${titles.length - 2} more`;
}

/** What the browser can tell before sending: the same rules the API checks. */
function problemsOf(row: DraftTaskEdit): string[] {
  const problems: string[] = [];
  if (!row.title.trim()) problems.push("Give it a title.");
  if (!row.job_role.trim()) problems.push("Give it a job role.");
  const hours = row.estimate_hours;
  if (!(hours >= 0.5 && hours <= 80 && Number.isInteger(hours * 2)))
    problems.push("Hours from 0.5 to 80, in half hours.");
  return problems;
}

/** The API's messages for one row: `tasks.3.assignee_id` (a rule) or `body.tasks.3.title` (a field). */
function serverProblems(error: unknown): Map<number, string[]> {
  const byRow = new Map<number, string[]>();
  if (!(error instanceof ApiError) || !Array.isArray(error.details)) return byRow;
  for (const detail of error.details as FieldError[]) {
    const match = /(?:^|\.)tasks\.(\d+)\./.exec(detail.field ?? "");
    if (!match) continue;
    const index = Number(match[1]);
    byRow.set(index, [...(byRow.get(index) ?? []), detail.message]);
  }
  return byRow;
}

/** The draft by step: every field editable, Re-plan dates, Create N tasks. */
export function PlanReview({ plan, people, deadline }: { plan: Plan; people: UserWithWorkload[]; deadline: string }) {
  const draft = plan.draft as PlanDraft;
  const navigate = useNavigate();
  const [rows, setRows] = useState<DraftTaskEdit[]>(() => draft.tasks.map(toEdit));
  const [stale, setStale] = useState(false);
  const [open, setOpen] = useState<number | null>(null);
  const [announcement, setAnnouncement] = useState("");
  const replanButton = useRef<HTMLButtonElement>(null);
  const replan = useReplan(plan.project_id);
  const apply = useApplyPlan(plan.project_id);
  const discard = useDiscardPlan(plan.project_id);
  const busy = replan.isPending || apply.isPending || discard.isPending;

  // A new draft from the server (after Re-plan dates) replaces the rows; the same draft fetched
  // again (polling, a focused window) changes nothing, so edits in progress are never lost.
  const draftKey = useMemo(() => JSON.stringify(draft), [draft]);
  const shown = useRef(draftKey);
  useEffect(() => {
    if (shown.current === draftKey) return;
    shown.current = draftKey;
    setRows(draft.tasks.map(toEdit));
    setStale(false);
  }, [draftKey, draft]);

  const names = useMemo(() => new Map(people.map((p) => [p.id, p.name])), [people]);
  const ticked = rows.filter((r) => r.include).length;
  // The server's "after the deadline" flag is replaced by one worked out from the row as edited.
  const flagsOf = (task: DraftTask) => task.flags.filter((f) => f.code !== "after_deadline");
  const needLook = draft.tasks.filter((t, i) => flagsOf(t).length > 0 || pastDeadline(rows[i], deadline)).length;
  const fromServer = serverProblems(apply.error ?? replan.error);
  const local = rows.map(problemsOf);
  const blocked = local.some((p) => p.length > 0);

  const change = (index: number, patch: Partial<DraftTaskEdit>, affectsDates = true) => {
    setRows(rows.map((row, i) => (i === index ? { ...row, ...patch } : row)));
    if (affectsDates) setStale(true);
  };

  // Follow-ups hang off the promise, not per-call onSuccess: TanStack skips that once this
  // component unmounts, which happens when the refreshed plan list no longer has a ready plan.
  // The button stays focusable while it works (aria-disabled, not disabled): a disabled button
  // drops keyboard focus to the page.
  const replanDates = () => {
    if (busy) return;
    setAnnouncement(""); // so the same words are announced again on the next re-plan
    replan
      .mutateAsync({ id: plan.id, tasks: rows })
      .then(() => {
        setStale(false); // also when the new draft is the same as the old one
        window.requestAnimationFrame(() => setAnnouncement("Dates updated."));
        replanButton.current?.focus();
      })
      .catch(() => undefined); // shown by the error banner
  };

  const create = () =>
    apply
      .mutateAsync({ id: plan.id, tasks: rows })
      .then((done) =>
        navigate(`/projects/${plan.project_id}?view=table`, {
          state: { notice: `Created ${done.created} ${done.created === 1 ? "task" : "tasks"} from the plan.` },
        }),
      )
      .catch(() => undefined); // shown by the error banner

  return (
    <section className="plan-review" aria-labelledby="plan-review-title">
      <div className="plan-summary">
        <div>
          <h2 id="plan-review-title" className="plan-review-title">
            Review the plan
          </h2>
          <p className="plan-summary-line">
            {stale
              ? editedSummary(rows, ticked, deadline)
              : summary(ticked, draft.ends_on, draft.overrun_working_days, deadline)}
          </p>
        </div>
        {needLook > 0 && (
          <p className="plan-look">
            <AlertTriangle size={16} aria-hidden="true" /> {needLook} {needLook === 1 ? "needs" : "need"} a look
          </p>
        )}
      </div>
      {draft.notes.length > 0 && (
        <ul className="plan-notes">
          {draft.notes.map((note) => (
            <li key={note}>{note}</li>
          ))}
        </ul>
      )}
      <ErrorBanner error={replan.error ?? apply.error ?? discard.error} />
      <p className="sr-only" role="status">
        {announcement}
      </p>

      {draft.steps.map((step, stepIndex) => (
        <div key={stepIndex} className="plan-step">
          <h3 className="plan-step-title">
            {step.name}
            {step.flags.map((f) => (
              <span key={f.code} className="plan-flag">
                <AlertTriangle size={14} aria-hidden="true" /> {f.message}
              </span>
            ))}
          </h3>
          <ul className="plan-rows">
            {draft.tasks.map((task, index) => {
              if (task.step !== stepIndex) return null;
              const row = rows[index];
              const problems = [...local[index], ...(fromServer.get(index) ?? [])];
              const problemId = `plan-row-problem-${index}`;
              const label = row.title.trim() || `task ${index + 1}`;
              const flags = flagsOf(task);
              const waitsFor = task.after
                .filter((other) => other !== index && rows[other]?.include)
                .map((other) => rows[other].title.trim() || `task ${other + 1}`);
              return (
                <li key={index} className={row.include ? "plan-row" : "plan-row row-muted"}>
                  <div className="plan-row-main">
                    <label className="plan-check">
                      <input
                        type="checkbox"
                        checked={row.include}
                        onChange={(e) => change(index, { include: e.target.checked })}
                      />
                      <span className="sr-only">Create "{label}"</span>
                    </label>
                    <input
                      className="plan-title"
                      value={row.title}
                      maxLength={200}
                      aria-label={`Title of task ${index + 1}`}
                      aria-invalid={!row.title.trim() || undefined}
                      aria-describedby={problems.length ? problemId : undefined}
                      onChange={(e) => change(index, { title: e.target.value }, false)}
                    />
                    <select
                      className="plan-person"
                      aria-label={`Person for "${label}"`}
                      value={row.assignee_id ?? ""}
                      onChange={(e) => change(index, { assignee_id: e.target.value ? Number(e.target.value) : null })}
                    >
                      <option value="">Unassigned</option>
                      {people.map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.name}
                        </option>
                      ))}
                      {row.assignee_id !== null && !names.has(row.assignee_id) && (
                        <option value={row.assignee_id}>Someone no longer active</option>
                      )}
                    </select>
                    <input
                      type="date"
                      className="plan-due"
                      aria-label={`Due date for "${label}"`}
                      value={row.due_date ?? ""}
                      onChange={(e) => change(index, { due_date: e.target.value || null })}
                    />
                    <label className="plan-hours">
                      <input
                        type="number"
                        min={0.5}
                        max={80}
                        step={0.5}
                        value={Number.isNaN(row.estimate_hours) ? "" : row.estimate_hours}
                        aria-label={`Hours for "${label}"`}
                        aria-describedby={problems.length ? problemId : undefined}
                        onChange={(e) => change(index, { estimate_hours: e.target.valueAsNumber })}
                      />
                      <span aria-hidden="true">h</span>
                    </label>
                    <button
                      type="button"
                      className="icon-button plan-more"
                      aria-expanded={open === index}
                      aria-label={`Details of "${label}"`}
                      onClick={() => setOpen(open === index ? null : index)}
                    >
                      <ChevronDown size={16} aria-hidden="true" />
                    </button>
                  </div>
                  {problems.length > 0 && (
                    <p id={problemId} className="field-error plan-row-problem">
                      {problems.join(" ")}
                    </p>
                  )}
                  <div className="plan-row-meta">
                    {task.reason && !flags.some((f) => f.message === task.reason) && <span>{task.reason}</span>}
                    {waitsFor.length > 0 && <span>Waits for: {waitsForLabel(waitsFor)}</span>}
                    {flags.map((f) => (
                      <span key={f.code} className="plan-flag">
                        <AlertTriangle size={14} aria-hidden="true" /> {f.message}
                      </span>
                    ))}
                    {pastDeadline(row, deadline) && (
                      <span className="plan-flag">
                        <AlertTriangle size={14} aria-hidden="true" /> Due after the deadline ({dayLabel(deadline)})
                      </span>
                    )}
                  </div>
                  {task.quote && (
                    <blockquote className="plan-quote">
                      “{task.quote}”{task.quote_time && <span className="num"> {task.quote_time}</span>}
                    </blockquote>
                  )}
                  {open === index && (
                    <div className="plan-details form">
                      <label>
                        Description
                        <textarea
                          rows={3}
                          maxLength={5000}
                          value={row.description}
                          onChange={(e) => change(index, { description: e.target.value }, false)}
                        />
                      </label>
                      <div className="form-row">
                        <label>
                          Job role
                          <input
                            value={row.job_role}
                            maxLength={80}
                            onChange={(e) => change(index, { job_role: e.target.value })}
                          />
                        </label>
                        <label>
                          Priority
                          <select
                            value={row.priority}
                            onChange={(e) => change(index, { priority: e.target.value as TaskPriority })}
                          >
                            <option value="high">High</option>
                            <option value="medium">Medium</option>
                            <option value="low">Low</option>
                          </select>
                        </label>
                      </div>
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        </div>
      ))}

      <div className="plan-actions">
        <button
          ref={replanButton}
          type="button"
          className="button"
          disabled={blocked}
          aria-disabled={busy || undefined}
          onClick={replanDates}
        >
          <RefreshCw size={16} aria-hidden="true" /> {replan.isPending ? "Re-planning…" : "Re-plan dates"}
        </button>
        {stale && <p className="plan-stale">Dates may be out of date. Re-plan dates to update them.</p>}
        {blocked && <p className="plan-stale">Fix the marked tasks to re-plan or create.</p>}
        <span className="plan-spacer" />
        <button
          type="button"
          className="button danger"
          disabled={busy}
          onClick={() => window.confirm("Discard this plan? Nothing is created.") && discard.mutate(plan.id)}
        >
          Discard
        </button>
        <button type="button" className="button primary" disabled={busy || blocked || ticked === 0} onClick={create}>
          {apply.isPending ? "Creating…" : `Create ${ticked} ${ticked === 1 ? "task" : "tasks"}`}
        </button>
      </div>
    </section>
  );
}
