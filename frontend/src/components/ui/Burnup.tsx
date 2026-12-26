import { useRef, useState, type PointerEvent } from "react";

import type { BurnupPoint } from "../../api/types";
import { useElementWidth } from "../../hooks/useElementWidth";
import { daysBetween, parseDay } from "../format";

const HEIGHT = 220;
const M = { top: 16, right: 16, bottom: 28, left: 44 };

/** A round gridline step (1, 2, 2.5 or 5 times a power of ten) giving about four lines. */
function niceStep(max: number): number {
  const raw = Math.max(max, 1) / 4;
  const magnitude = 10 ** Math.floor(Math.log10(raw));
  const r = raw / magnitude;
  return (r <= 1 ? 1 : r <= 2 ? 2 : r <= 2.5 ? 2.5 : r <= 5 ? 5 : 10) * magnitude;
}

export function shortDate(iso: string): string {
  return parseDay(iso).toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

const hours = (h: number) => `${Number.isInteger(h) ? h : h.toFixed(1)} h`;

/**
 * Completed hours against the total scope, day by day (a burnup). The x axis runs from the
 * start to the deadline (or to today, if that's later), so the runway left is visible; the
 * lines stop at today. Hovering shows that day's numbers.
 */
export function Burnup({ points, start, deadline }: { points: BurnupPoint[]; start: string; deadline: string }) {
  const box = useRef<HTMLDivElement>(null);
  const width = useElementWidth(box);
  const [hover, setHover] = useState<number | null>(null);

  const today = points[points.length - 1].date;
  const end = deadline > today ? deadline : today;
  const span = Math.max(1, daysBetween(start, end));
  const innerW = Math.max(0, width - M.left - M.right);
  const innerH = HEIGHT - M.top - M.bottom;
  const step = niceStep(Math.max(...points.map((p) => p.scope_hours)));
  const yMax = step * Math.max(1, Math.ceil(Math.max(...points.map((p) => p.scope_hours)) / step));
  const x = (date: string) => M.left + (daysBetween(start, date) / span) * innerW;
  const y = (h: number) => M.top + innerH - (h / yMax) * innerH;
  const line = (key: "scope_hours" | "completed_hours") =>
    points.map((p, i) => `${i ? "L" : "M"}${x(p.date).toFixed(1)},${y(p[key]).toFixed(1)}`).join(" ");
  const area = `${line("completed_hours")} L${x(today).toFixed(1)},${y(0)} L${x(start).toFixed(1)},${y(0)} Z`;
  // labels beside a line go on the side with room, inside the plot, clear of the y axis
  const deadlineRight = x(deadline) > M.left + innerW / 2;
  const ticks = Array.from({ length: Math.round(yMax / step) + 1 }, (_, i) => i * step);
  const last = points[points.length - 1];
  const summary =
    `Completed ${hours(last.completed_hours)} of ${hours(last.scope_hours)} by ${shortDate(today)}; ` +
    `the deadline is ${shortDate(deadline)}.`;

  const onMove = (event: PointerEvent<SVGSVGElement>) => {
    const rect = event.currentTarget.getBoundingClientRect();
    const day = Math.round(((event.clientX - rect.left - M.left) / innerW) * span);
    setHover(day >= 0 && day < points.length ? day : null);
  };
  const shown = hover === null ? null : points[hover];

  return (
    <div className="burnup" ref={box}>
      <ul className="chart-legend" aria-hidden="true">
        <li>
          <span className="legend-line legend-done" />
          Completed
        </li>
        <li>
          <span className="legend-line legend-scope" />
          Total scope
        </li>
      </ul>
      {width > 0 && (
        <svg
          width={width}
          height={HEIGHT}
          role="img"
          aria-label={summary}
          onPointerMove={onMove}
          onPointerLeave={() => setHover(null)}
        >
          {ticks.map((t) => (
            <g key={t}>
              <line className="chart-grid" x1={M.left} x2={M.left + innerW} y1={y(t)} y2={y(t)} />
              <text className="chart-axis" x={M.left - 8} y={y(t)} dy="0.32em" textAnchor="end">
                {hours(t)}
              </text>
            </g>
          ))}
          <text className="chart-axis" x={x(start)} y={HEIGHT - 8} textAnchor="start">
            {shortDate(start)}
          </text>
          <text className="chart-axis" x={x(end)} y={HEIGHT - 8} textAnchor="end">
            {end === deadline ? `Deadline ${shortDate(deadline)}` : `Today ${shortDate(end)}`}
          </text>
          <path className="burnup-area" d={area} />
          {/* markers above the shaded area, below the lines */}
          {deadline < today && (
            <line className="chart-marker chart-deadline" x1={x(deadline)} x2={x(deadline)} y1={M.top} y2={y(0)} />
          )}
          {today < end && (
            <>
              <line className="chart-marker" x1={x(today)} x2={x(today)} y1={M.top} y2={y(0)} />
              <text className="chart-axis" x={x(today)} y={M.top - 4} textAnchor="middle">
                Today
              </text>
            </>
          )}
          <path className="burnup-scope" d={line("scope_hours")} />
          <path className="burnup-done" d={line("completed_hours")} />
          {deadline < today && (
            // drawn after the lines, with a halo, so a line passing through never hides it
            <text
              className="chart-axis chart-label"
              x={deadlineRight ? x(deadline) - 4 : x(deadline) + 4}
              y={M.top + 10}
              textAnchor={deadlineRight ? "end" : "start"}
            >
              Deadline {shortDate(deadline)}
            </text>
          )}
          {points.length === 1 && (
            <>
              <circle className="burnup-dot-scope" cx={x(today)} cy={y(last.scope_hours)} r={4} />
              <circle className="burnup-dot-done" cx={x(today)} cy={y(last.completed_hours)} r={4} />
            </>
          )}
          {shown && (
            <g>
              <line className="chart-marker" x1={x(shown.date)} x2={x(shown.date)} y1={M.top} y2={y(0)} />
              <circle className="burnup-dot-scope" cx={x(shown.date)} cy={y(shown.scope_hours)} r={4} />
              <circle className="burnup-dot-done" cx={x(shown.date)} cy={y(shown.completed_hours)} r={4} />
            </g>
          )}
        </svg>
      )}
      {shown && (
        <div
          className="chart-tooltip"
          style={{ left: Math.min(x(shown.date) + 12, width - 180), top: M.top + 8 }}
          aria-hidden="true"
        >
          <strong>{shortDate(shown.date)}</strong>
          <span className="num">
            {hours(shown.completed_hours)} of {hours(shown.scope_hours)} done
          </span>
        </div>
      )}
    </div>
  );
}
