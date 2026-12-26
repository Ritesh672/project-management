import type { ProjectStatus } from "../api/types";

export { onHold } from "../api/projectState";

/** "Paused" or "Completed", for a project on hold. */
export const holdLabel = (status: ProjectStatus): string => (status === "paused" ? "Paused" : "Completed");

/** What a frozen task says to its employee instead of the controls they'd otherwise have. */
export const frozenLabel = (status: ProjectStatus): string => (status === "paused" ? "Paused" : "Project completed");
