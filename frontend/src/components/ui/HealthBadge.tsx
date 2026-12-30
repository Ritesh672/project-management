import { AlertTriangle, Archive, CheckCircle2, CircleCheckBig, CirclePause, XCircle } from "lucide-react";

import type { Health, ProjectStatus } from "../../api/types";
import { holdLabel, onHold } from "../projectState";

export const HEALTH_LABEL: Record<Health, string> = {
  on_track: "On track",
  at_risk: "At risk",
  off_track: "Off track",
};

const ICON = { on_track: CheckCircle2, at_risk: AlertTriangle, off_track: XCircle };

/**
 * How a project is doing, from the server: an icon and words, never colour alone. A paused or
 * completed project shows that instead, neutral: on hold is a state, not an alarm. So does an
 * archived one: nothing in it moves until it's restored.
 */
export function HealthBadge({
  health,
  status,
  archived = false,
}: {
  health: Health;
  status?: ProjectStatus;
  archived?: boolean;
}) {
  if (archived) {
    return (
      <span className="health-badge health-on-hold">
        <Archive size={14} aria-hidden="true" />
        Archived
      </span>
    );
  }
  if (status && onHold(status)) {
    const Icon = status === "paused" ? CirclePause : CircleCheckBig;
    return (
      <span className="health-badge health-on-hold">
        <Icon size={14} aria-hidden="true" />
        {holdLabel(status)}
      </span>
    );
  }
  const Icon = ICON[health];
  return (
    <span className={`health-badge health-${health}`}>
      <Icon size={14} aria-hidden="true" />
      {HEALTH_LABEL[health]}
    </span>
  );
}
