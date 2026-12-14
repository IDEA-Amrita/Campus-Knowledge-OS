const API_BASE = (import.meta.env.VITE_API_URL || "/api/v1").replace(/\/$/, "");
const API_TARGET = import.meta.env.VITE_BACKEND_URL || "http://127.0.0.1:8001";
const API_ORIGIN = API_BASE.startsWith("http")
  ? API_BASE.replace(/\/api\/v1$/, "")
  : "";
const expirationFromToken = (value: string | null) => {
  try {
    const payload = value?.split(".")[1];
    if (!payload) return 0;
    const normalized = payload.replace(/-/g, "+").replace(/_/g, "/");
    const claims = JSON.parse(
      atob(normalized.padEnd(Math.ceil(normalized.length / 4) * 4, "=")),
    );
    return typeof claims.exp === "number" ? claims.exp * 1000 : 0;
  } catch {
    return 0;
  }
};
export const apiTarget = API_ORIGIN || API_TARGET;
export type ApiError = Error & {
  status?: number;
  code?: string;
  details?: unknown;
};
let token = sessionStorage.getItem("campus-os-token");
let tokenExpiresAt =
  Number(sessionStorage.getItem("campus-os-token-expires-at")) ||
  expirationFromToken(token);
let refreshing: Promise<boolean> | null = null;
export const session = {
  token: () => token,
  save: (v: string | null, expiresInSeconds?: number) => {
    token = v;
    if (v) {
      sessionStorage.setItem("campus-os-token", v);
      if (
        typeof expiresInSeconds === "number" &&
        Number.isFinite(expiresInSeconds) &&
        expiresInSeconds > 0
      ) {
        tokenExpiresAt = Date.now() + expiresInSeconds * 1000;
        sessionStorage.setItem("campus-os-token-expires-at", String(tokenExpiresAt));
      } else {
        tokenExpiresAt = expirationFromToken(v);
        if (tokenExpiresAt) {
          sessionStorage.setItem("campus-os-token-expires-at", String(tokenExpiresAt));
        } else {
          sessionStorage.removeItem("campus-os-token-expires-at");
        }
      }
    } else {
      tokenExpiresAt = 0;
      sessionStorage.removeItem("campus-os-token");
      sessionStorage.removeItem("campus-os-token-expires-at");
    }
  },
};
async function refreshSession() {
  if (!token) return false;
  if (!refreshing)
    refreshing = fetch(`${API_BASE}/auth/refresh`, {
      method: "POST",
      headers: { Authorization: `Bearer ${token}` },
    })
      .then(async (r) => {
        if (!r.ok) return false;
        const d = await r.json();
        session.save(d.access_token, d.expires_in);
        return true;
      })
      .catch(() => false)
      .finally(() => {
        refreshing = null;
      });
  return refreshing;
}
export async function api<T = any>(
  path: string,
  init: RequestInit = {},
  retry = true,
): Promise<T> {
  const isAuthAction = /\/auth\/(login|refresh|logout)$/.test(path);
  if (
    token &&
    tokenExpiresAt &&
    tokenExpiresAt - Date.now() <= 60_000 &&
    !isAuthAction
  ) {
    const refreshed = await refreshSession();
    if (!refreshed && tokenExpiresAt <= Date.now()) {
      session.save(null);
      window.dispatchEvent(new Event("campus-os-session-expired"));
    }
  }
  const headers = new Headers(init.headers);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (
    init.body &&
    !(init.body instanceof FormData) &&
    !headers.has("Content-Type")
  )
    headers.set("Content-Type", "application/json");
  const url =
    path === "/health"
      ? `${API_ORIGIN}/health`
      : `${API_BASE}${path.startsWith("/") ? path : `/${path}`}`;
  let response: Response;
  try {
    response = await fetch(url, { ...init, headers });
  } catch {
    const e: ApiError = Object.assign(
      new Error(
        `The backend at ${apiTarget} did not respond. Start the FastAPI server and check VITE_API_URL or VITE_BACKEND_URL.`,
      ),
      { status: 0 },
    );
    throw e;
  }
  if (response.status === 401 && retry && token && !path.includes("/auth/")) {
    if (await refreshSession()) return api<T>(path, init, false);
    session.save(null);
    window.dispatchEvent(new Event("campus-os-session-expired"));
  }
  const data =
    response.status === 204 ? null : await response.json().catch(() => ({}));
  if (!response.ok) {
    const e: ApiError = Object.assign(
      new Error(
        data?.message ||
          (path === "/health" && data?.status === "database_unavailable"
            ? "The API server responded, but it cannot connect to PostgreSQL. Start the database and check backend/.env."
            : undefined) ||
          data?.detail?.message ||
          `Request failed (${response.status})`,
      ),
      { status: response.status, code: data?.code, details: data?.details },
    );
    throw e;
  }
  return data as T;
}
export const paths = {
  health: "/health",
  login: "/auth/login",
  me: "/auth/me",
  logout: "/auth/logout",
  search: "/search",
  curriculumQuery: "/curriculum/query",
  courses: "/curriculum/courses",
  course: (code: string) => `/curriculum/courses/${encodeURIComponent(code)}`,
  electives: "/curriculum/electives",
  notices: "/notices",
  noticeQuery: "/notices/query",
  notice: (id: string) => `/notices/${encodeURIComponent(id)}`,
  noticeHistory: (id: string) => `/notices/${encodeURIComponent(id)}/history`,
  verifyNotice: (id: string) =>
    `/admin/notices/${encodeURIComponent(id)}/verify`,
  pyqSearch: "/pyq/search",
  pyqPapers: "/pyq/papers",
  pyqQuestion: (id: string) => `/pyq/questions/${encodeURIComponent(id)}`,
  campusInfo: "/campus/info",
  campusInfoItem: (key: string) => `/campus/info/${encodeURIComponent(key)}`,
  timetable: "/timetable",
  adminTimetable: "/admin/timetable",
  calendar: "/calendar/events",
  adminCalendar: "/admin/calendar/events",
  verifyCalendarEvent: (id: string) =>
    `/admin/calendar/events/${encodeURIComponent(id)}/verify`,
  documents: "/admin/documents",
  document: (id: string) => `/admin/documents/${encodeURIComponent(id)}`,
  retryDocument: (id: string) =>
    `/admin/documents/${encodeURIComponent(id)}/retry`,
  updateDocumentStatus: (id: string) =>
    `/admin/documents/${encodeURIComponent(id)}/status`,
  storeChunks: (id: string) =>
    `/admin/documents/${encodeURIComponent(id)}/chunks`,
  importCourses: (id: string) =>
    `/admin/documents/${encodeURIComponent(id)}/curriculum/courses`,
  importPaper: (id: string) =>
    `/admin/documents/${encodeURIComponent(id)}/pyq/paper`,
  importNotice: (id: string) =>
    `/admin/documents/${encodeURIComponent(id)}/notice`,
  users: "/admin/users",
  userActive: (id: string) => `/admin/users/${encodeURIComponent(id)}/active`,
  auditLog: "/admin/audit-log",
};
export const query = (
  p: Record<string, string | number | undefined | null>,
) => {
  const x = new URLSearchParams();
  Object.entries(p).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== "") x.set(k, String(v));
  });
  return x.toString();
};
export const asArray = (d: any, ...keys: string[]) =>
  Array.isArray(d) ? d : keys.map((k) => d?.[k]).find(Array.isArray) || [];
export const messageOf = (e: unknown) =>
  e instanceof Error ? e.message : "Something went wrong. Please try again.";
