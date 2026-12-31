import type { ReactNode } from "react";

import { ApiError, isMissing, type FieldError } from "../api/client";

export function Loading({ label = "Loading…" }: { label?: string }) {
  return (
    <p className="hint" role="status">
      {label}
    </p>
  );
}

/**
 * Shows the API's message as written. A 422 also lists the problems the form doesn't show next
 * to a field (`inlineFields` names those it does). The request id is only for server faults,
 * where support needs it; a wrong password or a duplicate email is the user's to fix. `onRetry`
 * adds Try again, for something that failed to load.
 */
export function ErrorBanner({
  error,
  inlineFields = [],
  onRetry,
}: {
  error: unknown;
  inlineFields?: string[];
  onRetry?: () => void;
}) {
  if (!error) return null;
  const apiError = error instanceof ApiError ? error : null;
  const all = Array.isArray(apiError?.details) ? (apiError.details as FieldError[]) : [];
  const shownInline = (d: FieldError) => inlineFields.includes(d.field.split(".").pop() ?? "");
  // A rule the form already shows next to its field isn't repeated here.
  const allInline = all.length > 0 && all.every(shownInline);
  const message = allInline
    ? "Please fix the highlighted field."
    : error instanceof Error
      ? error.message
      : "Something went wrong.";
  const details = apiError?.code === "validation_error" ? all.filter((d) => !shownInline(d)) : [];
  const requestId = apiError && apiError.status >= 500 ? apiError.requestId : null;
  return (
    <div className="banner banner-error" role="alert">
      {message}
      {requestId && <span className="banner-ref"> Reference {requestId}</span>}
      {details.length > 0 && (
        <ul className="banner-list">
          {details.map((d) => (
            <li key={`${d.field}:${d.message}`}>{d.message}</li>
          ))}
        </ul>
      )}
      {onRetry && (
        <button type="button" className="button banner-retry" onClick={onRetry}>
          Try again
        </button>
      )}
    </div>
  );
}

/** A 404 on something that was open, in plain words: it was deleted, or left this person's reach. */
export function unavailable(error: Error | null, what: "task" | "issue" | "project"): Error | null {
  return isMissing(error) ? new Error(`This ${what} isn't available any more.`) : error;
}

/** Placeholder rows in the shape of the table that's loading, so nothing jumps when data arrives. */
export function SkeletonRows({ rows = 5, label = "Loading…" }: { rows?: number; label?: string }) {
  return (
    <div className="skeleton" role="status">
      <span className="sr-only">{label}</span>
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="skeleton-row">
          <span className="skeleton-block skeleton-wide" />
          <span className="skeleton-block" />
          <span className="skeleton-block skeleton-narrow" />
        </div>
      ))}
    </div>
  );
}

export function EmptyState({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="empty">
      <p className="empty-title">{title}</p>
      {children}
    </div>
  );
}
