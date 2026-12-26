import { FileUp, Plus, X } from "lucide-react";
import { useId, useRef, useState, type ChangeEvent, type FormEvent } from "react";
import { Link } from "react-router-dom";

import { ApiError } from "../api/client";
import { useCreatePlan } from "../api/plans";
import type { PlanInput, UserWithWorkload } from "../api/types";
import { ErrorBanner } from "./Feedback";
import { localToday } from "./format";

const SCOPE_CHARS = 6000;
const MAX_STEPS = 12;
const TRANSCRIPT_CHARS = 300_000; // as sent; the server tidies it to at most 100,000
const TRANSCRIPT_FILES = [".txt", ".vtt", ".srt"];

/** Who the allocator may choose from: everyone, or the people the admin picks. */
export function TeamPicker({
  people,
  picked,
  onChange,
}: {
  people: UserWithWorkload[];
  picked: number[] | null;
  onChange: (picked: number[] | null) => void;
}) {
  const name = useId();
  const toggle = (id: number) => {
    const current = new Set(picked ?? []);
    if (current.has(id)) current.delete(id);
    else current.add(id);
    onChange([...current]);
  };
  return (
    <fieldset className="plan-fieldset">
      <legend>Who can be assigned</legend>
      <label className="checkbox">
        <input type="radio" name={name} checked={picked === null} onChange={() => onChange(null)} />
        Everyone ({people.length})
      </label>
      <label className="checkbox">
        <input type="radio" name={name} checked={picked !== null} onChange={() => onChange(picked ?? [])} />
        Only the people I pick
      </label>
      {picked !== null && (
        <ul className="team-list">
          {people.map((person) => (
            <li key={person.id}>
              <label className="checkbox">
                <input type="checkbox" checked={picked.includes(person.id)} onChange={() => toggle(person.id)} />
                <span>
                  {person.name} <span className="optional">{person.job_role}</span>
                </span>
              </label>
            </li>
          ))}
        </ul>
      )}
    </fieldset>
  );
}

/** From a scope: the AI decides the steps, or the admin gives them. */
export function ScopeForm({ projectId, people }: { projectId: number; people: UserWithWorkload[] }) {
  const create = useCreatePlan(projectId);
  const [scope, setScope] = useState("");
  const [giveSteps, setGiveSteps] = useState(false);
  const [steps, setSteps] = useState<string[]>([""]);
  const [team, setTeam] = useState<number[] | null>(null);
  const stepsName = useId();

  const cleanSteps = steps.map((s) => s.trim()).filter(Boolean);
  const teamEmpty = team !== null && team.length === 0;
  const ready = scope.trim().length > 0 && (!giveSteps || cleanSteps.length > 0) && !teamEmpty;

  const submit = (event: FormEvent) => {
    event.preventDefault();
    const body: PlanInput = giveSteps
      ? { source: "steps", text: scope, steps: cleanSteps, team_ids: team }
      : { source: "scope", text: scope, team_ids: team };
    create.mutate(body);
  };

  return (
    <form className="form plan-form" onSubmit={submit}>
      {create.error instanceof ApiError && create.error.code === "ai_unavailable" ? (
        <AiOff projectId={projectId} />
      ) : (
        <ErrorBanner error={create.error} />
      )}
      <label>
        What should this project deliver?
        <textarea
          rows={8}
          maxLength={SCOPE_CHARS}
          value={scope}
          onChange={(e) => setScope(e.target.value)}
          placeholder="The pages, features and outcomes the work must cover."
          aria-describedby="scope-count"
        />
        <span id="scope-count" className="hint num">
          {scope.length.toLocaleString()} of {SCOPE_CHARS.toLocaleString()} characters
        </span>
      </label>

      <fieldset className="plan-fieldset">
        <legend>Steps</legend>
        <label className="checkbox">
          <input type="radio" name={stepsName} checked={!giveSteps} onChange={() => setGiveSteps(false)} />
          The AI decides the steps
        </label>
        <label className="checkbox">
          <input type="radio" name={stepsName} checked={giveSteps} onChange={() => setGiveSteps(true)} />
          I'll give the steps
        </label>
        {giveSteps && (
          <ol className="plan-steps">
            {steps.map((step, index) => (
              <li key={index}>
                <input
                  aria-label={`Step ${index + 1}`}
                  value={step}
                  maxLength={80}
                  onChange={(e) => setSteps(steps.map((s, i) => (i === index ? e.target.value : s)))}
                  placeholder={["Design", "Build", "Test", "Launch"][index] ?? "Another step"}
                />
                {steps.length > 1 && (
                  <button
                    type="button"
                    className="icon-button"
                    aria-label={`Remove step ${index + 1}`}
                    onClick={() => setSteps(steps.filter((_, i) => i !== index))}
                  >
                    <X size={16} aria-hidden="true" />
                  </button>
                )}
              </li>
            ))}
            {steps.length < MAX_STEPS && (
              <li>
                <button type="button" className="link-button" onClick={() => setSteps([...steps, ""])}>
                  <Plus size={16} aria-hidden="true" /> Add a step
                </button>
              </li>
            )}
          </ol>
        )}
      </fieldset>

      <TeamPicker people={people} picked={team} onChange={setTeam} />
      {teamEmpty && <p className="field-error">Pick at least one person, or choose everyone.</p>}

      <div className="form-actions">
        <button type="submit" className="button primary" disabled={!ready || create.isPending}>
          {create.isPending ? "Sending…" : "Draft the plan"}
        </button>
      </div>
    </form>
  );
}

