import { Ban } from "lucide-react";

/** "Needs you now": a solid red pill wherever a blocked task appears. The reason is read out too. */
export function BlockedPill({ reason }: { reason: string }) {
  return (
    <span className="blocked-pill" title={reason}>
      <Ban size={12} aria-hidden="true" />
      Blocked
      <span className="sr-only">: {reason}</span>
    </span>
  );
}
