import { AlertCircle, Ban, CalendarDays, Clock } from "lucide-react";
import { useLayoutEffect, useRef, useState } from "react";
import { Link, Navigate, useSearchParams } from "react-router-dom";

import { useMe } from "../api/auth";
import { useChangeStatus, useMyWork, useSetBlocked } from "../api/tasks";
import type { MyWork, Task, TaskGroup, TaskStatus } from "../api/types";
import { BlockDialog } from "../components/BlockForm";
import { EmptyState, ErrorBanner, SkeletonRows } from "../components/Feedback";
import { longDate, STATUS_LABEL } from "../components/format";
import { frozenLabel, onHold } from "../components/projectState";
import { TaskDetails } from "../components/TaskDetails";
import { AttentionStrip, type AttentionItem } from "../components/ui/AttentionStrip";
import { BlockedPill } from "../components/ui/BlockedPill";
import { DueDate } from "../components/ui/DueDate";
import { PageHeader } from "../components/ui/PageHeader";
import { PriorityIcon } from "../components/ui/PriorityIcon";
import { StatusMenu, StatusPill } from "../components/ui/StatusPill";

type Show = "overdue" | "blocked" | "today" | "next_7_days";
const SHOWS: Show[] = ["overdue", "blocked", "today", "next_7_days"];
type OpenGroup = "overdue" | "today" | "next_7_days" | "later";

const GROUP_TITLE: Record<OpenGroup | "on_hold" | "recently_done", string> = {
  overdue: "Overdue",
  today: "Today",
  next_7_days: "Next 7 days",
  later: "Later",
  on_hold: "On hold",
  recently_done: "Recently done",
};

const SHOW_NOTE: Record<Show, string> = {
  overdue: "Showing only overdue tasks.",
  blocked: "Showing only blocked tasks.",
  today: "Showing only tasks due today.",
  next_7_days: "Showing only tasks due in the next 7 days.",
};

/** The employee's home: what needs them now, then everything else by when it is due. */
export function MyWorkPage() {
  const { data: me } = useMe();
  const isAdmin = me?.role === "admin";
  const work = useMyWork(!isAdmin);
  const [params, setParams] = useSearchParams();
  const raw = params.get("show") as Show | null;
  const show = raw && SHOWS.includes(raw) ? raw : null;
  const [opened, setOpened] = useState<Task | null>(null);
  const [flagging, setFlagging] = useState<Task | null>(null);
  const [announcement, setAnnouncement] = useState("");

  if (isAdmin) return <Navigate to="/home" replace />; // admins hold no open tasks: their home is Home
  if (work.isPending) return <SkeletonRows rows={6} label="Loading your work" />;
  if (work.error) return <ErrorBanner error={work.error} />;
  const { counts, groups } = work.data;

  const setShow = (next: Show | null) => setParams(next ? { show: next } : {}, { replace: true });
  const strip: AttentionItem<Show>[] = [
    { key: "overdue", label: "Overdue", count: counts.overdue, tone: "attention", icon: <AlertCircle size={16} /> },
    { key: "blocked", label: "Blocked", count: counts.blocked, tone: "attention", icon: <Ban size={16} /> },
    { key: "today", label: "Due today", count: counts.due_today, tone: "soon", icon: <Clock size={16} /> },
    {
      key: "next_7_days",
      label: "Next 7 days",
      count: counts.due_next_7_days,
      tone: "neutral",
      icon: <CalendarDays size={16} />,
    },
  ];

  const openCount =
    groups.overdue.total + groups.today.total + groups.next_7_days.total + groups.later.total + groups.on_hold.total;
  const urgent = groups.overdue.total + groups.today.total + groups.next_7_days.total;

  return (
    <section>
      <PageHeader title="My work">
        <p className="num">{longDate(work.data.today)}</p>
      </PageHeader>

      {openCount === 0 && groups.recently_done.total === 0 ? (
        <EmptyState title="Nothing assigned to you yet.">
          <p>Your tasks show here, across every project, as soon as they're assigned to you.</p>
        </EmptyState>
      ) : (
        <>
          <AttentionStrip label="Needs your attention" items={strip} selected={show} onSelect={setShow} />
          {show && (
            <p className="filter-note">
              {SHOW_NOTE[show]}{" "}
              <button className="link-button" onClick={() => setShow(null)}>
                Show everything
              </button>
            </p>
          )}
          <WorkGroups
            work={work.data}
            show={show}
            laterOpen={urgent === 0}
            row={{ onOpen: setOpened, onFlag: setFlagging, onAnnounce: setAnnouncement }}
          />
        </>
      )}

      <p className="sr-only" role="status">
        {announcement}
      </p>
      {opened && <TaskDetails task={opened} onClose={() => setOpened(null)} />}
      {flagging && <BlockDialog task={flagging} onClose={() => setFlagging(null)} />}
    </section>
  );
}

