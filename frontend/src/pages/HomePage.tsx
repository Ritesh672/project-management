import { AlertCircle, Ban, Gauge, UserX } from "lucide-react";
import { Link } from "react-router-dom";

import { useDashboard } from "../api/projects";
import type { Dashboard } from "../api/types";
import { EmptyState, ErrorBanner, SkeletonRows } from "../components/Feedback";
import { addDays, formatDate, longDate } from "../components/format";
import { AttentionStrip, type AttentionItem } from "../components/ui/AttentionStrip";
import { Avatar } from "../components/ui/Avatar";
import { CapacityBar } from "../components/ui/CapacityBar";
import { ChartPanel } from "../components/ui/ChartPanel";
import { HealthBadge } from "../components/ui/HealthBadge";
import { PageHeader } from "../components/ui/PageHeader";
import { PaceBar } from "../components/ui/PaceBar";
import { StatTile } from "../components/ui/StatTile";
import { BarName, countTasks, StatusBar, StatusLegend } from "../components/ui/StatusBar";

const OPEN = "status=todo&status=in_progress&status=review"; // every status but completed

type Strip = "overdue" | "blocked" | "unassigned" | "over_capacity";

/**
 * The admin's home: what needs them across every project, the brief's totals and the split of
 * tasks across people, projects furthest behind first, and this week's workload. Every number
 * opens the list behind it.
 */
export function HomePage() {
  const dashboard = useDashboard();
  if (dashboard.isPending) return <SkeletonRows rows={6} label="Loading the dashboard" />;
  if (dashboard.error) return <ErrorBanner error={dashboard.error} />;
  const d = dashboard.data;

  const strip: AttentionItem<Strip>[] = [
    {
      key: "overdue",
      label: "Overdue tasks",
      count: d.attention.overdue,
      tone: "attention",
      icon: <AlertCircle size={16} />,
      to: "/tasks?overdue=true",
    },
    {
      key: "blocked",
      label: "Blocked",
      count: d.attention.blocked,
      tone: "attention",
      icon: <Ban size={16} />,
      to: "/tasks?blocked=true&ongoing=true", // paused and completed projects' tasks aren't counted
    },
    {
      key: "unassigned",
      label: "Open and unassigned",
      count: d.attention.unassigned,
      tone: "neutral",
      icon: <UserX size={16} />,
      to: `/tasks?${OPEN}&unassigned=true&ongoing=true`,
    },
    {
      key: "over_capacity",
      label: d.attention.over_capacity === 1 ? "Person over capacity" : "People over capacity",
      count: d.attention.over_capacity,
      tone: "attention", // the same red as the bars below: overdue work counts in the hours
      icon: <Gauge size={16} />,
      to: "/people",
    },
  ];

  return (
    <section>
      <PageHeader title="Home">
        <p className="num">{longDate(d.today)}</p>
      </PageHeader>
      <AttentionStrip label="Needs your attention" items={strip} />

      <section className="panel home-totals" aria-label="Totals">
        <div className="stat-row">
          <StatTile label="Projects" value={d.totals.projects} to="/projects" />
          <StatTile label="Tasks" value={d.totals.tasks} to="/tasks" />
          <StatTile label="Todo" value={d.totals.todo} to="/tasks?status=todo" />
          <StatTile label="In progress" value={d.totals.in_progress} to="/tasks?status=in_progress" />
          <StatTile label="Review" value={d.totals.review} to="/tasks?status=review" />
          <StatTile label="Completed" value={d.totals.completed} to="/tasks?status=completed" />
        </div>
        <StatusBar counts={d.totals} label="All tasks" linkFor={(s) => `/tasks?status=${s}`} />
      </section>

      <div className="dash-grid">
        <ProjectsPanel projects={d.projects} total={d.projects_total} hasProjects={d.totals.projects > 0} />
        <WorkloadPanel people={d.people.filter((p) => p.is_active && p.is_employee)} weekEnd={addDays(d.today, 7)} />
        <PeoplePanel people={d.people} unassigned={d.unassigned} />
      </div>
    </section>
  );
}

