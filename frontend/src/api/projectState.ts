import type { ProjectStatus } from "./types";

/**
 * A paused or completed project is on hold: nothing in it is late or this week's work, and its
 * employees can't change its tasks (the server's rule, `Project.ongoing`; docs/ARCHITECTURE.md).
 */
export const onHold = (status: ProjectStatus): boolean => status === "paused" || status === "completed";
