/** "Showing 51–100 of 230" with Previous/Next; the buttons only appear when there is more. */
export function Pager({
  total,
  limit,
  offset,
  onPage,
}: {
  total: number;
  limit: number;
  offset: number;
  onPage: (offset: number) => void;
}) {
  if (total === 0) return null;
  const last = Math.min(offset + limit, total);
  return (
    <div className="pager">
      <span className="hint num">
        Showing {offset + 1}–{last} of {total}
      </span>
      {total > limit && (
        <span className="pager-buttons">
          <button className="button" disabled={offset === 0} onClick={() => onPage(Math.max(0, offset - limit))}>
            Previous
          </button>
          <button className="button" disabled={last >= total} onClick={() => onPage(offset + limit)}>
            Next
          </button>
        </span>
      )}
    </div>
  );
}
