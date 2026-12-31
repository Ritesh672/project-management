import { Link } from "react-router-dom";

import { useMe } from "../api/auth";
import { useProjectOverview } from "../api/projects";
import type { Project, Task } from "../api/types";
import { Attachments } from "./Attachments";
import { EmptyState, ErrorBanner, SkeletonRows } from "./Feedback";
import { onHold } from "./projectState";
import { formatDate } from "./format";
import { Burnup, shortDate } from "./ui/Burnup";
import { ChartPanel } from "./ui/ChartPanel";
import { DueDate } from "./ui/DueDate";
import { BarName, countTasks, StatusBar, StatusLegend } from "./ui/StatusBar";
import { StatusPill } from "./ui/StatusPill";

/**
 * A project's own dashboard, filling itself in from its tasks: completed work against scope over
 * time, who's on it, and what's due this week. Employees see the same of their own tasks. The
 * project's own files come last, the same for everyone.
 */
export function ProjectOverview({ project, onOpen }: { project: Project; onOpen: (task: Task) => void }) {
  const { data: me } = useMe();
  const isAdmin = me?.role === "admin";
  const overview = useProjectOverview(project.id);
  if (overview.isPending) return <SkeletonRows rows={5} label="Loading the overview" />;
  if (overview.error) return <ErrorBanner error={overview.error} />;
  const { burnup, people, unassigned, due_soon, due_soon_total } = overview.data;

  const base = `/projects/${project.id}`;
  const rows = [
    ...people.map((p) => ({ key: String(p.id), name: p.name, counts: p, link: `assignee_id=${p.id}` })),
    ...(countTasks(unassigned) > 0
      ? [{ key: "none", name: "Unassigned", counts: unassigned, link: "unassigned=true" }]
      : []),
  ];
  const max = Math.max(1, ...rows.map((r) => countTasks(r.counts)));

  return (
    <div className="dash-grid">
      <ChartPanel
        title={isAdmin ? "Completed over time" : "Your completed work over time"}
        className="span-12"
        note="Estimated hours: what's done against everything planned so far, day by day."
        table={
          <table className="table">
            <thead>
              <tr>
                <th>Day</th>
                <th className="num">Completed</th>
                <th className="num">Total scope</th>
              </tr>
            </thead>
            <tbody>
              {burnup.map((p) => (
                <tr key={p.date}>
                  <td className="num">{formatDate(p.date)}</td>
                  <td className="num">{p.completed_hours} h</td>
                  <td className="num">{p.scope_hours} h</td>
                </tr>
              ))}
            </tbody>
          </table>
        }
      >
        {burnup.length && burnup[burnup.length - 1].scope_hours > 0 ? (
          <Burnup points={burnup} start={project.start_date} deadline={project.deadline} />
        ) : (
          <EmptyState title={burnup.length ? "No tasks yet." : `Starts on ${shortDate(project.start_date)}.`}>
            <p>
              {burnup.length ? "The chart fills in as tasks are added." : "The chart fills in from the start date."}
            </p>
          </EmptyState>
        )}
      </ChartPanel>

      <ChartPanel
        title={isAdmin ? "People on this project" : "Your tasks by status"}
        className="span-6"
        table={
          <table className="table">
            <thead>
              <tr>
                <th>Person</th>
                <th className="num">Completed</th>
                <th className="num">Review</th>
                <th className="num">In progress</th>
                <th className="num">Todo</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.key}>
                  <td>{r.name}</td>
                  <td className="num">{r.counts.completed}</td>
                  <td className="num">{r.counts.review}</td>
                  <td className="num">{r.counts.in_progress}</td>
                  <td className="num">{r.counts.todo}</td>
                </tr>
              ))}
            </tbody>
          </table>
        }
      >
        {rows.length === 0 ? (
          <EmptyState title="No tasks yet." />
        ) : (
          <>
            <StatusLegend />
            <ul className="bar-list">
              {rows.map((r) => (
                <li key={r.key}>
                  <BarName to={`${base}?${r.link}`} name={r.name} />
                  <StatusBar
                    counts={r.counts}
                    label={r.name}
                    scale={countTasks(r.counts) / max}
                    linkFor={(s) => `${base}?status=${s}&${r.link}`}
                  />
                  <span className="bar-total num">{countTasks(r.counts)}</span>
                </li>
              ))}
            </ul>
          </>
        )}
      </ChartPanel>

      <section className="panel span-6" aria-labelledby="due-soon">
        <div className="panel-head">
          <h2 id="due-soon">Due in the next 7 days</h2>
        </div>
        {onHold(project.status) ? (
          // nothing on hold is coming up: its dates move when it resumes
          <p className="hint">On hold: dates move when it resumes.</p>
        ) : due_soon.length === 0 ? (
          <EmptyState title="Nothing due this week." />
        ) : (
          <ul className="due-list">
            {due_soon.map((task) => (
              <li key={task.id}>
                <div className="due-main">
                  <button className="link-button row-title" onClick={() => onOpen(task)}>
                    {task.title}
                  </button>
                  <div className="row-meta">
                    <DueDate task={task} relative />
                    {isAdmin && <span>{task.assignee?.name ?? "Unassigned"}</span>}
                  </div>
                </div>
                <StatusPill status={task.status} />
              </li>
            ))}
          </ul>
        )}
        {due_soon_total > due_soon.length && (
          <p className="hint more-note">
            Showing {due_soon.length} of {due_soon_total}. <Link to={`${base}?sort=due_date`}>See all by due date</Link>
          </p>
        )}
      </section>

      <div className="panel span-12">
        <Attachments
          key={project.id}
          about={{ kind: "project", id: project.id }}
          status={project.status}
          archived={!!project.archived_at}
        />
      </div>
    </div>
  );
}
