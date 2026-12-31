import { useDraggable, useDroppable } from "@dnd-kit/core";
import { ChevronDown, GripVertical } from "lucide-react";
import { useCallback, useId, useRef, useState, type KeyboardEvent } from "react";

import { useMe } from "../api/auth";
import type { Task, TaskStatus } from "../api/types";
import { frozenLabel, onHold } from "./projectState";
import { Avatar } from "./ui/Avatar";
import { BlockedPill } from "./ui/BlockedPill";
import { DueDate } from "./ui/DueDate";
import { PriorityIcon } from "./ui/PriorityIcon";
import { leftFor, StatusChoices } from "./ui/StatusPill";

/** What a card tells its board. */
export type CardActions = {
  onOpen: (task: Task) => void;
  onMove: (task: Task, status: TaskStatus) => void;
  /** A key pressed on the card's handle. */
  onHandleKey: (event: KeyboardEvent, task: Task) => void;
  /** Focus left the handle for somewhere else on the page. */
  onHandleLeft: () => void;
};

/**
 * One task on the board. Someone who may move it drags it: by the mouse from anywhere on the card,
 * by a finger held on it, or with the keyboard from its handle. Its Move button does the same
 * without dragging. `held` says how it is being carried now, if it is.
 */
export function BoardCard({
  task,
  readOnly,
  held,
  actions,
}: {
  task: Task;
  /** An archived project: nobody moves its cards. */
  readOnly: boolean;
  held: "pointer" | "keyboard" | null;
  actions: CardActions;
}) {
  const { data: me } = useMe();
  const isAdmin = me?.role === "admin";
  const frozen = !isAdmin && onHold(task.project.status); // the server refuses an employee's change
  const canMove = !readOnly && (isAdmin || (task.assignee?.id === me?.id && !frozen));
  const drag = useDraggable({ id: task.id, data: { task }, disabled: !canMove });
  const drop = useDroppable({ id: task.id, data: { status: task.status, before: task.id } });
  const { setNodeRef: setDragRef } = drag;
  const { setNodeRef: setDropRef } = drop;
  const setRef = useCallback(
    (element: HTMLLIElement | null) => {
      setDragRef(element);
      setDropRef(element);
    },
    [setDragRef, setDropRef],
  );
  const [choosing, setChoosing] = useState(false);
  const toggle = useRef<HTMLButtonElement>(null);
  const choicesId = useId();

  const closeChoices = () => {
    setChoosing(false);
    toggle.current?.focus();
  };

  return (
    <li
      ref={setRef}
      {...drag.listeners}
      className={cardClass(task, canMove ? "card-movable" : "", held ? `card-held-${held}` : "")}
      // the choices close when focus leaves the card, so only one card has them open
      onBlur={(e) => choosing && leftFor(e) && setChoosing(false)}
    >
      {canMove && (
        <button
          type="button"
          className="card-handle"
          data-handle={task.id}
          title="Drag to move"
          aria-label={`Drag "${task.title}"`}
          aria-pressed={held === "keyboard"}
          aria-describedby={drag.attributes["aria-describedby"]}
          onKeyDown={(e) => actions.onHandleKey(e, task)}
          onBlur={(e) => leftFor(e) && actions.onHandleLeft()}
        >
          <GripVertical size={16} aria-hidden="true" />
        </button>
      )}
      <div className="card-body">
        <div className="card-head">
          <button className="link-button card-title" onClick={() => actions.onOpen(task)}>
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
        {choosing && canMove && (
          <StatusChoices
            id={choicesId}
            label={`Move "${task.title}" to`}
            visibleLabel="Move to"
            current={task.status}
            onChoose={(status) => {
              setChoosing(false);
              actions.onMove(task, status);
            }}
            onClose={closeChoices}
          />
        )}
        <CardFacts task={task} showAssignee={isAdmin} />
      </div>
    </li>
  );
}

/** The card that follows the pointer: the same face, nothing to press. */
export function LiftedCard({ task }: { task: Task }) {
  const { data: me } = useMe();
  return (
    <div className={cardClass(task, "card-lifted")}>
      <span className="card-handle">
        <GripVertical size={16} aria-hidden="true" />
      </span>
      <div className="card-body">
        <span className="card-title">{task.title}</span>
        <CardFacts task={task} showAssignee={me?.role === "admin"} />
      </div>
    </div>
  );
}

const cardClass = (task: Task, ...more: string[]) =>
  ["task-card", task.blocked_reason ? "task-card-blocked" : "", ...more].filter(Boolean).join(" ");

function CardFacts({ task, showAssignee }: { task: Task; showAssignee: boolean }) {
  return (
    <>
      {task.blocked_reason && <BlockedPill reason={task.blocked_reason} />}
      <div className="card-meta">
        {showAssignee &&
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
    </>
  );
}
