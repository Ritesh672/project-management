import { ListChecks, MessagesSquare } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";

import { ApiError } from "../api/client";
import { currentPlan, useDiscardPlan, useProjectPlans, useRetryPlan } from "../api/plans";
import { useProject } from "../api/projects";
import type { Plan, UserWithWorkload } from "../api/types";
import { useUsers } from "../api/users";
import { EmptyState, ErrorBanner, SkeletonRows } from "../components/Feedback";
import { PlanReview } from "../components/PlanReview";
import { AiOff, MeetingForm, ScopeForm } from "../components/PlanRequestForm";
import { PageHeader } from "../components/ui/PageHeader";
import { Tabs } from "../components/ui/Tabs";
import { parseId } from "../ids";

const SLOW_START_MS = 30_000;

/** True once the clock passes `at` (ms), and re-renders then: polling alone doesn't, because a
plan that is still queued comes back unchanged. */
function useAfter(at: number): boolean {
  const [passed, setPassed] = useState(() => Date.now() >= at);
  useEffect(() => {
    if (passed) return;
    const timer = window.setTimeout(() => setPassed(true), Math.max(0, at - Date.now()));
    return () => window.clearTimeout(timer);
  }, [at, passed]);
  return passed;
}

/** Waiting for the worker: what it's doing, and that the admin can leave. */
function PlanProgress({ plan }: { plan: Plan }) {
  const discard = useDiscardPlan(plan.project_id);
  const slow = useAfter(new Date(plan.created_at).getTime() + SLOW_START_MS);
  const reading =
    plan.parts_total > 1
      ? `Reading part ${Math.min(plan.parts_done + 1, plan.parts_total)} of ${plan.parts_total}`
      : null;
  return (
    <div className="panel plan-progress" role="status" aria-live="polite">
      <p className="strong">
        {plan.status === "queued" ? "Waiting for the planner…" : (reading ?? "Drafting the plan…")}
      </p>
      <p className="hint">
        This takes a minute or two. You can leave this page: the project page shows when the plan is ready.
      </p>
      {plan.status === "queued" && slow && (
        <p className="hint">
          The planner hasn't picked this up yet. If it stays like this, check that the worker is running.
        </p>
      )}
      <ErrorBanner error={discard.error} />
      <button type="button" className="button" disabled={discard.isPending} onClick={() => discard.mutate(plan.id)}>
        Stop and discard
      </button>
    </div>
  );
}

/** The last plan failed: say why, offer Try again while its text is kept. */
function PlanFailed({ plan }: { plan: Plan }) {
  const retry = useRetryPlan(plan.project_id);
  const discard = useDiscardPlan(plan.project_id);
  return (
    <div className="banner banner-error plan-failed" role="alert">
      <p>{plan.error_message ?? "The last plan failed."}</p>
      {retry.error instanceof ApiError && retry.error.code === "ai_unavailable" ? (
        <AiOff projectId={plan.project_id} />
      ) : (
        <ErrorBanner error={retry.error ?? discard.error} />
      )}
      <div className="plan-failed-actions">
        {plan.has_text && (
          <button type="button" className="button" disabled={retry.isPending} onClick={() => retry.mutate(plan.id)}>
            Try again
          </button>
        )}
        <button
          type="button"
          className="link-button"
          disabled={discard.isPending}
          onClick={() => discard.mutate(plan.id)}
        >
          {plan.has_text ? "Dismiss" : "Dismiss and start a new plan"}
        </button>
      </div>
    </div>
  );
}

export function PlanPage() {
  const id = parseId(useParams().projectId);
  const projectId = id ?? 0;
  const project = useProject(projectId, id !== null);
  const plans = useProjectPlans(projectId, id !== null);
  const people = useUsers({ role: "employee" }).data?.items ?? [];

  if (id === null || (project.error instanceof ApiError && project.error.status === 404))
    return (
      <EmptyState title="Project not found">
        <Link to="/projects">Back to projects</Link>
      </EmptyState>
    );
  if (project.isPending || plans.isPending) return <SkeletonRows rows={4} label="Loading the plan" />;
  if (project.error || plans.error) return <ErrorBanner error={project.error ?? plans.error} />;

  const p = project.data;
  const { open, latest } = currentPlan(plans.data);
  const failed = !open && latest?.status === "failed" ? latest : null;
  const plannable = p.status === "planning" || p.status === "active";

  return (
    <section>
      <PageHeader title="Plan with AI" back={{ to: `/projects/${p.id}`, label: p.name }}>
        <p>
          The AI drafts the tasks, code assigns people by role and sets due dates on working days, and you approve.
          Nothing is created until you do.
        </p>
      </PageHeader>
      {p.archived_at ? (
        <EmptyState title="An archived project can't be planned.">
          <p>Restore it from its page first.</p>
          <Link to={`/projects/${p.id}`}>Back to {p.name}</Link>
        </EmptyState>
      ) : !plannable ? (
        <EmptyState title={`A ${p.status} project can't be planned.`}>
          <Link to={`/projects/${p.id}`}>Back to {p.name}</Link>
        </EmptyState>
      ) : open?.status === "ready" && open.draft?.tasks.length === 0 ? (
        <EmptyState title={open.source === "transcript" ? "No agreed tasks found in this meeting" : "No tasks found"}>
          <p>
            {open.source === "transcript"
              ? "Discard this plan and try another meeting, or describe the scope instead."
              : "The AI found nothing to add. Discard this plan and try a fuller description."}
          </p>
          <DiscardButton plan={open} />
        </EmptyState>
      ) : open?.status === "ready" ? (
        <PlanReview key={open.id} plan={open} people={people} deadline={p.deadline} />
      ) : open ? (
        <PlanProgress plan={open} />
      ) : (
        <>
          {failed && <PlanFailed plan={failed} />}
          <PlanWays projectId={p.id} people={people} />
        </>
      )}
    </section>
  );
}

type Way = "scope" | "meeting";

/** The two ways in, one form shown at a time. */
function PlanWays({ projectId, people }: { projectId: number; people: UserWithWorkload[] }) {
  const [way, setWay] = useState<Way>("scope");
  return (
    <div className="panel plan-panel">
      <Tabs<Way>
        label="Plan from"
        panelId="plan-way"
        value={way}
        onChange={setWay}
        tabs={[
          { value: "scope", label: "From a scope", icon: <ListChecks size={16} aria-hidden="true" /> },
          { value: "meeting", label: "From a meeting", icon: <MessagesSquare size={16} aria-hidden="true" /> },
        ]}
      />
      <div role="tabpanel" id="plan-way" aria-labelledby={`plan-way-tab-${way}`} className="plan-way">
        {/* both stay mounted, so a pasted transcript survives a look at the other tab */}
        <div hidden={way !== "scope"}>
          <ScopeForm projectId={projectId} people={people} />
        </div>
        <div hidden={way !== "meeting"}>
          <MeetingForm projectId={projectId} people={people} />
        </div>
      </div>
    </div>
  );
}

function DiscardButton({ plan }: { plan: Plan }) {
  const discard = useDiscardPlan(plan.project_id);
  return (
    <button type="button" className="button" disabled={discard.isPending} onClick={() => discard.mutate(plan.id)}>
      Discard
    </button>
  );
}
