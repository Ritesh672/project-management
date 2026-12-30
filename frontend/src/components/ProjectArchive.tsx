import { Archive } from "lucide-react";
import type { Ref } from "react";

import type { useArchiveProject } from "../api/projects";
import type { Plan, Project } from "../api/types";
import { ErrorBanner } from "./Feedback";
import { formatWhen } from "./format";
import { openPlanNote } from "./ProjectHold";
import { Dialog } from "./ui/Dialog";

type ArchiveMutation = ReturnType<typeof useArchiveProject>;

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
          Archived{who} on {formatWhen(project.archived_at)}.
        </strong>{" "}
        It's out of the project lists, Home's counts and emails, and nothing in it can change until it's restored.
      </p>
      {isAdmin && (
        // not disabled while saving: a disabled button drops focus
        <button ref={restoreRef} className="button" onClick={() => !action.isPending && onRestore()}>
          Restore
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
        <p>Nothing is deleted. You can restore it from Projects, under Archived, and it comes back exactly as it was.</p>
        {planNote && <p>{planNote}</p>}
      </div>
      <div className="form-actions">
        <button className="button" onClick={onClose}>
          Cancel
        </button>
        <button className="button primary" onClick={() => !action.isPending && onConfirm()}>
          Archive project
        </button>
      </div>
    </Dialog>
  );
}
