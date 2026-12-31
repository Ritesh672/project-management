import {
  ArrowRightLeft,
  CircleDot,
  Gauge,
  History,
  Link2,
  MessageSquare,
  Pencil,
  RotateCcw,
  UserPlus,
  type LucideIcon,
} from "lucide-react";

import { isMissing } from "../api/client";
import { useIssueActivity } from "../api/issues";
import type { IssueEventKind } from "../api/types";
import { useOlder } from "../hooks/useOlder";
import { ErrorBanner, unavailable } from "./Feedback";
import { formatDateTime } from "./format";
import { describeEvent } from "./issues";

const ICON: Record<IssueEventKind, LucideIcon> = {
  created: CircleDot,
  edited: Pencil,
  linked: Link2,
  severity_changed: Gauge,
  assigned: UserPlus,
  status_changed: ArrowRightLeft,
  reopened: RotateCcw,
  commented: MessageSquare,
};

/** What happened to the issue, newest first. Neutral like notifications: history isn't how things
 *  stand now, so it takes no status colour. */
export function IssueActivity({ issueId }: { issueId: number }) {
  const query = useIssueActivity(issueId);
  // A change made while older pages load shifts them by one: the same line can come twice.
  const events = [...new Map(query.data?.pages.flatMap((page) => page.items).map((e) => [e.id, e])).values()];
  const { list, older } = useOlder<HTMLOListElement>(events.length);

  return (
    <section className="activity" aria-label="Activity">
      <h2>Activity</h2>
      {query.isPending && (
        <div className="comment-skeleton" role="status">
          <span className="sr-only">Loading activity</span>
          <span className="skeleton-block skeleton-wide" />
          <span className="skeleton-block skeleton-narrow" />
        </div>
      )}
      <ErrorBanner
        error={unavailable(query.error, "issue")}
        onRetry={
          isMissing(query.error)
            ? undefined
            : () => void (query.isFetchNextPageError ? query.fetchNextPage() : query.refetch())
        }
      />
      <ol className="timeline" ref={list}>
        {events.map((event) => {
          const Icon = ICON[event.kind] ?? History; // a kind newer than this page still shows
          return (
            <li key={event.id} tabIndex={-1}>
              <span className="timeline-icon">
                <Icon size={14} aria-hidden="true" />
              </span>
              <p>
                <span className="strong">{event.actor.name}</span> {describeEvent(event)}
                <time className="hint num" dateTime={event.created_at}>
                  {formatDateTime(event.created_at)}
                </time>
              </p>
            </li>
          );
        })}
      </ol>
      {query.hasNextPage && (
        <button
          type="button"
          className="button"
          onClick={() => {
            if (query.isFetchingNextPage) return;
            older();
            void query.fetchNextPage();
          }}
        >
          {query.isFetchingNextPage ? "Loading…" : "Show older activity"}
        </button>
      )}
    </section>
  );
}
