/**
 * Typed API client — the single integration seam.
 *
 * Every screen calls these functions; none call `fetch` directly. The base URL
 * is resolved once:
 *
 *   • NEXT_PUBLIC_API_BASE_URL set  → requests go to your FastAPI backend
 *   • unset                         → requests go to the built-in Next.js mock
 *                                     routes under /api/* (same shapes)
 *
 * So "integrating with FastAPI" is purely a matter of setting one env var and
 * making the backend return the shapes in src/lib/types.ts (see FASTAPI_CONTRACT.md).
 */
import type {
  ComparisonResponse,
  DashboardResponse,
  NewJobEstimate,
  NewJobPayload,
  ProjectsResponse,
  QueueResponse,
  SettingsResponse,
  ValidationResponse,
} from "./types";

const rawBase = process.env.NEXT_PUBLIC_API_BASE_URL?.replace(/\/$/, "") ?? "";
const isVercelPreview = typeof window !== "undefined" && window.location.hostname.includes("vercel.app");
const BASE = rawBase || (isVercelPreview ? "https://sih26142-temp.onrender.com" : "");

/** Build a URL: absolute FastAPI path when BASE is set, else local /api route. */
function url(path: string): string {
  const p = path.startsWith("/") ? path : `/${path}`;
  return BASE ? `${BASE}/api${p}` : `/api${p}`;
}

/** Resolve an API media path (such as /api/v1/jobs/{id}/tiles/enhanced) to an absolute URL when BASE is set. */
export function resolveMediaUrl(path: string): string {
  if (!path) return path;
  if (path.startsWith("http://") || path.startsWith("https://") || path.startsWith("data:")) {
    return path;
  }
  const full = path.startsWith("/api/") ? (BASE ? `${BASE}${path}` : path) : path;
  if (typeof window !== "undefined" && full.includes("/api/")) {
    const token = localStorage.getItem("bhudristi_token") || localStorage.getItem("ip-sakti-token");
    if (token && !full.includes("token=")) {
      const sep = full.includes("?") ? "&" : "?";
      return `${full}${sep}token=${encodeURIComponent(token)}`;
    }
  }
  return full;
}


async function get<T>(path: string, init?: RequestInit): Promise<T> {
  const p = path.startsWith("/") ? path : `/${path}`;
  const targetUrl = url(p);

  const token = typeof window !== "undefined"
    ? (localStorage.getItem("bhudristi_token") || localStorage.getItem("ip-sakti-token"))
    : null;

  const reqHeaders: Record<string, string> = {
    "Content-Type": "application/json",
    ...((init?.headers as Record<string, string>) || {}),
  };
  if (token && !reqHeaders["Authorization"]) {
    reqHeaders["Authorization"] = `Bearer ${token}`;
  }

  const res = await fetch(targetUrl, {
    cache: "no-store",
    ...init,
    headers: reqHeaders,
  });
  if (!res.ok) {
    if (res.status === 401 && typeof window !== "undefined") {
      localStorage.removeItem("bhudristi_token");
      localStorage.removeItem("bhudristi_user");
      localStorage.removeItem("ip-sakti-token");
      localStorage.removeItem("ip-sakti-user");
      document.cookie = "bhudristi_session=; path=/; max-age=0; SameSite=Lax";
      document.cookie = "ip_sakti_session=; path=/; max-age=0; SameSite=Lax";
      window.dispatchEvent(new Event("bhudristi-auth-expired"));
    }
    const errBody = await res.json().catch(() => null);
    const detail = errBody?.detail || errBody?.message;
    throw new Error(detail ? String(detail) : `API ${res.status} ${res.statusText} for ${path}`);
  }
  return (await res.json()) as T;
}

