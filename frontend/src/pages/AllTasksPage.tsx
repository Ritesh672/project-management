import { useState } from "react";

import { TASK_PAGE_SIZE, useAllTasks } from "../api/tasks";
import type { Task } from "../api/types";
import { useUsers } from "../api/users";
import { EmptyState, ErrorBanner, SkeletonRows } from "../components/Feedback";
import { TaskForm } from "../components/TaskForm";
import { TaskFilterBar, TaskTable } from "../components/TaskTable";
import { PageHeader } from "../components/ui/PageHeader";
import { Pager } from "../components/ui/Pager";
import { usePastEndGuard } from "../hooks/usePaging";
import { isFiltered, NO_FILTERS, useTaskFilters } from "../hooks/useTaskFilters";

/** Every task across projects (admins): where the dashboard's numbers lead. */
export function AllTasksPage() {
  const [filters, setFilters] = useTaskFilters();
  const tasks = useAllTasks(filters);
  const people = useUsers({}).data?.items;
  const [editing, setEditing] = useState<Task | null>(null);
  const correcting = usePastEndGuard(tasks.data, (offset) => setFilters({ page: offset / TASK_PAGE_SIZE + 1 }));
  const filtered = isFiltered(filters);

  return (
    <section>
      <PageHeader title="Tasks">
        <p>Every task, across projects.</p>
      </PageHeader>
      <TaskFilterBar filters={filters} onChange={setFilters} people={people} />
      <ErrorBanner error={tasks.error} />
      {(tasks.isPending || correcting) && <SkeletonRows rows={6} label="Loading tasks" />}
      {tasks.data && !correcting && tasks.data.items.length === 0 && (
        <EmptyState title={filtered ? "No tasks match these filters." : "No tasks yet."}>
          {filtered ? (
            <button className="link-button" onClick={() => setFilters(NO_FILTERS)}>
              Clear filters
            </button>
          ) : (
            <p>Tasks are added inside a project.</p>
          )}
        </EmptyState>
      )}
      {!!tasks.data?.items.length && !correcting && (
        <>
          <TaskTable tasks={tasks.data.items} onOpen={setEditing} showProject />
          <Pager
            total={tasks.data.total}
            limit={TASK_PAGE_SIZE}
            offset={tasks.data.offset}
            onPage={(offset) => setFilters({ page: offset / TASK_PAGE_SIZE + 1 })}
          />
        </>
      )}
      {editing && <TaskForm projectId={editing.project.id} task={editing} onClose={() => setEditing(null)} />}
    </section>
  );
}
