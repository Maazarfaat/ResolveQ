export interface SystemStatus {
  status: string;
  service: string;
  version: string;
  docker_available: boolean;
  sandbox_image: string;
  sandbox_image_ready: boolean;
  ai: {
    status: string;
    provider: string;
    model: string;
    ready: boolean;
    message: string;
    installed_models?: string[];
  };
  metrics: {
    total_investigations: number;
    diagnosed_incidents: number;
    verified_recoveries: number;
    prevented_unsafe_rollbacks: number;
    awaiting_approval: number;
  };
  ports: { backend: number; frontend: number };
}

export interface CommitInfo {
  commit_sha: string;
  short_sha: string;
  message: string;
  author: string;
  committed_at: string;
  tags: string[];
}

export interface RepositoryInfo {
  id: string;
  name: string;
  label?: string;
  description?: string;
  source_type: string;
  url_or_path: string;
  default_branch: string;
  head_commit: string | null;
  managed_deploy_commit: string | null;
  commit_count: number;
  commits: CommitInfo[];
  recommended_demos?: string[];
}

export interface DemoScenario {
  id: string;
  title: string;
  repo_slug: string;
  incident_description: string;
  expected_behavior: string;
  auto_evaluate_recovery: boolean;
  badge: string;
}

export interface Investigation {
  id: string;
  repository_id: string;
  repo_slug: string;
  title: string;
  incident_description: string;
  expected_behavior: string;
  observed_behavior: string | null;
  scenario_type: string;
  status: string;
  recovery_status: string;
  active_agent: string | null;
  current_action: string | null;
  current_commit_sha: string | null;
  branch: string;
  app_version: string | null;
  reproduced: boolean;
  reproduction_attempts: number;
  reproduction_failures: number;
  supported_hypothesis_id: string | null;
  diagnosis_summary: string | null;
  conflict_count: number;
  unresolved_conflicts: number;
  ai_provider: string;
  ai_model: string;
  ai_status: string;
  ai_warning: string | null;
  sandbox_container_id: string | null;
  sandbox_image: string | null;
  sandbox_status: string;
  error_message: string | null;
  progress: Record<string, string> | null;
  runtime_observations: Array<{ id: string; kind: string; source: string; severity: string; message: string; timestamp?: number }> | null;
  diff_summary: string | null;
  started_at: string | null;
  finished_at: string | null;
  active_duration_ms?: number | null;
  ai_inference_duration_ms?: number | null;
  approval_wait_started_at?: string | null;
  approval_wait_duration_ms?: number | null;
  recovery_verify_duration_ms?: number | null;
  verification_audit?: VerificationAudit | null;
  mode?: string;
  source_url?: string | null;
  repository_identifier?: string | null;
  repository_name?: string | null;
  repository_owner?: string | null;
  selected_branch?: string | null;
  commit_count?: number;
  repo_summary?: Record<string, unknown> | null;
  browser_map?: Record<string, unknown> | null;
  static_findings?: { tool?: string; total?: number; summary?: string; findings?: Array<Record<string, unknown>> } | null;
  analysis_scope?: string;
  scope_warning?: string | null;
  clarification_prompt?: string | null;
  created_at: string;
}

export interface FindingItem {
  id: string;
  investigation_id: string;
  title: string;
  source: string;
  severity: string;
  category: string;
  affected_target: string;
  affected_file: string | null;
  observed_behavior: string;
  expected_behavior: string;
  expected_provenance: string;
  functional_impact: string;
  reproduction_status: string;
  reproduction_count: number;
  reproduction_total: number;
  evidence_refs: string[];
  verification_status: string;
  test_count: number;
  created_at: string;
}

export interface GitHubInspectInfo {
  source_url: string;
  clone_url: string;
  repository_identifier: string;
  repository_owner: string;
  repository_name: string;
  accessible: boolean;
  default_branch: string;
  selected_branch: string;
  branches: string[];
  head_commit: string | null;
}

