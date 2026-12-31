import { useState, type FormEvent } from "react";

import { useMe } from "../api/auth";
import { ApiError, isOvertaken } from "../api/client";
import { useSaveIssue } from "../api/issues";
import { useProject, useProjectMembers } from "../api/projects";
import { TASK_PAGE_SIZE, useProjectTasks } from "../api/tasks";
import type { Issue, IssueInput, IssueSeverity, PersonRef, TaskRef } from "../api/types";
import { useDebounced } from "../hooks/useDebounced";
import { ErrorBanner, unavailable } from "./Feedback";
import { SEVERITIES, SEVERITY_LABEL } from "./issues";
import { Dialog } from "./ui/Dialog";

/**
 * Raise an issue in a project, about `task` when it's raised from one, or edit `issue`. Whoever
 * raises it picks the severity; after that only admins change it, and only they assign.
 */
export function IssueForm({
  projectId,
  issue,
  task,
  onClose,
  onSaved,
}: {
  projectId: number;
  issue?: Issue;
  task?: TaskRef;
  onClose: () => void;
  onSaved: (issue: Issue) => void;
}) {
  const isAdmin = useMe().data?.role === "admin";
  const save = useSaveIssue(projectId);
  // The issue as it was on opening: only what this person changed since is sent, so a colleague's
  // change made meanwhile isn't undone.
  const [before] = useState(issue);
  const [title, setTitle] = useState(before?.title ?? "");
  const [description, setDescription] = useState(before?.description ?? "");
  const [severity, setSeverity] = useState<IssueSeverity>(before?.severity ?? "medium");
  const [about, setAbout] = useState<TaskRef | null>(before?.task ?? task ?? null);
  const [assignee, setAssignee] = useState<PersonRef | null>(before?.assignee ?? null);
  const refused = save.error instanceof ApiError ? save.error.fieldErrors() : {};

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (save.isPending) return; // not disabled while saving: a disabled button drops focus
    const input: Partial<IssueInput> = {
      title: title.trim(),
      description: description.trim() || null,
      task_id: about?.id ?? null,
    };
    if (!before || isAdmin) input.severity = severity;
    if (isAdmin) input.assignee_id = assignee?.id ?? null;
    if (before) {
      if (input.title === before.title) delete input.title;
      if (input.description === before.description) delete input.description;
      if (input.task_id === (before.task?.id ?? null)) delete input.task_id;
      if (input.severity === before.severity) delete input.severity;
      if (input.assignee_id === (before.assignee?.id ?? null)) delete input.assignee_id;
      if (Object.keys(input).length === 0) return onClose(); // nothing to change
    }
    save.mutate({ ...input, id: before?.id }, { onSuccess: onSaved });
  };

  return (
    <Dialog title={before ? "Edit issue" : "Raise an issue"} onClose={onClose}>
      <form className="form" onSubmit={submit}>
        {isOvertaken(save.error) && (
          // the project was put on hold meanwhile: not a mistake in the form
          <div className="banner banner-hold" role="status">
            {save.error?.message} What you typed is still here.
          </div>
        )}
        <ErrorBanner
          error={isOvertaken(save.error) ? null : unavailable(save.error, before ? "issue" : "project")}
          inlineFields={["title", "description", "task_id", "assignee_id"]}
        />
        <label>
          Title
          <input
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder={before ? undefined : "What is wrong, in a few words"}
            required
            maxLength={200}
          />
          {refused.title && <span className="field-error">{refused.title}</span>}
        </label>
        <label>
          <span>
            Description <span className="optional">(optional)</span>
          </span>
          <textarea rows={4} value={description} onChange={(e) => setDescription(e.target.value)} maxLength={5000} />
          {refused.description && <span className="field-error">{refused.description}</span>}
        </label>
        {(!before || isAdmin) && (
          <label>
            Severity
            <select value={severity} onChange={(e) => setSeverity(e.target.value as IssueSeverity)}>
              {SEVERITIES.map((s) => (
                <option key={s} value={s}>
                  {SEVERITY_LABEL[s]}
                </option>
              ))}
            </select>
          </label>
        )}
        {task ? (
          <p className="issue-about">
            <span className="strong">About the task</span>
            <span>{task.title}</span>
          </p>
        ) : (
          <TaskPicker projectId={projectId} value={about} onChange={setAbout} ownOnly={!isAdmin} />
        )}
        {refused.task_id && (
          <span className="field-error">That task isn't in this project any more. Choose another, or none.</span>
        )}
        {isAdmin && (
          <AssigneePicker
            projectId={projectId}
            value={assignee}
            onChange={setAssignee}
            refused={!!refused.assignee_id && save.variables?.assignee_id === assignee?.id}
          />
        )}
        <div className="form-actions">
          <button type="button" className="button" onClick={onClose}>
            Cancel
          </button>
          <button className="button primary">{save.isPending ? "Saving…" : before ? "Save" : "Raise issue"}</button>
        </div>
      </form>
    </Dialog>
  );
}

