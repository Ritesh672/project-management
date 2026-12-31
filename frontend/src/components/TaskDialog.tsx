import { useRef, type ReactNode } from "react";

import type { Task } from "../api/types";
import { TaskComments } from "./TaskComments";
import { Dialog } from "./ui/Dialog";

/**
 * The task panel: the task itself (the admin's form or the read-only details, as `children`) with
 * its discussion beside it, or under it on a phone. `children` get the `close` to use: like Escape
 * and the backdrop, it asks before losing a comment that was typed and not added.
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
  children: (close: () => void) => ReactNode;
}) {
  const draft = useRef("");
  const close = () => {
    if (draft.current.trim() && !window.confirm("Your comment hasn't been added. Close and lose it?")) return;
    onClose();
  };
  return (
    <Dialog title={title} wide onClose={close}>
      <div className="task-panel">
        <div>{children(close)}</div>
        <TaskComments task={task} archived={archived} onDraft={(text) => (draft.current = text)} />
      </div>
    </Dialog>
  );
}
