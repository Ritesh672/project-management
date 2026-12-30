import { useMutation, useQuery, useQueryClient, type QueryKey } from "@tanstack/react-query";

import { api } from "./client";
import { useInvalidateWork } from "./invalidate";
import { onHold } from "./projectState";
import type { MyWork, Page, Task, TaskFilters, TaskInput, TaskStatus } from "./types";

export const TASK_PAGE_SIZE = 50;
export const BOARD_COLUMN_SIZE = 50;

export function useProjectTasks(projectId: number, filters: TaskFilters, enabled = true) {
  const { page = 1, ...query } = filters;
  return useQuery({
    enabled,
    queryKey: ["tasks", { projectId, ...filters }],
    queryFn: () =>
      api<Page<Task>>("GET", `/projects/${projectId}/tasks`, undefined, {
        ...query,
        limit: TASK_PAGE_SIZE,
        offset: (page - 1) * TASK_PAGE_SIZE,
      }),
    placeholderData: (previous) => previous, // keep rows on screen while a filter changes
  });
}

/** Every project's tasks (admins), for the lists the dashboard's numbers open. */
export function useAllTasks(filters: TaskFilters, enabled = true) {
  const { page = 1, ...query } = filters;
  return useQuery({
    enabled,
    queryKey: ["tasks", { scope: "all", ...filters }],
    queryFn: () =>
      api<Page<Task>>("GET", "/tasks", undefined, {
        ...query,
        limit: TASK_PAGE_SIZE,
        offset: (page - 1) * TASK_PAGE_SIZE,
      }),
    placeholderData: (previous) => previous,
  });
}

/** One task, for a link that opens it (a notification). Its key is apart from the lists' `["tasks"]`,
 *  whose entries are pages. */
export function useTask(id: number | null) {
  return useQuery({ enabled: id !== null, queryKey: ["task", id], queryFn: () => api<Task>("GET", `/tasks/${id}`) });
}

/** One board column: the same filters as the table, for one status, first page only. */
export function useBoardColumn(projectId: number, filters: TaskFilters, status: TaskStatus) {
  const { page: _page, ...query } = filters; // a board has no pages
  return useQuery({
    queryKey: ["tasks", { projectId, ...query, status: [status], board: true }],
    queryFn: () =>
      api<Page<Task>>("GET", `/projects/${projectId}/tasks`, undefined, {
        ...query,
        status: [status],
        limit: BOARD_COLUMN_SIZE,
        offset: 0,
      }),
    placeholderData: (previous) => previous,
  });
}

/** The signed-in person's tasks across projects, grouped by when they are due. */
export function useMyWork(enabled = true) {
  return useQuery({ enabled, queryKey: ["my-work"], queryFn: () => api<MyWork>("GET", "/me/summary") });
}

export function useSaveTask(projectId: number) {
  const invalidate = useInvalidateWork();
  return useMutation({
    mutationFn: ({ id, ...body }: Partial<TaskInput> & { id?: number }) =>
      id ? api<Task>("PATCH", `/tasks/${id}`, body) : api<Task>("POST", `/projects/${projectId}/tasks`, body),
    onSuccess: invalidate,
  });
}

/** A board column only holds its own status: a moved card leaves it at once. */
function leavesColumn(key: QueryKey, status: TaskStatus): boolean {
  const params = key[1] as { board?: boolean; status?: TaskStatus[] } | undefined;
  return !!params?.board && !!params.status?.length && !params.status.includes(status);
}

/**
 * Status changes show at once (optimistic) so the control never has to be disabled while
 * saving, and keyboard focus stays where it was. A failure refetches, which puts it back.
 */
export function useChangeStatus() {
  const queryClient = useQueryClient();
  const invalidate = useInvalidateWork();
  return useMutation({
    mutationFn: ({ id, status }: { id: number; status: TaskStatus }) => api<Task>("PATCH", `/tasks/${id}`, { status }),
    onMutate: async ({ id, status }) => {
      await Promise.all([
        queryClient.cancelQueries({ queryKey: ["tasks"] }),
        queryClient.cancelQueries({ queryKey: ["my-work"] }),
      ]);
      // Mirror the server's rules so nothing stale shows while the refetch runs.
      const done = status === "completed";
      const move = (t: Task): Task =>
        t.id === id
          ? {
              ...t,
              status,
              is_overdue: !done && t.due_in_days !== null && t.due_in_days < 0 && !onHold(t.project.status),
              blocked_reason: done ? null : t.blocked_reason,
            }
          : t;
      for (const [key, page] of queryClient.getQueriesData<Page<Task>>({ queryKey: ["tasks"] })) {
        if (!page) continue;
        const gone = leavesColumn(key, status) && page.items.some((t) => t.id === id);
        queryClient.setQueryData<Page<Task>>(key, {
          ...page,
          items: gone ? page.items.filter((t) => t.id !== id) : page.items.map(move),
          total: gone ? page.total - 1 : page.total,
        });
      }
      queryClient.setQueryData<MyWork>(["my-work"], (work) => {
        if (!work) return work;
        const groups = Object.fromEntries(
          Object.entries(work.groups).map(([name, group]) => [name, { ...group, items: group.items.map(move) }]),
        ) as MyWork["groups"];
        return { ...work, groups };
      });
    },
    onSettled: invalidate,
  });
}

/** Flag a task as blocked with a reason, or clear the flag (null). */
export function useSetBlocked() {
  const invalidate = useInvalidateWork();
  return useMutation({
    mutationFn: ({ id, reason }: { id: number; reason: string | null }) =>
      api<Task>("PATCH", `/tasks/${id}`, { blocked_reason: reason }),
    onSuccess: invalidate,
  });
}

export function useDeleteTask() {
  const invalidate = useInvalidateWork();
  return useMutation({ mutationFn: (id: number) => api<void>("DELETE", `/tasks/${id}`), onSuccess: invalidate });
}
