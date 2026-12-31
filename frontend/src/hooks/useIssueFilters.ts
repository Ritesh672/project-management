import { useSearchParams } from "react-router-dom";

import type { IssueFilters } from "../api/types";
import { ISSUE_STATUSES, SEVERITIES } from "../components/issues";
import { parseId } from "../ids";

const MAX_PAGE = 100_000; // a hand-edited ?page=2e17 falls back to page 1

export const NO_ISSUE_FILTERS: IssueFilters = {
  status: [],
  severity: [],
  assignee_id: undefined,
  unassigned: undefined,
};

export const issuesFiltered = (f: IssueFilters): boolean =>
  f.status.length > 0 || f.severity.length > 0 || !!f.assignee_id || !!f.unassigned;

/** A hand-edited link can hold anything: unknown values are dropped rather than sent to the API. */
function read(params: URLSearchParams): IssueFilters {
  const unassigned = params.get("unassigned") === "true" || undefined;
  const page = Number(params.get("page"));
  return {
    status: ISSUE_STATUSES.filter((s) => params.getAll("status").includes(s)),
    severity: SEVERITIES.filter((s) => params.getAll("severity").includes(s)),
    assignee_id: unassigned ? undefined : (parseId(params.get("assignee_id") ?? undefined) ?? undefined),
    unassigned,
    page: Number.isSafeInteger(page) && page > 1 && page <= MAX_PAGE ? page : 1,
  };
}

export type IssueFilterChange = Partial<IssueFilters> | ((now: IssueFilters) => Partial<IssueFilters>);

/**
 * The Issues tab's filters and page, in the URL beside `?view=issues`: a filtered list can be sent
 * as a link and survives Back and a reload. The only place that reads or writes them.
 */
export function useIssueFilters(): [IssueFilters, (change: IssueFilterChange) => void] {
  const [params, setParams] = useSearchParams();

  /** Changing a filter starts again from page 1. */
  const update = (change: IssueFilterChange) => {
    // From the address bar, not this render: a second quick click can come before the page has
    // caught up with the first, and would undo it.
    const now = read(new URLSearchParams(window.location.search));
    const merged = { ...now, page: 1, ...(typeof change === "function" ? change(now) : change) };
    const out = new URLSearchParams({ view: "issues" });
    merged.status.forEach((s) => out.append("status", s));
    merged.severity.forEach((s) => out.append("severity", s));
    if (merged.assignee_id) out.set("assignee_id", String(merged.assignee_id));
    if (merged.unassigned) out.set("unassigned", "true");
    if (merged.page && merged.page > 1) out.set("page", String(merged.page));
    setParams(out, { replace: true });
  };

  return [read(params), update];
}
