import type {
  DemoScenario,
  FindingItem,
  GitHubInspectInfo,
  Investigation,
  InvestigationBundle,
  RepositoryInfo,
  SystemStatus,
} from "./types";

export const API_BASE = (
  import.meta.env.VITE_API_BASE_URL !== undefined
    ? import.meta.env.VITE_API_BASE_URL
    : "http://127.0.0.1:8001"
).replace(/\/$/, "");

export const SHOWCASE_ONLY = String(import.meta.env.VITE_SHOWCASE_ONLY || "").toLowerCase() === "true";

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

export interface ShowcaseItem {
  slug: string;
  label: string;
  investigation_id: string;
  title: string;
  repository: string;
  mode: string;
  status: string;
  recovery_status: string;
  commit_short: string;
  diagnosis_summary: string;
  initial: {
    unique_checks?: number;
    total_executions?: number;
    passed_executions?: number;
    failed_executions?: number;
    unique_confirmed_defects?: number;
    supporting_findings?: number;
  };
  post_recovery: {
    status?: string;
    is_successful?: boolean;
    restored_commit_sha?: string;
    checks_passed?: number;
    checks_total?: number;
    approval_status?: string;
  } | null;
  unique_defects: Array<{ defect_id: string; title: string; route: string; severity: string }>;
  supporting_finding_count: number;
  requirement_coverage: {
    verified_requirements?: number;
    total_requirements?: number;
    coverage_pct?: number;
    verdict?: string;
  } | null;
  evidence_total: number;
  evidence_valid: number;
  report_html_url: string;
  html_size_bytes: number;
}

export interface ShowcaseManifest {
  showcase_only: boolean;
  notice: string;
  version: string;
  items: ShowcaseItem[];
}

export async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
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

export const getShowcaseManifest = async (): Promise<ShowcaseManifest> => {
  const res = await fetch("/demo-showcase/manifest.json");
  if (!res.ok) throw new Error("Demo showcase manifest unavailable.");
  return res.json();
};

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
