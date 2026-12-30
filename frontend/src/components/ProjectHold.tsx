import { useEffect, useRef, useState } from "react";

import type { ProjectAction, useProjectAction } from "../api/projects";
import type { Plan, Project, ProjectResumed } from "../api/types";
import { ErrorBanner } from "./Feedback";
import { dayLabel } from "./format";
import { onHold } from "./projectState";
import { Dialog } from "./ui/Dialog";

/** What a paused or completed project means, at the top of its page, for everyone. */
export function HoldBanner({ project }: { project: Project }) {
  if (!onHold(project.status)) return null;
  return (
    <div className="banner banner-hold">
      {project.status === "paused"
        ? `Paused since ${project.paused_on ? dayLabel(project.paused_on) : "today"}. Employees can't change its tasks, ` +
          "no reminders go out and nothing counts as late. Resuming moves open due dates and the deadline later by " +
          "the working days it was paused."
        : "Completed. Its tasks are frozen for employees and no reminders go out. Reopen it to carry on."}
    </div>
  );
}

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

/** What resume did, in words: "Resumed. 4 due dates and the deadline moved 3 working days later." */
export function resumedNotice({ moved_working_days: days, moved_tasks: tasks }: ProjectResumed): string {
  if (days === 0) return "Resumed. No working days were lost while it was paused.";
  const later = `moved ${plural(days, "working day", "working days")} later.`;
  return tasks > 0
    ? `Resumed. ${plural(tasks, "due date", "due dates")} and the deadline ${later}`
    : `Resumed. The deadline ${later}`;
}

/** What pausing, completing or archiving does to an open AI plan: it's discarded. */
export function openPlanNote(openPlan: Plan | null | undefined): string | null {
  if (!openPlan) return null;
  return openPlan.status === "ready"
    ? "The AI plan waiting for review is discarded."
    : "The AI plan being drafted is discarded.";
}

/**
 * Pause, Resume, Complete or Reopen, as the project's state allows, for the page header (admins).
 * Pause and Complete confirm in a dialog that says what will happen; Resume and Reopen act at
 * once and `onDone` says what happened. The page owns `action`, and shows its error under the
 * header; the dialog shows it too.
 */
export function HoldActions({
  project,
  openPlan,
  action,
  onDone,
}: {
  project: Project;
  openPlan: Plan | null | undefined;
  action: ReturnType<typeof useProjectAction>;
  onDone: (notice: string | undefined) => void;
}) {
  const [confirming, setConfirming] = useState<"pause" | "complete" | null>(null);
  const first = useRef<HTMLButtonElement>(null);
  // After a dialog's action, focus goes on to the state button. In an effect, so it runs after the
  // dialog's own cleanup, which hands focus back to what opened it (Complete's button may be gone).
  const refocus = useRef(false);
  useEffect(() => {
    if (!refocus.current || confirming) return;
    refocus.current = false;
    first.current?.focus();
  });

  const run = (which: ProjectAction) => {
    if (action.isPending) return; // not disabled while saving: a disabled button drops focus
    onDone(undefined); // an earlier notice no longer says what just happened
    action.mutate(
      { id: project.id, action: which },
      {
        onSuccess: (answer) => {
          refocus.current = confirming !== null; // Resume and Reopen keep focus on their own button
          setConfirming(null);
          if (which === "resume") onDone(resumedNotice(answer as ProjectResumed));
          else onDone(which === "reopen" ? "Reopened." : undefined);
        },
      },
    );
  };
  const confirm = (which: "pause" | "complete") => {
    action.reset(); // an earlier refusal isn't about this
    setConfirming(which);
  };
  const close = () => {
    setConfirming(null);
    action.reset();
  };

  const firstAction =
    project.status === "paused"
      ? { label: "Resume", go: () => run("resume") }
      : project.status === "completed"
        ? { label: "Reopen", go: () => run("reopen") }
        : { label: "Pause", go: () => confirm("pause") };
  const openTasks = project.stats.total_tasks - project.stats.completed;
  const planNote = openPlanNote(openPlan);

  return (
    <>
      {/* one button whose words change (Pause, Resume, Reopen), so focus stays on it as the state changes */}
      <button ref={first} className="button" onClick={firstAction.go}>
        {firstAction.label}
      </button>
      {project.status !== "completed" && (
        <button className="button" onClick={() => confirm("complete")}>
          Complete
        </button>
      )}
      {confirming && (
        <Dialog
          title={confirming === "pause" ? `Pause "${project.name}"?` : `Complete "${project.name}"?`}
          onClose={close}
        >
          {/* only this dialog's own refusal: an earlier one can outlive reset() for a render */}
          <ErrorBanner error={action.variables?.action === confirming ? action.error : null} />
          {confirming === "pause" ? (
            <p>
              Employees can't change its tasks, no reminders go out and nothing in it counts as late. Resuming moves
              open due dates and the deadline later by the working days it was paused.
            </p>
          ) : (
            <p>
              {openTasks > 0
                ? `${plural(openTasks, "task is", "tasks are")} still open. They stay as they are, frozen for ` +
                  "employees, and no reminders go out. "
                : "Every task is done. "}
              You can reopen it later.
            </p>
          )}
          {planNote && <p>{planNote}</p>}
          <div className="form-actions">
            <button className="button" onClick={close}>
              Cancel
            </button>
            <button className="button primary" onClick={() => run(confirming)}>
              {confirming === "pause" ? "Pause project" : "Complete project"}
            </button>
          </div>
        </Dialog>
      )}
    </>
  );
}