export interface VerificationAudit {
  evidence_integrity_ok: boolean;
  evidence_total: number;
  evidence_valid: number;
  tampered_or_missing: string[];
  duplicate_observations_filtered: number;
  unique_observations: number;
  inconsistent_probes: string[];
  non_logic_failures: string[];
  unresolved_conflict_count: number;
  has_material_unresolved_conflict: boolean;
  supported_hypothesis_codes: string[];
  relevance_warnings: string[];
  overlap_refinements: string[];
  blocks_recovery_approval: boolean;
}

export interface TimingBreakdown {
  active_duration_ms: number | null;
  ai_inference_duration_ms: number;
  approval_wait_duration_ms: number;
  recovery_verify_duration_ms: number;
  total_elapsed_ms: number | null;
  is_awaiting_approval: boolean;
}

export interface EvidenceMatrixCell {
  status: "SUPPORTING" | "CONTRADICTING" | "NEUTRAL" | "INCONCLUSIVE" | "NOT_EXECUTED";
  rationale: string;
  probe_id: string | null;
  probe_name: string | null;
  endpoint: string | null;
  http_method: string | null;
  http_status: number | null;
  outcome: string | null;
  request_payload: Record<string, unknown> | null;
  expected_summary: string | null;
  actual_summary: string | null;
  response_body: Record<string, unknown> | null;
  assertion_details: Array<{ check: string; expected?: unknown; actual?: unknown; passed: boolean }>;
  timestamp: string | null;
  evidence_id: string | null;
  evidence_ref: string | null;
  git_diff_excerpt: string;
}

export interface EvidenceMatrix {
  columns: Array<{
    probe_id: string;
    name: string;
    method: string;
    endpoint: string;
    http_status: number | null;
    outcome: string | null;
    phase: string;
  }>;
  rows: Array<{
    hypothesis_id: string;
    code: string;
    title: string;
    causal_claim: string;
    mechanism: string;
    status: string;
    evidence_score: number | null;
    cells: Record<string, EvidenceMatrixCell>;
  }>;
  score_disclaimer: string;
  is_legacy_matrix?: boolean;
}

export interface AgentExecution {
  id: string;
  agent_name: string;
  agent_role: string;
  status: string;
  model_used: string | null;
  used_real_llm: boolean;
  permitted_tools: string[];
  input_summary?: Record<string, unknown>;
  output_payload: Record<string, unknown>;
  decision_summary: string | null;
  evidence_references: string[];
  duration_ms: number;
  prompt_tokens: number;
  output_tokens: number;
  error_message: string | null;
  finished_at: string | null;
}

export interface EvidenceRef {
  ref: string;
  summary: string;
}

export interface Hypothesis {
  id: string;
  code: string;
  title: string;
  explanation: string;
  category: string;
  status: string;
  causal_claim?: string | null;
  predicted_behavior?: string | null;
  expected_supporting?: string[];
  expected_contradicting?: string[];
  supporting_evidence: EvidenceRef[];
  contradicting_evidence: EvidenceRef[];
  required_experiments: string[];
  evidence_score: number | null;
  score_method: string | null;
  decision_rationale: string | null;
  status_history: Array<{ from: string; to: string; rationale: string; timestamp: string }>;
}

export interface TestResult {
  id: string;
  candidate_id?: string | null;
  phase: string;
  probe_id: string;
  name: string;
  status: string;
  outcome?: string | null;
  commit_sha: string | null;
  http_method: string;
  endpoint: string;
  http_status: number | null;
  request_payload: Record<string, unknown> | null;
  expected_summary: string;
  actual_summary: string;
  response_body: Record<string, unknown> | null;
  assertion_details: Array<{ check: string; expected?: unknown; actual?: unknown; passed: boolean }>;
  duration_ms: number;
  created_at: string;
}

export interface EvidenceItem {
  id: string;
  phase: string;
  kind: string;
  title: string;
  source: string;
  rel_path: string;
  media_type: string;
  size_bytes: number;
  sha256: string;
  integrity?: { valid: boolean; reason: string; actual_sha256: string | null };
  created_at: string;
}

