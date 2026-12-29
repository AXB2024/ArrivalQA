// Typed fetch wrapper: adds the access token and turns the API's error envelope into ApiError.

export interface ApiErrorBody {
  error: {
    code: string;
    message: string;
    details: Record<string, unknown>;
    request_id: string | null;
  };
}

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    public readonly code: string,
    message: string,
    public readonly requestId: string | null,
    public readonly details: Record<string, unknown> = {},
  ) {
    super(message);
    this.name = "ApiError";
  }
}

const BASE = "/api/v1";
// sessionStorage: a reload keeps the login, closing the tab ends it.
const TOKEN_KEY = "arrival-qa.token";

let token: string | null = null;
let onUnauthorized: (() => void) | null = null;

export function loadStoredToken(): string | null {
  token = sessionStorage.getItem(TOKEN_KEY);
  return token;
}

export function setToken(next: string | null): void {
  token = next;
  if (next === null) sessionStorage.removeItem(TOKEN_KEY);
  else sessionStorage.setItem(TOKEN_KEY, next);
}

/** Called when the API refuses the current token (expired, or the account changed). */
export function setUnauthorizedHandler(handler: (() => void) | null): void {
  onUnauthorized = handler;
}

export type QueryValue = string | number | boolean | null | undefined;

/** Build "/path?a=1", leaving out empty values. */
export function withQuery(path: string, params: Record<string, QueryValue>): string {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== null && value !== undefined && value !== "") query.set(key, String(value));
  }
  const text = query.toString();
  return text ? `${path}?${text}` : path;
}

interface RequestOptions {
  method?: "GET" | "POST" | "PATCH";
  body?: unknown;
  form?: Record<string, string>;
  headers?: Record<string, string>;
  signal?: AbortSignal;
}

async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const sentToken = token;
  const headers: Record<string, string> = { ...options.headers };
  if (sentToken) headers.Authorization = `Bearer ${sentToken}`;
  let body: BodyInit | undefined;
  if (options.form) body = new URLSearchParams(options.form);
  else if (options.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(options.body);
  }

  let response: Response;
  try {
    response = await fetch(`${BASE}${path}`, {
      method: options.method ?? "GET",
      headers,
      body,
      signal: options.signal,
    });
  } catch (error) {
    if (options.signal?.aborted) throw error;
    throw new ApiError(0, "NETWORK_ERROR", "Can't reach the server. Check that it is running.", null);
  }

  const parsed: unknown = await response.json().catch(() => null);
  if (response.ok) return parsed as T;

  // Only when the refused token is still the one in use: a slow answer to an old request
  // must not end a session that has been renewed since.
  if (response.status === 401 && sentToken !== null && sentToken === token) onUnauthorized?.();
  const envelope = (parsed as Partial<ApiErrorBody> | null)?.error;
  throw new ApiError(
    response.status,
    envelope?.code ?? "HTTP_ERROR",
    envelope?.message ?? `The server answered with an error (${response.status}).`,
    envelope?.request_id ?? null,
    envelope?.details ?? {},
  );
}

export const apiGet = <T>(path: string, signal?: AbortSignal) => request<T>(path, { signal });

export const apiPost = <T>(path: string, body?: unknown, headers?: Record<string, string>) =>
  request<T>(path, { method: "POST", body, headers });

export const apiPatch = <T>(path: string, body: unknown) =>
  request<T>(path, { method: "PATCH", body });

export const apiPostForm = <T>(path: string, form: Record<string, string>) =>
  request<T>(path, { method: "POST", form });

export function errorMessage(error: unknown): string {
  if (!(error instanceof ApiError)) return "Something went wrong.";
  const fields = error.details.errors;
  if (Array.isArray(fields) && fields.length > 0) {
    return `${error.message} ${fields.map(describeFieldError).join("; ")}`;
  }
  return error.message;
}

function describeFieldError(entry: unknown): string {
  const { loc, msg } = entry as { loc?: unknown[]; msg?: string };
  // loc is e.g. ["body", "occurred_at"]; the first part only says where the field was sent.
  const field = (loc ?? []).slice(1).join(".").replace(/_/g, " ");
  return [field, msg].filter(Boolean).join(": ");
}
