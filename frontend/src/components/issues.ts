import type { Issue, IssueEvent, IssueSeverity, IssueStatus, PersonRef, ProjectStatus } from "../api/types";
import { onHold } from "./projectState";

export const ISSUE_STATUSES: IssueStatus[] = ["open", "in_progress", "resolved", "closed"];
export const SEVERITIES: IssueSeverity[] = ["critical", "high", "medium", "low"]; // worst first

export const ISSUE_STATUS_LABEL: Record<IssueStatus, string> = {
  open: "Open",
  in_progress: "In progress",
  resolved: "Resolved",
  closed: "Closed",
};

export const SEVERITY_LABEL: Record<IssueSeverity, string> = {
  critical: "Critical",
  high: "High",
  medium: "Medium",
  low: "Low",
};

/** Resolved or closed: nobody has to act on it now. */
export const isFinished = (status: IssueStatus): boolean => status === "resolved" || status === "closed";

/** What the button for a move says. Going back to open is a reopening once the issue was finished. */
export function moveLabel(from: IssueStatus, to: IssueStatus): string {
  if (to === "open") return isFinished(from) ? "Reopen" : "Back to open";
  return { in_progress: "Start work", resolved: "Resolve", closed: "Close issue" }[to];
}

/** Why a project's issues can't change, as the server's rule has it; null when this person may write. */
export function issuesReadOnly(isAdmin: boolean, archived: boolean, status: ProjectStatus): string | null {
  if (archived) return "This project is archived, so its issues are read-only until it's restored.";
  if (isAdmin || !onHold(status)) return null;
  return status === "paused"
    ? "This project is paused, so only admins can raise or change issues until it resumes."
    : "This project is completed, so only admins can raise or change issues.";
}

/** Who may move an issue, for someone who may not: "Only Ravi Kumar, Asha Rao or an admin can …". */
export function whoCanChange({ reporter, assignee }: Pick<Issue, "reporter" | "assignee">): string {
  const people: PersonRef[] = assignee && assignee.id !== reporter.id ? [reporter, assignee] : [reporter];
  return `Only ${people.map((p) => p.name).join(", ")} or an admin can change this issue.`;
}

const statusWord = (value: string | null) => ISSUE_STATUS_LABEL[value as IssueStatus] ?? value;
const severityWord = (value: string | null) => SEVERITY_LABEL[value as IssueSeverity] ?? value;

/** One line of the history, to follow the person's name: "moved it from Open to In progress". */
export function describeEvent({ kind, from_value: from, to_value: to }: IssueEvent): string {
  switch (kind) {
    case "created":
      return "raised it";
    case "edited":
      return "edited the title or description";
    case "linked":
      if (!to) return `removed the link to the task "${from}"`;
      return from ? `changed the linked task from "${from}" to "${to}"` : `linked it to the task "${to}"`;
    case "severity_changed":
      return `changed the severity from ${severityWord(from)} to ${severityWord(to)}`;
    case "assigned":
      if (!to) return `unassigned ${from}`;
      return from ? `reassigned it from ${from} to ${to}` : `assigned it to ${to}`;
    case "status_changed":
      return `moved it from ${statusWord(from)} to ${statusWord(to)}`;
    case "reopened":
      return "reopened it";
    case "commented":
      return "commented";
    default: // a kind newer than this page still reads as a change
      return "changed it";
  }
}
