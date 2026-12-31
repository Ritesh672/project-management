import { Bell } from "lucide-react";
import { useEffect, useId, useRef, useState, type RefObject } from "react";
import { Link } from "react-router-dom";

import { useMarkRead, useNotifications, useUnreadCount } from "../api/notifications";
import { ErrorBanner, SkeletonRows } from "./Feedback";
import { NotificationList } from "./NotificationList";
import { leftFor } from "./ui/StatusPill";

const LATEST = 10;

/** The bell with its unread count. It opens the latest notifications beside it; Escape, a click
 *  elsewhere or tabbing out closes them. */
export function NotificationBell() {
  const unread = useUnreadCount().data ?? 0;
  const [open, setOpen] = useState(false);
  const wrap = useRef<HTMLDivElement>(null);
  const toggle = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLElement>(null);
  const panelId = useId();

  useEffect(() => {
    // Not only on blur: Safari doesn't focus a clicked button, so there may be no focus to lose.
    if (!open) return;
    const onPointerDown = (event: PointerEvent) => !wrap.current?.contains(event.target as Node) && setOpen(false);
    document.addEventListener("pointerdown", onPointerDown);
    return () => document.removeEventListener("pointerdown", onPointerDown);
  }, [open]);

  return (
    <div
      className="bell"
      ref={wrap}
      onBlur={(event) => open && leftFor(event) && setOpen(false)}
      onKeyDown={(event) => {
        if (event.key !== "Escape" || !open) return;
        setOpen(false);
        toggle.current?.focus();
      }}
    >
      <button
        ref={toggle}
        type="button"
        className="icon-button"
        aria-label={unread ? `Notifications, ${unread} unread` : "Notifications"}
        title="Notifications"
        aria-expanded={open}
        aria-controls={open ? panelId : undefined}
        onClick={() => setOpen(!open)}
      >
        <Bell size={18} aria-hidden="true" />
        {unread > 0 && (
          <span className="bell-count num" aria-hidden="true">
            {unread > 99 ? "99+" : unread}
          </span>
        )}
      </button>
      {open && <BellPanel id={panelId} panel={panel} unread={unread} onClose={() => setOpen(false)} />}
    </div>
  );
}

function BellPanel({
  id,
  panel,
  unread,
  onClose,
}: {
  id: string;
  panel: RefObject<HTMLElement>;
  unread: number;
  onClose: () => void;
}) {
  const latest = useNotifications({ limit: LATEST });
  const markRead = useMarkRead();

  /** The panel closes and focus goes to the page, unless the link opens in another tab. */
  const follow = (event: React.MouseEvent) => {
    if (event.ctrlKey || event.metaKey || event.shiftKey) return;
    onClose();
    document.getElementById("content")?.focus({ preventScroll: true });
  };

  return (
    <section className="bell-panel" id={id} ref={panel} tabIndex={-1} aria-label="Notifications">
      <div className="bell-head">
        <h2>Notifications</h2>
        {unread > 0 && (
          <button
            type="button"
            className="link-button"
            onClick={() => {
              panel.current?.focus(); // the button goes once nothing is unread
              markRead.mutate(undefined);
            }}
          >
            Mark all read
          </button>
        )}
      </div>
      <div className="bell-body">
        <ErrorBanner error={markRead.error} />
        <ErrorBanner error={latest.error} onRetry={() => void latest.refetch()} />
        {latest.isPending && <SkeletonRows rows={4} label="Loading notifications" />}
        {latest.data?.total === 0 && <p className="hint bell-empty">Nothing yet. Changes to your work show here.</p>}
        {!!latest.data?.items.length && (
          <NotificationList
            items={latest.data.items}
            onRead={(item) => {
              panel.current?.focus();
              markRead.mutate(item.id);
            }}
            onFollow={follow}
          />
        )}
      </div>
      <Link className="bell-all" to="/notifications" onClick={follow}>
        See all notifications
      </Link>
    </section>
  );
}