export const api = {
  isRemote: Boolean(BASE),
  baseUrl: BASE || "(built-in mock routes)",
  mediaUrl: resolveMediaUrl,

  getDashboard: (project?: string) => {
    const qs = project && project !== "All Projects" && project !== "all"
      ? `?project=${encodeURIComponent(project)}`
      : "";
    return get<DashboardResponse>(`/dashboard${qs}`);
  },

  getQueue: (params?: { page?: number; status?: string; project?: string; date_range?: string; q?: string }) => {
    const s = new URLSearchParams();
    if (params?.page) s.set("page", String(params.page));
    if (params?.status && params.status !== "all") s.set("status", params.status);
    if (params?.project && params.project !== "all") s.set("project", params.project);
    if (params?.date_range && params.date_range !== "all") s.set("date_range", params.date_range);
    if (params?.q) s.set("q", params.q);
    const qs = s.toString();
    return get<QueueResponse>(`/queue${qs ? `?${qs}` : ""}`);
  },

  getProjects: (params?: { category?: string; q?: string; sort?: string; page?: number }) => {
    const s = new URLSearchParams();
    if (params?.category && params.category !== "All") s.set("category", params.category);
    if (params?.q) s.set("q", params.q);
    if (params?.sort) s.set("sort", params.sort);
    if (params?.page) s.set("page", String(params.page));
    const qs = s.toString();
    return get<ProjectsResponse>(`/projects${qs ? `?${qs}` : ""}`);
  },

  createProject: (body: { name: string; category: string; description?: string; total_area_km2?: number }) =>
    get<import("./types").Project>("/projects", { method: "POST", body: JSON.stringify(body) }),

  deleteProject: (projectId: string, confirmName?: string) => {
    const qs = confirmName ? `?confirm_name=${encodeURIComponent(confirmName)}` : "";
    return get<{ status: string; deleted_jobs?: number; message?: string }>(
      `/projects/${encodeURIComponent(projectId)}${qs}`,
      { method: "DELETE" }
    );
  },

  getMlStatus: () => get<Record<string, unknown>>("/ml/status"),

  uploadGeoTiff: async (file: File, project: string, model: string = "cnn") => {
    const form = new FormData();
    form.append("file", file);
    form.append("project", project);
    form.append("model", model);
    form.append("auto_run", "true");
    const token = typeof window !== "undefined"
      ? (localStorage.getItem("bhudristi_token") || localStorage.getItem("ip-sakti-token"))
      : null;
    const headers: Record<string, string> = {};
    if (token) headers["Authorization"] = `Bearer ${token}`;
    const res = await fetch(url("/jobs"), { method: "POST", body: form, headers });
    if (!res.ok) {
      const txt = await res.text().catch(() => res.statusText);
      throw new Error(`Upload failed (${res.status}): ${txt}`);
    }
    return (await res.json()) as { job_id: string; status: string };
  },

  getComparison: (jobId: string) => get<ComparisonResponse>(`/comparison/${encodeURIComponent(jobId)}`),

  getValidation: (jobId: string) => get<ValidationResponse>(`/validation/${encodeURIComponent(jobId)}`),

  getSettings: () => get<SettingsResponse>("/settings"),

  saveSettings: (body: Partial<SettingsResponse>) =>
    get<SettingsResponse>("/settings", { method: "PUT", body: JSON.stringify(body) }),

  estimateJob: (body: Partial<NewJobPayload> & { area_km2?: number }) =>
    get<NewJobEstimate>("/jobs/estimate", { method: "POST", body: JSON.stringify(body) }),

  submitJob: (body: NewJobPayload) =>
    get<{ job_id: string; status: string; submitted?: string }>("/jobs", { method: "POST", body: JSON.stringify(body) }),

  jobs: {
    simulateComplete: (jobId: string) =>
      get<{ status: string; job: any }>(`/jobs/${encodeURIComponent(jobId)}/simulate-complete`, { method: "POST" }),
    retry: (jobId: string) =>
      get<{ status: string; job_id: string; message?: string }>(`/jobs/${encodeURIComponent(jobId)}/retry`, { method: "POST" }),
    cancel: (jobId: string) =>
      get<{ status: string; job_id?: string }>(`/jobs/${encodeURIComponent(jobId)}`, { method: "DELETE" }),
    exportZipUrl: (jobId: string) => url(`/jobs/${encodeURIComponent(jobId)}/export`),
  },

  cluster: {
    status: (forceRefresh: boolean = false) =>
      get<{ gpus?: import("./types").PhysicalGpu[]; nodes: any[]; summary: Record<string, any> }>(
        `/cluster/status${forceRefresh ? "?refresh=true" : ""}`
      ),
    flush: () => get<{ status: string; message: string; gpus?: import("./types").PhysicalGpu[]; nodes: any[]; summary: Record<string, any> }>("/cluster/flush", { method: "POST" }),
    rebalance: () => get<{ status: string; message: string; gpus?: import("./types").PhysicalGpu[]; nodes: any[]; summary: Record<string, any> }>("/cluster/rebalance", { method: "POST" }),
    restartNode: (nodeId: string) =>
      get<{ status: string; message: string; gpus?: import("./types").PhysicalGpu[]; nodes: any[]; summary: Record<string, any> }>(`/cluster/nodes/${encodeURIComponent(nodeId)}/restart`, { method: "POST" }),
  },

  workspace: {
    getAll: () => get<any>("/settings/workspace"),
    inviteTeam: (body: { email: string; name?: string; role: string; projects?: string[] }) =>
      get<any>("/settings/team/invite", { method: "POST", body: JSON.stringify(body) }),
    removeTeamMember: (id: number) =>
      get<any>(`/settings/team/${id}`, { method: "DELETE" }),
    createApiKey: (name: string) =>
      get<any>("/settings/api-keys", { method: "POST", body: JSON.stringify({ name }) }),
    revokeApiKey: (id: number) =>
      get<any>(`/settings/api-keys/${id}/revoke`, { method: "POST" }),
    createWebhook: (body: { name: string; endpoint: string; events?: string[] }) =>
      get<any>("/settings/webhooks", { method: "POST", body: JSON.stringify(body) }),
    toggleWebhook: (id: number) =>
      get<any>(`/settings/webhooks/${id}`, { method: "PATCH" }),
    deleteWebhook: (id: number) =>
      get<any>(`/settings/webhooks/${id}`, { method: "DELETE" }),
    testWebhook: (id: number) =>
      get<{ status: string; http_status: number; message: string }>(`/settings/webhooks/${id}/test`, { method: "POST" }),
    addDataSource: (body: { name: string; type?: string; collections?: string[] }) =>
      get<any>("/settings/data-sources", { method: "POST", body: JSON.stringify(body) }),
    updateDataSource: (id: number, status: string) =>
      get<any>(`/settings/data-sources/${id}`, { method: "PATCH", body: JSON.stringify({ status }) }),
    testDataSource: (id: number) =>
      get<any>(`/settings/data-sources/${id}/test`, { method: "POST" }),
    saveDataPreferences: (body: Record<string, unknown>) =>
      get<any>("/settings/data-sources/preferences", { method: "PUT", body: JSON.stringify(body) }),
    saveSecurity: (body: Record<string, unknown>) =>
      get<any>("/settings/security", { method: "PUT", body: JSON.stringify(body) }),
    revokeSession: (id: number) =>
      get<any>(`/settings/sessions/${id}`, { method: "DELETE" }),
    revokeOtherSessions: () =>
      get<any>("/settings/sessions/revoke-others", { method: "POST" }),
    saveBilling: (body: Record<string, unknown>) =>
      get<any>("/settings/billing", { method: "PUT", body: JSON.stringify(body) }),
    cleanupStorage: () =>
      get<any>("/settings/billing/cleanup", { method: "POST" }),
    exportUrl: (format: string = "zip") => url(`/settings/export?format=${encodeURIComponent(format)}`),
  },

  /** Downloadable report/document URLs (served as application/pdf) and SMTP email delivery. */
  reports: {
    validation: (jobId: string) => url(`/reports/validation/${encodeURIComponent(jobId)}`),
    comparison: (jobId: string) => url(`/reports/comparison/${encodeURIComponent(jobId)}`),
    job: (jobId: string) => url(`/reports/job/${encodeURIComponent(jobId)}`),
    invoice: (id: string, amount?: number, date?: string) => {
      const s = new URLSearchParams();
      if (amount != null) s.set("amount", String(amount));
      if (date) s.set("date", date);
      const qs = s.toString();
      return url(`/reports/invoice/${encodeURIComponent(id)}${qs ? `?${qs}` : ""}`);
    },
    email: (
      reportType: "validation" | "comparison" | "job" | "invoice",
      jobId: string,
      email?: string,
      extra?: { amount?: number; date?: string }
    ) =>
      get<{ status: string; message: string; filename?: string }>(
        `/reports/${reportType}/${encodeURIComponent(jobId)}/email`,
        {
          method: "POST",
          body: JSON.stringify({ email, ...extra }),
        }
      ),
  },

  /** Notifications service — live alerts, in-app feed, and SMTP channel testing. */
  notifications: {
    list: () => get<import("./types").NotificationItem[]>("/notifications"),
    markRead: (id: string) =>
      get<{ status: string }>(`/notifications/${encodeURIComponent(id)}/read`, { method: "POST" }),
    markAllRead: () =>
      get<{ status: string; message: string }>("/notifications/read-all", { method: "POST" }),
    clearAll: () =>
      get<{ status: string; message: string }>("/notifications", { method: "DELETE" }),
    dismiss: (id: string) =>
      get<{ status: string }>(`/notifications/${encodeURIComponent(id)}`, { method: "DELETE" }),
    sendTest: (email?: string, channel: string = "Email") =>
      get<{ status: string; message: string; timestamp?: string }>("/notifications/test", {
        method: "POST",
        body: JSON.stringify({ email, channel }),
      }),
    getSettings: () => get<import("./types").NotificationPreferences>("/notifications/settings"),
    saveSettings: (preferences: Partial<import("./types").NotificationPreferences>) =>
      get<{ status: string; preferences: any }>("/notifications/settings", {
        method: "PUT",
        body: JSON.stringify(preferences),
      }),
    getEmailCatalog: () =>
      get<{ total: number; smtp_server: string; types: any[] }>("/notifications/email/catalog"),
    sendEmailType: (email: string, type: string, extra?: any, provider: "auto" | "supabase" | "smtp" = "auto") =>
      get<{ status: string; type: string; recipient: string; provider: string }>(
        "/notifications/email/send-type",
        {
          method: "POST",
          body: JSON.stringify({ email, type, extra, provider }),
        }
      ),
    sendAllSampleEmails: (email?: string) =>
      get<{ status: string; recipient: string; total_dispatches: number }>(
        "/notifications/email/send-all-samples",
        {
          method: "POST",
          body: JSON.stringify({ email }),
        }
      ),
  },
};

