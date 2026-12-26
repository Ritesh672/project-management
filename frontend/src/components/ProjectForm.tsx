import { useState, type FormEvent } from "react";

import { useMe } from "../api/auth";
import { ApiError } from "../api/client";
import { useSaveProject } from "../api/projects";
import { useUsers } from "../api/users";
import type { Project, ProjectInput } from "../api/types";
import { ErrorBanner } from "./Feedback";
import { Dialog } from "./ui/Dialog";
import { localToday } from "./format";

export function ProjectForm({
  project,
  onClose,
  onSaved,
}: {
  project: Project | null;
  onClose: () => void;
  onSaved: (project: Project) => void;
}) {
  const save = useSaveProject();
  const { data: me } = useMe();
  // The manager gets the escalation emails, so handing a project over is part of editing it.
  const adminsQuery = useUsers({ role: "admin" });
  const admins = adminsQuery.data?.items ?? [];
  // Keep the current choice visible while the list loads, or if that person is no longer an admin.
  const current = project?.manager ?? (me ? { id: me.id, name: me.name } : null);
  const currentMissing = current !== null && !admins.some((admin) => admin.id === current.id);
  const [form, setForm] = useState<ProjectInput>({
    name: project?.name ?? "",
    description: project?.description ?? "",
    start_date: project?.start_date ?? localToday(),
    deadline: project?.deadline ?? "",
    manager_id: project?.manager.id ?? me?.id ?? null,
  });
  const fieldErrors = save.error instanceof ApiError ? save.error.fieldErrors() : {};
  const set = (key: keyof ProjectInput, value: string | number) => setForm({ ...form, [key]: value });

  const submit = (event: FormEvent) => {
    event.preventDefault();
    const { manager_id, ...rest } = form;
    const managerChanged = !project || manager_id !== project.manager.id;
    save.mutate(
      {
        ...rest,
        description: form.description?.trim() || null,
        id: project?.id,
        ...(managerChanged ? { manager_id } : {}), // an untouched manager is never re-validated
      },
      { onSuccess: onSaved },
    );
  };

  return (
    <Dialog title={project ? "Edit project" : "New project"} onClose={onClose}>
      <form className="form" onSubmit={submit}>
        <ErrorBanner error={save.error ?? adminsQuery.error} inlineFields={["name", "deadline", "manager_id"]} />
        <label>
          Name
          <input value={form.name} onChange={(e) => set("name", e.target.value)} required maxLength={120} />
          {fieldErrors.name && <span className="field-error">{fieldErrors.name}</span>}
        </label>
        <label>
          <span>
            Description <span className="optional">(optional)</span>
          </span>
          <textarea
            rows={3}
            value={form.description ?? ""}
            onChange={(e) => set("description", e.target.value)}
            maxLength={2000}
          />
        </label>
        <div className="form-row">
          <label>
            Start
            <input type="date" value={form.start_date} onChange={(e) => set("start_date", e.target.value)} required />
          </label>
          <label>
            Deadline
            <input
              type="date"
              value={form.deadline}
              min={form.start_date}
              onChange={(e) => set("deadline", e.target.value)}
              required
            />
            {fieldErrors.deadline && <span className="field-error">{fieldErrors.deadline}</span>}
          </label>
        </div>
        <label>
          Manager
          <select value={form.manager_id ?? ""} onChange={(e) => set("manager_id", Number(e.target.value))} required>
            {current && currentMissing && (
              <option value={current.id}>
                {adminsQuery.isPending ? current.name : `${current.name} (no longer an active admin)`}
              </option>
            )}
            {admins.map((admin) => (
              <option key={admin.id} value={admin.id}>
                {admin.id === me?.id ? `${admin.name} (you)` : admin.name}
              </option>
            ))}
          </select>
          <span className="hint">The admin responsible for this project.</span>
          {fieldErrors.manager_id && <span className="field-error">{fieldErrors.manager_id}</span>}
        </label>
        <div className="form-actions">
          <button type="button" className="button" onClick={onClose}>
            Cancel
          </button>
          <button className="button primary" disabled={save.isPending}>
            {project ? "Save" : "Create project"}
          </button>
        </div>
      </form>
    </Dialog>
  );
}
