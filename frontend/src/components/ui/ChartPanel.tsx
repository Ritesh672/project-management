import { useId, useState, type ReactNode } from "react";

/**
 * A titled panel for a chart, with a "Show as table" switch: every chart has a table with the
 * same numbers, for screen readers, for copying, and for anyone who'd rather read than look.
 */
export function ChartPanel({
  title,
  note,
  table,
  children,
  className = "",
}: {
  title: string;
  note?: ReactNode;
  table: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  const [asTable, setAsTable] = useState(false);
  const id = useId();
  return (
    <section className={`panel chart-panel ${className}`} aria-labelledby={id}>
      <div className="panel-head">
        <h2 id={id}>{title}</h2>
        <button type="button" className="link-button" onClick={() => setAsTable(!asTable)}>
          {asTable ? "Show as chart" : "Show as table"}
        </button>
      </div>
      {note && <p className="hint panel-note">{note}</p>}
      {asTable ? <div className="table-wrap">{table}</div> : children}
    </section>
  );
}
