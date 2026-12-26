import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "./client";
import { useInvalidateWork } from "./invalidate";
import type { DraftTaskEdit, Plan, PlanInput } from "./types";

export const OPEN_PLAN = ["queued", "running", "ready"] as const;
const WORKING = ["queued", "running"];

/** A project's plans, newest first; polled while one is being drafted. */
export function useProjectPlans(projectId: number, enabled = true) {
  return useQuery({
    enabled,
    queryKey: ["plans", "project", projectId],
    queryFn: () => api<Plan[]>("GET", `/projects/${projectId}/plans`),
    refetchInterval: (query) => (query.state.data?.some((p) => WORKING.includes(p.status)) ? 2000 : false),
  });
}

export function useCreatePlan(projectId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: PlanInput) => api<Plan>("POST", `/projects/${projectId}/plans`, body),
    onSettled: () => queryClient.invalidateQueries({ queryKey: ["plans", "project", projectId] }),
  });
}

function usePlanAction<T, V>(projectId: number, request: (variables: V) => Promise<T>, refreshesWork = false) {
  const queryClient = useQueryClient();
  const invalidateWork = useInvalidateWork();
  return useMutation({
    mutationFn: request,
    onSettled: () =>
      Promise.all([
        queryClient.invalidateQueries({ queryKey: ["plans", "project", projectId] }),
        refreshesWork ? invalidateWork() : null,
      ]),
  });
}

export const useReplan = (projectId: number) =>
  usePlanAction(projectId, ({ id, tasks }: { id: number; tasks: DraftTaskEdit[] }) =>
    api<Plan>("POST", `/plans/${id}/allocate`, { tasks }),
  );

/** Creating tasks moves counts everywhere: the shared helper refreshes all of it. */
export const useApplyPlan = (projectId: number) =>
  usePlanAction(
    projectId,
    ({ id, tasks }: { id: number; tasks: DraftTaskEdit[] }) =>
      api<{ created: number; task_ids: number[] }>("POST", `/plans/${id}/apply`, { tasks }),
    true,
  );

export const useRetryPlan = (projectId: number) =>
  usePlanAction(projectId, (id: number) => api<Plan>("POST", `/plans/${id}/retry`));

export const useDiscardPlan = (projectId: number) =>
  usePlanAction(projectId, (id: number) => api<void>("DELETE", `/plans/${id}`));

/** The plan that holds the project's slot (queued, running or ready), else the newest one. */
export function currentPlan(plans: Plan[] | undefined): { open: Plan | null; latest: Plan | null } {
  const open = plans?.find((plan) => (OPEN_PLAN as readonly string[]).includes(plan.status)) ?? null;
  return { open, latest: plans?.[0] ?? null };
}
