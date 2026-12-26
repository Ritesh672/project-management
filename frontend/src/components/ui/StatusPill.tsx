import { ChevronDown } from "lucide-react";
import { useEffect, useId, useRef, useState, type FocusEvent, type KeyboardEvent } from "react";

import type { TaskStatus } from "../../api/types";
import { STATUS_LABEL } from "../format";

const STATUSES: TaskStatus[] = ["todo", "in_progress", "completed"];

/**
 * Whether focus left `currentTarget` for somewhere else on the page. Switching to another window
 * also blurs, with nowhere to go: that keeps things open, so focus comes back to where it was.
 */
export function leftFor(event: FocusEvent<HTMLElement>): boolean {
  const next = event.relatedTarget as Node | null;
  if (next) return !event.currentTarget.contains(next);
  return document.hasFocus();
}

/** A task's status as a solid pill. Colour comes from the status, never from anything else. */
export function StatusPill({ status }: { status: TaskStatus }) {
  return <span className={`status-pill status-${status}`}>{STATUS_LABEL[status]}</span>;
}

/**
 * The other statuses as pill buttons, for changing or moving a task. Focus starts on the first;
 * arrow keys go between them without changing anything; Enter or a click picks one; Escape
 * closes. (A native select changes the status on the first arrow key in Chrome on Windows, so a
 * keyboard user would save a status, or complete a task, just by looking through the options.)
 */
export function StatusChoices({
  id,
  label,
  visibleLabel,
  current,
  onChoose,
  onClose,
}: {
  id: string;
  label: string;
  visibleLabel: string;
  current: TaskStatus;
  onChoose: (status: TaskStatus) => void;
  onClose: () => void;
}) {
  const group = useRef<HTMLDivElement>(null);
  useEffect(() => group.current?.querySelector("button")?.focus(), []);

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const buttons = [...(group.current?.querySelectorAll("button") ?? [])];
    const index = buttons.indexOf(document.activeElement as HTMLButtonElement);
    const step = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1 }[event.key];
    if (event.key === "Escape") {
      event.preventDefault();
      onClose();
    } else if (step) {
      event.preventDefault();
      buttons[(index + step + buttons.length) % buttons.length]?.focus();
    }
  };

  return (
    <div ref={group} id={id} className="status-choices" role="group" aria-label={label} onKeyDown={onKeyDown}>
      <span className="choices-label" aria-hidden="true">
        {visibleLabel}
      </span>
      {STATUSES.filter((s) => s !== current).map((s) => (
        <button key={s} type="button" className={`status-pill status-${s}`} onClick={() => onChoose(s)}>
          {STATUS_LABEL[s]}
        </button>
      ))}
    </div>
  );
}

/**
 * The status pill as a button for people allowed to change it: it opens the other statuses
 * beneath it. Choosing one closes them and leaves focus on the pill, which then reads the new
 * status; clicking or tabbing away closes them too.
 */
export function StatusMenu({
  status,
  title,
  onChange,
}: {
  status: TaskStatus;
  title: string;
  onChange: (status: TaskStatus) => void;
}) {
  const [open, setOpen] = useState(false);
  const toggle = useRef<HTMLButtonElement>(null);
  const choicesId = useId();
  const close = () => {
    setOpen(false);
    toggle.current?.focus();
  };

  return (
    <div className="status-menu" onBlur={(e) => open && leftFor(e) && setOpen(false)}>
      <button
        ref={toggle}
        type="button"
        className={`status-pill status-toggle status-${status}`}
        aria-label={`Status of ${title}: ${STATUS_LABEL[status]}`}
        aria-expanded={open}
        aria-controls={open ? choicesId : undefined}
        onClick={() => setOpen(!open)}
        onKeyDown={(e) => e.key === "Escape" && open && close()}
      >
        {STATUS_LABEL[status]}
        <ChevronDown size={14} aria-hidden="true" />
      </button>
      {open && (
        <StatusChoices
          id={choicesId}
          label={`Change "${title}" to`}
          visibleLabel="Change to"
          current={status}
          onChoose={(next) => {
            close();
            onChange(next);
          }}
          onClose={close}
        />
      )}
    </div>
  );
}
