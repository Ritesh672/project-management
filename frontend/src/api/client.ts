// One fetch wrapper for the whole app. The session lives in an httpOnly cookie, so requests
// only need `credentials: "same-origin"`; errors arrive in the API's single error shape.

export type FieldError = { field: string; message: string };

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly details: unknown,
    readonly requestId: string | null,
  ) {
    super(message);
  }

  /** Field-level messages from a 422, keyed by the last part of the field path. */
  fieldErrors(): Record<string, string> {
    if (!Array.isArray(this.details)) return {};
    const out: Record<string, string> = {};
    for (const item of this.details as FieldError[]) {
      out[item.field.split(".").pop() ?? item.field] = item.message;
    }
    return out;
  }
}

export const isMissing = (error: Error | null): boolean => error instanceof ApiError && error.status === 404;

/** Refused for how things stand now (someone changed them meanwhile), not for what was sent. */
export const isOvertaken = (error: Error | null): boolean =>
  error instanceof ApiError && (error.status === 403 || error.status === 409);

type Method = "GET" | "POST" | "PATCH" | "DELETE";

export type Query = Record<string, string | number | boolean | string[] | null | undefined>;

function toSearch(query?: Query): string {
  if (!query) return "";
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value === undefined || value === null || value === "") continue;
    if (Array.isArray(value)) value.forEach((v) => params.append(key, v));
    else params.set(key, String(value));
  }
  const text = params.toString();
  return text ? `?${text}` : "";
}

export async function api<T>(method: Method, path: string, body?: unknown, query?: Query): Promise<T> {
  const form = body instanceof FormData; // a file: the browser writes its content type, boundary included
  const response = await fetch(`/api${path}${toSearch(query)}`, {
    method,
    credentials: "same-origin",
    headers: body === undefined || form ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : form ? body : JSON.stringify(body),
  }).catch(() => {
    // no answer at all; the browser's own words for it ("Failed to fetch") help nobody
    throw new Error("The server can't be reached. Check your connection and try again.");
  });
  if (response.status === 204) return undefined as T;
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const error = data?.error ?? {};
    throw new ApiError(
      response.status,
      error.code ?? "unknown_error",
      error.message ?? `Request failed (${response.status})`,
      error.details ?? null,
      error.request_id ?? response.headers.get("X-Request-ID"),
    );
  }
  return data as T;
}
