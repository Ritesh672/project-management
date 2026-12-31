import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "./client";
import { useInvalidateWork } from "./invalidate";
import type { Dashboard, Page, PersonRef, Project, ProjectInput, ProjectOverview, ProjectResumed } from "./types";

export const PROJECT_PAGE_SIZE = 25;

/** Active projects, or with `archived` the archived ones, most recently archived first. */
export function useProjects(q: string, offset: number, archived = false) {
  return useQuery({
    queryKey: ["projects", { q, offset, archived }],
    queryFn: () =>
      api<Page<Project>>("GET", "/projects", undefined, {
        q,
        limit: PROJECT_PAGE_SIZE,
        offset,
        archived: archived || undefined, // the active list asks without it
      }),
    // the last page stays on screen while the next loads (search, paging), but not across the
    // Active/Archived switch: one list's rows must never show under the other's columns
    placeholderData: (previous, previousQuery) =>
      (previousQuery?.queryKey[1] as { archived?: boolean } | undefined)?.archived === archived ? previous : undefined,
  });
}

export function useProject(id: number, enabled = true) {
  return useQuery({ enabled, queryKey: ["projects", id], queryFn: () => api<Project>("GET", `/projects/${id}`) });
}

/** Under ["projects", id] so anything that refreshes the project refreshes its overview too. */
export function useProjectOverview(id: number, enabled = true) {
  return useQuery({
    enabled,
    queryKey: ["projects", id, "overview"],
    queryFn: () => api<ProjectOverview>("GET", `/projects/${id}/overview`),
  });
}

/** Who can be mentioned in the project, and be given its issues (but for the manager, an admin): its
 *  manager and everyone with a task in it. */
export function useProjectMembers(id: number, enabled = true) {
  return useQuery({
    enabled,
    queryKey: ["projects", id, "members"],
    queryFn: () => api<PersonRef[]>("GET", `/projects/${id}/members`),
  });
}

export function useDashboard(enabled = true) {
  return useQuery({ enabled, queryKey: ["dashboard"], queryFn: () => api<Dashboard>("GET", "/dashboard") });
}

export function useSaveProject() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ id, ...body }: ProjectInput & { id?: number }) =>
      id ? api<Project>("PATCH", `/projects/${id}`, body) : api<Project>("POST", "/projects", body),
    onSuccess: () =>
      Promise.all([
        queryClient.invalidateQueries({ queryKey: ["projects"] }),
        queryClient.invalidateQueries({ queryKey: ["dashboard"] }),
      ]),
  });
}

export type ProjectAction = "pause" | "resume" | "complete" | "reopen";

/** Pause, resume, complete or reopen. Every list can change (counts, My work, workload, dates),
 *  so everything refreshes. Resume answers how far dates moved; the others the project. */
export function useProjectAction() {
  const queryClient = useQueryClient();
  const invalidate = useInvalidateWork();
  return useMutation({
    mutationFn: ({ id, action }: { id: number; action: ProjectAction }) =>
      api<Project | ProjectResumed>("POST", `/projects/${id}/${action}`),
    // pause and complete also discard an open AI plan; a refusal (another admin got there first)
    // refreshes too, so the page shows the project as it now is
    onSettled: () => Promise.all([invalidate(), queryClient.invalidateQueries({ queryKey: ["plans"] })]),
  });
}

/** Archive or restore. Archiving takes the project out of every list, count and email, and
 *  discards its open AI plan; restoring puts it all back. So everything refreshes, as on pause;
 *  a refusal (another admin got there first) too, so the page shows the project as it now is. */
export function useArchiveProject() {
  const queryClient = useQueryClient();
  const invalidate = useInvalidateWork();
  return useMutation({
    mutationFn: ({ id, action }: { id: number; action: "archive" | "restore" }) =>
      api<Project>("POST", `/projects/${id}/${action}`),
    onSettled: () => Promise.all([invalidate(), queryClient.invalidateQueries({ queryKey: ["plans"] })]),
  });
}

/** Hand a project to another admin: the one change an archived project takes, so an admin who
 *  leaves can pass it on. Only `manager_id` is sent; the manager's name shows on every list. A
 *  refusal refreshes too, so an admin who is no longer active leaves the picker. */
export function useChangeManager() {
  const invalidate = useInvalidateWork();
  return useMutation({
    mutationFn: ({ id, manager_id }: { id: number; manager_id: number }) =>
      api<Project>("PATCH", `/projects/${id}`, { manager_id }),
    onSettled: () => invalidate(),
  });
}

export function useDeleteProject() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api<void>("DELETE", `/projects/${id}`),
    onSuccess: (_data, id) => {
      // The deleted project's page may render once more while the router moves away (navigation
      // runs in a transition), so its own queries are left alone: refetching them would 404, and
      // they're dropped once the page closes. Every other list (the sidebar's too) refreshes.
      const ofDeleted = (key: readonly unknown[]) =>
        (key[0] === "projects" && key[1] === id) ||
        ((key[0] === "tasks" || key[0] === "issues") &&
          (key[1] as { projectId?: number } | undefined)?.projectId === id);
      void queryClient.invalidateQueries({
        predicate: (query) =>
          ["projects", "tasks", "issues", "users", "dashboard", "my-work", "notifications"].includes(
            query.queryKey[0] as string,
          ) && !ofDeleted(query.queryKey),
      });
    },
  });
}