export interface ConflictItem {
  id: string;
  conflict_type: string;
  title: string;
  description: string;
  evidence_refs: string[];
  hypothesis_id: string | null;
  impact: string;
  reexecution_requested: string | null;
  reexecution_count: number;
  resolution_status: string;
  final_decision: string | null;
  scope?: string;
  candidate_id?: string | null;
  candidate_commit_sha?: string | null;
  created_at: string;
}

export interface MatrixRow {
  probe_id: string;
  name: string;
  before_status: string;
  after_status: string;
  before_summary: string;
  after_summary: string;
  before_http: number | null;
  after_http: number | null;
  outcome: string;
}

export interface RecoveryCandidate {
  id: string;
  current_commit_sha: string;
  candidate_commit_sha: string;
  candidate_short_sha: string;
  candidate_tag: string | null;
  candidate_message: string;
  status: string;
  diff_summary: string | null;
  repro_fixed: boolean;
  health_ok: boolean;
  regression_passed: number;
  regression_failed: number;
  regression_total: number;
  new_regressions: Array<{ probe_id: string; name: string; detail: string }>;
  comparison_matrix: MatrixRow[];
  evidence_digest: string | null;
  verification_summary: string | null;
  block_reason: string | null;
  eligible_for_approval: boolean;
  independent_regression_count?: number;
  missing_coverage?: string[];
  verified_at: string | null;
}

export interface RecoveryApproval {
  id: string;
  candidate_id: string;
  bound_commit_sha: string;
  bound_current_commit_sha?: string | null;
  bound_evidence_digest: string;
  decision: string;
  approver_name: string;
  comment: string | null;
  is_valid: boolean;
  invalidated_reason: string | null;
  decided_at: string;
}

export interface RecoveryResult {
  id: string;
  candidate_id: string;
  status: string;
  previous_commit_sha: string | null;
  restored_commit_sha: string | null;
  deploy_path: string | null;
  post_health_ok: boolean;
  post_repro_fixed: boolean;
  post_regression_passed: number;
  post_regression_total: number;
  deployment_before_sha?: string | null;
  deployment_after_sha?: string | null;
  restored_on_failure?: boolean;
  summary: string;
  executed_at: string;
}

export interface AuditEvent {
  id: string;
  source: string;
  level: string;
  event_type: string;
  message: string;
  details?: Record<string, unknown>;
  timestamp: string;
}

export interface TestPlanProbe {
  probe_id: string;
  name?: string;
  role: string;
  method?: string;
  path: string;
  query?: Record<string, unknown>;
  payload?: Record<string, unknown> | null;
  expected_status?: number[];
  assertions?: Array<{ field: string; op: string; value?: unknown; tolerance?: number }>;
  provenance: string;
  planner_source?: string;
  rationale: string;
}

export interface TestPlan {
  summary?: string;
  used_llm?: boolean;
  planner_source?: string;
  llm_attempts?: number;
  llm_error?: string | null;
  ai_unavailable?: boolean;
  needs_clarification?: boolean;
  clarification_prompt?: string | null;
  discovered_operations?: Array<{ method: string; path: string; summary?: string }>;
  rejected_probes?: Array<{ probe: string; reason: string }>;
  extracted_expectations?: {
    user_expected_text?: string;
    extracted_expected_behavior?: string;
    expectation_provenance?: string;
    has_explicit_expectation?: boolean;
  };
  probes?: TestPlanProbe[];
}

export interface InvestigationBundle {
  investigation: Investigation;
  agents: AgentExecution[];
  hypotheses: Hypothesis[];
  test_results: TestResult[];
  evidence: EvidenceItem[];
  conflicts: ConflictItem[];
  recovery_candidates: RecoveryCandidate[];
  recovery_approvals: RecoveryApproval[];
  recovery_results: RecoveryResult[];
  audit_events: AuditEvent[];
  findings?: FindingItem[];
  evidence_matrix?: EvidenceMatrix;
  timing_breakdown?: TimingBreakdown;
  stage_timings?: Record<string, number> | null;
  repository_commits?: CommitInfo[];
  test_plan?: TestPlan | null;
  managed_deployment?: { folder: string; exists: boolean; head_commit: string | null; isolated: boolean } | null;
  insights?: ReportInsights;
}

