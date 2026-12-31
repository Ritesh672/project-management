import { useInfiniteQuery, useMutation, useQueryClient } from "@tanstack/react-query";

import { api, ApiError } from "./client";
import { nextOffset } from "./paging";
import type { Comment, Page } from "./types";

export const COMMENT_CHARS = 2000; // the server's limit, after trimming
const COMMENT_PAGE_SIZE = 10;

/** What a discussion is about: the server keeps one kind of comment for both. */
export type CommentSubject = { kind: "task" | "issue"; id: number };

const pathOf = ({ kind, id }: CommentSubject) => `/${kind}s/${id}/comments`;
const keyOf = ({ kind, id }: CommentSubject) => ["comments", kind, id];

/** A task's or an issue's comments, newest first, with older ones a page at a time. */
export function useComments(about: CommentSubject) {
  return useInfiniteQuery({
    queryKey: keyOf(about),
    queryFn: ({ pageParam }) =>
      api<Page<Comment>>("GET", pathOf(about), undefined, { limit: COMMENT_PAGE_SIZE, offset: pageParam }),
    initialPageParam: 0,
    getNextPageParam: nextOffset,
  });
}

export function useAddComment(about: CommentSubject) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: string) => api<Comment>("POST", pathOf(about), { body }),
    onSuccess: () =>
      Promise.all([
        queryClient.invalidateQueries({ queryKey: keyOf(about) }),
        // an issue's history also says that someone commented
        about.kind === "issue" && queryClient.invalidateQueries({ queryKey: ["issues", about.id, "activity"] }),
      ]),
  });
}

export function useDeleteComment(about: CommentSubject) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (id: number) =>
      api<void>("DELETE", `/comments/${id}`).catch((error) => {
        // already deleted (in another tab, or by an admin): it's gone, which is what was asked
        if (!(error instanceof ApiError && error.status === 404)) throw error;
      }),
    onSettled: () => queryClient.invalidateQueries({ queryKey: keyOf(about) }),
  });
}
