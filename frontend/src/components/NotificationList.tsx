import {
  AlertCircle,
  ArrowRightLeft,
  AtSign,
  Ban,
  Bell,
  CircleDot,
  Clock,
  Hourglass,
  UserPlus,
  type LucideIcon,
} from "lucide-react";
import type { MouseEvent } from "react";
import { Link } from "react-router-dom";

import type { Notification, NotificationKind } from "../api/types";
import { formatDateTime } from "./format";

const ICON: Record<NotificationKind, LucideIcon> = {
  task_assigned: UserPlus,
  status_changed: ArrowRightLeft,
  task_blocked: Ban,
  due_soon: Clock,
  overdue: AlertCircle,
  late_untouched: Hourglass,
  mentioned: AtSign,
  issue_raised: CircleDot,
  issue_assigned: UserPlus,
  issue_status_changed: ArrowRightLeft,
};

/** Its issue, its task (opened by the project's page), else its project; nothing once they are deleted. */
function linkOf({ project_id, task_id, issue_id }: Notification): string | null {
  if (issue_id !== null) return `/issues/${issue_id}`;
  if (project_id === null) return null;
  return task_id === null ? `/projects/${project_id}` : `/projects/${project_id}?task=${task_id}`;
}

/**
 * Notifications as rows, for the bell and the page. Opening one marks it read; one with nothing
 * left to open says it all in its text, so it gets a Mark read button instead. Icons are neutral:
 * a row is history, and status colours are for how things stand now.
 */
export function NotificationList({
  items,
  onRead,
  onFollow,
}: {
  items: Notification[];
  onRead: (item: Notification) => void;
  onFollow?: (event: MouseEvent) => void;
}) {
  return (
    <ul className="notice-list">
      {items.map((item) => {
        const Icon = ICON[item.kind] ?? Bell; // a kind newer than this page still shows
        const link = linkOf(item);
        const unread = item.read_at === null;
        const words = (
          <>
            <Icon size={16} aria-hidden="true" />
            <span className="notice-text">
              {unread && <span className="sr-only">Unread: </span>}
              {item.text}
              <time className="hint num" dateTime={item.created_at}>
                {formatDateTime(item.created_at)}
              </time>
            </span>
            {unread && <span className="unread-dot" aria-hidden="true" />}
          </>
        );
        return (
          <li key={item.id} className={unread ? "notice-unread" : undefined}>
            {link ? (
              <Link
                className="notice"
                to={link}
                onClick={(event) => {
                  if (unread) onRead(item);
                  onFollow?.(event);
                }}
              >
                {words}
              </Link>
            ) : (
              <div className="notice">
                {words}
                {unread && (
                  <button type="button" className="link-button notice-read" onClick={() => onRead(item)}>
                    Mark read
                  </button>
                )}
              </div>
            )}
          </li>
        );
      })}
    </ul>
  );
}
