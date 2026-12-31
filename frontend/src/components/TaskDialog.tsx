import { useRef, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";

import { useFileOnItsWay, type AttachmentSubject } from "../api/attachments";
import { useMe } from "../api/auth";
import type { Issue, Task } from "../api/types";
import { Attachments } from "./Attachments";
import { Comments } from "./Comments";
import { IssueForm } from "./IssueForm";
import { issuesReadOnly } from "./issues";
import { Dialog } from "./ui/Dialog";

/**
 * The task panel: the task itself (the admin's form or the read-only details, as `children`) with
 * its files under it and its discussion beside it, or below on a phone. `children` get the `close`
 * to use: like Escape and the backdrop, it asks before losing a comment that was typed and not added,
 * or sight of a file still on its way. They also place
 * the Raise issue button among their actions (null where the server would refuse); its form opens
 * over the task, so nothing half-typed here is lost.
 */
export function TaskDialog({
  title,
  task,
  archived = false,
  onClose,
  children,
}: {
  title: string;
  task: Task;
  archived?: boolean;
  onClose: () => void;
  children: (close: () => void, raiseIssue: ReactNode) => ReactNode;
}) {
  const draft = useRef("");
  const isAdmin = useMe().data?.role === "admin";
  const [raising, setRaising] = useState(false);
  const [raised, setRaised] = useState<Issue | null>(null);
  const files: AttachmentSubject = { kind: "task", id: task.id };
  const fileOnItsWay = useFileOnItsWay(files);
  const mayLeave = () => {
    if (draft.current.trim() && !window.confirm("Your comment hasn't been added. Close and lose it?")) return false;
    const file = fileOnItsWay();
    return (
      !file ||
      window.confirm(
        `"${file.name}" is still uploading. Close anyway? The upload carries on; open this task again to see whether it worked.`,
      )
    );
  };
  const close = () => mayLeave() && onClose();
  const raiseIssue = issuesReadOnly(isAdmin, archived, task.project.status) ? null : (
    <button type="button" className="button" onClick={() => setRaising(true)}>
      Raise issue
    </button>
  );
  return (
    <Dialog title={title} wide onClose={close}>
      <div className="task-panel">
        <div>
          {raised && (
            <div className="banner banner-done" role="status">
              Issue raised.{" "}
              <Link
                to={`/issues/${raised.id}`}
                onClick={(event) => {
                  if (event.ctrlKey || event.metaKey || event.shiftKey) return; // a new tab: the task stays open
                  if (!mayLeave()) event.preventDefault();
                }}
              >
                Open the issue
              </Link>
            </div>
          )}
          {children(close, raiseIssue)}
          <Attachments about={files} status={task.project.status} archived={archived} assignee={task.assignee} />
        </div>
        <Comments
          about={{ kind: "task", id: task.id }}
          project={task.project}
          archived={archived}
          onDraft={(text) => (draft.current = text)}
        />
      </div>
      {raising && (
        <IssueForm
          projectId={task.project.id}
          task={{ id: task.id, title: task.title }}
          onClose={() => setRaising(false)}
          onSaved={(issue) => {
            setRaising(false);
            setRaised(issue);
          }}
        />
      )}
    </Dialog>
  );
}
