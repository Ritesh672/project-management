import { useEffect, useRef, useState } from "react";

import { useMe } from "../api/auth";
import { ApiError } from "../api/client";
import { useDeleteComment, useTaskComments } from "../api/comments";
import type { Comment, ProjectStatus, Task } from "../api/types";
import { CommentForm, taskGone } from "./CommentForm";
import { ErrorBanner } from "./Feedback";
import { formatDateTime } from "./format";
import { onHold } from "./projectState";
import { Avatar } from "./ui/Avatar";

/** Why there is no comment box, as the server's rule has it; null when the person may write. */
function readOnlyReason(isAdmin: boolean, archived: boolean, status: ProjectStatus): string | null {
  if (archived) return "This project is archived, so comments are read-only until it's restored.";
  if (isAdmin || !onHold(status)) return null;
  return status === "paused"
    ? "This project is paused, so only admins can comment until it resumes."
    : "This project is completed, so only admins can comment.";
}

/**
 * A task's discussion: the box, then the comments, newest first. Whoever can open the task can
 * write here, theirs or not, while its project allows it. Their text is shown as plain text.
 */
export function TaskComments({
  task,
  archived,
  onDraft,
}: {
  task: Task;
  archived: boolean;
  onDraft: (text: string) => void;
}) {
  const { data: me } = useMe();
  const isAdmin = me?.role === "admin";
  const query = useTaskComments(task.id);
  const remove = useDeleteComment(task.id);
  const [announcement, setAnnouncement] = useState("");
  const heading = useRef<HTMLHeadingElement>(null);
  const list = useRef<HTMLUListElement>(null);
  const focusFrom = useRef<number | null>(null);

  // A comment added while older pages load shifts them by one: the same one can come twice.
  const comments = [...new Map(query.data?.pages.flatMap((page) => page.items).map((c) => [c.id, c])).values()];
  const total = query.data?.pages[query.data.pages.length - 1].total;
  const reason = readOnlyReason(isAdmin, archived, task.project.status);

  useEffect(() => {
    // Show older may have gone with its last page: focus goes to the first comment it brought.
    if (focusFrom.current === null || comments.length <= focusFrom.current) return;
    (list.current?.children[focusFrom.current] as HTMLElement | undefined)?.focus();
    focusFrom.current = null;
  }, [comments.length]);

  const deleteComment = (comment: Comment) => {
    const whose = comment.author.id === me?.id ? "your" : `${comment.author.name}'s`;
    if (!window.confirm(`Delete ${whose} comment?`)) return;
    heading.current?.focus(); // its button goes with it
    setAnnouncement("");
    remove.mutate(comment.id, { onSuccess: () => setAnnouncement("Comment deleted.") });
  };

  return (
    <section className="comments" aria-label="Comments" data-later>
      <h3 ref={heading} tabIndex={-1}>
        Comments {!!total && <span className="section-count num">{total}</span>}
      </h3>
      {reason ? (
        <p className="hint">{reason}</p>
      ) : (
        <CommentForm
          task={task}
          onDraft={(text) => {
            setAnnouncement(""); // so the next "Comment added." is a change, and is read out too
            onDraft(text);
          }}
          onAdded={() => setAnnouncement("Comment added.")}
        />
      )}
      <p className="sr-only" role="status">
        {announcement}
      </p>
      <ErrorBanner error={taskGone(remove.error)} />
      {query.isPending && (
        <div className="comment-skeleton" role="status">
          <span className="sr-only">Loading comments</span>
          <span className="skeleton-block skeleton-narrow" />
          <span className="skeleton-block skeleton-wide" />
        </div>
      )}
      <ErrorBanner
        error={taskGone(query.error)}
        onRetry={
          query.error instanceof ApiError && query.error.status === 404
            ? undefined
            : () => void (query.isFetchNextPageError ? query.fetchNextPage() : query.refetch())
        }
      />
      {query.data && comments.length === 0 && (
        <p className="hint">{reason ? "No comments." : "No comments yet. Ask a question or share an update."}</p>
      )}
      {comments.length > 0 && (
        <ul className="comment-list" ref={list}>
          {comments.map((comment) => (
            <li key={comment.id} tabIndex={-1}>
              <div className="comment-head">
                <Avatar name={comment.author.name} size="sm" />
                <span className="comment-author">{comment.author.name}</span>
                <time className="hint num" dateTime={comment.created_at}>
                  {formatDateTime(comment.created_at)}
                </time>
                {!reason && (isAdmin || comment.author.id === me?.id) && (
                  <button
                    type="button"
                    className="link-button comment-delete"
                    aria-label={`Delete the comment by ${comment.author.name}, ${formatDateTime(comment.created_at)}`}
                    onClick={() => deleteComment(comment)}
                  >
                    Delete
                  </button>
                )}
              </div>
              <p className="comment-body">{comment.body}</p>
            </li>
          ))}
        </ul>
      )}
      {query.hasNextPage && (
        <button
          type="button"
          className="button"
          onClick={() => {
            if (query.isFetchingNextPage) return;
            focusFrom.current = comments.length;
            void query.fetchNextPage();
          }}
        >
          {query.isFetchingNextPage ? "Loading…" : "Show older comments"}
        </button>
      )}
    </section>
  );
}