type RowActions = {
  onOpen: (task: Task) => void;
  onFlag: (task: Task) => void;
  onAnnounce: (message: string) => void;
};

const OPEN_GROUPS: OpenGroup[] = ["overdue", "today", "next_7_days", "later"];

function WorkGroups({
  work,
  show,
  laterOpen,
  row,
}: {
  work: MyWork;
  show: Show | null;
  laterOpen: boolean;
  row: RowActions;
}) {
  const { groups, counts } = work;

  if (show && show !== "blocked") {
    const group = groups[show];
    return group.total ? (
      <WorkSection name={show} group={group} row={row} />
    ) : (
      <EmptyState title={`Nothing ${show === "overdue" ? "overdue" : "due then"}.`} />
    );
  }
  if (show === "blocked") {
    // Blocked tasks sit in their date groups; this view picks them out of what was loaded.
    const sections = OPEN_GROUPS.map((name) => ({ name, items: groups[name].items.filter((t) => t.blocked_reason) }));
    const shown = sections.reduce((sum, s) => sum + s.items.length, 0);
    return (
      <>
        {counts.blocked === 0 && <EmptyState title="Nothing is blocked." />}
        {sections
          .filter((s) => s.items.length)
          .map((s) => (
            <WorkSection key={s.name} name={s.name} group={{ items: s.items, total: s.items.length }} row={row} />
          ))}
        {counts.blocked > shown && (
          <p className="hint more-note">
            {counts.blocked - shown} more blocked {counts.blocked - shown === 1 ? "task is" : "tasks are"} further down
            long lists; they're in each project's task list.
          </p>
        )}
      </>
    );
  }
  return (
    <>
      {(["overdue", "today", "next_7_days"] as const).map(
        (name) => groups[name].total > 0 && <WorkSection key={name} name={name} group={groups[name]} row={row} />,
      )}
      {groups.later.total > 0 && (
        <WorkSection name="later" group={groups.later} collapsible open={laterOpen} row={row} />
      )}
      {groups.on_hold.total > 0 && (
        // tasks of paused or completed projects: nothing to do until they resume or reopen
        <WorkSection name="on_hold" group={groups.on_hold} collapsible row={row} />
      )}
      {groups.recently_done.total > 0 && (
        <WorkSection name="recently_done" group={groups.recently_done} collapsible row={row} />
      )}
    </>
  );
}

function WorkSection({
  name,
  group,
  collapsible = false,
  open = false,
  row,
}: {
  name: OpenGroup | "on_hold" | "recently_done";
  group: TaskGroup;
  collapsible?: boolean;
  open?: boolean;
  row: RowActions;
}) {
  const headingId = `group-${name}`;
  const list = (
    <>
      <ul className="work-list">
        {group.items.map((task) => (
          <WorkRow key={task.id} task={task} headingId={headingId} {...row} />
        ))}
      </ul>
      {group.total > group.items.length && (
        <p className="hint more-note">
          Showing {group.items.length} of {group.total}. The rest are in each project's task list.
        </p>
      )}
    </>
  );
  const heading = (
    <>
      {GROUP_TITLE[name]} <span className="section-count num">{group.total}</span>
    </>
  );
  if (collapsible) {
    return (
      <details className="work-section" open={open}>
        <summary id={headingId}>
          <h2>{heading}</h2>
        </summary>
        {list}
      </details>
    );
  }
  return (
    <section className="work-section">
      <h2 id={headingId} tabIndex={-1}>
        {heading}
      </h2>
      {list}
    </section>
  );
}

