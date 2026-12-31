import { useMutation, useMutationState, useQuery, useQueryClient, type MutationState } from "@tanstack/react-query";

import { api, isMissing, isOvertaken } from "./client";
import { useInvalidateWork } from "./invalidate";
import type { PersonRef } from "./types";

// The server's limits; it has the last word on both.
export const MAX_FILES = 20; // on a task, and on a project itself
export const MAX_FILE_BYTES = 10 * 1024 * 1024;

/** What the server accepts, judged by the file's own bytes, with the name people know it by. */
export const FILE_TYPES = {
  "image/png": "PNG",
  "image/jpeg": "JPEG",
  "image/gif": "GIF",
  "image/webp": "WebP",
  "application/pdf": "PDF",
} as const;

export type Attachment = {
  id: number;
  filename: string;
  content_type: keyof typeof FILE_TYPES;
  size_bytes: number;
  uploaded_by: PersonRef;
  created_at: string;
};

/** What a file is attached to. A project's list doesn't hold its tasks' files. */
export type AttachmentSubject = { kind: "task" | "project"; id: number };

const pathOf = ({ kind, id }: AttachmentSubject) => `/${kind}s/${id}/attachments`;
const keyOf = ({ kind, id }: AttachmentSubject) => ["attachments", kind, id];
const uploadKey = (about: AttachmentSubject) => [...keyOf(about), "upload"];

/** Where the browser itself reads a file: an image for the preview, a PDF as a download. */
export const fileUrl = (id: number): string => `/api/attachments/${id}/file`;

/** A task's or a project's files, newest first: at most MAX_FILES, so no pages. The list is forgotten
 *  as soon as it's off screen (`gcTime`), so a deleted task or project leaves none behind. */
export function useAttachments(about: AttachmentSubject) {
  return useQuery({ queryKey: keyOf(about), queryFn: () => api<Attachment[]>("GET", pathOf(about)), gcTime: 0 });
}

/** A file only changes its own list. A refusal can mean that the task, the project or who has it
 *  changed meanwhile, so then everything refreshes. */
function useRefresh(about: AttachmentSubject) {
  const queryClient = useQueryClient();
  const invalidate = useInvalidateWork();
  const refreshList = () => queryClient.invalidateQueries({ queryKey: keyOf(about) });
  return {
    onSuccess: refreshList,
    onError: (error: Error) => {
      void refreshList();
      if (isMissing(error) || isOvertaken(error)) void invalidate();
    },
  };
}

export function useUploadAttachment(about: AttachmentSubject) {
  const refresh = useRefresh(about);
  return useMutation({
    mutationKey: uploadKey(about),
    networkMode: "always", // offline it fails and says so, instead of waiting without a word
    mutationFn: (file: File) => {
      const form = new FormData();
      form.append("file", file);
      return api<Attachment>("POST", pathOf(about), form);
    },
    ...refresh,
  });
}

/**
 * The latest upload here: on its way, saved or refused. It is read from the cache and not from the
 * component that sent it, because an upload outlives a closed dialog: opening it again shows how
 * the upload stands.
 */
export function useLatestUpload(about: AttachmentSubject): MutationState<Attachment, Error, File> | undefined {
  return useMutationState({
    filters: { mutationKey: uploadKey(about) },
    select: (mutation) => mutation.state as MutationState<Attachment, Error, File>,
  }).at(-1);
}

/** Asks for the file on its way at this very moment, ahead of the next render. */
export function useFileOnItsWay(about: AttachmentSubject): () => File | undefined {
  const queryClient = useQueryClient();
  return () =>
    queryClient.getMutationCache().find<Attachment, Error, File>({ mutationKey: uploadKey(about), status: "pending" })
      ?.state.variables;
}

export function useDeleteAttachment(about: AttachmentSubject) {
  const refresh = useRefresh(about);
  return useMutation({
    networkMode: "always",
    mutationFn: ({ id }: Attachment) =>
      api<void>("DELETE", `/attachments/${id}`).catch((error) => {
        // already deleted (in another tab, or by an admin): it's gone, which is what was asked
        if (!isMissing(error)) throw error;
      }),
    ...refresh,
  });
}
