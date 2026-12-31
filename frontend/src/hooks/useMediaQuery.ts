import { useEffect, useState } from "react";

/** Whether a CSS media query matches now, kept up to date (e.g. the phone layout). */
export function useMediaQuery(query: string): boolean {
  const [matches, setMatches] = useState(() => window.matchMedia(query).matches);
  useEffect(() => {
    const list = window.matchMedia(query);
    const update = () => setMatches(list.matches);
    update();
    list.addEventListener("change", update);
    return () => list.removeEventListener("change", update);
  }, [query]);
  return matches;
}

export const PHONE = "(max-width: 720px)";
export const REDUCED_MOTION = "(prefers-reduced-motion: reduce)";
