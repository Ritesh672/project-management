import type { Page } from "./types";

/** Where the next older page of an endless list starts; undefined on the last one. */
export const nextOffset = ({ items, offset, total }: Page<unknown>): number | undefined =>
  items.length > 0 && offset + items.length < total ? offset + items.length : undefined;
