import { ChevronDown } from "lucide-react";
import { useId, useRef, useState } from "react";

import { useMe } from "../api/auth";
import { useBoardColumn, useChangeStatus } from "../api/tasks";
import type { Task, TaskFilters, TaskStatus } from "../api/types";
import { ErrorBanner } from "./Feedback";
import { STATUS_LABEL } from "./format";
import { Avatar } from "./ui/Avatar";
import { BlockedPill } from "./ui/BlockedPill";
import { DueDate } from "./ui/DueDate";
import { frozenLabel, onHold } from "./projectState";
import { PriorityIcon } from "./ui/PriorityIcon";
import { leftFor, StatusChoices } from "./ui/StatusPill";

const STATUSES: TaskStatus[] = ["todo", "in_progress", "completed"];

type Move = (task: Task, status: TaskStatus) => void;

/**
 * A project's tasks as columns by status, Notion-style: the same filters and order as the
 * table. A card moves with its Move button (no drag and drop); after a move, focus goes to the
 * column it landed in and the move is announced.
 */
export function TaskBoard({
  projectId,
  filters,
  onOpen,
  onShowAll,
  readOnly = false,
}: {
  projectId: number;
  filters: TaskFilters;
  onOpen: (task: Task) => void;
  onShowAll: (status: TaskStatus) => void;
  /** An archived project: cards have no Move. */
  readOnly?: boolean;
}) {
  const changeStatus = useChangeStatus();
  const headings = useRef<Partial<Record<TaskStatus, HTMLHeadingElement | null>>>({});
  const [announcement, setAnnouncement] = useState("");
  // A status filter narrows the board to those columns, as it narrows the table to those rows.
  const columns = filters.status.length ? STATUSES.filter((s) => filters.status.includes(s)) : STATUSES;

  const move: Move = (task, status) => {
    // Focus follows the card to its new column; if the status filter hides that column, it stays
    // on the column the card left. The announcement waits for the server.
    const hidden = !headings.current[status];
    const target = headings.current[status] ?? headings.current[task.status];
    changeStatus.mutate(
      { id: task.id, status },
      {
        onSuccess: () =>
          setAnnouncement(
            `Moved "${task.title}" to ${STATUS_LABEL[status]}${hidden ? " (hidden by the status filter)" : ""}.`,
          ),
        onError: () => {
          setAnnouncement(`Couldn't move "${task.title}".`);
          headings.current[task.status]?.focus(); // the card went back: so does focus
        },
      },
    );
    requestAnimationFrame(() => target?.focus());
  };

  return (
    <>
      <ErrorBanner error={changeStatus.error} />
      <p className="sr-only" role="status">
        {announcement}
      </p>
      <div className="board">
        {columns.map((status) => (
          <BoardColumn
            key={status}
            projectId={projectId}
            filters={filters}
            status={status}
            headingRef={(el) => (headings.current[status] = el)}
            onOpen={onOpen}
            onMove={readOnly ? undefined : move}
            onShowAll={() => onShowAll(status)}
          />
        ))}
      </div>
    </>
  );
}

function BoardColumn({
  projectId,
  filters,
  status,
  headingRef,
  onOpen,
  onMove,
  onShowAll,
}: {
  projectId: number;
  filters: TaskFilters;
  status: TaskStatus;
  headingRef: (el: HTMLHeadingElement | null) => void;
  onOpen: (task: Task) => void;
  onMove?: Move;
  onShowAll: () => void;
}) {
  const column = useBoardColumn(projectId, filters, status);
  const tasks = column.data?.items ?? [];
  const total = column.data?.total ?? 0;
  const headingId = `column-${status}`;

  return (
    <section className="board-column" aria-labelledby={headingId}>
      <h3 className="column-head" id={headingId} ref={headingRef} tabIndex={-1}>
        <span className={`column-dot status-${status}`} aria-hidden="true" />
        {STATUS_LABEL[status]}
        <span className="column-count num">{column.data ? total : ""}</span>
        {column.data && <span className="sr-only">, {total === 1 ? "1 task" : `${total} tasks`}</span>}
      </h3>
      <ErrorBanner error={column.error} />
      {column.isPending && (
        <div className="card-skeleton" role="status">
          <span className="sr-only">Loading {STATUS_LABEL[status]} tasks</span>
        </div>
      )}
      {column.data && tasks.length === 0 && <p className="column-empty">No tasks</p>}
      {tasks.length > 0 && (
        <ul className="card-list">
          {tasks.map((task) => (
            <BoardCard key={task.id} task={task} onOpen={onOpen} onMove={onMove} />
          ))}
        </ul>
      )}
      {total > tasks.length && (
        <p className="column-more">
          Showing {tasks.length} of {total}.{" "}
          <button className="link-button" onClick={onShowAll}>
            See all in the table
          </button>
        </p>
      )}
    </section>
  );
}

/** Without `onMove` (an archived project) the card has no Move. */
function BoardCard({ task, onOpen, onMove }: { task: Task; onOpen: (task: Task) => void; onMove?: Move }) {
  const { data: me } = useMe();
  const isAdmin = me?.role === "admin";
  const frozen = !isAdmin && onHold(task.project.status); // the server refuses an employee's change
  const canMove = !!onMove && (isAdmin || (task.assignee?.id === me?.id && !frozen));
  const [choosing, setChoosing] = useState(false);
  const toggle = useRef<HTMLButtonElement>(null);
  const choicesId = useId();

  const closeChoices = () => {
    setChoosing(false);
    toggle.current?.focus();
  };

  return (
    <li
      className={`task-card${task.blocked_reason ? " task-card-blocked" : ""}`}
      // the choices close when focus leaves the card, so only one card has them open
      onBlur={(e) => choosing && leftFor(e) && setChoosing(false)}
    >
      <div className="card-head">
        <button className="link-button card-title" onClick={() => onOpen(task)}>
          {task.title}
        </button>
        {canMove && (
          <button
            ref={toggle}
            type="button"
            className="move-toggle"
            aria-label={`Move "${task.title}"`}
            aria-expanded={choosing}
            aria-controls={choosing ? choicesId : undefined}
            onClick={() => setChoosing(!choosing)}
            onKeyDown={(e) => e.key === "Escape" && choosing && closeChoices()}
          >
            Move
            <ChevronDown size={14} aria-hidden="true" />
          </button>
        )}
        {frozen && <span className="frozen-note">{frozenLabel(task.project.status)}</span>}
      </div>
      {choosing && onMove && (
        <StatusChoices
          id={choicesId}
          label={`Move "${task.title}" to`}
          visibleLabel="Move to"
          current={task.status}
          onChoose={(status) => {
            setChoosing(false);
            onMove(task, status);
          }}
          onClose={closeChoices}
        />
      )}
      {task.blocked_reason && <BlockedPill reason={task.blocked_reason} />}
      <div className="card-meta">
        {isAdmin &&
          (task.assignee ? (
            <span title={task.assignee.name}>
              <Avatar name={task.assignee.name} size="sm" />
              <span className="sr-only">Assigned to {task.assignee.name}</span>
            </span>
          ) : (
            <span className="hint">Unassigned</span>
          ))}
        <PriorityIcon priority={task.priority} />
        <DueDate task={task} relative />
      </div>
    </li>
  );
}
