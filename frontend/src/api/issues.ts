import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "./client";
import { useInvalidateWork } from "./invalidate";
import { nextOffset } from "./paging";
import type { Issue, IssueEvent, IssueFilters, IssueInput, IssueStatus, Page } from "./types";

export const ISSUE_PAGE_SIZE = 25;
const ACTIVITY_PAGE_SIZE = 20;

/** A project's issues, whoever has them, newest first. */
export function useProjectIssues(projectId: number, { page = 1, ...query }: IssueFilters) {
  return useQuery({
    queryKey: ["issues", { projectId, page, ...query }],
    queryFn: () =>
      api<Page<Issue>>("GET", `/projects/${projectId}/issues`, undefined, {
        ...query,
        limit: ISSUE_PAGE_SIZE,
        offset: (page - 1) * ISSUE_PAGE_SIZE,
      }),
    // rows stay on screen while a filter changes, but never another project's
    placeholderData: (previous, previousQuery) =>
      (previousQuery?.queryKey[1] as { projectId?: number } | undefined)?.projectId === projectId
        ? previous
        : undefined,
  });
}

export function useIssue(id: number) {
  return useQuery({ queryKey: ["issues", id], queryFn: () => api<Issue>("GET", `/issues/${id}`) });
}

/** What happened to an issue, newest first, with older lines a page at a time. */
export function useIssueActivity(id: number) {
  return useInfiniteQuery({
    queryKey: ["issues", id, "activity"],
    queryFn: ({ pageParam }) =>
      api<Page<IssueEvent>>("GET", `/issues/${id}/activity`, undefined, {
        limit: ACTIVITY_PAGE_SIZE,
        offset: pageParam,
      }),
    initialPageParam: 0,
    getNextPageParam: nextOffset,
  });
}

/** Raise an issue, or with an id change the fields sent. A refusal refreshes too: someone else
 *  changed the issue or its project, and the screen should show how they stand now. */
export function useSaveIssue(projectId: number) {
  const queryClient = useQueryClient();
  const invalidate = useInvalidateWork();
  return useMutation({
    mutationFn: ({ id, ...body }: Partial<IssueInput> & { id?: number }) =>
      id ? api<Issue>("PATCH", `/issues/${id}`, body) : api<Issue>("POST", `/projects/${projectId}/issues`, body),
    onSuccess: (issue) => queryClient.setQueryData(["issues", issue.id], issue),
    onSettled: () => void invalidate(),
  });
}

export function useMoveIssue(id: number) {
  const queryClient = useQueryClient();
  const invalidate = useInvalidateWork();
  return useMutation({
    mutationFn: (status: IssueStatus) => api<Issue>("POST", `/issues/${id}/status`, { status }),
    onSuccess: (issue) => queryClient.setQueryData(["issues", id], issue),
    onSettled: () => void invalidate(), // as for useSaveIssue
  });
}
