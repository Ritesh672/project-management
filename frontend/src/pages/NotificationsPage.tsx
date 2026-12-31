import { useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";

import { NOTIFICATION_PAGE_SIZE, useMarkRead, useNotifications, useUnreadCount } from "../api/notifications";
import { EmptyState, ErrorBanner, SkeletonRows } from "../components/Feedback";
import { NotificationList } from "../components/NotificationList";
import { PageHeader } from "../components/ui/PageHeader";
import { Pager } from "../components/ui/Pager";
import { useOffsetPaging, usePastEndGuard } from "../hooks/usePaging";

/** Everything the person was told, newest first; `?unread=true` keeps what they haven't read. */
export function NotificationsPage() {
  const [params, setParams] = useSearchParams();
  const unread = params.get("unread") === "true";
  const [offset, setOffset] = useOffsetPaging(String(unread));
  const notifications = useNotifications({ unread, offset });
  const correcting = usePastEndGuard(notifications.data, setOffset);
  const count = useUnreadCount().data ?? 0;
  const markRead = useMarkRead();
  const [announcement, setAnnouncement] = useState("");
  const results = useRef<HTMLDivElement>(null);
  const setUnread = (next: boolean) => setParams(next ? { unread: "true" } : {});

  return (
    <section>
      <PageHeader
        title="Notifications"
        actions={
          count > 0 && (
            <button
              className="button"
              onClick={() => {
                results.current?.focus(); // the button goes once nothing is unread
                setAnnouncement("");
                markRead.mutate(undefined, { onSuccess: () => setAnnouncement("All notifications marked read.") });
              }}
            >
              Mark all read
            </button>
          )
        }
      >
        <p>What changed in your work, newest first.</p>
      </PageHeader>
      <div className="toolbar">
        <div className="segmented" role="group" aria-label="Show notifications">
          {[false, true].map((value) => (
            <button
              key={String(value)}
              className={unread === value ? "on" : ""}
              aria-pressed={unread === value}
              onClick={() => setUnread(value)}
            >
              {value ? "Unread" : "All"}
              {value && count > 0 && <span className="section-count num"> {count}</span>}
            </button>
          ))}
        </div>
      </div>
      <p className="sr-only" role="status">
        {announcement}
      </p>
      <ErrorBanner error={markRead.error} />
      <ErrorBanner error={notifications.error} onRetry={() => void notifications.refetch()} />
      <div ref={results} tabIndex={-1} role="region" aria-label={unread ? "Unread notifications" : "All notifications"}>
        {(notifications.isPending || correcting) && <SkeletonRows rows={6} label="Loading notifications" />}
        {notifications.data?.total === 0 && (
          <EmptyState title={unread ? "Nothing unread." : "No notifications yet."}>
            {unread ? (
              <button className="link-button" onClick={() => setUnread(false)}>
                Show all notifications
              </button>
            ) : (
              <p>You'll be told here when your work changes or someone mentions you in a comment.</p>
            )}
          </EmptyState>
        )}
        {!!notifications.data?.items.length && (
          <>
            <NotificationList
              items={notifications.data.items}
              onRead={(item) => {
                results.current?.focus(); // under Unread its row goes
                markRead.mutate(item.id);
              }}
            />
            <Pager
              total={notifications.data.total}
              limit={NOTIFICATION_PAGE_SIZE}
              offset={notifications.data.offset}
              onPage={setOffset}
            />
          </>
        )}
      </div>
    </section>
  );
}
