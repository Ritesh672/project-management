import {
  DndContext,
  DragOverlay,
  MouseSensor,
  TouchSensor,
  useDroppable,
  useSensor,
  useSensors,
  type CollisionDetection,
} from "@dnd-kit/core";
import { useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent } from "react";

import { ApiError } from "../api/client";
import { BOARD_COLUMN_SIZE, useBoardColumn, useMoveCard } from "../api/tasks";
import type { CardMove, Task, TaskFilters, TaskStatus } from "../api/types";
import { REDUCED_MOTION, useMediaQuery } from "../hooks/useMediaQuery";
import { isFiltered } from "../hooks/useTaskFilters";
import { BoardCard, LiftedCard, type CardActions } from "./BoardCard";
import {
  applyMove,
  describePlace,
  placeBefore,
  placeOf,
  stepFrom,
  type Column,
  type Columns,
  type Place,
} from "./boardMoves";
import { ErrorBanner } from "./Feedback";
import { STATUS_LABEL, STATUSES } from "./format";

/** A card picked up and not yet put down, over the columns as they were then: a reload meanwhile
 *  doesn't move anything under the pointer. */
type Held = CardMove & { from: Columns; by: "pointer" | "keyboard" };
/** A card dropped, or sent with Move, while it is saved. It shows there only under the filters it
 *  was moved under. */
type Saving = CardMove & { view: string };
type Refusal = { task: Task; reason: string };

const HOW_TO_DRAG =
  "Press Space to pick up the card, the arrow keys to move it, Space again to drop it, or Escape to put it back.";
// The board speaks for itself, with the column's name and the place in it.
const SILENT = {
  onDragStart: () => undefined,
  onDragOver: () => undefined,
  onDragEnd: () => undefined,
  onDragCancel: () => undefined,
};
// At an edge the page or board scrolls along: slow enough to stop at the next column on a phone.
const EDGE_SCROLL = { acceleration: 4 };
const GAP = 12; // px either side of a column that still counts as it: the space between two

/**
 * What the pointer is at: the card it would push down, or the end of a column. It reads where the
 * cards are now, since they shift as the gap moves, and leaves out the held card, so the gap
 * can't flicker between two places. Left or right of the board it is nowhere, and the card goes back.
 */
const underPointer: CollisionDetection = ({ active, pointerCoordinates, droppableContainers }) => {
  if (!pointerCoordinates) return [];
  const { x, y } = pointerCoordinates;
  const column = droppableContainers.find(({ data, node }) => {
    if (data.current?.before !== null || !node.current) return false;
    const { left, right } = node.current.getBoundingClientRect();
    return x >= left - GAP && x <= right + GAP;
  });
  if (!column) return [];
  const below = droppableContainers
    .filter((c) => c.data.current?.status === column.id && c.id !== column.id && c.id !== active.id)
    .flatMap(({ id, node }) => {
      const box = node.current?.getBoundingClientRect();
      return box && y < box.top + box.height / 2 ? [{ id, top: box.top }] : [];
    })
    .sort((a, b) => a.top - b.top);
  return [{ id: below[0]?.id ?? column.id }];
};

/** Why a move was refused, for the person who made it. `above` is the card it was to follow, if
 *  that one's own move there was refused. */
function reasonFor(error: Error, above: Task | undefined): string {
  if (!(error instanceof ApiError)) return error.message;
  if (error.status === 404) return "It's no longer on this board.";
  if (error.status === 409 && error.fieldErrors().after_id)
    return above
      ? `It was to go under "${above.title}", which couldn't move there.`
      : "Someone else changed that column first. The board is up to date now, so try again.";
  return error.status >= 500 && error.requestId ? `${error.message} Reference ${error.requestId}` : error.message;
}

/**
 * A project's tasks as columns by status, sharing the table's filters. Cards keep the order people
 * give them. A drop, or a choice from Move, shows at once and is saved behind it; if the server
 * refuses, the card goes back and a message says why. Everything is also announced for screen readers.
 */
