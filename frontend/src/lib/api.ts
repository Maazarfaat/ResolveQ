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

export async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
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

export const evidenceDownloadUrl = (invId: string, evId: string) =>
  `${API_BASE}/api/investigations/${invId}/evidence/${evId}`;
export const reportJsonUrl = (invId: string, download = false) =>
  `${API_BASE}/api/investigations/${invId}/report${download ? "?download=true" : ""}`;
export const reportHtmlUrl = (invId: string, download = false) =>
  `${API_BASE}/api/investigations/${invId}/report/html${download ? "?download=true" : ""}`;
export const reportPdfUrl = (invId: string) =>
  `${API_BASE}/api/investigations/${invId}/report/html?print_mode=true`;
export const eventsStreamUrl = (invId: string) => `${API_BASE}/api/investigations/${invId}/events`;
