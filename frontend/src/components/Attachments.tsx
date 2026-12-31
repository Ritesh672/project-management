import { FileText, Image, Paperclip } from "lucide-react";
import { useEffect, useId, useRef, useState, type ChangeEvent } from "react";

import {
  FILE_TYPES,
  MAX_FILE_BYTES,
  MAX_FILES,
  fileUrl,
  useAttachments,
  useDeleteAttachment,
  useFileChanges,
  useUploadAttachment,
  type Attachment,
  type AttachmentSubject,
  type FileAction,
} from "../api/attachments";
import { useMe } from "../api/auth";
import { ApiError, isMissing } from "../api/client";
import type { PersonRef, ProjectStatus } from "../api/types";
import { ErrorBanner, unavailable } from "./Feedback";
import { formatDateTime, formatSize } from "./format";
import { onHold } from "./projectState";
import { Dialog } from "./ui/Dialog";

const ACCEPT = Object.keys(FILE_TYPES).join(",");

/** Why this person can't add or remove files here, as the server's rule has it; null when they may. */
function lockedReason(isAdmin: boolean, archived: boolean, status: ProjectStatus): string | null {
  if (archived) return "This project is archived, so files can't be added or removed until it's restored.";
  if (isAdmin || !onHold(status)) return null;
  return status === "paused"
    ? "This project is paused, so only admins can add or remove files until it resumes."
    : "This project is completed, so only admins can add or remove files.";
}

/** What the browser can tell before sending: a connection can drop before a "too large" is read. */
function unsendable(file: File): string | null {
  if (file.size === 0) return `"${file.name}" is empty. Choose a file with something in it.`;
  if (file.size > MAX_FILE_BYTES) return `"${file.name}" is over 10 MB, the most a file can be.`;
  return null;
}

/** The server's sentence about a file, after the file's name and what didn't happen to it. */
function refusal(filename: string, action: FileAction, error: Error): Error {
  const message = `"${filename}" wasn't ${action === "upload" ? "added" : "deleted"}. ${error.message}`;
  return error instanceof ApiError
    ? new ApiError(error.status, error.code, message, error.details, error.requestId)
    : new Error(message);
}

/**
 * The files of a task or of a project itself: Choose file for whoever may add one, then the list,
 * for everyone who can open it. An image opens in a preview, a PDF downloads. Whether a file is
 * really what its name says is the server's to judge, and its refusal is shown as it words it. One
 * file is added and one deleted at a time, so every one that is refused gets to say so.
 */
