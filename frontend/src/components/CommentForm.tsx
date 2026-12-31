import { AtSign } from "lucide-react";
import { useEffect, useId, useLayoutEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";

import { useMe } from "../api/auth";
import { ApiError } from "../api/client";
import { COMMENT_CHARS, useAddComment } from "../api/comments";
import { useProjectMembers } from "../api/projects";
import type { Task } from "../api/types";
import { ErrorBanner } from "./Feedback";
import { completeMention, matchPeople, mentionAt, startMention } from "./mentions";
import { Avatar } from "./ui/Avatar";

const COUNT_FROM = COMMENT_CHARS - 200; // the count shows only when the limit is near

/** A 404 on a task's comments in plain words: it was deleted, or left this person's reach. */
export function taskGone(error: Error | null): Error | null {
  return error instanceof ApiError && error.status === 404 ? new Error("This task isn't available any more.") : error;
}

/**
 * The comment box. Typing `@` (or Mention) lists the project's people under it: focus stays in the
 * box, arrow keys move through the names, Enter writes the full name, Escape closes the list and
 * not the dialog. `onDraft` hears what is typed and not added yet.
 */
export function CommentForm({
  task,
  onDraft,
  onAdded,
}: {
  task: Task;
  onDraft: (text: string) => void;
  onAdded: () => void;
}) {
  const { data: me } = useMe();
  const add = useAddComment(task.id);
  const members = useProjectMembers(task.project.id);
  const [text, setText] = useState("");
  const [caret, setCaret] = useState(0);
  const [focused, setFocused] = useState(false);
  const [closedAt, setClosedAt] = useState<number | null>(null); // the `@` whose list was closed
  const [active, setActive] = useState(0);
  const [problem, setProblem] = useState<string | null>(null);
  const box = useRef<HTMLTextAreaElement>(null);
  const moveCaret = useRef<number | null>(null);
  const id = useId();

  const length = [...text.trim()].length; // as the server counts: characters, trimmed
  const fieldProblem = problem ?? (add.error instanceof ApiError ? add.error.fieldErrors().body : undefined);

  // the list of names
  const query = focused ? mentionAt(text, caret) : null;
  const others = (members.data ?? []).filter((person) => person.id !== me?.id); // nobody is told of their own comment
  const choices = query ? matchPeople(others, query.text) : [];
  const picking = query !== null && query.at !== closedAt;
  const listed = picking && choices.length > 0;
  const current = Math.min(active, choices.length - 1);
  const optionId = (index: number) => `${id}-option-${index}`;
  const note = !picking
    ? null
    : members.isPending
      ? "Loading people…"
      : members.isError
        ? "Couldn't load this project's people. You can still type @ and a full name."
        : others.length === 0
          ? "Nobody else is in this project yet."
          : null;

  useEffect(() => setActive(0), [query?.at, query?.text]);
  useEffect(() => {
    if (closedAt !== null && query?.at !== closedAt) setClosedAt(null); // a later `@` opens its own list
  }, [closedAt, query?.at]);
  useEffect(() => {
    if (listed) document.getElementById(optionId(current))?.scrollIntoView({ block: "nearest" });
  }, [listed, current]);
  useLayoutEffect(() => {
    // React puts the caret at the end when it writes the value: put it where the edit left it.
    if (moveCaret.current === null) return;
    box.current?.setSelectionRange(moveCaret.current, moveCaret.current);
    moveCaret.current = null;
  }, [text]);

  const write = (next: string) => {
    setText(next);
    onDraft(next);
    setProblem(null); // a message about the last try goes as soon as they type
    if (add.isError) add.reset(); // never while saving: that would drop onSuccess
  };
  const edit = (next: { value: string; caret: number }) => {
    write(next.value);
    setCaret(next.caret);
    moveCaret.current = next.caret;
    box.current?.focus();
  };
  const pick = (name: string) => {
    if (!query) return;
    edit(completeMention(text, query, name));
    setClosedAt(query.at);
  };

  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.nativeEvent.isComposing || !picking) return;
    if (event.key === "Escape" && (listed || note)) {
      event.preventDefault(); // closes the list, not the dialog
      setClosedAt(query.at);
    } else if (listed && (event.key === "ArrowDown" || event.key === "ArrowUp")) {
      event.preventDefault();
      setActive((current + (event.key === "ArrowDown" ? 1 : -1) + choices.length) % choices.length);
    } else if (listed && event.key === "Enter") {
      event.preventDefault();
      pick(choices[current].name);
    }
  };

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (add.isPending) return; // not disabled while saving: a disabled button drops focus
    if (length === 0 || length > COMMENT_CHARS) {
      setProblem(
        length === 0
          ? "Write a comment first."
          : `A comment can be up to ${COMMENT_CHARS.toLocaleString("en")} characters. Shorten it by ${length - COMMENT_CHARS}.`,
      );
      box.current?.focus();
      return;
    }
    add.mutate(text.trim(), {
      onSuccess: () => {
        // what was typed while it saved is a new draft, not part of what was sent
        if (box.current?.value === text) write("");
        onAdded();
      },
    });
  };

  return (
    <form className="form comment-form" onSubmit={submit} noValidate>
      <ErrorBanner error={taskGone(add.error)} inlineFields={["body"]} />
      <div className="comment-field">
        <label htmlFor={`${id}-box`}>Add a comment</label>
        <textarea
          ref={box}
          id={`${id}-box`}
          rows={3}
          value={text}
          aria-required="true"
          aria-invalid={fieldProblem ? true : undefined}
          aria-describedby={`${fieldProblem ? `${id}-problem ` : ""}${id}-hint`}
          aria-autocomplete="list"
          aria-controls={listed ? `${id}-people` : undefined}
          aria-activedescendant={listed ? optionId(current) : undefined}
          onChange={(e) => {
            write(e.target.value);
            setCaret(e.target.selectionStart);
          }}
          onSelect={(e) => setCaret(e.currentTarget.selectionStart)}
          onFocus={() => setFocused(true)}
          onBlur={() => setFocused(false)}
          onKeyDown={onKeyDown}
        />
        {listed && (
          <ul className="mention-list" id={`${id}-people`} role="listbox" aria-label="People in this project">
            {choices.map((choice, index) => (
              <li
                key={choice.name}
                id={optionId(index)}
                role="option"
                aria-selected={index === current}
                onMouseDown={(e) => e.preventDefault()} // focus stays in the box
                onClick={() => pick(choice.name)}
              >
                <Avatar name={choice.name} size="sm" />
                <span className="mention-name">{choice.name}</span>
                {choice.people > 1 && <span className="hint">{choice.people} people, all notified</span>}
              </li>
            ))}
          </ul>
        )}
        {note && <p className="hint mention-note">{note}</p>}
        <p className="sr-only" role="status">
          {listed
            ? `${choices.length} ${choices.length === 1 ? "person" : "people"} to mention. Up and Down to choose, Enter to add.`
            : note}
        </p>
        {fieldProblem && (
          <span id={`${id}-problem`} className="field-error" role="alert">
            {fieldProblem}
          </span>
        )}
        <div className="comment-tools">
          <span id={`${id}-hint`} className="hint">
            Type @ to mention someone.
          </span>
          {length > COUNT_FROM && (
            <span className={`hint num${length > COMMENT_CHARS ? " text-attention" : ""}`}>
              {length.toLocaleString("en")} of {COMMENT_CHARS.toLocaleString("en")}
            </span>
          )}
        </div>
      </div>
      <div className="form-actions comment-actions">
        <button
          type="button"
          className="button"
          onMouseDown={(e) => e.preventDefault()} // keep the caret where it was
          onClick={() => {
            setClosedAt(null);
            // an `@` just typed is waiting for a name already
            const waiting = mentionAt(text, caret)?.text === "";
            if (waiting) box.current?.focus();
            else edit(startMention(text, caret));
          }}
        >
          <AtSign size={16} aria-hidden="true" /> Mention
        </button>
        <button className="button primary">{add.isPending ? "Adding…" : "Add comment"}</button>
      </div>
    </form>
  );
}
