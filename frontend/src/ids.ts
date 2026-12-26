const MAX_ID = 2_147_483_647; // the database's integer range, as the API checks

/** Ids in links are whole numbers in the database's range; anything else is a wrong link. */
export function parseId(raw: string | undefined): number | null {
  const id = /^\d{1,10}$/.test(raw ?? "") ? Number(raw) : NaN;
  return id > 0 && id <= MAX_ID ? id : null;
}