export function TaskBoard({
  projectId,
  filters,
  onOpen,
  onShowAll,
  onClearFilters,
  readOnly = false,
}: {
  projectId: number;
  filters: TaskFilters;
  onOpen: (task: Task) => void;
  onShowAll: (status: TaskStatus) => void;
  onClearFilters: () => void;
  /** An archived project: no card moves. */
  readOnly?: boolean;
}) {
  const queries = {
    todo: useBoardColumn(projectId, filters, "todo"),
    in_progress: useBoardColumn(projectId, filters, "in_progress"),
    review: useBoardColumn(projectId, filters, "review"),
    completed: useBoardColumn(projectId, filters, "completed"),
  };
  const moveCard = useMoveCard(projectId);
  const [held, setHeld] = useState<Held | null>(null);
  const [saving, setSaving] = useState<Saving[]>([]);
  const [refusals, setRefusals] = useState<Refusal[]>([]);
  const refusedMoves = useRef(new Map<number, CardMove>()); // by card: what a card dropped under it needs to know
  const [announcement, setAnnouncement] = useState("");
  const headings = useRef<Partial<Record<TaskStatus, HTMLHeadingElement | null>>>({});
  const board = useRef<HTMLDivElement>(null);
  const reducedMotion = useMediaQuery(REDUCED_MOTION);
  const sensors = useSensors(
    useSensor(MouseSensor, { activationConstraint: { distance: 6 } }), // a click still opens the task
    useSensor(TouchSensor, { activationConstraint: { delay: 250, tolerance: 8 } }), // a swipe still scrolls
  );

  // A status filter narrows the board to those columns, as it narrows the table to those rows.
  const statuses = filters.status.length ? STATUSES.filter((s) => filters.status.includes(s)) : STATUSES;
  const loaded: Columns = {};
  for (const status of statuses) {
    const page = queries[status].data;
    if (page) loaded[status] = { tasks: page.items, total: page.total };
  }
  // What the server last said, with the moves it is still saving on top: reloads can come and go.
  const view = JSON.stringify(filters);
  const settled = saving.filter((move) => move.view === view).reduce(applyMove, loaded);
  const columns = held ? applyMove(held.from, held) : settled;
  const nothingMatches =
    isFiltered(filters) && statuses.every((s) => !queries[s].isPlaceholderData && columns[s]?.total === 0);

  // Focus stays on the handle of a card moved with the keyboard, though React makes the card anew
  // in another column; if the card is no longer shown, on its column's heading.
  const followed = useRef<{ id: number; status: TaskStatus } | null>(null);
  useLayoutEffect(() => {
    if (!followed.current || document.activeElement !== document.body) return;
    const { id, status } = followed.current;
    const handle = board.current?.querySelector<HTMLElement>(`[data-handle="${id}"]`);
    (handle ?? headings.current[status])?.focus();
  });
  // The whole card comes into view, not only its handle, as it is carried and when it is refused and
  // goes back: a phone shows about one column.
  useLayoutEffect(() => {
    if (held?.by === "pointer") return;
    const id = held?.task.id ?? refusals.find((r) => r.task.id === followed.current?.id)?.task.id;
    const handle = board.current?.querySelector(`[data-handle="${id}"]`);
    handle?.closest(".task-card")?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }, [held, refusals]);
  // A refusal explains only the moves made around it.
  useEffect(() => {
    if (!held && !saving.length) refusedMoves.current.clear();
  }, [held, saving]);

  const pickUp = (id: number, by: Held["by"]) => {
    const place = placeOf(settled, id);
    if (!place) return;
    const task = settled[place.status]!.tasks[place.index];
    setHeld({ task, status: place.status, afterId: place.afterId, from: settled, by });
    setRefusals([]);
    setAnnouncement(`Picked up "${task.title}". ${describePlace(settled, id)}.`);
  };

  const carryTo = (place: Place) => {
    if (!held || (place.status === held.status && place.afterId === held.afterId)) return;
    const next = { ...held, ...place };
    if (held.by === "keyboard") followed.current = { id: held.task.id, status: place.status };
    setHeld(next);
    setAnnouncement(`${describePlace(applyMove(held.from, next), held.task.id)}.`);
  };

  const putBack = () => {
    if (!held) return;
    setHeld(null);
    setAnnouncement(`"${held.task.title}" is back in ${describePlace(held.from, held.task.id)}.`);
  };

  // Archived by someone else meanwhile: the card is let go.
  useEffect(() => {
    if (readOnly) putBack();
  }, [readOnly]); // only that change lets go; putBack is new on every render

  /** Show the card in its new place and save it behind that. Resolves to whether it was saved. */
  const save = async (task: Task, place: Place, where: string): Promise<boolean> => {
    const move: Saving = { task, ...place, view };
    const settle = (refused: Refusal[]) => {
      setSaving((moves) => moves.filter((m) => m !== move));
      setRefusals((all) => [...all.filter((r) => r.task.id !== task.id), ...refused]); // a card's latest news
    };
    setSaving((moves) => [...moves, move]);
    try {
      await moveCard.mutateAsync(move);
    } catch (error) {
      const above = refusedMoves.current.get(place.afterId as number); // none for the top or the end
      refusedMoves.current.set(task.id, move);
      settle([{ task, reason: reasonFor(error as Error, above?.status === place.status ? above.task : undefined) }]);
      return false;
    }
    refusedMoves.current.delete(task.id);
    settle([]);
    setAnnouncement(`Moved "${task.title}" to ${where}.`);
    return true;
  };

  const drop = () => {
    if (!held) return;
    const { task, status, afterId, from } = held;
    const start = placeOf(from, task.id);
    if (start?.status === status && start.afterId === afterId) return putBack();
    const after = applyMove(from, held);
    const cutOff = placeOf(after, task.id)!.index >= BOARD_COLUMN_SIZE;
    const where = `${describePlace(after, task.id)}${cutOff ? ", below the cards shown here" : ""}`;
    setHeld(null);
    void save(task, { status, afterId }, where);
  };

  const actions: CardActions = {
    onOpen,
    onMove: (task, status) => {
      // Focus follows the card to its new column; if the status filter hides that column, it stays
      // on the column the card left. The announcement waits for the server.
      const hidden = !headings.current[status];
      const target = headings.current[status] ?? headings.current[task.status];
      setRefusals([]);
      const where = `${STATUS_LABEL[status]}${hidden ? " (hidden by the status filter)" : ""}`;
      void save(task, { status, afterId: "end" }, where).then((saved) => {
        // the card went back: so does focus, unless it has moved on
        if (!saved && document.activeElement === target) headings.current[task.status]?.focus();
      });
      requestAnimationFrame(() => target?.focus());
    },
    onHandleKey: (event: KeyboardEvent, task: Task) => {
      const carrying = held?.by === "keyboard";
      if (event.key === " " || event.key === "Enter") {
        event.preventDefault();
        if (event.repeat) return; // a key held down is one press
        if (carrying) return drop();
        followed.current = { id: task.id, status: task.status };
        pickUp(task.id, "keyboard");
      } else if (carrying && event.key === "Escape") {
        event.preventDefault();
        putBack();
      } else if (carrying && event.key.startsWith("Arrow")) {
        event.preventDefault(); // the page doesn't scroll away
        const place = stepFrom(columns, task.id, event.key);
        if (place) carryTo(place);
      }
    },
    onHandleLeft: () => {
      followed.current = null;
      if (held?.by === "keyboard") putBack();
    },
  };

  return (
    <DndContext
      sensors={sensors}
      collisionDetection={underPointer}
      autoScroll={EDGE_SCROLL}
      accessibility={{ announcements: SILENT, screenReaderInstructions: { draggable: HOW_TO_DRAG } }}
      onDragStart={({ active }) => pickUp(Number(active.id), "pointer")}
      onDragOver={({ over }) => {
        if (!held) return;
        const target = over?.data.current as { status: TaskStatus; before: number | null } | undefined;
        const place = target
          ? placeBefore(columns, held.task.id, target.status, target.before)
          : placeOf(held.from, held.task.id);
        if (place) carryTo({ status: place.status, afterId: place.afterId });
      }}
      onDragEnd={drop}
      onDragCancel={putBack}
    >
      {refusals.map(({ task, reason }) => (
        <div key={task.id} className="banner banner-error" role="alert">
          Couldn't move "{task.title}". {reason}
        </div>
      ))}
      <p className="sr-only" role="status">
        {announcement}
      </p>
      {nothingMatches && (
        <p className="board-note">
          No tasks match these filters.{" "}
          <button className="link-button" onClick={onClearFilters}>
            Clear filters
          </button>
        </p>
      )}
      <div className={`board${held?.by === "pointer" ? " board-dragging" : ""}`} ref={board}>
        {statuses.map((status) => (
          <BoardColumn
            key={status}
            status={status}
            query={queries[status]}
            column={columns[status]}
            held={held}
            readOnly={readOnly}
            headingRef={(el) => (headings.current[status] = el)}
            actions={actions}
            onShowAll={() => onShowAll(status)}
          />
        ))}
      </div>
      <DragOverlay dropAnimation={reducedMotion ? null : { duration: 150, easing: "ease-out" }}>
        {held?.by === "pointer" && <LiftedCard task={held.task} />}
      </DragOverlay>
    </DndContext>
  );
}

