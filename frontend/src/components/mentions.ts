import type { PersonRef } from "../api/types";

/** The `@` being typed: where it is, and what follows it up to the caret. */
export type MentionQuery = { at: number; text: string };
/** A name to offer. Members who share a name are one choice: the server tells all of them. */
export type MentionChoice = { name: string; people: number };

const ENDS_IN_WORD = /[\p{L}\p{N}\p{M}_]$/u;
const STARTS_WITH_WORD = /^[\p{L}\p{N}\p{M}_]/u;
const MAX_QUERY = 120; // as long as a name can be

/**
 * The mention at the caret, if any. An `@` inside a word (an email address) isn't one, as on the
 * server, which alone decides who a comment mentions (backend/app/services/mentions.py): this only
 * helps to write the full name it looks for.
 */
export function mentionAt(value: string, caret: number): MentionQuery | null {
  const before = value.slice(0, caret);
  const at = before.lastIndexOf("@");
  if (at < 0 || ENDS_IN_WORD.test(before.slice(0, at))) return null;
  const text = before.slice(at + 1);
  return text.includes("\n") || text.length > MAX_QUERY ? null : { at, text };
}

const plain = (text: string) => text.normalize("NFC").toLowerCase().replace(/\s+/g, " ");

/** Names with a word that starts with what was typed, in the order given. */
export function matchPeople(people: PersonRef[], typed: string): MentionChoice[] {
  const query = plain(typed);
  const choices = new Map<string, MentionChoice>();
  for (const { name } of people) {
    const key = plain(name);
    if (!key.startsWith(query) && !key.includes(` ${query}`)) continue;
    const same = choices.get(key);
    choices.set(key, { name: same?.name ?? name, people: (same?.people ?? 0) + 1 });
  }
  return [...choices.values()];
}

/** The text with the mention completed, and where the caret goes: after the name and one space. */
export function completeMention(value: string, query: MentionQuery, name: string): { value: string; caret: number } {
  const rest = value.slice(query.at + 1 + query.text.length);
  const space = rest === "" || STARTS_WITH_WORD.test(rest) ? " " : "";
  const end = query.at + 1 + name.length;
  return {
    value: `${value.slice(0, query.at)}@${name}${space}${rest}`,
    caret: end + (space || rest.startsWith(" ") ? 1 : 0),
  };
}

/** The text with an `@` typed at the caret, after a space if a word is there. */
export function startMention(value: string, caret: number): { value: string; caret: number } {
  const before = value.slice(0, caret);
  const typed = ENDS_IN_WORD.test(before) ? " @" : "@";
  return { value: before + typed + value.slice(caret), caret: caret + typed.length };
}
