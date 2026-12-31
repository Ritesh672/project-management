import type { TaskPriority } from "../../api/types";
import { PRIORITY_LABEL } from "../format";

const FILLED: Record<TaskPriority, number> = { low: 1, medium: 2, high: 3 };

/** Three bars, filled up to a level. */
export function LevelBars({ filled }: { filled: number }) {
  return (
    <svg viewBox="0 0 14 12" width="14" height="12" aria-hidden="true">
      {[0, 1, 2].map((i) => (
        <rect
          key={i}
          x={i * 5}
          y={8 - i * 4}
          width="3.5"
          height={4 + i * 4}
          rx="1"
          className={i < filled ? "on" : "off"}
        />
      ))}
    </svg>
  );
}

/** Priority as three bars, filled by level: an icon rather than a colour keeps the canvas quiet. */
export function PriorityIcon({ priority, showLabel = false }: { priority: TaskPriority; showLabel?: boolean }) {
  const label = `${PRIORITY_LABEL[priority]} priority`;
  return (
    <span className={`priority priority-${priority}`} title={label}>
      <LevelBars filled={FILLED[priority]} />
      {showLabel ? <span>{PRIORITY_LABEL[priority]}</span> : <span className="sr-only">{label}</span>}
    </span>
  );
}
