import type { Health, ProjectStatus } from "../../api/types";
import { onHold } from "../projectState";

/**
 * Progress against time: the fill is work done (by estimated hours), the marker is how much of
 * the project's time has passed. A fill behind the marker is the project falling behind, and
 * the fill takes the project's health colour, or a neutral grey while the project is paused or
 * completed (on hold is a state, not an alarm), or archived. Both numbers come from the server.
 */
export function PaceBar({
  percent,
  elapsed,
  health,
  status,
  archived = false,
  compact = false,
}: {
  percent: number;
  elapsed: number;
  health: Health;
  status?: ProjectStatus;
  archived?: boolean;
  compact?: boolean;
}) {
  const tone = archived || (status && onHold(status)) ? "on-hold" : health;
  const label = `${percent}% done, ${elapsed}% of the time gone`;
  return (
    <div className={`pace${compact ? " pace-compact" : ""}`} role="img" aria-label={label} title={label}>
      <div className="pace-track">
        <div className={`pace-fill pace-${tone}`} style={{ width: `${percent}%` }} />
        <div className="pace-marker" style={{ left: `${elapsed}%` }} />
      </div>
      {compact ? (
        <span className="pace-value num">{percent}%</span>
      ) : (
        <div className="pace-legend">
          <span className="num">{percent}% done</span>
          <span className="num">{elapsed}% of the time gone</span>
        </div>
      )}
    </div>
  );
}
