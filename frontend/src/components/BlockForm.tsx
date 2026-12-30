import { useEffect, useId, useRef, useState, type FormEvent } from "react";

import { ApiError } from "../api/client";
import { useSetBlocked } from "../api/tasks";
import type { Task } from "../api/types";
import { ErrorBanner } from "./Feedback";
import { Dialog } from "./ui/Dialog";

/** The reason form, used in its own dialog (My work) and inside a task's details. */
export function BlockForm({
  task,
  onDone,
  onCancel,
}: {
  task: Task;
  onDone: (task: Task) => void;
  onCancel: () => void;
}) {
  const setBlocked = useSetBlocked();
  const [reason, setReason] = useState("");
  const [blank, setBlank] = useState(false); // spaces alone pass `required`, so the form checks
  const fieldErrors = setBlocked.error instanceof ApiError ? setBlocked.error.fieldErrors() : {};
  const problem = blank ? "This can't be blank." : fieldErrors.blocked_reason;
  const problemId = useId(); // the form can be on screen twice (My work and a task's details)
  const box = useRef<HTMLTextAreaElement>(null);
  useEffect(() => box.current?.focus(), []); // the form replaces what had focus: start in the box

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (setBlocked.isPending) return; // not disabled while saving: a disabled button drops focus
    if (!reason.trim()) {
      setBlank(true);
      box.current?.focus();
      return;
    }
    setBlocked.mutate({ id: task.id, reason: reason.trim() }, { onSuccess: onDone });
  };

  return (
    <form className="form" onSubmit={submit}>
      <ErrorBanner error={setBlocked.error} inlineFields={["blocked_reason"]} />
      <label>
        What's stopping you?
        <textarea
          ref={box}
          rows={3}
          required
          maxLength={200}
          value={reason}
          aria-invalid={problem ? true : undefined}
          aria-describedby={problem ? problemId : undefined}
          onChange={(e) => {
            setReason(e.target.value);
            setBlank(false); // a message about the last try goes as soon as they type
            if (setBlocked.isError) setBlocked.reset(); // never while saving: that would drop onSuccess
          }}
          placeholder="For example: waiting for the API keys from the client"
        />
        {problem && (
          <span id={problemId} className="field-error">
            {problem}
          </span>
        )}
        <span className="hint">
          Admins and this project's members can read it on the task. Clear it once you can carry on.
        </span>
      </label>
      <div className="form-actions">
        <button type="button" className="button" onClick={onCancel}>
          Cancel
        </button>
        <button className="button primary">Flag as blocked</button>
      </div>
    </form>
  );
}

export function BlockDialog({ task, onClose }: { task: Task; onClose: () => void }) {
  return (
    <Dialog title={`Flag "${task.title}" as blocked`} onClose={onClose}>
      <BlockForm task={task} onDone={onClose} onCancel={onClose} />
    </Dialog>
  );
}
