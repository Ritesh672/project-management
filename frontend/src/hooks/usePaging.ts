import { useEffect, useState } from "react";

import type { Page } from "../api/types";

/**
 * Offset paging that belongs to one view (a search text, a toggle). Any change of view, including
 * clearing a search, starts again at the first page.
 */
export function useOffsetPaging(view: string): [number, (offset: number) => void] {
  const [state, setState] = useState({ view, offset: 0 });
  // React's pattern for resetting state when an input changes: adjust it while rendering.
  if (state.view !== view) setState({ view, offset: 0 });
  const offset = state.view === view ? state.offset : 0;
  return [offset, (next) => setState({ view, offset: next })];
}

/**
 * A page can point past the end: an old bookmark, or deleting the only row on the last page.
 * This moves to the last page and returns true while it does, so callers show "Loading"
 * instead of a false "nothing here yet".
 */
export function usePastEndGuard(data: Page<unknown> | undefined, goTo: (lastOffset: number) => void): boolean {
  const total = data?.total ?? 0;
  const pastEnd = !!data && data.items.length === 0 && total > 0 && data.offset > 0;
  const lastOffset = data && pastEnd ? Math.floor((total - 1) / data.limit) * data.limit : 0;
  useEffect(() => {
    if (pastEnd) goTo(lastOffset);
  }, [pastEnd, lastOffset]); // goTo is new on every render; only the page result decides
  return pastEnd;
}
