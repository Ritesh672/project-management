import { useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";

import { useMe } from "../api/auth";
import { PROJECT_PAGE_SIZE, useProjects } from "../api/projects";
import type { Project } from "../api/types";
import { EmptyState, ErrorBanner, SkeletonRows } from "../components/Feedback";
import { daysLeftLabel, formatDate, formatDateTime, localToday } from "../components/format";
import { holdLabel, onHold } from "../components/projectState";
import { ProjectForm } from "../components/ProjectForm";
import { HealthBadge } from "../components/ui/HealthBadge";
import { PaceBar } from "../components/ui/PaceBar";
import { PageHeader } from "../components/ui/PageHeader";
import { Pager } from "../components/ui/Pager";
import { useDebounced } from "../hooks/useDebounced";
import { useOffsetPaging, usePastEndGuard } from "../hooks/usePaging";

/** Counts by status, with the overdue count as the one thing that stands out. */
function TaskCounts({ project }: { project: Project }) {
  const s = project.stats;
  if (s.total_tasks === 0) return <span className="hint">No tasks yet</span>;
  return (
    <div className="counts">
      <span className="num">{s.todo} todo</span>
      <span className="num">{s.in_progress} in progress</span>
      <span className="num">{s.review} in review</span>
      <span className="num">{s.completed} done</span>
      {s.overdue > 0 && <span className="badge badge-attention num">{s.overdue} overdue</span>}
    </div>
  );
}

function Deadline({ project }: { project: Project }) {
  const open = project.stats.total_tasks > project.stats.completed;
  // a paused or completed project is never late: its deadline moves when it resumes
  const late = open && !onHold(project.status) && project.deadline < localToday();
  return (
    <div className="deadline">
      <span className="num">{formatDate(project.deadline)}</span>
      {onHold(project.status) ? (
        <span className="hint">{holdLabel(project.status)}</span>
      ) : (
        open && <span className={`hint${late ? " text-attention" : ""}`}>{daysLeftLabel(project.deadline)}</span>
      )}
    </div>
  );
}

/** "Meera Rao on Dec 30, 2026 at 14:46": who put an archived project away, and when. */
const archivedBy = (project: Project) =>
  [project.archived_by?.name, project.archived_at && formatDateTime(project.archived_at)].filter(Boolean).join(" on ");

/** Active or Archived, in the URL (`?archived=true`) so a link or Back keeps the view. Admins only:
 *  employees never see archived projects. */
function useArchivedView(isAdmin: boolean): [boolean, (archived: boolean) => void] {
  const [params, setParams] = useSearchParams();
  const archived = isAdmin && params.get("archived") === "true";
  const setArchived = (next: boolean) => {
    const out = new URLSearchParams(params);
    if (next) out.set("archived", "true");
    else out.delete("archived");
    setParams(out);
  };
  return [archived, setArchived];
}

export function ProjectsPage() {
  const { data: me } = useMe();
  const isAdmin = me?.role === "admin";
  const navigate = useNavigate();
  const [archived, setArchived] = useArchivedView(isAdmin);
  const [search, setSearch] = useState("");
  const q = useDebounced(search, 300);
  const [offset, setOffset] = useOffsetPaging(`${archived}:${q}`);
  const projects = useProjects(q, offset, archived);
  const correcting = usePastEndGuard(projects.data, setOffset);
  const [creating, setCreating] = useState(false);

  return (
    <section>
      <PageHeader
        title="Projects"
        actions={
          isAdmin && (
            <button className="button primary" onClick={() => setCreating(true)}>
              New project
            </button>
          )
        }
      >
        <p>
          {!isAdmin
            ? "Projects you have tasks in."
            : archived
              ? "Projects put away, latest first. They stay out of the lists, counts and emails until restored."
              : "Every project, with progress against the time gone."}
        </p>
      </PageHeader>
      <div className="toolbar">
        {isAdmin && (
          <div className="segmented" role="group" aria-label="Show projects">
            {[false, true].map((value) => (
              <button
                key={String(value)}
                className={archived === value ? "on" : ""}
                aria-pressed={archived === value}
                onClick={() => setArchived(value)}
              >
                {value ? "Archived" : "Active"}
              </button>
            ))}
          </div>
        )}
        <input
          type="search"
          maxLength={120}
          placeholder={archived ? "Search archived projects" : "Search projects"}
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          aria-label={archived ? "Search archived projects" : "Search projects"}
        />
      </div>

      <ErrorBanner error={projects.error} />
      {projects.error && (
        <button className="button" onClick={() => void projects.refetch()}>
          Try again
        </button>
      )}
      {(projects.isPending || correcting) && <SkeletonRows label="Loading projects" />}
      {projects.data?.total === 0 &&
        (archived ? (
          <EmptyState title={q ? "No archived project matches that search." : "No archived projects."}>
            {!q && <p>Archive a project from its page to take it out of the lists. Nothing in it is lost.</p>}
          </EmptyState>
        ) : (
          <EmptyState title={q ? "No project matches that search." : "No projects yet."}>
            {!q && isAdmin && <p>Create one to start planning work.</p>}
            {!q && !isAdmin && <p>You'll see projects here once you're assigned a task.</p>}
          </EmptyState>
        ))}
      {archived && !!projects.data?.items.length && (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Project</th>
                <th className="hide-sm">Archived by</th>
                <th>Tasks done</th>
                <th className="hide-sm">Deadline</th>
              </tr>
            </thead>
            <tbody>
              {projects.data.items.map((p) => (
                <tr key={p.id}>
                  <td>
                    <Link className="row-title" to={`/projects/${p.id}`}>
                      {p.name}
                    </Link>
                    <div className="hint">Managed by {p.manager.name}</div>
                    {/* the Archived by column is hidden on phones: the same words under the name */}
                    <div className="show-sm hint">Archived by {archivedBy(p)}</div>
                  </td>
                  <td className="hide-sm">
                    {p.archived_by?.name}
                    {p.archived_at && <div className="hint num">{formatDateTime(p.archived_at)}</div>}
                  </td>
                  <td className="num nowrap">
                    {p.stats.total_tasks ? (
                      `${p.stats.completed} of ${p.stats.total_tasks}`
                    ) : (
                      <span className="hint">No tasks</span>
                    )}
                  </td>
                  <td className="hide-sm nowrap num">{formatDate(p.deadline)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {!archived && !!projects.data?.items.length && (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Project</th>
                <th className="hide-sm">{isAdmin ? "Progress" : "Your progress"}</th>
                <th>Tasks</th>
                <th>Deadline</th>
              </tr>
            </thead>
            <tbody>
              {projects.data.items.map((p) => (
                <tr key={p.id}>
                  <td>
                    <Link className="row-title" to={`/projects/${p.id}`}>
                      {p.name}
                    </Link>
                    <div className="hint">Managed by {p.manager.name}</div>
                    <div className="show-sm">
                      <HealthBadge health={p.health} status={p.status} />
                    </div>
                  </td>
                  <td className="hide-sm col-pace">
                    <div className="pace-health">
                      <PaceBar
                        percent={p.stats.progress_percent}
                        elapsed={p.time_elapsed_percent}
                        health={p.health}
                        status={p.status}
                        compact
                      />
                      <HealthBadge health={p.health} status={p.status} />
                    </div>
                  </td>
                  <td>
                    <TaskCounts project={p} />
                  </td>
                  <td className="nowrap">
                    <Deadline project={p} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {projects.data && !correcting && (
        <Pager total={projects.data.total} limit={PROJECT_PAGE_SIZE} offset={offset} onPage={setOffset} />
      )}

      {creating && (
        <ProjectForm
          project={null}
          onClose={() => setCreating(false)}
          onSaved={(project) => navigate(`/projects/${project.id}`)}
        />
      )}
    </section>
  );
}