function BoardColumn({
  status,
  query,
  column,
  held,
  readOnly,
  headingRef,
  actions,
  onShowAll,
}: {
  status: TaskStatus;
  query: ReturnType<typeof useBoardColumn>;
  /** Undefined until it has loaded; nothing can be dropped here before that. */
  column: Column | undefined;
  held: Held | null;
  readOnly: boolean;
  headingRef: (el: HTMLHeadingElement | null) => void;
  actions: CardActions;
  onShowAll: () => void;
}) {
  const { setNodeRef } = useDroppable({ id: status, data: { status, before: null }, disabled: !column });
  const headingId = `column-${status}`;

  return (
    <section className="board-column" aria-labelledby={headingId} ref={setNodeRef}>
      <h3 className="column-head" id={headingId} ref={headingRef} tabIndex={-1}>
        <span className={`column-dot status-${status}`} aria-hidden="true" />
        {STATUS_LABEL[status]}
        <span className="column-count num">{column?.total}</span>
        {column && <span className="sr-only">, {column.total === 1 ? "1 task" : `${column.total} tasks`}</span>}
      </h3>
      {query.error && (
        <>
          <ErrorBanner error={query.error} />
          <button className="button" onClick={() => void query.refetch()}>
            Try again
          </button>
        </>
      )}
      {query.isPending && (
        <div className="card-skeleton" role="status">
          <span className="sr-only">Loading {STATUS_LABEL[status]} tasks</span>
        </div>
      )}
      {column?.tasks.length === 0 && <p className="column-empty">No tasks</p>}
      {!!column?.tasks.length && (
        <ul className="card-list">
          {column.tasks.map((task) => (
            <BoardCard
              key={task.id}
              task={task}
              readOnly={readOnly}
              held={held?.task.id === task.id ? held.by : null}
              actions={actions}
            />
          ))}
        </ul>
      )}
      {column && column.total > column.tasks.length && (
        <p className="column-more">
          Showing {column.tasks.length} of {column.total}.{" "}
          <button className="link-button" onClick={onShowAll}>
            See all in the table
          </button>
        </p>
      )}
    </section>
  );
}
