import type {
  DemoScenario,
  FindingItem,
  GitHubInspectInfo,
  Investigation,
  InvestigationBundle,
  RepositoryInfo,
  SystemStatus,
} from "./types";

export const FRONTEND_ONLY =
  String(import.meta.env.VITE_FRONTEND_ONLY || "").toLowerCase() === "true";

// Prevent any accidental localhost API requests in frontend-only hosted builds.
export const API_BASE = FRONTEND_ONLY
  ? ""
  : (
      import.meta.env.VITE_API_BASE_URL !== undefined
        ? import.meta.env.VITE_API_BASE_URL
        : "http://127.0.0.1:8001"
    ).replace(/\/$/, "");

const TOKEN_KEY = "resolveq-auth-token";

export function getStoredToken(): string | null {
  try {
    return localStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

export function setStoredToken(token: string | null): void {
  try {
    if (token) localStorage.setItem(TOKEN_KEY, token);
    else localStorage.removeItem(TOKEN_KEY);
  } catch {
    /* ignore storage errors */
  }
}

export interface AuthModeInfo {
  public_mode: boolean;
  requires_auth: boolean;
  local_repos_enabled: boolean;
  max_concurrent: number;
}

export interface AuthUser {
  id: string;
  username: string;
  role: "user" | "admin";
}

export async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  if (FRONTEND_ONLY) {
    throw new Error("Backend connection is disabled in frontend-only mode.");
  }
  const token = getStoredToken();
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...init?.headers,
    },
  });
  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const data = await res.json();
      detail = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail);
    } catch {
      /* ignore non-JSON errors */
    }
    throw new Error(detail);
  }
  return res.json();
}

export const getAuthMode = async (): Promise<AuthModeInfo> => {
  if (FRONTEND_ONLY) {
    throw new Error("Backend connection is disabled in frontend-only mode.");
  }
  const ctrl = new AbortController();
  const timer = window.setTimeout(() => ctrl.abort(), 3500);
  try {
    const res = await fetch(`${API_BASE}/api/auth/mode`, { signal: ctrl.signal });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return await res.json();
  } finally {
    window.clearTimeout(timer);
  }
};

export const loginUser = (username: string, password: string) =>
  apiFetch<{ access_token: string; user: AuthUser }>("/api/auth/login", {
    method: "POST",
    body: JSON.stringify({ username, password }),
  });

export const getMe = () => apiFetch<AuthUser & { public_mode: boolean }>("/api/auth/me");

export const getSystemStatus = () => apiFetch<SystemStatus>("/api/system/status");
export const getRepositories = () => apiFetch<{ repositories: RepositoryInfo[] }>("/api/repositories");
export const getDemoScenarios = () => apiFetch<{ scenarios: DemoScenario[] }>("/api/demo-scenarios");
export const getInvestigations = () => apiFetch<{ investigations: Investigation[]; total: number }>("/api/investigations");
export const getInvestigationBundle = (id: string) => apiFetch<InvestigationBundle>(`/api/investigations/${id}`);

export interface ProfileInfo {
  profile_id: string;
  name: string;
  description: string;
  framework: string;
  requires_database_health: boolean;
  probe_count: number;
  match_paths: string[];
}

export const getProfiles = () => apiFetch<{ profiles: ProfileInfo[] }>("/api/profiles");
export const registerRepository = (payload: {
  local_path: string;
  slug?: string;
  label?: string;
  default_profile_id?: string;
}) =>
  apiFetch<{ repository: { id: string; label: string } }>("/api/repositories/register", {
    method: "POST",
    body: JSON.stringify(payload),
  });

export const inspectGitHubRepository = (url: string, branch?: string) =>
  apiFetch<{ repository: GitHubInspectInfo }>("/api/repositories/inspect-github", {
    method: "POST",
    body: JSON.stringify({ url, branch: branch || undefined }),
  });

export const getFindings = (invId: string) =>
  apiFetch<{ investigation_id: string; findings: FindingItem[]; total: number }>(
    `/api/investigations/${invId}/findings`
  );

export const createInvestigation = (payload: {
  mode?: "repo_analysis" | "report_incident";
  github_url?: string;
  branch?: string;
  repo_slug?: string;
  title: string;
  incident_description: string;
  expected_behavior: string;
  scenario_type: string;
  auto_evaluate_recovery: boolean;
  profile_id?: string;
  max_recovery_candidates?: number;
  custom_probe?: {
    name?: string;
    method: string;
    path: string;
    query?: Record<string, unknown>;
    payload?: Record<string, unknown>;
    expected_status: number;
    expected_response?: Record<string, unknown>;
  };
  additional_regression_probes?: Array<{
    name?: string;
    method: string;
    path: string;
    query?: Record<string, unknown>;
    payload?: Record<string, unknown>;
    expected_status: number;
    expected_response?: Record<string, unknown>;
  }>;
}) =>
  apiFetch<Investigation>("/api/investigations", {
    method: "POST",
    body: JSON.stringify(payload),
  });

export const cancelInvestigation = (id: string) =>
  apiFetch<Investigation>(`/api/investigations/${id}/cancel`, { method: "POST" });

export const clarifyInvestigation = (
  id: string,
  payload: {
    expected_result: string;
    selected_method?: string;
    selected_path?: string;
    additional_context?: string;
  }
) =>
  apiFetch<Investigation>(`/api/investigations/${id}/clarify`, {
    method: "POST",
    body: JSON.stringify(payload),
  });

export const approveRecovery = (id: string, candidate_id: string, approver_name: string, comment: string) =>
  apiFetch(`/api/investigations/${id}/recovery/approve`, {
    method: "POST",
    body: JSON.stringify({ candidate_id, approver_name, comment }),
  });

export const rejectRecovery = (id: string, candidate_id: string, approver_name: string, comment: string) =>
  apiFetch(`/api/investigations/${id}/recovery/reject`, {
    method: "POST",
    body: JSON.stringify({ candidate_id, approver_name, comment }),
  });

export const executeRecovery = (id: string, candidate_id: string, approver_name: string, comment: string) =>
  apiFetch(`/api/investigations/${id}/recovery/execute`, {
    method: "POST",
    body: JSON.stringify({ candidate_id, approver_name, comment }),
  });

function _appendToken(url: string): string {
  const tok = getStoredToken();
  if (!tok) return url;
  return `${url}${url.includes("?") ? "&" : "?"}access_token=${encodeURIComponent(tok)}`;
}

export const evidenceDownloadUrl = (invId: string, evId: string) =>
  _appendToken(`${API_BASE}/api/investigations/${invId}/evidence/${evId}`);
export const reportJsonUrl = (invId: string, download = false) =>
  _appendToken(`${API_BASE}/api/investigations/${invId}/report${download ? "?download=true" : ""}`);
export const reportHtmlUrl = (invId: string, download = false, includeScreenshots = false) => {
  const params = new URLSearchParams();
  if (download) params.set("download", "true");
  if (includeScreenshots) params.set("include_screenshots", "true");
  const qs = params.toString();
  return _appendToken(`${API_BASE}/api/investigations/${invId}/report/html${qs ? `?${qs}` : ""}`);
};
export const reportPdfUrl = (invId: string, includeScreenshots = false) => {
  const params = new URLSearchParams({ print_mode: "true" });
  if (includeScreenshots) params.set("include_screenshots", "true");
  return _appendToken(`${API_BASE}/api/investigations/${invId}/report/html?${params.toString()}`);
};
export const eventsStreamUrl = (invId: string) => _appendToken(`${API_BASE}/api/investigations/${invId}/events`);