/** One of the project's tasks, or none. A search box appears once they don't fit on one page. */
function TaskPicker({
  projectId,
  value,
  onChange,
  ownOnly,
}: {
  projectId: number;
  value: TaskRef | null;
  onChange: (task: TaskRef | null) => void;
  ownOnly: boolean;
}) {
  const [search, setSearch] = useState("");
  const q = useDebounced(search.trim(), 300);
  const tasks = useProjectTasks(projectId, { status: [], priority: [], sort: "attention", q: q || undefined });
  const listed = tasks.data?.items ?? [];
  const long = q !== "" || search !== "" || (tasks.data?.total ?? 0) > TASK_PAGE_SIZE;
  const kept = value && !listed.some((task) => task.id === value.id); // searching doesn't unselect it

  return (
    <>
      {long && (
        <label>
          Find a task
          <input type="search" maxLength={100} value={search} onChange={(e) => setSearch(e.target.value)} />
          <span className="hint" role="status">
            {q && tasks.data && !tasks.isPlaceholderData
              ? `${tasks.data.total} ${tasks.data.total === 1 ? "task matches" : "tasks match"}. Choose it below.`
              : "Narrows the list below."}
          </span>
        </label>
      )}
      <label>
        <span>
          Linked task <span className="optional">(optional)</span>
        </span>
        <select
          value={value?.id ?? ""}
          onChange={(e) => {
            const id = Number(e.target.value);
            const task = listed.find((t) => t.id === id) ?? (value?.id === id ? value : null);
            onChange(task && { id: task.id, title: task.title });
          }}
        >
          <option value="">None</option>
          {kept && <option value={value.id}>{value.title}</option>}
          {listed.map((task) => (
            <option key={task.id} value={task.id}>
              {task.title}
            </option>
          ))}
        </select>
        {tasks.isError && <span className="hint">Couldn't load the tasks. You can link one later.</span>}
        {ownOnly && !tasks.isError && (
          <span className="hint">These are your tasks. For a colleague's, open it and raise the issue there.</span>
        )}
      </label>
    </>
  );
}

/** Who can take the issue: the people with a task in the project, not the admin who manages it. */
function AssigneePicker({
  projectId,
  value,
  onChange,
  refused,
}: {
  projectId: number;
  value: PersonRef | null;
  onChange: (person: PersonRef | null) => void;
  refused: boolean;
}) {
  const managerId = useProject(projectId).data?.manager.id;
  const members = useProjectMembers(projectId);
  const loaded = managerId !== undefined && members.isSuccess;
  const people = loaded ? (members.data ?? []).filter((person) => person.id !== managerId) : [];
  const kept = value && !people.some((person) => person.id === value.id);

  return (
    <label>
      <span>
        Assignee <span className="optional">(optional)</span>
      </span>
      <select
        value={value?.id ?? ""}
        onChange={(e) => {
          const id = Number(e.target.value);
          onChange(people.find((person) => person.id === id) ?? (value?.id === id ? value : null));
        }}
      >
        <option value="">Unassigned</option>
        {kept && <option value={value.id}>{value.name}</option>}
        {people.map((person) => (
          <option key={person.id} value={person.id}>
            {person.name}
          </option>
        ))}
      </select>
      {refused && value && (
        <span className="field-error">
          {value.name} can't take this issue. Only an active employee with a task in this project can.
        </span>
      )}
      <span className="hint">
        {members.isError
          ? "Couldn't load this project's people. You can assign it later."
          : loaded && people.length === 0
            ? "Nobody has a task in this project yet. Give someone a task first, then they can take issues."
            : "People with a task in this project."}
      </span>
    </label>
  );
}