export interface DefectGroup {
  defect_id: string;
  title: string;
  route: string;
  method: string;
  http_status: number | null;
  category: string;
  severity: string;
  affected_file: string | null;
  root_cause_status: string | null;
  expected_behavior: string;
  observed_behavior: string;
  functional_impact: string;
  supporting_findings: Array<{ title: string; observed_behavior: string; source: string }>;
  evidence_refs: string[];
  sources: string[];
}

export interface ApiVisualComparison {
  probe_id: string;
  name: string;
  method: string;
  endpoint: string;
  request_payload: Record<string, unknown>;
  before_status: string | null;
  before_http: number | null;
  before_summary: string | null;
  before_body: Record<string, unknown>;
  candidate_status: string | null;
  candidate_http: number | null;
  candidate_body: Record<string, unknown>;
  post_status: string | null;
  post_http: number | null;
  post_body: Record<string, unknown>;
  fields: Array<{
    field: string;
    expected: unknown;
    actual: unknown;
    candidate: unknown;
    restored: unknown;
    mismatch: boolean;
    corrected: boolean;
  }>;
  numeric_bars: Array<{
    field: string;
    label: string;
    expected: number | null;
    actual: number | null;
    restored: number | null;
    is_restored_verified: boolean;
  }>;
  has_exec_recovery: boolean;
  plain_explanation: string;
  is_business_logic_mismatch: boolean;
}

export interface SourceCodeEvidenceEntry {
  candidate_id: string;
  candidate_short_sha: string;
  candidate_tag: string;
  current_short_sha: string;
  status: string;
  is_restored: boolean;
  certainty: string;
  verified_file_hint: string | null;
  files: Array<{
    file: string;
    note?: string;
    truncated?: boolean;
    removed_count: number;
    added_count: number;
    rows: Array<{
      kind: "context" | "removed" | "restored";
      cand_line: number | null;
      cand_code: string;
      curr_line: number | null;
      curr_code: string;
    }>;
  }>;
}

export interface AiGrounding {
  has_conflicts: boolean;
  notes: Array<{
    agent_name: string;
    classification: string;
    issue: string;
    deterministic_replacement: string;
    original_llm_text: string;
  }>;
  diagnosis_overridden: boolean;
  authoritative_diagnosis: string;
  original_diagnosis: string | null;
}

export interface PhaseMetrics {
  initial: {
    commit_sha: string | null;
    unique_checks: number;
    total_executions: number;
    passed_executions: number;
    failed_executions: number;
    failed_unique_checks: number;
    automation_errors: number;
    unique_confirmed_defects: number;
    supporting_findings: number;
    reproduction_attempts: number;
    reproduction_failures: number;
    reproduced: boolean;
  };
  candidate_executions: number;
  post_recovery: {
    status: string;
    is_successful: boolean;
    previous_commit_sha: string | null;
    restored_commit_sha: string | null;
    health_ok: boolean;
    repro_fixed: boolean;
    checks_passed: number;
    checks_total: number;
    evidence_valid: number;
    evidence_total: number;
    approval_status: string;
    approver_name: string | null;
    executed_at: string | null;
    summary: string;
  } | null;
  has_successful_recovery: boolean;
}

export interface ReportInsights {
  defect_summary: {
    unique_defects: DefectGroup[];
    unique_defect_count: number;
    supporting_finding_count: number;
    grouped_duplicates_collapsed: number;
  };
  api_comparisons: ApiVisualComparison[];
  source_evidence: SourceCodeEvidenceEntry[];
  ai_grounding: AiGrounding;
  phase_metrics: PhaseMetrics;
}

export interface CustomProbeInputPayload {
  name?: string;
  method: string;
  path: string;
  query?: Record<string, unknown>;
  payload?: Record<string, unknown>;
  expected_status: number;
  expected_response?: Record<string, unknown>;
}
