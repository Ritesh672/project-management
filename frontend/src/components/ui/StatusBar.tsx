import { Link } from "react-router-dom";

import { PHONE, useMediaQuery } from "../../hooks/useMediaQuery";

import type { StatusCounts, TaskStatus } from "../../api/types";
import { STATUS_LABEL } from "../format";

/** Fixed order everywhere a chart splits tasks by status: the nearest to done first. */
export const CHART_ORDER: TaskStatus[] = ["completed", "review", "in_progress", "todo"];

export const countTasks = (counts: StatusCounts): number => CHART_ORDER.reduce((sum, s) => sum + counts[s], 0);

export function describeCounts(counts: StatusCounts): string {
  return CHART_ORDER.map((s) => `${counts[s]} ${STATUS_LABEL[s].toLowerCase()}`).join(", ");
}

/**
 * One stacked bar of tasks by status, each segment labelled with its count. With `linkFor`,
 * every segment is a link to the tasks behind it, except on phones, where a segment can be far
 * narrower than a finger: there the row's own link and "Show as table" are the doors. `scale`
 * (0–1) shortens the bar so several bars can be compared by length; segments never get a
 * minimum width, which would break that.
 */
export function StatusBar({
  counts,
  label,
  linkFor,
  scale = 1,
}: {
  counts: StatusCounts;
  label: string;
  linkFor?: (status: TaskStatus) => string;
  scale?: number;
}) {
  const phone = useMediaQuery(PHONE);
  const total = countTasks(counts);
  if (total === 0) return <span className="hint">No tasks</span>;
  return (
    // with links it's a group of links; without (phones, or no linkFor) it's one image, as the
    // pace bar and burnup are: a labelled group with nothing readable inside is often skipped
    <div
      className="status-bar"
      role={linkFor && !phone ? "group" : "img"}
      aria-label={`${label}: ${describeCounts(counts)}`}
    >
      <div className="status-bar-track" style={{ width: `${Math.max(scale, 0.08) * 100}%` }}>
        {CHART_ORDER.filter((s) => counts[s] > 0).map((status) => {
          const words = `${counts[status]} ${STATUS_LABEL[status].toLowerCase()}`;
          const props = {
            className: `status-seg seg-${status}`,
            // grow from zero, not from the digits' width, so lengths follow the counts exactly
            style: { flex: `${counts[status]} 1 0` },
            title: `${label}: ${words}`,
          };
          return linkFor && !phone ? (
            <Link key={status} to={linkFor(status)} {...props} aria-label={`${label}: ${words}`}>
              <span className="seg-count">{counts[status]}</span>
            </Link>
          ) : (
            <span key={status} {...props} aria-hidden="true">
              <span className="seg-count">{counts[status]}</span>
            </span>
          );
        })}
      </div>
    </div>
  );
}

/** The key to the status colours, for panels with stacked bars. */
export function StatusLegend() {
  return (
    <ul className="chart-legend" aria-hidden="true">
      {CHART_ORDER.map((s) => (
        <li key={s}>
          <span className={`legend-swatch seg-${s}`} />
          {STATUS_LABEL[s]}
        </li>
      ))}
    </ul>
  );
}

/** A row's name in a list of bars: a link to all that row's tasks, with an optional marker
 * ("deactivated") kept outside the name so truncating a long name never hides it. */
export function BarName({ to, name, flag }: { to: string; name: string; flag?: string | null }) {
  return (
    <Link className="bar-name" to={to} title={flag ? `${name} (${flag})` : name}>
      <span className="bar-label">{name}</span>
      {flag && <span className="bar-flag">{flag}</span>}
    </Link>
  );
}
