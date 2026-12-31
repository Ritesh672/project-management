import { useMutation, useMutationState, useQuery, useQueryClient, type Mutation } from "@tanstack/react-query";
import { useEffect, useRef } from "react";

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

export type FileAction = "upload" | "delete";
const changeKey = (about: AttachmentSubject, action: FileAction) => [...keyOf(about), action];
const nameOf = (file: File | Attachment): string => (file instanceof File ? file.name : file.filename);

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
    mutationKey: changeKey(about, "upload"),
    networkMode: "always", // offline it fails and says so, instead of waiting without a word
    mutationFn: (file: File) => {
      const form = new FormData();
      form.append("file", file);
      return api<Attachment>("POST", pathOf(about), form);
    },
    ...refresh,
  });
}

/** An upload or a delete of these files: on its way, done or refused. */
export type FileChange = {
  id: number;
  action: FileAction;
  filename: string;
  status: "idle" | "pending" | "success" | "error";
  error: Error | null;
};

const finished = (mutation: Mutation) => mutation.state.status !== "pending";

/**
 * The uploads and deletes of these files, oldest first. They are read from the cache and not from the
 * component that sent them, because they outlive a closed dialog: opening it again shows how they
 * stand. Once their outcome has been on screen it goes with the list, or with `forget`, so an old
 * refusal never comes back. `onItsWay` asks at this very moment, ahead of the next render.
 */
export function useFileChanges(about: AttachmentSubject) {
  const cache = useQueryClient().getMutationCache();
  const changes = useMutationState<FileChange>({
    filters: { mutationKey: keyOf(about) },
    select: ({ mutationId, options, state }) => ({
      id: mutationId,
      action: options.mutationKey?.at(-1) as FileAction,
      filename: nameOf(state.variables as File | Attachment),
      status: state.status,
      error: state.error as Error | null,
    }),
  });
  const done = () => cache.findAll({ mutationKey: keyOf(about), predicate: finished });
  const forget = () => done().forEach((mutation) => cache.remove(mutation));

  const leaving = useRef<number>();
  useEffect(() => {
    window.clearTimeout(leaving.current);
    return () => {
      const seen = done(); // not what finishes from here on: nobody has read that yet
      // a moment later: React's strict mode takes every new screen down once and puts it back
      leaving.current = window.setTimeout(() => seen.forEach((mutation) => cache.remove(mutation)));
    };
  }, []); // a list stays with one task or project for as long as it's on screen
  return { changes, forget, onItsWay: useOnItsWay(about) };
}

/** Asks for the name of the file being added or deleted at this very moment. */
export function useOnItsWay(about: AttachmentSubject): (action: FileAction) => string | undefined {
  const cache = useQueryClient().getMutationCache();
  return (action) => {
    const mutation = cache.find({ mutationKey: changeKey(about, action), status: "pending" });
    return mutation && nameOf(mutation.state.variables as File | Attachment);
  };
}

export function useDeleteAttachment(about: AttachmentSubject) {
  const refresh = useRefresh(about);
  return useMutation({
    mutationKey: changeKey(about, "delete"),
    networkMode: "always",
    mutationFn: ({ id }: Attachment) =>
      api<void>("DELETE", `/attachments/${id}`).catch((error) => {
        // already deleted (in another tab, or by an admin): it's gone, which is what was asked
        if (!isMissing(error)) throw error;
      }),
    ...refresh,
  });
}
