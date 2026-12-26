import { Columns3, LayoutDashboard, List, Sparkles } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";

import { useMe } from "../api/auth";
import { ApiError } from "../api/client";
import { currentPlan, useProjectPlans } from "../api/plans";
import { useDeleteProject, useProject, useProjectAction } from "../api/projects";
import { TASK_PAGE_SIZE, useProjectTasks } from "../api/tasks";
import type { Task } from "../api/types";
import { useUsers } from "../api/users";
import { EmptyState, ErrorBanner, SkeletonRows } from "../components/Feedback";
import { daysLeftLabel, formatDate } from "../components/format";
import { HoldActions, HoldBanner } from "../components/ProjectHold";
import { holdLabel, onHold } from "../components/projectState";
import { ProjectForm } from "../components/ProjectForm";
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
      <p>It may have been deleted, or the link is wrong.</p>
      <Link to="/projects">Back to projects</Link>
    </EmptyState>
  );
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

  const correcting = usePastEndGuard(tasks.data, (offset) => setFilters({ page: offset / TASK_PAGE_SIZE + 1 }));

  if (id === null || (project.error instanceof ApiError && project.error.status === 404)) return <ProjectNotFound />;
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
  const plannable = p.status === "planning" || p.status === "active";
  const openPlan = currentPlan(plans.data).open;

  return (
    <section>
      <PageHeader
        title={p.name}
        back={{ to: "/projects", label: "Projects" }}
        actions={
          isAdmin && (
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
              <button className="button danger" onClick={deleteProject}>
                Delete
              </button>
            </>
          )
        }
      >
        {p.description && <p className="pre-wrap">{p.description}</p>}
        <ul className="meta-list">
          <li className="num">
            {formatDate(p.start_date)} to {formatDate(p.deadline)}
          </li>
          {onHold(p.status) ? <li>{holdLabel(p.status)}</li> : open && <li>{daysLeftLabel(p.deadline)}</li>}
          <li>Managed by {p.manager.name}</li>
        </ul>
      </PageHeader>

      {/* the page stays mounted when moving to another project: a refusal belongs to its own */}
      {hold.variables?.id === projectId && <ErrorBanner error={hold.error} />}
      <HoldBanner project={p} />
      {notice.text && notice.projectId === projectId && (
        <div className="banner banner-done" role="status">
          {notice.text}
        </div>
      )}
      {isAdmin && openPlan && (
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
            <HealthBadge health={p.health} status={p.status} />
          </div>
          <PaceBar
            percent={p.stats.progress_percent}
            elapsed={p.time_elapsed_percent}
            health={p.health}
            status={p.status}
          />
        </div>
        <div className="stat-row">
          <StatTile label="Todo" value={p.stats.todo} />
          <StatTile label="In progress" value={p.stats.in_progress} />
          <StatTile label="Completed" value={p.stats.completed} />
          <StatTile
            label="Overdue"
            value={p.stats.overdue}
            tone={p.stats.overdue ? "attention" : undefined}
            pressed={!!filters.overdue}
            onClick={() => setFilters({ overdue: filters.overdue ? undefined : true })}
            title={filters.overdue ? "Show all tasks" : "Show only overdue tasks"}
          />
        </div>
      </div>

      <div className="section-head">
        <h2 className="sr-only">Tasks</h2>
        <Tabs<ProjectView>
          label="Task views"
          panelId="task-view"
          value={view}
          onChange={setView}
          tabs={[
            { value: "overview", label: "Overview", icon: <LayoutDashboard size={16} aria-hidden="true" /> },
            { value: "table", label: "Tasks", icon: <List size={16} aria-hidden="true" /> },
            { value: "board", label: "Board", icon: <Columns3 size={16} aria-hidden="true" /> },
          ]}
        />
        {isAdmin && (
          <button className="button primary" onClick={() => setTaskForm("new")}>
            Add task
          </button>
        )}
      </div>
      {view !== "overview" && (
        // the overview covers the whole project; filters belong to the task views
        <TaskFilterBar filters={filters} onChange={setFilters} people={isAdmin ? people : undefined} />
      )}
      <ErrorBanner error={remove.error} />
      <div role="tabpanel" id="task-view" aria-labelledby={`task-view-tab-${view}`}>
        {view === "overview" ? (
          <ProjectOverview project={p} onOpen={(task) => setTaskForm(task)} />
        ) : view === "board" ? (
          <TaskBoard
            projectId={p.id}
            filters={filters}
            onOpen={(task) => setTaskForm(task)}
            onShowAll={(status) => setFilters({ status: [status] }, "table")}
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
                {!filtered && isAdmin && <p>Add the first task to get this project moving.</p>}
              </EmptyState>
            )}
            {!!tasks.data?.items.length && (
              <>
                <TaskTable tasks={tasks.data.items} onOpen={(task) => setTaskForm(task)} />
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
      {taskForm && isAdmin && (
        <TaskForm projectId={p.id} task={taskForm === "new" ? null : taskForm} onClose={() => setTaskForm(null)} />
      )}
      {taskForm && taskForm !== "new" && !isAdmin && <TaskDetails task={taskForm} onClose={() => setTaskForm(null)} />}
    </section>
  );
}
