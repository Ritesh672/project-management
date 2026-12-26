import { AlertTriangle } from "lucide-react";
import { useRef, useState, type FormEvent } from "react";

import { useMe } from "../api/auth";
import { ApiError } from "../api/client";
import type { Invite, InviteEmail, Role, UserInput, UserWithWorkload } from "../api/types";
import { PEOPLE_PAGE_SIZE, useCreateUser, useReissueLink, useUpdateUser, useUsers } from "../api/users";
import { EmptyState, ErrorBanner, SkeletonRows } from "../components/Feedback";
import { formatWhen } from "../components/format";
import { Avatar } from "../components/ui/Avatar";
import { CapacityBar } from "../components/ui/CapacityBar";
import { Dialog } from "../components/ui/Dialog";
import { PageHeader } from "../components/ui/PageHeader";
import { Pager } from "../components/ui/Pager";
import { useDebounced } from "../hooks/useDebounced";
import { useOffsetPaging, usePastEndGuard } from "../hooks/usePaging";

type PersonFormState = Omit<UserInput, "weekly_capacity_hours"> & { weekly_capacity_hours: string };
/** An invite to show; `replacedEmail` once a link was copied instead of an emailed one. */
type ShownInvite = Invite & { replacedEmail?: boolean };

const EMPTY: PersonFormState = { name: "", email: "", role: "employee", job_role: "", weekly_capacity_hours: "40" };

export function PeoplePage() {
  const [search, setSearch] = useState("");
  const [showInactive, setShowInactive] = useState(false);
  const q = useDebounced(search, 300);
  const [offset, setOffset] = useOffsetPaging(`${q}|${showInactive}`);
  const users = useUsers({ q, include_inactive: showInactive, offset });
  const correcting = usePastEndGuard(users.data, setOffset);
  const [editing, setEditing] = useState<UserWithWorkload | "new" | null>(null);
  const [invite, setInvite] = useState<ShownInvite | null>(null);

  return (
    <section>
      <PageHeader
        title="People"
        actions={
          <button className="button primary" onClick={() => setEditing("new")}>
            Add person
          </button>
        }
      >
        <p>Who can be assigned work, and what's due for them this week against their weekly hours.</p>
      </PageHeader>

      <div className="toolbar">
        <input
          type="search"
          maxLength={100}
          placeholder="Search name or email"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          aria-label="Search people"
        />
        <label className="checkbox">
          <input type="checkbox" checked={showInactive} onChange={(e) => setShowInactive(e.target.checked)} />
          Show deactivated
        </label>
      </div>

      <ErrorBanner error={users.error} />
      {(users.isPending || correcting) && <SkeletonRows label="Loading people" />}
      {users.data?.total === 0 && (
        <EmptyState title={q ? "Nobody matches that search." : "No people yet."}>
          {!q && <p>Add your team so work can be assigned to them.</p>}
        </EmptyState>
      )}
      {users.data && users.data.items.length > 0 && (
        <>
          <PeopleTable people={users.data.items} onEdit={setEditing} onInvite={setInvite} />
          <Pager total={users.data.total} limit={PEOPLE_PAGE_SIZE} offset={offset} onPage={setOffset} />
        </>
      )}

      {editing && (
        <PersonForm
          person={editing === "new" ? null : editing}
          onClose={() => setEditing(null)}
          onInvite={(created) => {
            setEditing(null);
            setInvite(created);
          }}
        />
      )}
      {invite?.delivery === "email" && (
        <InviteSent
          invite={invite}
          onLink={(link) => setInvite({ ...link, replacedEmail: true })}
          onClose={() => setInvite(null)}
        />
      )}
      {invite?.delivery === "link" && <InviteLink invite={invite} onClose={() => setInvite(null)} />}
    </section>
  );
}

