import axios, { AxiosError } from "axios";

export const API_BASE = import.meta.env.VITE_API_BASE || "/api";

export const http = axios.create({
  baseURL: API_BASE,
  withCredentials: true,             // Flask session cookie (HttpOnly, SameSite=Lax)
  timeout: 120_000,                  // snapshot / LLM calls can be slow
  headers: { "Content-Type": "application/json" },
});
export const httpRoot = axios.create({ withCredentials: true, timeout: 30_000 });
// If TEAM_PULSE_API_KEY is enforced server-side, callers may set it explicitly.
export function setApiKey(key: string | null) {
  if (key) http.defaults.headers.common["X-API-Key"] = key;
  else delete http.defaults.headers.common["X-API-Key"];
}

export type ApiResult<T> = { ok: true; data: T } | { ok: false; error: string; status?: number };

// All backend /api/* endpoints answer JSON, even on error (app._json_errors).
export async function call<T>(path: string, body?: unknown, method: "POST" | "GET" = "POST"): Promise<ApiResult<T>> {
  try {
    const res = method === "GET"
      ? await http.get<T>(path)
      : await http.post<T>(path, body ?? {});
    return { ok: true, data: res.data };
  } catch (e) {
    const err = e as AxiosError<{ error?: string }>;
    const status = err.response?.status;
    if (status === 401) {
      return { ok: false, error: "Unauthorized. Complete workspace setup or provide an API key.", status };
    }
    return {
      ok: false,
      status,
      error: err.response?.data?.error || err.message || "Request failed",
    };
  }
}