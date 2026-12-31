import { useMutation, useQuery, useQueryClient, type QueryKey } from "@tanstack/react-query";

import { api } from "./client";
import { useInvalidateWork } from "./invalidate";
import { onHold } from "./projectState";
import type { CardMove, MyWork, Page, Task, TaskFilters, TaskInput, TaskStatus } from "./types";

export const TASK_PAGE_SIZE = 50;
export const BOARD_COLUMN_SIZE = 100; // the most the API gives at once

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

/**
 * One board column: the same filters as the table, for one status, in the order its cards were
 * put, first page only. Not asked for (`enabled`) while the status filter hides it.
 */
export function useBoardColumn(projectId: number, filters: TaskFilters, status: TaskStatus) {
  const { page: _page, sort: _sort, order: _order, ...query } = filters; // the board has its own order, and no pages
  return useQuery({
    enabled: filters.status.length === 0 || filters.status.includes(status),
    queryKey: ["tasks", { projectId, ...query, status: [status], board: true }],
    queryFn: () =>
      api<Page<Task>>("GET", `/projects/${projectId}/tasks`, undefined, {
        ...query,
        status: [status],
        sort: "position",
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

/** A task as the server will have it in that status, so nothing stale shows while a change is saved. */
export function withStatus(task: Task, status: TaskStatus): Task {
  const done = status === "completed";
  return {
    ...task,
    status,
    is_overdue: !done && task.due_in_days !== null && task.due_in_days < 0 && !onHold(task.project.status),
    blocked_reason: done ? null : task.blocked_reason,
  };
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
      const move = (t: Task): Task => (t.id === id ? withStatus(t, status) : t);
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

/**
 * Save where a card was dropped or sent with Move. The board shows it there meanwhile
 * (`TaskBoard`), until this settles: after a success that is once the lists are fresh, so the card
 * never jumps back. One at a time, in order: the next card may have been dropped right after this
 * one, which the server only accepts once this one is there, and a second choice for the same card
 * is saved last, so it wins. An ordinary change of status already puts a card at the end of the
 * whole column, however much of it is on screen.
 */
export function useMoveCard(projectId: number) {
  const invalidate = useInvalidateWork();
  return useMutation({
    scope: { id: `board-${projectId}` },
    networkMode: "always", // offline it fails and says so, instead of waiting while the card looks saved
    mutationFn: ({ task, status, afterId }: CardMove) =>
      afterId === "end"
        ? api<Task>("PATCH", `/tasks/${task.id}`, { status })
        : api<Task>("PATCH", `/tasks/${task.id}/move`, { status, after_id: afterId }),
    onSuccess: invalidate,
    onError: () => void invalidate(), // the card goes back at once; the lists follow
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