function PeopleTable({
  people,
  onEdit,
  onInvite,
}: {
  people: UserWithWorkload[];
  onEdit: (person: UserWithWorkload) => void;
  onInvite: (invite: Invite) => void;
}) {
  const { data: me } = useMe();
  const update = useUpdateUser();
  const reissue = useReissueLink();

  return (
    <>
      <ErrorBanner error={update.error ?? reissue.error} />
      <div className="table-wrap">
        <table className="table">
          <thead>
            <tr>
              <th>Name</th>
              <th className="hide-sm">Role</th>
              <th className="hide-sm">This week</th>
              <th className="hide-sm">Overdue</th>
              <th aria-label="Actions" />
            </tr>
          </thead>
          <tbody>
            {people.map((person) => (
              <tr key={person.id} className={person.is_active ? "" : "row-muted"}>
                <td>
                  <div className="person">
                    <span className="hide-sm">
                      <Avatar name={person.name} />
                    </span>
                    <div>
                      <div className="row-title">{person.name}</div>
                      <div className="hint">{person.email}</div>
                      {!person.has_password && person.is_active && person.invite_email && (
                        <InviteEmailState state={person.invite_email} />
                      )}
                      <div className="hint show-sm">{person.role === "admin" ? "Admin" : person.job_role}</div>
                      <div className="show-sm badges">
                        {!person.has_password && person.is_active && <span className="badge">Invite pending</span>}
                        {!person.is_active && <span className="badge">Deactivated</span>}
                        {person.overdue_tasks > 0 && (
                          <span className="badge badge-attention num">{person.overdue_tasks} overdue</span>
                        )}
                      </div>
                      {person.role === "employee" && (
                        <div className="show-sm person-block">
                          <CapacityBar hours={person.week_hours} capacity={person.weekly_capacity_hours} />
                        </div>
                      )}
                    </div>
                  </div>
                </td>
                <td className="hide-sm">
                  <div>{person.role === "admin" ? "Admin" : person.job_role}</div>
                  {!person.has_password && person.is_active && <span className="badge">Invite pending</span>}
                  {!person.is_active && <span className="badge">Deactivated</span>}
                </td>
                <td className="hide-sm">
                  {person.role === "employee" ? (
                    <>
                      <CapacityBar hours={person.week_hours} capacity={person.weekly_capacity_hours} />
                      <div className="hint num">
                        {person.open_tasks} open {person.open_tasks === 1 ? "task" : "tasks"}
                      </div>
                    </>
                  ) : (
                    <span className="hint">Not assigned tasks</span>
                  )}
                </td>
                <td className={`num hide-sm ${person.overdue_tasks > 0 ? "text-attention strong" : "hint"}`}>
                  {person.overdue_tasks}
                </td>
                <td>
                  <div className="actions">
                    <button className="link-button" onClick={() => onEdit(person)}>
                      Edit
                    </button>
                    {person.is_active && (
                      <button
                        className="link-button"
                        onClick={() => reissue.mutate({ id: person.id }, { onSuccess: onInvite })}
                      >
                        {person.has_password ? "Reset link" : "New invite"}
                      </button>
                    )}
                    {person.id !== me?.id && (
                      <button
                        className="link-button"
                        onClick={() => {
                          const verb = person.is_active ? "Deactivate" : "Reactivate";
                          const note = person.is_active ? " Their unfinished tasks will become unassigned." : "";
                          if (window.confirm(`${verb} ${person.name}?${note}`)) {
                            update.mutate({ id: person.id, is_active: !person.is_active });
                          }
                        }}
                      >
                        {person.is_active ? "Deactivate" : "Reactivate"}
                      </button>
                    )}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}

function PersonForm({
  person,
  onClose,
  onInvite,
}: {
  person: UserWithWorkload | null;
  onClose: () => void;
  onInvite: (invite: Invite) => void;
}) {
  const { data: me } = useMe();
  const create = useCreateUser();
  const update = useUpdateUser();
  const [form, setForm] = useState<PersonFormState>(
    person
      ? {
          name: person.name,
          email: person.email,
          role: person.role,
          job_role: person.job_role ?? "",
          weekly_capacity_hours: String(person.weekly_capacity_hours),
        }
      : EMPTY,
  );
  const mutation = person ? update : create;
  const fieldErrors = mutation.error instanceof ApiError ? mutation.error.fieldErrors() : {};
  const isSelf = !!person && person.id === me?.id; // the API refuses changing your own access
  const pendingInvite = !!person && !person.has_password && person.is_active;

  const set = <K extends keyof PersonFormState>(key: K, value: PersonFormState[K]) =>
    setForm({ ...form, [key]: value });

  const submit = (event: FormEvent) => {
    event.preventDefault();
    const body = {
      ...form,
      weekly_capacity_hours: Number(form.weekly_capacity_hours),
      job_role: form.job_role?.trim() ? form.job_role.trim() : null,
    };
    if (person) update.mutate({ id: person.id, ...body }, { onSuccess: onClose });
    else create.mutate(body, { onSuccess: onInvite });
  };

  return (
    <Dialog title={person ? `Edit ${person.name}` : "Add a person"} onClose={onClose}>
      <form className="form" onSubmit={submit}>
        <ErrorBanner error={mutation.error} inlineFields={["name", "email"]} />
        <label>
          Name
          <input value={form.name} onChange={(e) => set("name", e.target.value)} required maxLength={100} />
          {fieldErrors.name && <span className="field-error">{fieldErrors.name}</span>}
        </label>
        <label>
          Email
          <input
            type="email"
            value={form.email}
            onChange={(e) => set("email", e.target.value)}
            required
            aria-describedby={pendingInvite ? "email-invite-note" : undefined}
          />
          {fieldErrors.email && <span className="field-error">{fieldErrors.email}</span>}
          {pendingInvite && form.email.trim().toLowerCase() !== person?.email && (
            <span id="email-invite-note" className="hint">
              Changing the address cancels their invite link; a new invite is emailed if email is on.
            </span>
          )}
        </label>
        <div className="form-row">
          <label>
            Access
            <select value={form.role} onChange={(e) => set("role", e.target.value as Role)} disabled={isSelf}>
              <option value="employee">Employee</option>
              <option value="admin">Admin (project manager)</option>
            </select>
            {isSelf && <span className="hint">You can't change your own access.</span>}
          </label>
          <label>
            Hours per week
            <input
              type="number"
              min={1}
              max={60}
              value={form.weekly_capacity_hours}
              onChange={(e) => set("weekly_capacity_hours", e.target.value)}
              required
            />
          </label>
        </div>
        <label>
          <span>Job role {form.role === "admin" && <span className="optional">(optional)</span>}</span>
          <input
            value={form.job_role ?? ""}
            onChange={(e) => set("job_role", e.target.value)}
            placeholder="Backend developer, Designer, QA engineer…"
            required={form.role === "employee"}
            maxLength={80}
          />
          <span className="hint">The AI planner assigns tasks by job role.</span>
        </label>
        <div className="form-actions">
          <button type="button" className="button" onClick={onClose}>
            Cancel
          </button>
          <button className="button primary" disabled={mutation.isPending}>
            {person ? "Save" : "Add and create invite"}
          </button>
        </div>
      </form>
    </Dialog>
  );
}

/** A pending person's newest invite email, in words: never colour alone. */
function InviteEmailState({ state }: { state: InviteEmail }) {
  if (state.status === "failed")
    return (
      <div className="invite-failed">
        <AlertTriangle size={14} aria-hidden="true" /> Invite email failed: {state.error ?? "no reason given"}
      </div>
    );
  return (
    <div className="hint">{state.status === "queued" ? "Invite queued" : `Invite emailed ${formatWhen(state.at)}`}</div>
  );
}

/** The invite is queued as an email; a link can be copied instead (the emailed one then stops working). */
function InviteSent({
  invite,
  onLink,
  onClose,
}: {
  invite: Invite;
  onLink: (link: Invite) => void;
  onClose: () => void;
}) {
  const reissue = useReissueLink();
  return (
    <Dialog title={`Invite for ${invite.user.name}`} onClose={onClose}>
      <ErrorBanner error={reissue.error} />
      <p>
        Invite on its way to {invite.user.email}. The link in it works once and expires {invite.link_hours} hours after
        it's sent.
      </p>
      <div className="form-actions">
        <button
          type="button"
          className="button"
          disabled={reissue.isPending}
          onClick={() => reissue.mutate({ id: invite.user.id, send: "link" }, { onSuccess: onLink })}
        >
          Copy a link instead
        </button>
        <button type="button" className="button primary" onClick={onClose}>
          Done
        </button>
      </div>
    </Dialog>
  );
}

function InviteLink({ invite, onClose }: { invite: ShownInvite; onClose: () => void }) {
  const [copied, setCopied] = useState<"yes" | "manual" | null>(null);
  const field = useRef<HTMLInputElement>(null);
  const url = invite.invite_url ?? "";
  const expires = invite.expires_at ? formatWhen(invite.expires_at) : "";
  const copy = async () => {
    // The clipboard API needs HTTPS (or localhost); elsewhere select the link for Ctrl+C.
    try {
      await navigator.clipboard.writeText(url);
      setCopied("yes");
    } catch {
      field.current?.select();
      setCopied("manual");
    }
  };
  return (
    <Dialog title={`Link for ${invite.user.name}`} onClose={onClose}>
      <p>
        Send this link to {invite.user.email}. It works once and expires {expires}.
      </p>
      {invite.replacedEmail && <p className="hint">The emailed link no longer works.</p>}
      <div className="copy-row">
        <input ref={field} readOnly value={url} onFocus={(e) => e.target.select()} aria-label="Invite link" />
        <button className="button primary" onClick={copy}>
          {copied === "yes" ? "Copied" : "Copy"}
        </button>
      </div>
      {copied === "manual" && <p className="hint">Press Ctrl+C (⌘C on a Mac) to copy the selected link.</p>}
    </Dialog>
  );
}
