import { OctagonAlert } from "lucide-react";

import type { IssueSeverity, IssueStatus } from "../../api/types";
import { isFinished, ISSUE_STATUS_LABEL, SEVERITY_LABEL } from "../issues";
import { LevelBars } from "./PriorityIcon";

const FILLED: Record<Exclude<IssueSeverity, "critical">, number> = { high: 3, medium: 2, low: 1 };

/** An issue's status as a solid pill, in the colours a task's status has where the meaning is the same. */
export function IssueStatusPill({ status }: { status: IssueStatus }) {
  return <span className={`status-pill issue-${status}`}>{ISSUE_STATUS_LABEL[status]}</span>;
}

/**
 * How bad an issue is: bars and a word, as priority. Only a critical issue nobody has finished yet
 * is red ("needs you now"); once it is resolved or closed the severity is a fact, not an alarm.
 */
export function SeverityBadge({ severity, status }: { severity: IssueSeverity; status: IssueStatus }) {
  const urgent = severity === "critical" && !isFinished(status);
  return (
    <span className={`severity${urgent ? " severity-urgent" : ""}`}>
      {severity === "critical" ? (
        <OctagonAlert size={14} aria-hidden="true" />
      ) : (
        <LevelBars filled={FILLED[severity]} />
      )}
      {SEVERITY_LABEL[severity]}
      <span className="sr-only"> severity</span>
    </span>
  );
}