/** From a meeting: a transcript uploaded or pasted, the date it was held, and the team. */
export function MeetingForm({ projectId, people }: { projectId: number; people: UserWithWorkload[] }) {
  const create = useCreatePlan(projectId);
  const today = localToday();
  const [transcript, setTranscript] = useState("");
  const [meetingDate, setMeetingDate] = useState(today);
  const [team, setTeam] = useState<number[] | null>(null);
  const [fileName, setFileName] = useState<string | null>(null);
  const [fileError, setFileError] = useState<string | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);

  const teamEmpty = team !== null && team.length === 0;
  const dateLater = meetingDate > today;
  const dateOk = meetingDate !== "" && !dateLater;
  const ready = transcript.trim().length > 0 && dateOk && !teamEmpty;

  const readFile = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    event.target.value = ""; // the same file can be chosen again after editing
    if (!file) return;
    setFileError(null);
    if (!TRANSCRIPT_FILES.some((ending) => file.name.toLowerCase().endsWith(ending))) {
      setFileError("Choose a .txt, .vtt or .srt file. For a Word file, copy its text into the box.");
      return;
    }
    try {
      const text = await file.text();
      if (text.length > TRANSCRIPT_CHARS) {
        setFileError(
          `${file.name} has ${text.length.toLocaleString()} characters; at most ` +
            `${TRANSCRIPT_CHARS.toLocaleString()} can be sent. Split the meeting.`,
        );
        return;
      }
      setTranscript(text);
      setFileName(file.name);
    } catch {
      setFileError(`${file.name} couldn't be read. Paste its text into the box instead.`);
    }
  };

  const submit = (event: FormEvent) => {
    event.preventDefault();
    create.mutate({ source: "transcript", text: transcript, meeting_date: meetingDate, team_ids: team });
  };

  return (
    <form className="form plan-form" onSubmit={submit}>
      {create.error instanceof ApiError && create.error.code === "ai_unavailable" ? (
        <AiOff projectId={projectId} />
      ) : (
        <ErrorBanner error={create.error} />
      )}
      <div className="plan-file">
        <button type="button" className="button" onClick={() => fileInput.current?.click()}>
          <FileUp size={16} aria-hidden="true" /> Upload a transcript
        </button>
        <span className="hint" aria-live="polite">
          {fileName ? `${fileName} is in the box below.` : "A .txt, .vtt or .srt file, read here in your browser."}
        </span>
        <input
          ref={fileInput}
          type="file"
          accept={TRANSCRIPT_FILES.join(",")}
          hidden
          aria-label="Transcript file"
          onChange={readFile}
        />
      </div>
      {fileError && (
        <p className="field-error" role="alert">
          {fileError}
        </p>
      )}

      <label>
        The transcript
        <textarea
          rows={12}
          maxLength={TRANSCRIPT_CHARS}
          value={transcript}
          onChange={(e) => setTranscript(e.target.value)}
          placeholder="Paste it here, or upload the file."
          aria-describedby="transcript-note transcript-count"
        />
        <span id="transcript-note" className="hint">
          Before it's sent, timing lines are tidied and the names and emails of people in TaskFlow are swapped for
          stand-ins. Everything else goes as written, so cut small talk or anything private. It's deleted once you
          create the tasks or discard the plan.
        </span>
        <span id="transcript-count" className="hint num">
          {transcript.length.toLocaleString()} of {TRANSCRIPT_CHARS.toLocaleString()} characters
        </span>
      </label>

      <label className="plan-date">
        Meeting date
        <input
          type="date"
          value={meetingDate}
          max={today}
          required
          aria-invalid={dateLater}
          aria-describedby={dateLater ? "meeting-date-error" : undefined}
          onChange={(e) => setMeetingDate(e.target.value)}
        />
        {dateLater && (
          <span id="meeting-date-error" className="field-error" role="alert">
            The meeting can't be after today.
          </span>
        )}
      </label>

      <TeamPicker people={people} picked={team} onChange={setTeam} />
      {teamEmpty && <p className="field-error">Pick at least one person, or choose everyone.</p>}

      <div className="form-actions">
        <button type="submit" className="button primary" disabled={!ready || create.isPending}>
          {create.isPending ? "Sending…" : "Find the tasks"}
        </button>
      </div>
    </form>
  );
}

/** No AI key on this server: say so plainly, and point to adding tasks by hand. */
export function AiOff({ projectId }: { projectId: number }) {
  return (
    <div className="banner banner-info" role="alert">
      AI planning is off on this server. <Link to={`/projects/${projectId}`}>Add tasks by hand</Link> on the project
      page instead.
    </div>
  );
}
