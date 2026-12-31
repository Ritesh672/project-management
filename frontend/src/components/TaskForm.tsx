import { useRef, useState, type FormEvent, type ReactNode } from "react";

import { ApiError } from "../api/client";
import { useDeleteTask, useSaveTask, useSetBlocked } from "../api/tasks";
import type { Task, TaskInput, TaskPriority } from "../api/types";
import { useUsers } from "../api/users";
import { ErrorBanner } from "./Feedback";
import { BlockedPill } from "./ui/BlockedPill";
import { TaskDialog } from "./TaskDialog";
import { Dialog } from "./ui/Dialog";

type TaskFormState = Omit<TaskInput, "estimate_hours"> & { estimate_hours: string };

/** Admin form for adding a task, or editing one with its discussion beside it. */
export function TaskForm({ projectId, task, onClose }: { projectId: number; task: Task | null; onClose: () => void }) {
  if (!task)
    return (
      <Dialog title="Add a task" onClose={onClose}>
        <TaskFields projectId={projectId} task={null} onClose={onClose} onDeleted={onClose} />
      </Dialog>
    );
  return (
    <TaskDialog title="Edit task" task={task} onClose={onClose}>
      {(close, raiseIssue) => (
        <TaskFields projectId={projectId} task={task} raiseIssue={raiseIssue} onClose={close} onDeleted={onClose} />
      )}
    </TaskDialog>
  );
}

/** The fields and their actions. The assignee list shows each person's load. */
function TaskFields({
  projectId,
  task,
  raiseIssue,
  onClose,
  onDeleted,
}: {
  projectId: number;
  task: Task | null;
  raiseIssue?: ReactNode;
  onClose: () => void;
  onDeleted: () => void;
}) {
  const save = useSaveTask(projectId);
  const remove = useDeleteTask();
  const unblock = useSetBlocked();
  const [blocked, setBlocked] = useState(task?.blocked_reason ?? null);
  const titleInput = useRef<HTMLInputElement>(null);
  const people = useUsers({}); // the same cached query the page uses
  // Number fields hold the text as typed, so they can be cleared and take "1.5"; it becomes
  // a number on submit.
  const [form, setForm] = useState<TaskFormState>({
    title: task?.title ?? "",
    description: task?.description ?? "",
    assignee_id: task?.assignee?.id ?? null,
    priority: task?.priority ?? "medium",
    estimate_hours: String(task?.estimate_hours ?? 4),
    due_date: task?.due_date ?? null,
  });
  const fieldErrors = save.error instanceof ApiError ? save.error.fieldErrors() : {};
  const set = <K extends keyof TaskFormState>(key: K, value: TaskFormState[K]) => setForm({ ...form, [key]: value });
  const employees = (people.data?.items ?? []).filter((p) => p.role === "employee" && p.is_active);
  // Until the list loads, keep the current assignee selectable rather than showing "Unassigned".
  const current = task?.assignee && !employees.some((p) => p.id === task.assignee?.id) ? task.assignee : null;

  const submit = (event: FormEvent) => {
    event.preventDefault();
    save.mutate(
      {
        ...form,
        estimate_hours: Number(form.estimate_hours),
        description: form.description?.trim() || null,
        due_date: form.due_date || null,
        id: task?.id,
      },
      { onSuccess: onClose },
    );
  };

  const deleteTask = () => {
    if (task && window.confirm(`Delete "${task.title}"?`)) remove.mutate(task.id, { onSuccess: onDeleted });
  };

  return (
    <form className="form" onSubmit={submit}>
      <ErrorBanner error={save.error ?? remove.error ?? unblock.error} inlineFields={["title", "estimate_hours"]} />
      {task && blocked && (
        <div className="blocked-note">
          <BlockedPill reason={blocked} />
          <p aria-hidden="true">{blocked}</p>
          <button
            type="button"
            className="link-button"
            onClick={() =>
              unblock.mutate(
                { id: task.id, reason: null },
                {
                  onSuccess: () => {
                    setBlocked(null);
                    titleInput.current?.focus(); // the button is gone: keep focus in the form
                  },
                },
              )
            }
          >
            Unblock
          </button>
        </div>
      )}
      <label>
        Title
        <input
          ref={titleInput}
          value={form.title}
          onChange={(e) => set("title", e.target.value)}
          required
          maxLength={200}
        />
        {fieldErrors.title && <span className="field-error">{fieldErrors.title}</span>}
      </label>
      <label>
        <span>
          Description <span className="optional">(optional)</span>
        </span>
        <textarea
          rows={3}
          value={form.description ?? ""}
          onChange={(e) => set("description", e.target.value)}
          maxLength={5000}
        />
      </label>
      <label>
        Assignee
        <select
          value={form.assignee_id ?? ""}
          onChange={(e) => set("assignee_id", e.target.value ? Number(e.target.value) : null)}
        >
          <option value="">Unassigned</option>
          {current && <option value={current.id}>{current.name}</option>}
          {employees.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name} · {p.job_role} · {p.open_hours}/{p.weekly_capacity_hours} h
            </option>
          ))}
        </select>
        <span className="hint">Hours show each person's open work against their weekly capacity.</span>
      </label>
      <div className="form-row">
        <label>
          Priority
          <select value={form.priority} onChange={(e) => set("priority", e.target.value as TaskPriority)}>
            <option value="high">High</option>
            <option value="medium">Medium</option>
            <option value="low">Low</option>
          </select>
        </label>
        <label>
          Estimate (hours)
          <input
            type="number"
            min={0.5}
            max={80}
            step={0.5}
            value={form.estimate_hours}
            onChange={(e) => set("estimate_hours", e.target.value)}
            required
          />
          {fieldErrors.estimate_hours && <span className="field-error">{fieldErrors.estimate_hours}</span>}
        </label>
      </div>
      <label>
        <span>
          Due date <span className="optional">(optional)</span>
        </span>
        <input type="date" value={form.due_date ?? ""} onChange={(e) => set("due_date", e.target.value || null)} />
      </label>
      <div className="form-actions">
        {task && (
          <div className="actions-start">
            <button type="button" className="button danger" onClick={deleteTask}>
              Delete
            </button>
            {raiseIssue}
          </div>
        )}
        <button type="button" className="button" onClick={onClose}>
          Cancel
        </button>
        <button className="button primary" disabled={save.isPending}>
          {task ? "Save" : "Add task"}
        </button>
      </div>
    </form>
  );
}
