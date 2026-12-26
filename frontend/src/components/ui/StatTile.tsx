import { Link } from "react-router-dom";

/**
 * A count with its label. With `to` it is a link to the list behind the number; with `onClick`
 * a toggle that narrows the page it's on.
 */
export function StatTile({
  label,
  value,
  tone,
  pressed,
  onClick,
  to,
  title,
}: {
  label: string;
  value: number | string;
  tone?: "attention";
  pressed?: boolean;
  onClick?: () => void;
  to?: string;
  title?: string;
}) {
  const interactive = onClick || to;
  const className = `stat${tone ? ` stat-${tone}` : ""}${interactive ? " stat-button" : ""}`;
  const body = (
    <>
      <span className="stat-value num">{value}</span>
      <span className="stat-label">{label}</span>
    </>
  );
  if (to) {
    return (
      <Link className={className} to={to} title={title}>
        {body}
      </Link>
    );
  }
  return onClick ? (
    <button type="button" className={className} onClick={onClick} aria-pressed={pressed} title={title}>
      {body}
    </button>
  ) : (
    <div className={className}>{body}</div>
  );
}
