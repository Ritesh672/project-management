import { CircleDot, Columns3, LayoutDashboard, List, Sparkles } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Link, useLocation, useNavigate, useParams, useSearchParams } from "react-router-dom";

import { useMe } from "../api/auth";
import { ApiError } from "../api/client";
import { currentPlan, useProjectPlans } from "../api/plans";
import { useArchiveProject, useDeleteProject, useProject, useProjectAction } from "../api/projects";
import { TASK_PAGE_SIZE, useProjectTasks, useTask } from "../api/tasks";
import type { Task } from "../api/types";
import { useUsers } from "../api/users";
import { EmptyState, ErrorBanner, SkeletonRows } from "../components/Feedback";
import { daysLeftLabel, formatDate } from "../components/format";
import { ArchiveDialog, ArchivedBanner, ManagerDialog } from "../components/ProjectArchive";
import { IssueForm } from "../components/IssueForm";
import { issuesReadOnly } from "../components/issues";
import { HoldActions, HoldBanner } from "../components/ProjectHold";
import { holdLabel, onHold } from "../components/projectState";
import { ProjectForm } from "../components/ProjectForm";
import { ProjectIssues } from "../components/ProjectIssues";
import { ProjectOverview } from "../components/ProjectOverview";
import { TaskBoard } from "../components/TaskBoard";
import { TaskDetails } from "../components/TaskDetails";
import { TaskForm } from "../components/TaskForm";
import { TaskFilterBar, TaskTable } from "../components/TaskTable";
import { HealthBadge } from "../components/ui/HealthBadge";
import { PaceBar } from "../components/ui/PaceBar";
import { PageHeader } from "../components/ui/PageHeader";
import { Pager } from "../components/ui/Pager";
import { StatTile } from "../components/ui/StatTile";
import { Tabs } from "../components/ui/Tabs";
import { usePastEndGuard } from "../hooks/usePaging";
import { parseId } from "../ids";
import { isFiltered, NO_FILTERS, useProjectView, useTaskFilters, type ProjectView } from "../hooks/useTaskFilters";

function ProjectNotFound() {
  return (
    <EmptyState title="Project not found">
      <p>It may have been deleted or archived, or the link is wrong.</p>
      <Link to="/projects">Back to projects</Link>
    </EmptyState>
  );
}

/** A notification's task that no longer opens: an ordinary end of its story, not a fault. */
function TaskUnavailable({ isAdmin }: { isAdmin: boolean }) {
  return (
    <EmptyState title="That task isn't available any more">
      <p>
        {isAdmin
          ? "It has been deleted since."
          : "It may have been deleted, its project archived, or you no longer have tasks in that project."}
      </p>
      <Link to="/notifications">Back to notifications</Link>
    </EmptyState>
  );
}

/** `?task=12`, as notifications link: that task to open over the page, whoever holds it. */
function useLinkedTask(projectId: number, open: (task: Task) => void) {
  const [params, setParams] = useSearchParams();
  const id = parseId(params.get("task") ?? undefined);
  const task = useTask(id);
  const found = id !== null && task.isSuccess && !task.isFetching ? task.data : null; // never a cached copy
  useEffect(() => {
    if (found?.project.id !== projectId) return;
    open(found);
    // It has done its job: closing the task, Back or a reload shouldn't open it again.
    setParams(
      (current) => {
        const rest = new URLSearchParams(current);
        rest.delete("task");
        return rest;
      },
      { replace: true },
    );
  }, [found, projectId]); // open and setParams are new on every render; only the task should trigger this
  const missing = task.error instanceof ApiError && task.error.status === 404;
  return {
    asked: id !== null,
    opening: id !== null && task.isFetching,
    gone: id !== null && (missing || (!!found && found.project.id !== projectId)),
    error: id !== null && !missing ? task.error : null,
    retry: () => void task.refetch(),
  };
}

