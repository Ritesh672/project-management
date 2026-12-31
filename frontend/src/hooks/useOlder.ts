import { useEffect, useRef } from "react";

/**
 * Keyboard focus for a list that grows by "Show older": the button may go with its last page, so
 * focus moves to the first item it brought (items need `tabIndex={-1}`). Call `older()` on pressing it.
 */
export function useOlder<T extends HTMLElement>(count: number) {
  const list = useRef<T>(null);
  const focusFrom = useRef<number | null>(null);
  useEffect(() => {
    if (focusFrom.current === null || count <= focusFrom.current) return;
    (list.current?.children[focusFrom.current] as HTMLElement | undefined)?.focus();
    focusFrom.current = null;
  }, [count]);
  return { list, older: () => (focusFrom.current = count) };
}
