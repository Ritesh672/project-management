import type { ReactNode } from "react";
import { Link } from "react-router-dom";

export type AttentionItem<K extends string> = {
  key: K;
  label: string;
  count: number;
  /** attention: needs you now (red); soon: coming up (amber). Zero counts are always quiet. */
  tone: "attention" | "soon" | "neutral";
  icon: ReactNode;
  /** A link to the list behind the count, for strips whose tasks live on another page. */
  to?: string;
};

/**
 * The loud row at the top of a home screen. Each count is a door to the tasks behind it: a
 * toggle that narrows this page (My work), or a link to the list elsewhere (the admin's Home).
 */
export function AttentionStrip<K extends string>({
  label,
  items,
  selected = null,
  onSelect,
}: {
  label: string;
  items: AttentionItem<K>[];
  selected?: K | null;
  onSelect?: (key: K | null) => void;
}) {
  return (
    <div className="attention-strip" role="group" aria-label={label}>
      {items.map((item) => {
        const tone = item.count > 0 ? item.tone : "quiet";
        const body = (
          <>
            <span className="strip-icon" aria-hidden="true">
              {item.icon}
            </span>
            <span className="strip-value num">{item.count}</span>
            <span className="strip-label">{item.label}</span>
          </>
        );
        if (item.to) {
          return (
            <Link key={item.key} to={item.to} className={`strip-item strip-${tone}`}>
              {body}
            </Link>
          );
        }
        const pressed = selected === item.key;
        return (
          <button
            key={item.key}
            type="button"
            className={`strip-item strip-${tone}`}
            aria-pressed={pressed}
            onClick={() => onSelect?.(pressed ? null : item.key)}
          >
            {body}
          </button>
        );
      })}
    </div>
  );
}