export function Attachments({
  about,
  status,
  archived,
  assignee = null,
}: {
  about: AttachmentSubject;
  status: ProjectStatus;
  archived: boolean;
  /** A task's: the one employee who may add files to it. */
  assignee?: PersonRef | null;
}) {
  const { data: me } = useMe();
  const isAdmin = me?.role === "admin";
  const query = useAttachments(about);
  const upload = useUploadAttachment(about);
  const remove = useDeleteAttachment(about);
  const { changes, forget, onItsWay } = useFileChanges(about);
  const [problem, setProblem] = useState<{ text: string; attempt: number } | null>(null);
  const [announcement, setAnnouncement] = useState("");
  const [previewing, setPreviewing] = useState<Attachment | null>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const chosen = useRef(false);
  const before = useRef(changes);
  const hintId = useId();

  const files = query.data ?? [];
  const full = files.length >= MAX_FILES;
  const locked = lockedReason(isAdmin, archived, status);
  const mayAdd = isAdmin || about.kind === "project" || (!!me && assignee?.id === me.id);
  const reason =
    locked ??
    (!mayAdd
      ? `Only ${assignee ? `${assignee.name} or ` : ""}an admin can add files.`
      : full
        ? `This ${about.kind} has ${MAX_FILES} files, the most it can hold. One has to be deleted before another is added.`
        : null);
  const uploading = changes.find((change) => change.action === "upload" && change.status === "pending");
  const Heading = about.kind === "task" ? "h3" : "h2"; // a task's sits under its dialog's title

  useEffect(() => {
    // The last file that fits takes Choose file away, and the focus with it.
    if (full && chosen.current && document.activeElement === document.body) heading.current?.focus();
    chosen.current = false;
  }, [full]);

  useEffect(() => {
    // said once, as each one is done: whichever comes last is what was just heard
    const waiting = new Set(before.current.filter((change) => change.status === "pending").map((change) => change.id));
    for (const { id, status: outcome, action, filename } of changes)
      if (outcome === "success" && waiting.has(id))
        setAnnouncement(`"${filename}" ${action === "upload" ? "added" : "deleted"}.`);
    before.current = changes;
  }, [changes]);

  /** What was said about earlier files goes when the person starts something new. */
  const startAfresh = () => {
    setProblem(null);
    setAnnouncement("");
    forget();
  };

  const choose = (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    event.target.value = ""; // so the same file can be chosen again
    if (!file || onItsWay("upload")) return;
    startAfresh();
    const text = unsendable(file);
    if (text) return setProblem({ text, attempt: (problem?.attempt ?? 0) + 1 });
    chosen.current = true;
    upload.mutate(file);
  };

  const deleteFile = (file: Attachment) => {
    if (onItsWay("delete") || !window.confirm(`Delete "${file.filename}"? It can't be brought back.`)) return;
    heading.current?.focus(); // its button goes with it
    startAfresh();
    remove.mutate(file);
  };

  return (
    <section className="attachments" aria-label="Attachments" data-later>
      <div className="attachments-head">
        <Heading ref={heading} tabIndex={-1}>
          Attachments {files.length > 0 && <span className="section-count num">{files.length}</span>}
        </Heading>
        {!reason && (
          // The label is what is seen and pressed; the input inside it is what the keyboard reaches.
          // Never disabled while a file is on its way: a disabled control drops focus.
          <label className="button file-button">
            <Paperclip size={16} aria-hidden="true" />
            {uploading ? "Uploading…" : "Choose file"}
            <input
              type="file"
              className="sr-only"
              accept={ACCEPT}
              aria-describedby={hintId}
              onClick={(event) => onItsWay("upload") && event.preventDefault()}
              onChange={choose}
            />
          </label>
        )}
      </div>
      {about.kind === "project" && <p className="hint">The project's own files. A task's files are on the task.</p>}
      <p className="hint" id={hintId}>
        {reason ?? "PNG, JPEG, GIF, WebP or PDF, up to 10 MB."}
      </p>
      <p className={uploading ? "hint file-status" : "sr-only"} role="status">
        {uploading && `Uploading "${uploading.filename}"…`}
      </p>
      <p className="sr-only" role="status">
        {announcement}
      </p>
      {problem && <ErrorBanner key={problem.attempt} error={new Error(problem.text)} />}
      {changes.map(({ id, action, filename, error }) => {
        const reworded = unavailable(error, about.kind);
        return <ErrorBanner key={id} error={reworded && refusal(filename, action, reworded)} />;
      })}
      {query.isPending && (
        <div className="comment-skeleton" role="status">
          <span className="sr-only">Loading attachments</span>
          <span className="skeleton-block skeleton-wide" />
          <span className="skeleton-block skeleton-narrow" />
        </div>
      )}
      <ErrorBanner
        error={unavailable(query.error, about.kind)}
        onRetry={isMissing(query.error) ? undefined : () => void query.refetch()}
      />
      {query.data && files.length === 0 && (
        <p className="hint">{reason ? "No files." : "No files yet. Add a screenshot, a design or a PDF."}</p>
      )}
      {files.length > 0 && (
        <ul className="file-list">
          {files.map((file) => {
            const isPdf = file.content_type === "application/pdf";
            const Icon = isPdf ? FileText : Image;
            return (
              <li key={file.id}>
                <Icon size={16} aria-hidden="true" />
                <div className="file-main">
                  {isPdf ? (
                    // `download` as well as the server's header: if the file has just been deleted,
                    // the browser reports a failed download and the app stays on screen
                    <a
                      className="file-name"
                      href={fileUrl(file.id)}
                      download={file.filename}
                      aria-label={`Download ${file.filename}`}
                      title="Download"
                    >
                      {file.filename}
                    </a>
                  ) : (
                    <button
                      type="button"
                      className="link-button file-name"
                      aria-label={`Preview ${file.filename}`}
                      title="Preview"
                      onClick={() => setPreviewing(file)}
                    >
                      {file.filename}
                    </button>
                  )}
                  <p className="row-meta">
                    <span className="num">
                      {FILE_TYPES[file.content_type]}, {formatSize(file.size_bytes)}
                    </span>
                    <span>
                      {file.uploaded_by.name},{" "}
                      <time className="num" dateTime={file.created_at}>
                        {formatDateTime(file.created_at)}
                      </time>
                    </span>
                  </p>
                </div>
                {!locked && (isAdmin || file.uploaded_by.id === me?.id) && (
                  <button
                    type="button"
                    className="link-button file-delete"
                    aria-label={`Delete ${file.filename}`}
                    onClick={() => deleteFile(file)}
                  >
                    Delete
                  </button>
                )}
              </li>
            );
          })}
        </ul>
      )}
      {previewing && <Preview file={previewing} onClose={() => setPreviewing(null)} />}
    </section>
  );
}

/** One image, as large as the window allows and never larger than it is. */
function Preview({ file, onClose }: { file: Attachment; onClose: () => void }) {
  const [state, setState] = useState<"loading" | "shown" | "failed">("loading");
  const [attempt, setAttempt] = useState(0);
  return (
    <Dialog title={file.filename} wide onClose={onClose}>
      <div className="preview">
        {state === "loading" && (
          <p className="hint" role="status">
            Loading the image…
          </p>
        )}
        {state === "failed" ? (
          <ErrorBanner
            error={new Error("This image can't be shown. It may have been deleted since.")}
            onRetry={() => {
              setAttempt(attempt + 1);
              setState("loading");
            }}
          />
        ) : (
          <img
            key={attempt}
            src={fileUrl(file.id)}
            alt={file.filename}
            onLoad={() => setState("shown")}
            onError={() => setState("failed")}
          />
        )}
      </div>
      <div className="form-actions">
        <a className="button" href={fileUrl(file.id)} download={file.filename}>
          Download
        </a>
        <button type="button" className="button" onClick={onClose}>
          Close
        </button>
      </div>
    </Dialog>
  );
}
