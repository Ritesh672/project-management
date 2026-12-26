import { AlertTriangle } from "lucide-react";

/** This week's open hours against weekly capacity; over capacity turns to the attention colour. */
export function CapacityBar({ hours, capacity }: { hours: number; capacity: number }) {
  const ratio = capacity > 0 ? hours / capacity : 0;
  const over = ratio > 1;
  return (
    <div
      className={`capacity${over ? " capacity-over" : ""}`}
      title={`${hours} h due this week, of ${capacity} h a week`}
    >
      <div className="capacity-track">
        <div className="capacity-fill" style={{ width: `${Math.min(ratio, 1) * 100}%` }} />
      </div>
      <span className="capacity-value num">
        {over && <AlertTriangle size={14} aria-hidden="true" />}
        {hours} / {capacity} h{over && <span className="sr-only"> (over capacity)</span>}
      </span>
    </div>
  );
}
