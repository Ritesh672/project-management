import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "./client";
import { useInvalidateWork } from "./invalidate";
import type { Invite, Page, User, UserInput, UserWithWorkload } from "./types";

export type UserFilters = { q?: string; role?: string; include_inactive?: boolean; offset?: number };

/** Teams are small: one page of 100 covers the pickers; the People page pages past it. */
export const PEOPLE_PAGE_SIZE = 100;

export function useUsers(filters: UserFilters, enabled = true) {
  return useQuery({
    enabled,
    queryKey: ["users", filters],
    queryFn: () => api<Page<UserWithWorkload>>("GET", "/users", undefined, { ...filters, limit: PEOPLE_PAGE_SIZE }),
    placeholderData: (previous) => previous,
  });
}

/** One person (admins), e.g. to name a former member a filter points at. */
export function useUser(id: number | undefined) {
  return useQuery({
    enabled: id !== undefined,
    queryKey: ["users", "one", id],
    queryFn: () => api<UserWithWorkload>("GET", `/users/${id}`),
  });
}

export function useCreateUser() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: UserInput) => api<Invite>("POST", "/users", body),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["users"] }),
  });
}

/** A rename shows on tasks, projects and (for yourself) the header; deactivating unassigns tasks. */
export function useUpdateUser() {
  const invalidate = useInvalidateWork();
  return useMutation({
    mutationFn: ({ id, ...body }: Partial<UserInput> & { id: number; is_active?: boolean }) =>
      api<User>("PATCH", `/users/${id}`, body),
    onSuccess: invalidate,
  });
}

/** A new invite (emailed when it can be, or `send: "link"` for a link to copy) or a reset link. */
export function useReissueLink() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ id, send }: { id: number; send?: "email" | "link" }) =>
      api<Invite>("POST", `/users/${id}/invite`, send ? { send } : undefined),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["users"] }),
  });
}
