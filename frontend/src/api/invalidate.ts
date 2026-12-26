import { useQueryClient } from "@tanstack/react-query";

import { meKey } from "./auth";

/**
 * One place that knows what a change can affect. Tasks move project counts, My work, the
 * dashboards and workload;
 * people's names appear on tasks and projects; your own record is the header. Refreshing all
 * of them is cheap for a team-sized app and never leaves a stale number on screen.
 */
export function useInvalidateWork() {
  const queryClient = useQueryClient();
  return () =>
    Promise.all(
      [["tasks"], ["my-work"], ["projects"], ["dashboard"], ["users"], meKey].map((queryKey) =>
        queryClient.invalidateQueries({ queryKey }),
      ),
    );
}
