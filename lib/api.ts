import type { AgentsResponse, RunRecord, RunRequest, RunsResponse, RunSummary } from "./types";

/**
 * Typed client for the FastAPI backend (docs/api-contract.md).
 * Uses relative URLs: in dev next.config.ts rewrites /api/py/* to uvicorn,
 * in production Vercel serves /api/py/* from the Python function (same origin).
 *
 * With login enabled (AUTH_ENABLED=true) the root layout renders
 * <html data-api-base="/api/proxy">, and requests go through the authenticated
 * Next.js proxy (app/api/proxy/[...path]/route.ts) instead.
 */

const DIRECT_BASE = "/api/py";
const PROXY_BASE = "/api/proxy";

/** Fired on window when an API call returns 401 (session expired); see SessionExpiredBanner. */
export const AUTH_EXPIRED_EVENT = "trajectory-eval:auth-expired";

function apiBase(): string {
  if (typeof document !== "undefined" && document.documentElement.dataset.apiBase === PROXY_BASE) return PROXY_BASE;
  return DIRECT_BASE;
}

const USE_MOCK = process.env.NEXT_PUBLIC_USE_MOCK === "1";

export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }

  get isRateLimited(): boolean {
    return this.status === 429;
  }

  get isUnauthorized(): boolean {
    return this.status === 401;
  }

  get isNotFound(): boolean {
    return this.status === 404;
  }
}

/** Turns FastAPI's `detail` (a string, or a list of validation errors on 422) into text. */
function formatDetail(detail: unknown): string | null {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    const parts = detail.map((d) => {
      if (d && typeof d === "object" && "msg" in d) {
        const loc = "loc" in d && Array.isArray(d.loc) ? d.loc.filter((x: unknown) => x !== "body").join(".") : "";
        return loc ? `${loc}: ${String(d.msg)}` : String(d.msg);
      }
      return JSON.stringify(d);
    });
    return parts.join("; ");
  }
  if (detail != null) return JSON.stringify(detail);
  return null;
}

function fallbackMessage(status: number): string {
  switch (status) {
    case 401:
      return "Your session has expired. Please sign in again.";
    case 400:
      return "The request was rejected.";
    case 404:
      return "Not found.";
    case 409:
      return "This action conflicts with the run's current state.";
    case 422:
      return "The request is invalid.";
    case 429:
      return "Too many requests. Please wait a moment and try again.";
    case 502:
    case 503:
    case 504:
      return "The backend is unavailable or timed out. Please try again.";
    default:
      return `Request failed (HTTP ${status}).`;
  }
}

/** Retry-After is seconds (or an HTTP date); render it for humans. */
function formatRetryAfter(value: string | null): string | null {
  if (!value) return null;
  let seconds = Number(value);
  if (!Number.isFinite(seconds)) {
    const date = Date.parse(value);
    if (Number.isNaN(date)) return null;
    seconds = (date - Date.now()) / 1000;
  }
  if (seconds <= 0) return null;
  if (seconds < 90) return `${Math.ceil(seconds)} s`;
  if (seconds < 5400) return `${Math.ceil(seconds / 60)} min`;
  const at = new Date(Date.now() + seconds * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  return `${Math.round(seconds / 3600)} h (around ${at})`;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${apiBase()}${path}`, {
      ...init,
      headers: { Accept: "application/json", ...(init?.body ? { "Content-Type": "application/json" } : {}), ...init?.headers },
      cache: "no-store",
    });
  } catch {
    throw new ApiError(0, "Could not reach the server. Check your connection and that the backend is running.");
  }

  const text = await res.text();
  let body: unknown = null;
  if (text) {
    try {
      body = JSON.parse(text);
    } catch {
      body = null;
    }
  }

  if (!res.ok) {
    const detail = body && typeof body === "object" && "detail" in body ? formatDetail(body.detail) : null;
    let message = detail ?? fallbackMessage(res.status);
    if (res.status === 429) {
      // Both the per-hour rate limit and the daily budget arrive as 429 with a `detail`.
      const retry = formatRetryAfter(res.headers.get("Retry-After"));
      const reason = (detail ?? "Too many requests").trim().replace(/\.$/, "");
      message = `${reason}. ${retry ? `Try again in ${retry}.` : "Please wait a while and try again."}`;
    }
    if (res.status === 401) {
      message = fallbackMessage(401);
      if (typeof window !== "undefined") window.dispatchEvent(new Event(AUTH_EXPIRED_EVENT));
    }
    throw new ApiError(res.status, message);
  }
  if (body === null) throw new ApiError(res.status, "The server returned an invalid response.");
  return body as T;
}

const delay = (ms: number) => new Promise((r) => setTimeout(r, ms));

async function mockApi() {
  return import("./mock");
}

export async function listAgents(): Promise<string[]> {
  if (USE_MOCK) return (await mockApi()).MOCK_AGENTS;
  return (await request<AgentsResponse>("/agents")).agents;
}

export async function createRun(req: RunRequest): Promise<RunRecord> {
  if (USE_MOCK) {
    const m = await mockApi();
    await delay(1500);
    return { ...m.MOCK_RUN, task: req.task, agent: req.agent ?? m.MOCK_RUN.agent };
  }
  return request<RunRecord>("/runs", { method: "POST", body: JSON.stringify(req) });
}

export async function listRuns(limit = 50): Promise<RunSummary[]> {
  if (USE_MOCK) return (await mockApi()).MOCK_SUMMARIES.slice(0, limit);
  return (await request<RunsResponse>(`/runs?limit=${encodeURIComponent(limit)}`)).runs;
}

export async function getRun(id: string): Promise<RunRecord> {
  if (USE_MOCK) {
    const run = (await mockApi()).MOCK_RUNS.find((r) => r.id === id);
    if (!run) throw new ApiError(404, "Run not found");
    return run;
  }
  return request<RunRecord>(`/runs/${encodeURIComponent(id)}`);
}

export async function reevaluateRun(id: string): Promise<RunRecord> {
  if (USE_MOCK) {
    await delay(1200);
    return getRun(id);
  }
  return request<RunRecord>(`/runs/${encodeURIComponent(id)}/evaluations`, { method: "POST" });
}

export function errorMessage(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return "Something went wrong.";
}
