import { useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";

import { useMe } from "../api/auth";
import { isMissing, isOvertaken } from "../api/client";
import { useIssue, useMoveIssue } from "../api/issues";
import { useProject } from "../api/projects";
import type { Issue, IssueStatus, Project } from "../api/types";
import { Comments } from "../components/Comments";
import { EmptyState, ErrorBanner, SkeletonRows } from "../components/Feedback";
import { formatDateTime } from "../components/format";
import { IssueActivity } from "../components/IssueActivity";
import { IssueForm } from "../components/IssueForm";
import { ISSUE_STATUS_LABEL, issuesReadOnly, moveLabel, whoCanChange } from "../components/issues";
import { Avatar } from "../components/ui/Avatar";
import { IssueStatusPill, SeverityBadge } from "../components/ui/IssueBadges";
import { PageHeader } from "../components/ui/PageHeader";
import { parseId } from "../ids";

/** One issue at `/issues/12`, where the bell and the emails lead. */
export function IssuePage() {
  const id = parseId(useParams().issueId);
  // the key: going from one issue to another starts afresh, with no notice or form of the first
  return id === null ? <IssueUnavailable /> : <IssueLoader key={id} id={id} />;
}

/** An ordinary end to a link's story, not a fault, so it is told calmly and has a way on. */
function IssueUnavailable() {
  const isAdmin = useMe().data?.role === "admin";
  return (
    <EmptyState title="That issue isn't available">
      <p>
        {isAdmin
          ? "Its project may have been deleted, or the link is wrong."
          : "Its project may have been archived or deleted, or you no longer have tasks in it."}
      </p>
      <Link to="/projects">Back to projects</Link>
    </EmptyState>
  );
}

function IssueLoader({ id }: { id: number }) {
  const issue = useIssue(id);
  // the issue doesn't say whether its project is archived; the project does
  const project = useProject(issue.data?.project.id ?? 0, issue.isSuccess);
  if (isMissing(issue.error) || isMissing(project.error)) return <IssueUnavailable />;
  if (issue.data && project.data) return <IssueView issue={issue.data} project={project.data} />;
  const failed = issue.error ? issue : project;
  if (failed.error) return <ErrorBanner error={failed.error} onRetry={() => void failed.refetch()} />;
  return <SkeletonRows rows={3} label="Loading issue" />;
}

/**
 * How the issue stands, with the moves this person may make, then its discussion and history. The
 * server's `next_statuses` says where it can go, not who may move it: that is worked out here.
 */
function IssueView({ issue, project }: { issue: Issue; project: Project }) {
  const { data: me } = useMe();
  const isAdmin = me?.role === "admin";
  const move = useMoveIssue(issue.id);
  const [editing, setEditing] = useState(false);
  const [announcement, setAnnouncement] = useState("");
  const status = useRef<HTMLParagraphElement>(null);

  const archived = !!project.archived_at;
  const readOnly = issuesReadOnly(isAdmin, archived, project.status);
  const isReporter = issue.reporter.id === me?.id;
  const canEdit = !readOnly && (isAdmin || isReporter);
  const canMove = canEdit || (!readOnly && issue.assignee?.id === me?.id);

  const moveTo = (next: IssueStatus) => {
    if (move.isPending) return; // not disabled while saving: a disabled button drops focus
    setAnnouncement("");
    move.mutate(next, {
      onSuccess: () => {
        setAnnouncement(`Moved to ${ISSUE_STATUS_LABEL[next]}.`);
        status.current?.focus(); // the buttons change with the status, so the one pressed may go
      },
      onError: () => status.current?.focus(),
    });
  };
  // Someone else moved or reassigned it, or put its project on hold: the page has refreshed to match.
  const overtaken = isOvertaken(move.error);

  return (
    <section>
      <PageHeader
        title={issue.title}
        back={{ to: `/projects/${project.id}?view=issues`, label: `Issues in ${project.name}` }}
        actions={
          canEdit && (
            <button
              className="button"
              onClick={() => {
                setAnnouncement(""); // so a second "Issue saved." is a change, and is read out too
                setEditing(true);
              }}
            >
              Edit
            </button>
          )
        }
      >
        <p className="num">
          Raised by {isReporter ? "you" : issue.reporter.name} on {formatDateTime(issue.created_at)}
        </p>
      </PageHeader>

      <p className="sr-only" role="status">
        {announcement}
      </p>
      {overtaken && (
        <div className="banner banner-hold" role="status">
          Someone changed this issue or its project a moment ago, so your change wasn't made. This is how it stands now.
        </div>
      )}
      <ErrorBanner error={overtaken || isMissing(move.error) ? null : move.error} />

      <div className="panel issue-panel">
        <div className="issue-status">
          <p ref={status} tabIndex={-1}>
            <span className="sr-only">Status: </span>
            <IssueStatusPill status={issue.status} />
          </p>
          {canMove && (
            <div className="issue-moves" role="group" aria-label="Change status">
              {issue.next_statuses.map((next) => (
                <button key={next} className="button" onClick={() => moveTo(next)}>
                  {move.isPending && move.variables === next ? "Saving…" : moveLabel(issue.status, next)}
                </button>
              ))}
            </div>
          )}
          {!canMove && <p className="hint">{readOnly ?? whoCanChange(issue)}</p>}
        </div>
        <dl className="issue-facts">
          <div>
            <dt>Severity</dt>
            <dd>
              <SeverityBadge severity={issue.severity} status={issue.status} />
            </dd>
          </div>
          <div>
            <dt>Assignee</dt>
            <dd>
              {issue.assignee ? (
                <span className="person">
                  <Avatar name={issue.assignee.name} size="sm" />
                  {issue.assignee.id === me?.id ? "You" : issue.assignee.name}
                </span>
              ) : (
                "Unassigned"
              )}
            </dd>
          </div>
          <div className="issue-task">
            <dt>Linked task</dt>
            <dd>
              {issue.task ? (
                <Link to={`/projects/${project.id}?task=${issue.task.id}`}>{issue.task.title}</Link>
              ) : (
                "None"
              )}
            </dd>
          </div>
          {issue.resolved_at && (
            <div>
              <dt>Resolved</dt>
              <dd className="num">{formatDateTime(issue.resolved_at)}</dd>
            </div>
          )}
          {issue.closed_at && (
            <div>
              <dt>Closed</dt>
              <dd className="num">{formatDateTime(issue.closed_at)}</dd>
            </div>
          )}
        </dl>
        <p className={issue.description ? "issue-description" : "hint"}>{issue.description || "No description."}</p>
      </div>

      <div className="issue-columns">
        <div className="panel">
          <Comments about={{ kind: "issue", id: issue.id }} project={issue.project} archived={archived} />
        </div>
        <div className="panel">
          <IssueActivity issueId={issue.id} />
        </div>
      </div>

      {editing && (
        <IssueForm
          projectId={project.id}
          issue={issue}
          onClose={() => setEditing(false)}
          onSaved={() => {
            setEditing(false);
            move.reset(); // an earlier refusal no longer says what just happened
            setAnnouncement("Issue saved.");
          }}
        />
      )}
    </section>
  );
}