/**
 * A row that leaves its list while it holds focus (completed, reopened, unblocked under
 * "Blocked") hands focus on: to the next row, else the previous one, else the group's heading,
 * else the page. Called as the row unmounts, while it is still in the document.
 */
function handFocusOn(row: HTMLElement, headingId: string) {
  const neighbour = (row.nextElementSibling ?? row.previousElementSibling) as HTMLElement | null;
  const neighbourId = neighbour?.dataset.taskId;
  requestAnimationFrame(() => {
    const active = document.activeElement;
    if (active && active !== document.body && document.contains(active)) return; // already moved on
    const target =
      (neighbourId && document.querySelector<HTMLElement>(`[data-task-id="${neighbourId}"] .row-title`)) ||
      document.getElementById(headingId) ||
      document.getElementById("content");
    target?.focus();
  });
}

function statusMessage(task: Task, status: TaskStatus): string {
  if (status === "completed") return `"${task.title}" completed. It's under Recently done.`;
  if (task.status === "completed") return `"${task.title}" reopened as ${STATUS_LABEL[status]}.`;
  return `"${task.title}" is now ${STATUS_LABEL[status]}.`;
}

function WorkRow({ task, headingId, onOpen, onFlag, onAnnounce }: { task: Task; headingId: string } & RowActions) {
  const changeStatus = useChangeStatus();
  const setBlocked = useSetBlocked();
  const rowRef = useRef<HTMLLIElement>(null);
  const done = task.status === "completed";
  const frozen = onHold(task.project.status); // paused or completed project: the server refuses a change
  // Announce from the mutation's promise, not a per-call onSuccess: the row can unmount before
  // the change finishes (its own group may reload first), and TanStack skips onSuccess callbacks
  // of a component that has gone. Errors already show in the row's banner.
  const announceWhenDone = (saving: Promise<unknown>, message: string) =>
    saving.then(
      () => onAnnounce(message),
      () => undefined,
    );

  // Layout-effect cleanup runs before React removes the row's elements, so it can still see
  // whether the row holds focus and which row comes next. (Checking after the refetch raced
  // React's render on a fresh database: the row was sometimes still there, then took focus with it.)
  const heading = useRef(headingId);
  heading.current = headingId;
  useLayoutEffect(() => {
    const row = rowRef.current;
    return () => {
      if (row?.contains(document.activeElement)) handFocusOn(row, heading.current);
    };
  }, []);

  return (
    <li ref={rowRef} data-task-id={task.id} className={`work-row${done ? " row-done" : ""}`}>
      <div className="work-main">
        <button className="link-button row-title" onClick={() => onOpen(task)}>
          {task.title}
        </button>
        <div className="row-meta">
          <Link to={`/projects/${task.project.id}`}>{task.project.name}</Link>
          {!done && <DueDate task={task} relative />}
          <PriorityIcon priority={task.priority} />
        </div>
        {task.blocked_reason && (
          <p className="blocked-line">
            <BlockedPill reason={task.blocked_reason} />
            <span aria-hidden="true">{task.blocked_reason}</span>
          </p>
        )}
        <ErrorBanner error={changeStatus.error ?? setBlocked.error} />
      </div>
      <div className="work-actions">
        {frozen ? (
          <>
            <StatusPill status={task.status} />
            <span className="frozen-note">{frozenLabel(task.project.status)}</span>
          </>
        ) : (
          <StatusMenu
            status={task.status}
            title={task.title}
            onChange={(status) =>
              announceWhenDone(changeStatus.mutateAsync({ id: task.id, status }), statusMessage(task, status))
            }
          />
        )}
        {!done && !frozen && (
          // One button whose words change, so focus stays put when the flag is set or cleared.
          <button
            className="link-button"
            onClick={() =>
              task.blocked_reason
                ? announceWhenDone(
                    setBlocked.mutateAsync({ id: task.id, reason: null }),
                    `"${task.title}" is no longer blocked.`,
                  )
                : onFlag(task)
            }
          >
            {task.blocked_reason ? "Unblock" : "Flag blocked"}
          </button>
        )}
      </div>
    </li>
  );
}
