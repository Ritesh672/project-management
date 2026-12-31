import { Link } from "react-router-dom";

import { useMe } from "../api/auth";
import { ISSUE_PAGE_SIZE, useProjectIssues } from "../api/issues";
import { useProjectMembers } from "../api/projects";
import type { Issue, IssueFilters, PersonRef, Project } from "../api/types";
import {
  issuesFiltered,
  NO_ISSUE_FILTERS,
  useIssueFilters,
  type IssueFilterChange,
} from "../hooks/useIssueFilters";
import { usePastEndGuard } from "../hooks/usePaging";
import { EmptyState, ErrorBanner, SkeletonRows } from "./Feedback";
import { formatDateTime } from "./format";
import { isFinished, ISSUE_STATUS_LABEL, ISSUE_STATUSES, issuesReadOnly, SEVERITIES, SEVERITY_LABEL } from "./issues";
import { Avatar } from "./ui/Avatar";
import { IssueStatusPill, SeverityBadge } from "./ui/IssueBadges";
import { Pager } from "./ui/Pager";

/** The project's Issues tab: every issue in it, whoever has it, newest first. */
export function ProjectIssues({ project }: { project: Project }) {
  const { data: me } = useMe();
  const [filters, setFilters] = useIssueFilters();
  const issues = useProjectIssues(project.id, filters);
  const members = useProjectMembers(project.id).data ?? [];
  const goTo = (offset: number) => setFilters({ page: offset / ISSUE_PAGE_SIZE + 1 });
  const correcting = usePastEndGuard(issues.data, goTo);
  const reason = issuesReadOnly(me?.role === "admin", !!project.archived_at, project.status);
  const items = issues.data?.items ?? [];
  const filtered = issuesFiltered(filters);
  // someone who has left the project can still hold its issues: a row in the list names them
  const chosen = items.find((issue) => issue.assignee?.id === filters.assignee_id)?.assignee;

  return (
    <>
      <IssueFilterBar
        filters={filters}
        onChange={setFilters}
        people={members.filter((person) => person.id !== project.manager.id)}
        chosen={chosen}
      />
      {reason && <p className="hint issue-note">{reason}</p>}
      <ErrorBanner error={issues.error} onRetry={() => void issues.refetch()} />
      {(issues.isPending || correcting) && <SkeletonRows label="Loading issues" />}
      {issues.data?.total === 0 && (
        <EmptyState title={filtered ? "No issues match these filters." : "No issues yet."}>
          {filtered ? (
            <button className="link-button" onClick={() => setFilters(NO_ISSUE_FILTERS)}>
              Clear filters
            </button>
          ) : (
            !reason && <p>Raise one when something is wrong or in the way, and follow it here until it's closed.</p>
          )}
        </EmptyState>
      )}
      {items.length > 0 && issues.data && (
        <>
          <IssueTable issues={items} />
          <Pager total={issues.data.total} limit={ISSUE_PAGE_SIZE} offset={issues.data.offset} onPage={goTo} />
        </>
      )}
    </>
  );
}

/** Several statuses and severities at once, and one person or nobody. Values live in the URL. */
function IssueFilterBar({
  filters,
  onChange,
  people,
  chosen,
}: {
  filters: IssueFilters;
  onChange: (change: IssueFilterChange) => void;
  people: PersonRef[];
  chosen?: PersonRef | null;
}) {
  const offList = filters.assignee_id && !people.some((person) => person.id === filters.assignee_id);
  return (
    <div className="toolbar">
      <Toggles
        label="Status"
        options={ISSUE_STATUSES}
        words={ISSUE_STATUS_LABEL}
        chosen={filters.status}
        onToggle={(status) => onChange((now) => ({ status: toggled(now.status, status) }))}
      />
      <Toggles
        label="Severity"
        options={SEVERITIES}
        words={SEVERITY_LABEL}
        chosen={filters.severity}
        onToggle={(severity) => onChange((now) => ({ severity: toggled(now.severity, severity) }))}
      />
      <select
        aria-label="Assignee"
        value={filters.unassigned ? "none" : (filters.assignee_id ?? "")}
        onChange={(e) => {
          const value = e.target.value;
          onChange({
            unassigned: value === "none" || undefined,
            assignee_id: value && value !== "none" ? Number(value) : undefined,
          });
        }}
      >
        <option value="">Anyone</option>
        <option value="none">Unassigned</option>
        {people.map((person) => (
          <option key={person.id} value={person.id}>
            {person.name}
          </option>
        ))}
        {offList && <option value={filters.assignee_id}>{chosen?.name ?? "Someone else"}</option>}
      </select>
    </div>
  );
}

const toggled = <T,>(chosen: T[], option: T): T[] =>
  chosen.includes(option) ? chosen.filter((o) => o !== option) : [...chosen, option];

function Toggles<T extends string>({
  label,
  options,
  words,
  chosen,
  onToggle,
}: {
  label: string;
  options: T[];
  words: Record<T, string>;
  chosen: T[];
  onToggle: (option: T) => void;
}) {
  return (
    <div className="segmented" role="group" aria-label={label}>
      {options.map((option) => {
        const on = chosen.includes(option);
        return (
          <button
            key={option}
            className={on ? "on" : ""}
            aria-pressed={on}
            onClick={() => onToggle(option)}
          >
            {words[option]}
          </button>
        );
      })}
    </div>
  );
}

function IssueTable({ issues }: { issues: Issue[] }) {
  return (
    <div className="table-wrap">
      <table className="table">
        <thead>
          <tr>
            <th>Issue</th>
            <th className="hide-sm">Severity</th>
            <th className="hide-sm issue-person">Assignee</th>
            <th>Status</th>
          </tr>
        </thead>
        <tbody>
          {issues.map((issue) => (
            <tr key={issue.id} className={isFinished(issue.status) ? "row-done" : ""}>
              <td>
                <Link className="row-title" to={`/issues/${issue.id}`}>
                  {issue.title}
                </Link>
                <div className="row-meta">
                  <span className="show-sm">
                    <SeverityBadge severity={issue.severity} status={issue.status} />
                  </span>
                  <span className="show-sm">{issue.assignee?.name ?? "Unassigned"}</span>
                  <span className="num">
                    Raised by {issue.reporter.name}, {formatDateTime(issue.created_at)}
                  </span>
                  {issue.task && <span>About "{issue.task.title}"</span>}
                </div>
              </td>
              <td className="hide-sm">
                <SeverityBadge severity={issue.severity} status={issue.status} />
              </td>
              <td className="hide-sm">
                {issue.assignee ? (
                  <span className="person">
                    <Avatar name={issue.assignee.name} size="sm" />
                    {issue.assignee.name}
                  </span>
                ) : (
                  <span className="hint">Unassigned</span>
                )}
              </td>
              <td>
                <IssueStatusPill status={issue.status} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
