import { useEffect, useRef, useState } from "react";

import { useMe } from "../api/auth";
import { useSetBlocked } from "../api/tasks";
import type { Task } from "../api/types";
import { BlockForm } from "./BlockForm";
import { ErrorBanner } from "./Feedback";
import { holdLabel, onHold } from "./projectState";
import { TaskDialog } from "./TaskDialog";
import { BlockedPill } from "./ui/BlockedPill";
import { DueDate } from "./ui/DueDate";
import { PriorityIcon } from "./ui/PriorityIcon";
import { StatusPill } from "./ui/StatusPill";

/**
 * What an employee sees on opening a task: everything about it, and, if it's theirs, the one thing
 * they can say about it besides its status: that they're blocked, and why. The reason form opens in
 * the same dialog; when it closes, focus goes back to the button that opened it. A colleague's task
 * is read-only and says who can change it. Admins see it in an archived project, where nothing can
 * change. The discussion is TaskDialog's.
 */
export function TaskDetails({
  task: initial,
  archived = false,
  onClose,
}: {
  task: Task;
  archived?: boolean;
  onClose: () => void;
}) {
  const { data: me } = useMe();
  const [task, setTask] = useState(initial); // shows a flag set or cleared here straight away
  const [flagging, setFlagging] = useState(false);
  const setBlocked = useSetBlocked();
  const flagButton = useRef<HTMLButtonElement>(null);
  // a paused or completed project's tasks are frozen for their employee (the server refuses a change)
  const frozen = me?.role !== "admin" && onHold(task.project.status);
  const mine = task.assignee?.id === me?.id;
  const canFlag = mine && task.status !== "completed" && !frozen && !archived;

  const returnFocus = useRef(false);
  const backToDetails = (updated?: Task) => {
    if (updated) setTask(updated);
    returnFocus.current = true;
    setFlagging(false);
  };
  useEffect(() => {
    // After the details are back on screen (not before: the button doesn't exist until then).
    if (flagging || !returnFocus.current) return;
    returnFocus.current = false;
    flagButton.current?.focus();
  }, [flagging]);

  return (
    <TaskDialog
      title={flagging ? `Flag "${task.title}" as blocked` : task.title}
      task={task}
      archived={archived}
      onClose={onClose}
    >
      {(close, raiseIssue) =>
        flagging ? (
          <BlockForm task={task} onDone={backToDetails} onCancel={() => backToDetails()} />
        ) : (
          <>
            <ErrorBanner error={setBlocked.error} />
            {task.blocked_reason && (
              <div className="blocked-note">
                <BlockedPill reason={task.blocked_reason} />
                <p aria-hidden="true">{task.blocked_reason}</p>
              </div>
            )}
            <p className={task.description ? "pre-wrap" : "hint"}>{task.description || "No description."}</p>
            <dl className="details">
              <dt>Status</dt>
              <dd>
                <StatusPill status={task.status} />
              </dd>
              <dt>Assignee</dt>
              <dd>{!task.assignee ? "Unassigned" : mine ? "You" : task.assignee.name}</dd>
              <dt>Priority</dt>
              <dd>
                <PriorityIcon priority={task.priority} showLabel />
              </dd>
              <dt>Due</dt>
              <dd>
                <DueDate task={task} />
              </dd>
              <dt>Estimate</dt>
              <dd className="num">{task.estimate_hours} h</dd>
              {task.job_role && (
                <>
                  <dt>Job role</dt>
                  <dd>{task.job_role}</dd>
                </>
              )}
              <dt>Project</dt>
              <dd>
                {task.project.name}
                {onHold(task.project.status) && <span className="frozen-note">{holdLabel(task.project.status)}</span>}
              </dd>
            </dl>
            {archived && (
              <p className="hint">This project is archived, so its tasks can't change until it's restored.</p>
            )}
            {frozen && !archived && (
              <p className="hint">
                {task.project.status === "paused"
                  ? "This project is paused, so its tasks can't change until an admin resumes it."
                  : "This project is completed, so its tasks can't change unless an admin reopens it."}
              </p>
            )}
            {!mine && !frozen && !archived && (
              <p className="hint">
                Only {task.assignee ? `${task.assignee.name} or ` : ""}an admin can change this task.
              </p>
            )}
            <div className="form-actions">
              <div className="actions-start">
                {canFlag && (
                  // One button whose words change, so focus stays on it when the flag is cleared.
                  <button
                    ref={flagButton}
                    className="button"
                    onClick={() =>
                      task.blocked_reason
                        ? setBlocked.mutate({ id: task.id, reason: null }, { onSuccess: setTask })
                        : setFlagging(true)
                    }
                  >
                    {task.blocked_reason ? "Unblock" : "Flag blocked"}
                  </button>
                )}
                {raiseIssue}
              </div>
              <button className="button" onClick={close}>
                Close
              </button>
            </div>
          </>
        )
      }
    </TaskDialog>
  );
}