export function ProjectPage() {
  const id = parseId(useParams().projectId);
  const projectId = id ?? 0;
  const { data: me } = useMe();
  const isAdmin = me?.role === "admin";
  const navigate = useNavigate();
  const project = useProject(projectId, id !== null);
  const [filters, setFilters] = useTaskFilters();
  const [view, setView] = useProjectView();
  const tasks = useProjectTasks(projectId, filters, id !== null && view === "table"); // the board asks per column
  const people = useUsers({}, isAdmin).data?.items; // people are admin-only
  const remove = useDeleteProject();
  const hold = useProjectAction();
  const plans = useProjectPlans(projectId, id !== null && isAdmin);
  const location = useLocation();
  // A notice passed by the page before (Create tasks) is shown once: it's dropped from the
  // history entry, so Back or a reload doesn't show it again.
  const [notice, setNotice] = useState(() => ({
    projectId,
    text: (location.state as { notice?: string } | null)?.notice,
  }));
  useEffect(() => {
    if ((location.state as { notice?: string } | null)?.notice)
      navigate(`${location.pathname}${location.search}`, { replace: true, state: null });
  }, [location, navigate]);
  useEffect(() => {
    // moving to another project keeps this page mounted: the notice belongs to the first one
    if (notice.text && notice.projectId !== projectId) setNotice({ projectId, text: undefined });
  }, [notice, projectId]);
  const [editingProject, setEditingProject] = useState(false);
  const [taskForm, setTaskForm] = useState<Task | "new" | null>(null);
  const [raising, setRaising] = useState(false);
  const linked = useLinkedTask(projectId, setTaskForm);
  const archive = useArchiveProject();
  const [confirmingArchive, setConfirmingArchive] = useState(false);
  const archived = !!project.data?.archived_at;
  const [changingManager, setChangingManager] = useState(false);
  useEffect(() => {
    // Archived or restored from elsewhere while a dialog was open (a refusal, then the refetch):
    // the question is answered, so it closes instead of coming back by itself on the next change.
    if (archived) setConfirmingArchive(false);
    else setChangingManager(false);
  }, [archived]);
  // After Archive, focus goes to the banner's Restore; after Restore, back to Archive. In an effect
  // on the change itself, so it runs after the dialog's cleanup hands focus back to a button
  // that's gone. Only for a change made here: another admin's shows no jump.
  const archiveButton = useRef<HTMLButtonElement>(null);
  const restoreButton = useRef<HTMLButtonElement>(null);
  const moveFocus = useRef(false);
  useEffect(() => {
    if (!moveFocus.current) return;
    moveFocus.current = false;
    (archived ? restoreButton : archiveButton).current?.focus();
  }, [archived]);

  // Only in the table: on the Issues tab `?page=` is the issues' own, and tasks.data can be a cached page.
  const correcting = usePastEndGuard(view === "table" ? tasks.data : undefined, (offset) =>
    setFilters({ page: offset / TASK_PAGE_SIZE + 1 }),
  );

  if (id === null || (project.error instanceof ApiError && project.error.status === 404))
    return linked.asked ? <TaskUnavailable isAdmin={isAdmin} /> : <ProjectNotFound />;
  if (project.isPending) return <SkeletonRows rows={3} label="Loading project" />;
  if (project.error) return <ErrorBanner error={project.error} />;
  const p = project.data;
  const filtered = isFiltered(filters);

  const deleteProject = () => {
    const count = p.stats.total_tasks;
    const message = count ? `Delete "${p.name}" and its ${count} tasks?` : `Delete "${p.name}"?`;
    if (window.confirm(message)) remove.mutate(p.id, { onSuccess: () => navigate("/projects") });
  };

  const open = p.stats.total_tasks > p.stats.completed;
  const plannable = !archived && (p.status === "planning" || p.status === "active");
  const openPlan = currentPlan(plans.data).open;
  // an archived project is read-only for everyone until restored: no control that would be refused
  const canEdit = isAdmin && !archived;

  const runArchive = (action: "archive" | "restore") => {
    setNotice({ projectId, text: undefined }); // an earlier notice no longer says what just happened
    moveFocus.current = true;
    archive.mutate(
      { id: p.id, action },
      {
        onSuccess: () => {
          setConfirmingArchive(false);
          if (action === "restore") setNotice({ projectId, text: "Restored. It's back in the lists and counts." });
        },
        onError: () => (moveFocus.current = false),
      },
    );
  };
  const closeArchive = () => {
    setConfirmingArchive(false);
    archive.reset();
  };

  return (
    <section>
      <PageHeader
        title={p.name}
        back={{ to: "/projects", label: "Projects" }}
        actions={
          isAdmin &&
          (archived ? (
            // Restore is on the banner, next to what it undoes. Handing the project over and
            // deleting it stay possible (the server allows both on an archived project).
            <>
              <button className="button" onClick={() => setChangingManager(true)}>
                Change manager
              </button>
              <button className="button danger" onClick={deleteProject}>
                Delete
              </button>
            </>
          ) : (
            <>
              {plannable && (
                <Link className="button" to={`/projects/${p.id}/plan`}>
                  <Sparkles size={16} aria-hidden="true" /> Plan with AI
                </Link>
              )}
              <HoldActions
                project={p}
                openPlan={openPlan}
                action={hold}
                onDone={(text) => setNotice({ projectId, text })}
              />
              <button className="button" onClick={() => setEditingProject(true)}>
                Edit
              </button>
              <button
                ref={archiveButton}
                className="button"
                onClick={() => {
                  archive.reset(); // an earlier refusal isn't about this
                  setConfirmingArchive(true);
                }}
              >
                Archive
              </button>
              <button className="button danger" onClick={deleteProject}>
                Delete
              </button>
            </>
          ))
        }
      >
        {p.description && <p className="pre-wrap">{p.description}</p>}
        <ul className="meta-list">
          <li className="num">
            {formatDate(p.start_date)} to {formatDate(p.deadline)}
          </li>
          {/* archived work isn't late or due: the banner says why */}
          {onHold(p.status) ? (
            <li>{holdLabel(p.status)}</li>
          ) : (
            open && !archived && <li>{daysLeftLabel(p.deadline)}</li>
          )}
          <li>Managed by {p.manager.name}</li>
        </ul>
      </PageHeader>

      <p className="sr-only" role="status">
        {linked.opening && "Opening the task"}
      </p>
      {linked.gone && (
        <div className="banner banner-hold" role="status">
          That task isn't available any more. <Link to="/notifications">Back to notifications</Link>
        </div>
      )}
      <ErrorBanner error={linked.error} onRetry={linked.retry} />
      {/* the page stays mounted when moving to another project: a refusal belongs to its own */}
      {hold.variables?.id === projectId && <ErrorBanner error={hold.error} />}
      {/* while the dialog is open it shows its own error; the page's would repeat it behind the backdrop */}
      {archive.variables?.id === projectId && !confirmingArchive && <ErrorBanner error={archive.error} />}
      <ArchivedBanner
        project={p}
        isAdmin={isAdmin}
        action={archive}
        onRestore={() => runArchive("restore")}
        restoreRef={restoreButton}
      />
      {/* archived wins: its banner says the project can't change, so Resume or Reopen can wait */}
      {!archived && <HoldBanner project={p} />}
      {notice.text && notice.projectId === projectId && (
        <div className="banner banner-done" role="status">
          {notice.text}
        </div>
      )}
      {canEdit && openPlan && (
        <div className="banner banner-info plan-banner" role="status">
          {openPlan.status === "ready" ? "A plan is ready to review." : "The AI is drafting a plan."}{" "}
          <Link to={`/projects/${p.id}/plan`}>{openPlan.status === "ready" ? "Review the plan" : "See progress"}</Link>
        </div>
      )}
      {!isAdmin && <p className="hint">These numbers cover your tasks in this project.</p>}
      <div className="panel project-summary">
        <div className="project-pace">
          <div className="pace-head">
            <span className="stat-label">{isAdmin ? "Progress" : "Your progress"}</span>
            <HealthBadge health={p.health} status={p.status} archived={archived} />
          </div>
          <PaceBar
            percent={p.stats.progress_percent}
            elapsed={p.time_elapsed_percent}
            health={p.health}
            status={p.status}
            archived={archived}
          />
        </div>
        <div className="stat-row">
          <StatTile label="Todo" value={p.stats.todo} />
          <StatTile label="In progress" value={p.stats.in_progress} />
          <StatTile label="Review" value={p.stats.review} />
          <StatTile label="Completed" value={p.stats.completed} />
          <StatTile
            label="Overdue"
            value={p.stats.overdue}
            tone={p.stats.overdue ? "attention" : undefined}
            pressed={!!filters.overdue}
            onClick={() =>
              view === "issues" // whose filters aren't the tasks': go to the tasks with only this one
                ? setFilters({ ...NO_FILTERS, overdue: true }, "table")
                : setFilters({ overdue: filters.overdue ? undefined : true })
            }
            title={filters.overdue ? "Show all tasks" : "Show only overdue tasks"}
          />
        </div>
      </div>

      <div className="section-head">
        <h2 className="sr-only">{view === "issues" ? "Issues" : "Tasks"}</h2>
        <Tabs<ProjectView>
          label="Project views"
          panelId="task-view"
          value={view}
          onChange={setView}
          tabs={[
            { value: "overview", label: "Overview", icon: <LayoutDashboard size={16} aria-hidden="true" /> },
            { value: "table", label: "Tasks", icon: <List size={16} aria-hidden="true" /> },
            { value: "board", label: "Board", icon: <Columns3 size={16} aria-hidden="true" /> },
            { value: "issues", label: "Issues", icon: <CircleDot size={16} aria-hidden="true" /> },
          ]}
        />
        {canEdit && view !== "issues" && (
          <button className="button primary" onClick={() => setTaskForm("new")}>
            Add task
          </button>
        )}
        {view === "issues" && !issuesReadOnly(isAdmin, archived, p.status) && (
          <button className="button primary" onClick={() => setRaising(true)}>
            Raise issue
          </button>
        )}
      </div>
      {(view === "table" || view === "board") && (
        // the overview covers the whole project, and issues bring their own filters
        <TaskFilterBar filters={filters} onChange={setFilters} people={isAdmin ? people : undefined} sortable={view === "table"} />
      )}
      <ErrorBanner error={remove.error} />
      <div role="tabpanel" id="task-view" aria-labelledby={`task-view-tab-${view}`}>
        {view === "overview" ? (
          <ProjectOverview project={p} onOpen={(task) => setTaskForm(task)} />
        ) : view === "issues" ? (
          <ProjectIssues project={p} />
        ) : view === "board" ? (
          <TaskBoard
            key={p.id} // a move being saved belongs to its own project's board
            projectId={p.id}
            readOnly={archived}
            filters={filters}
            onOpen={(task) => setTaskForm(task)}
            onShowAll={(status) => setFilters({ status: [status] }, "table")}
            onClearFilters={() => setFilters(NO_FILTERS)}
          />
        ) : (
          <>
            <ErrorBanner error={tasks.error} />
            {(tasks.isPending || correcting) && <SkeletonRows label="Loading tasks" />}
            {tasks.data?.total === 0 && (
              <EmptyState title={filtered ? "No tasks match these filters." : "No tasks yet."}>
                {filtered && (
                  <button className="link-button" onClick={() => setFilters(NO_FILTERS)}>
                    Clear filters
                  </button>
                )}
                {!filtered && canEdit && <p>Add the first task to get this project moving.</p>}
              </EmptyState>
            )}
            {!!tasks.data?.items.length && (
              <>
                <TaskTable tasks={tasks.data.items} onOpen={(task) => setTaskForm(task)} readOnly={archived} />
                <Pager
                  total={tasks.data.total}
                  limit={TASK_PAGE_SIZE}
                  offset={tasks.data.offset}
                  onPage={(offset) => setFilters({ page: offset / TASK_PAGE_SIZE + 1 })}
                />
              </>
            )}
          </>
        )}
      </div>

      {editingProject && (
        <ProjectForm project={p} onClose={() => setEditingProject(false)} onSaved={() => setEditingProject(false)} />
      )}
      {taskForm && canEdit && (
        <TaskForm projectId={p.id} task={taskForm === "new" ? null : taskForm} onClose={() => setTaskForm(null)} />
      )}
      {taskForm && taskForm !== "new" && !canEdit && (
        <TaskDetails task={taskForm} archived={archived} onClose={() => setTaskForm(null)} />
      )}
      {raising && (
        <IssueForm
          projectId={p.id}
          onClose={() => setRaising(false)}
          onSaved={(issue) => navigate(`/issues/${issue.id}`)}
        />
      )}
      {changingManager && archived && <ManagerDialog project={p} onClose={() => setChangingManager(false)} />}
      {confirmingArchive && !archived && (
        <ArchiveDialog
          project={p}
          openPlan={openPlan}
          action={archive}
          onConfirm={() => runArchive("archive")}
          onClose={closeArchive}
        />
      )}
    </section>
  );
}