function ProjectsPanel({
  projects,
  total,
  hasProjects,
}: {
  projects: Dashboard["projects"];
  total: number;
  hasProjects: boolean;
}) {
  return (
    <section className="panel span-12" aria-labelledby="home-projects">
      <div className="panel-head">
        <h2 id="home-projects">Projects</h2>
        <Link to="/projects">All projects</Link>
      </div>
      {projects.length === 0 ? (
        <EmptyState title={hasProjects ? "No open projects." : "No projects yet."}>
          <Link to="/projects">{hasProjects ? "See all projects" : "Create the first project"}</Link>
        </EmptyState>
      ) : (
        <>
          <p className="hint panel-note">Furthest behind first.</p>
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Project</th>
                  <th className="hide-sm">Progress</th>
                  <th>Health</th>
                  <th className="hide-sm">Overdue</th>
                  <th className="hide-md">Deadline</th>
                </tr>
              </thead>
              <tbody>
                {projects.map((p) => (
                  <tr key={p.id}>
                    <td>
                      <Link className="row-title" to={`/projects/${p.id}?view=overview`}>
                        {p.name}
                      </Link>
                      <div className="row-meta num">
                        <span>{p.open_tasks} open</span>
                        <span className="show-md">Due {formatDate(p.deadline)}</span>
                        {p.overdue > 0 && (
                          <Link className="show-sm due-late" to={`/projects/${p.id}?overdue=true`}>
                            {p.overdue} overdue
                          </Link>
                        )}
                      </div>
                    </td>
                    <td className="hide-sm col-pace">
                      <PaceBar
                        percent={p.progress_percent}
                        elapsed={p.time_elapsed_percent}
                        health={p.health}
                        status={p.status}
                        compact
                      />
                    </td>
                    <td>
                      <HealthBadge health={p.health} status={p.status} />
                    </td>
                    <td className="hide-sm num">
                      {p.overdue > 0 ? (
                        <Link className="due-late" to={`/projects/${p.id}?overdue=true`}>
                          {p.overdue}
                        </Link>
                      ) : (
                        <span className="hint">0</span>
                      )}
                    </td>
                    <td className="hide-md nowrap num">{formatDate(p.deadline)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {total > projects.length && (
            <p className="hint more-note">
              Showing the {projects.length} furthest behind of {total}. <Link to="/projects">All projects</Link>
            </p>
          )}
        </>
      )}
    </section>
  );
}

function WorkloadPanel({ people, weekEnd }: { people: Dashboard["people"]; weekEnd: string }) {
  // the hours are open work due by a week from today: the link opens exactly those tasks
  const thisWeek = (id: number) => `/tasks?${OPEN}&assignee_id=${id}&due_by=${weekEnd}&ongoing=true&sort=due_date`;
  return (
    <ChartPanel
      title="Workload this week"
      className="span-5"
      note="Open work due in the next 7 days, overdue included, against each person's weekly hours."
      table={
        <table className="table">
          <thead>
            <tr>
              <th>Person</th>
              <th className="num">This week</th>
              <th className="num">Capacity</th>
              <th className="num">Overdue</th>
            </tr>
          </thead>
          <tbody>
            {people.map((p) => (
              <tr key={p.id}>
                <td>{p.name}</td>
                <td className="num">{p.week_hours} h</td>
                <td className="num">{p.weekly_capacity_hours} h</td>
                <td className="num">{p.overdue}</td>
              </tr>
            ))}
          </tbody>
        </table>
      }
    >
      {people.length === 0 ? (
        <EmptyState title="No one to show yet.">
          <Link to="/people">Add people</Link>
        </EmptyState>
      ) : (
        <ul className="load-list">
          {people.map((p) => (
            <li key={p.id}>
              <Link className="load-row" to={thisWeek(p.id)}>
                <span className="load-person">
                  <Avatar name={p.name} size="sm" />
                  <span className="load-name">{p.name}</span>
                </span>
                <CapacityBar hours={p.week_hours} capacity={p.weekly_capacity_hours} />
              </Link>
            </li>
          ))}
        </ul>
      )}
    </ChartPanel>
  );
}

/** The brief's "distribution of tasks across employees", by status, with an Unassigned row. */
function PeoplePanel({ people, unassigned }: { people: Dashboard["people"]; unassigned: Dashboard["unassigned"] }) {
  const rows = [
    ...people.map((p) => ({
      key: String(p.id),
      name: p.name,
      // someone who left, or became an admin, keeps their completed work: every task is in a row
      flag: !p.is_active ? "deactivated" : !p.is_employee ? "admin" : null,
      counts: p,
      link: `assignee_id=${p.id}`,
      overdue: p.overdue,
    })),
    ...(countTasks(unassigned) > 0
      ? [{ key: "none", name: "Unassigned", flag: null, counts: unassigned, link: "unassigned=true", overdue: null }]
      : []),
  ];
  const max = Math.max(1, ...rows.map((r) => countTasks(r.counts)));
  return (
    <ChartPanel
      title="Tasks by person"
      className="span-7"
      table={
        <table className="table">
          <thead>
            <tr>
              <th>Person</th>
              <th className="num">Completed</th>
              <th className="num">Review</th>
              <th className="num">In progress</th>
              <th className="num">Todo</th>
              <th className="num">Overdue</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.key}>
                <td>
                  {r.name}
                  {r.flag && <span className="hint"> ({r.flag})</span>}
                </td>
                <td className="num">{r.counts.completed}</td>
                <td className="num">{r.counts.review}</td>
                <td className="num">{r.counts.in_progress}</td>
                <td className="num">{r.counts.todo}</td>
                <td className="num">{r.overdue ?? "—"}</td>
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
                <BarName to={`/tasks?${r.link}`} name={r.name} flag={r.flag} />
                <StatusBar
                  counts={r.counts}
                  label={r.name}
                  scale={countTasks(r.counts) / max}
                  linkFor={(s) => `/tasks?status=${s}&${r.link}`}
                />
                <span className="bar-total num">{countTasks(r.counts)}</span>
              </li>
            ))}
          </ul>
        </>
      )}
    </ChartPanel>
  );
}
