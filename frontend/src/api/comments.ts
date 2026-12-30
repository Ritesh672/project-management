import { useInfiniteQuery, useMutation, useQueryClient } from "@tanstack/react-query";

import { api, ApiError } from "./client";
import type { Comment, Page } from "./types";

export const COMMENT_CHARS = 2000; // the server's limit, after trimming
const COMMENT_PAGE_SIZE = 10;

/** A task's comments, newest first, with older ones a page at a time. */
export function useTaskComments(taskId: number) {
  return useInfiniteQuery({
    queryKey: ["comments", taskId],
    queryFn: ({ pageParam }) =>
      api<Page<Comment>>("GET", `/tasks/${taskId}/comments`, undefined, {
        limit: COMMENT_PAGE_SIZE,
        offset: pageParam,
      }),
    initialPageParam: 0,
    getNextPageParam: ({ items, offset, total }) =>
      items.length > 0 && offset + items.length < total ? offset + items.length : undefined,
  });
}

export function useAddComment(taskId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: string) => api<Comment>("POST", `/tasks/${taskId}/comments`, { body }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["comments", taskId] }),
  });
}

export function useDeleteComment(taskId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (id: number) =>
      api<void>("DELETE", `/comments/${id}`).catch((error) => {
        // already deleted (in another tab, or by an admin): it's gone, which is what was asked
        if (!(error instanceof ApiError && error.status === 404)) throw error;
      }),
    onSettled: () => queryClient.invalidateQueries({ queryKey: ["comments", taskId] }),
  });
}
