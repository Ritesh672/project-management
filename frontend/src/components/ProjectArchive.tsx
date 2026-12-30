import { Archive } from "lucide-react";
import { useState, type FormEvent, type Ref } from "react";
import { Link } from "react-router-dom";

import { useMe } from "../api/auth";
import { ApiError } from "../api/client";
import { useChangeManager, type useArchiveProject } from "../api/projects";
import type { Plan, Project } from "../api/types";
import { useUsers } from "../api/users";
import { ErrorBanner } from "./Feedback";
import { formatDateTime } from "./format";
import { openPlanNote } from "./ProjectHold";
import { Dialog } from "./ui/Dialog";

type ArchiveMutation = ReturnType<typeof useArchiveProject>;

/** True while this button's own action is on its way, for an "Archiving…" or "Restoring…" label. */
const saving = (action: ArchiveMutation, which: "archive" | "restore") =>
  action.isPending && action.variables?.action === which;

/** An archive is a fact, not an alarm: a neutral banner saying who put it away, when, and what
 *  that means, with Restore for admins. "Archived" never takes a status colour. */
export function ArchivedBanner({
  project,
  isAdmin,
  action,
  onRestore,
  restoreRef,
}: {
  project: Project;
  isAdmin: boolean;
  action: ArchiveMutation;
  onRestore: () => void;
  restoreRef: Ref<HTMLButtonElement>;
}) {
  if (!project.archived_at) return null;
  const who = project.archived_by ? ` by ${project.archived_by.name}` : "";
  return (
    <div className="banner banner-hold banner-archived">
      <Archive size={18} aria-hidden="true" />
      <p>
        <strong>
          Archived{who} on {formatDateTime(project.archived_at)}.
        </strong>{" "}
        It's out of the project lists, Home's counts and emails. Nothing in it can change until it's restored, except
        who manages it.
      </p>
      {isAdmin && (
        // not disabled while saving: a disabled button drops focus
        <button ref={restoreRef} className="button" onClick={() => !action.isPending && onRestore()}>
          {saving(action, "restore") ? "Restoring…" : "Restore"}
        </button>
      )}
    </div>
  );
}

/** Archive asks first and says what happens, including that nothing is lost. */
export function ArchiveDialog({
  project,
  openPlan,
  action,
  onConfirm,
  onClose,
}: {
  project: Project;
  openPlan: Plan | null | undefined;
  action: ArchiveMutation;
  onConfirm: () => void;
  onClose: () => void;
}) {
  const planNote = openPlanNote(openPlan);
  return (
    <Dialog title={`Archive "${project.name}"?`} onClose={onClose}>
      {/* only this dialog's own refusal: an earlier Restore's can outlive reset() for a render */}
      <ErrorBanner error={action.variables?.action === "archive" ? action.error : null} />
      <div className="dialog-text">
        <p>
          It leaves the project lists, Home's counts and every email, and becomes read-only: nobody can change it or
          its tasks, and employees no longer see it.
        </p>
        <p>
          Nothing is deleted. You can restore it from Projects, under Archived, and it comes back exactly as it was.
        </p>
        {planNote && <p>{planNote}</p>}
      </div>
      <div className="form-actions">
        <button className="button" onClick={onClose}>
          Cancel
        </button>
        <button className="button primary" onClick={() => !action.isPending && onConfirm()}>
          {saving(action, "archive") ? "Archiving…" : "Archive project"}
        </button>
      </div>
    </Dialog>
  );
}

/**
 * The one change an archived project takes: who manages it, so an admin who leaves can hand it
 * over (an admin who manages a project can't be deactivated). Only the manager is sent.
 */
export function ManagerDialog({ project, onClose }: { project: Project; onClose: () => void }) {
  const { data: me } = useMe();
  const change = useChangeManager();
  const adminsQuery = useUsers({ role: "admin" }); // active admins only
  const admins = adminsQuery.data?.items ?? [];
  const [managerId, setManagerId] = useState(project.manager.id);
  const currentListed = admins.some((admin) => admin.id === project.manager.id);
  const noOneElse = !!adminsQuery.data && admins.every((admin) => admin.id === project.manager.id);
  const fieldErrors = change.error instanceof ApiError ? change.error.fieldErrors() : {};

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (change.isPending) return;
    if (managerId === project.manager.id) return onClose(); // nothing to change
    change.mutate({ id: project.id, manager_id: managerId }, { onSuccess: onClose });
  };

  return (
    <Dialog title="Change manager" onClose={onClose}>
      <form className="form" onSubmit={submit}>
        <ErrorBanner error={change.error ?? adminsQuery.error} inlineFields={["manager_id"]} />
        <p className="hint">
          The project stays archived. Its manager is the admin it belongs to, and gets its emails once it's restored.
        </p>
        <label>
          Manager
          <select value={managerId} onChange={(e) => setManagerId(Number(e.target.value))} required>
            {!currentListed && (
              <option value={project.manager.id}>
                {adminsQuery.isPending ? project.manager.name : `${project.manager.name} (no longer an active admin)`}
              </option>
            )}
            {admins.map((admin) => (
              <option key={admin.id} value={admin.id}>
                {admin.id === me?.id ? `${admin.name} (you)` : admin.name}
              </option>
            ))}
          </select>
          {fieldErrors.manager_id && <span className="field-error">{fieldErrors.manager_id}</span>}
        </label>
        {noOneElse && (
          <p className="hint">
            There's no other active admin. Add one under <Link to="/people">People</Link> first.
          </p>
        )}
        <div className="form-actions">
          <button type="button" className="button" onClick={onClose}>
            Cancel
          </button>
          <button className="button primary">{change.isPending ? "Saving…" : "Save manager"}</button>
        </div>
      </form>
    </Dialog>
  );
}
