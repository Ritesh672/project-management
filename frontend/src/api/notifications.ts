import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "./client";
import type { Notification, Page } from "./types";

export const NOTIFICATION_PAGE_SIZE = 25;
const REFRESH_MS = 30_000; // and on window focus, as every query (main.tsx)

/** The number on the bell. */
export function useUnreadCount() {
  return useQuery({
    queryKey: ["notifications", "unread-count"],
    queryFn: async () => (await api<{ unread: number }>("GET", "/notifications/unread-count")).unread,
    refetchInterval: REFRESH_MS,
  });
}

/** Your notifications, newest first; kept as fresh as the number on the bell. */
export function useNotifications({
  unread = false,
  offset = 0,
  limit = NOTIFICATION_PAGE_SIZE,
}: {
  unread?: boolean;
  offset?: number;
  limit?: number;
}) {
  return useQuery({
    queryKey: ["notifications", { unread, offset, limit }],
    queryFn: () =>
      api<Page<Notification>>("GET", "/notifications", undefined, { unread: unread || undefined, limit, offset }),
    refetchInterval: REFRESH_MS,
    // a page stays on screen while the next loads, but never under the other filter
    placeholderData: (previous, previousQuery) =>
      (previousQuery?.queryKey[1] as { unread?: boolean } | undefined)?.unread === unread ? previous : undefined,
  });
}

/** Mark one read, or with no id all of them. Reading changes nothing but the inbox. */
export function useMarkRead() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (id?: number) => api<void>("POST", id ? `/notifications/${id}/read` : "/notifications/read-all"),
    onSettled: () => queryClient.invalidateQueries({ queryKey: ["notifications"] }),
  });
}
