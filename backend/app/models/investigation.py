"""ResolveQ ORM Models — all 13 required investigation & recovery entities."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


class InvestigationStatus:
    QUEUED = "QUEUED"
    INITIALIZING_SANDBOX = "INITIALIZING_SANDBOX"
    REPRODUCING = "REPRODUCING"
    HYPOTHESIZING = "HYPOTHESIZING"
    EXPERIMENTING = "EXPERIMENTING"
    VERIFYING = "VERIFYING"
    EVALUATING_RECOVERY = "EVALUATING_RECOVERY"
    AWAITING_APPROVAL = "AWAITING_APPROVAL"
    ROLLBACK_IN_PROGRESS = "ROLLBACK_IN_PROGRESS"
    COMPLETED = "COMPLETED"
    NEEDS_CLARIFICATION = "NEEDS_CLARIFICATION"
    HUMAN_INTERVENTION_REQUIRED = "HUMAN_INTERVENTION_REQUIRED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"

    TERMINAL = {COMPLETED, NEEDS_CLARIFICATION, HUMAN_INTERVENTION_REQUIRED, FAILED, CANCELLED}


class RecoveryStatus:
    NOT_REQUIRED = "NOT_REQUIRED"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
    RECOVERY_UNSUPPORTED = "RECOVERY_UNSUPPORTED"
    NO_SAFE_CANDIDATE = "NO_SAFE_CANDIDATE"
    CANDIDATE_FOUND = "CANDIDATE_FOUND"
    VERIFYING = "VERIFYING"
    VERIFIED = "VERIFIED"
    AWAITING_APPROVAL = "AWAITING_APPROVAL"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    ROLLBACK_SUCCESSFUL = "ROLLBACK_SUCCESSFUL"
    ROLLBACK_BLOCKED = "ROLLBACK_BLOCKED"
    ALREADY_AT_TARGET = "ALREADY_AT_TARGET"
    INSUFFICIENT_REGRESSION_COVERAGE = "INSUFFICIENT_REGRESSION_COVERAGE"
    POST_RECOVERY_FAILED = "POST_RECOVERY_FAILED"
    HUMAN_INTERVENTION_REQUIRED = "HUMAN_INTERVENTION_REQUIRED"


class UserAccount(Base):
    __tablename__ = "user_accounts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    username: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(256), nullable=False)
    role: Mapped[str] = mapped_column(String(20), default="user", nullable=False)  # "user" | "admin"
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class Repository(Base):
    __tablename__ = "repositories"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    source_type: Mapped[str] = mapped_column(String(30), default="demo_local", nullable=False)
    url_or_path: Mapped[str] = mapped_column(String(500), nullable=False)
    default_branch: Mapped[str] = mapped_column(String(100), default="main")
    detected_framework: Mapped[str | None] = mapped_column(String(60), nullable=True)
    detected_language: Mapped[str | None] = mapped_column(String(40), nullable=True)
    is_approved: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class ApplicationVersion(Base):
    __tablename__ = "application_versions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    repository_id: Mapped[str] = mapped_column(String(36), ForeignKey("repositories.id"), nullable=False)
    commit_sha: Mapped[str] = mapped_column(String(40), nullable=False)
    short_sha: Mapped[str] = mapped_column(String(12), nullable=False)
    tag: Mapped[str | None] = mapped_column(String(60), nullable=True)
    version_label: Mapped[str] = mapped_column(String(100), default="unknown")
    commit_message: Mapped[str] = mapped_column(Text, default="")
    author: Mapped[str] = mapped_column(String(120), default="")
    committed_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class Investigation(Base):
    __tablename__ = "investigations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    repository_id: Mapped[str] = mapped_column(String(36), ForeignKey("repositories.id"), nullable=False)
    repo_slug: Mapped[str] = mapped_column(String(120), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    incident_description: Mapped[str] = mapped_column(Text, nullable=False)
    expected_behavior: Mapped[str] = mapped_column(Text, nullable=False)
    observed_behavior: Mapped[str | None] = mapped_column(Text, nullable=True)
    scenario_type: Mapped[str] = mapped_column(String(50), default="custom")
    status: Mapped[str] = mapped_column(String(40), default=InvestigationStatus.QUEUED, nullable=False)
    recovery_status: Mapped[str] = mapped_column(String(40), default=RecoveryStatus.NOT_REQUIRED, nullable=False)
    active_agent: Mapped[str | None] = mapped_column(String(60), nullable=True)
    current_action: Mapped[str | None] = mapped_column(String(250), nullable=True)

    current_commit_sha: Mapped[str | None] = mapped_column(String(40), nullable=True)
    branch: Mapped[str] = mapped_column(String(100), default="main")
    app_version: Mapped[str | None] = mapped_column(String(60), nullable=True)

    reproduced: Mapped[bool] = mapped_column(Boolean, default=False)
    reproduction_attempts: Mapped[int] = mapped_column(Integer, default=0)
    reproduction_failures: Mapped[int] = mapped_column(Integer, default=0)

    supported_hypothesis_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    diagnosis_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    conflict_count: Mapped[int] = mapped_column(Integer, default=0)
    unresolved_conflicts: Mapped[int] = mapped_column(Integer, default=0)

    ai_provider: Mapped[str] = mapped_column(String(40), default="ollama")
    ai_model: Mapped[str] = mapped_column(String(100), default="qwen2.5-coder:3b")
    ai_status: Mapped[str] = mapped_column(String(30), default="PENDING")
    ai_warning: Mapped[str | None] = mapped_column(Text, nullable=True)

    sandbox_container_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    sandbox_image: Mapped[str | None] = mapped_column(String(120), nullable=True)
    sandbox_status: Mapped[str] = mapped_column(String(30), default="NOT_STARTED")

    cancellation_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    progress: Mapped[dict | None] = mapped_column(JSON, default=dict)
    runtime_observations: Mapped[list | None] = mapped_column(JSON, default=list)
    diff_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    auto_evaluate_recovery: Mapped[bool] = mapped_column(Boolean, default=True)
    probe_focus: Mapped[str] = mapped_column(String(60), default="auto")
    profile_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    discovered_routes: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    custom_probe_spec: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    max_recovery_candidates: Mapped[int] = mapped_column(Integer, default=5)

    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Phase 6E separated timing metrics & Phase 6C independent verification audit
    active_duration_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    ai_inference_duration_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    approval_wait_started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    approval_wait_duration_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    recovery_verify_duration_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    verification_audit: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # Iteration 1 — Autonomous GitHub & Repository Analysis fields
    mode: Mapped[str] = mapped_column(String(30), default="report_incident")
    source_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    repository_identifier: Mapped[str | None] = mapped_column(String(200), nullable=True)
    repository_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    repository_owner: Mapped[str | None] = mapped_column(String(120), nullable=True)
    selected_branch: Mapped[str | None] = mapped_column(String(120), nullable=True)
    commit_count: Mapped[int] = mapped_column(Integer, default=0)
    repo_summary: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    browser_map: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    static_findings: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    analysis_scope: Mapped[str] = mapped_column(String(40), default="full")
    scope_warning: Mapped[str | None] = mapped_column(Text, nullable=True)
    clarification_prompt: Mapped[str | None] = mapped_column(Text, nullable=True)
    owner_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class AgentExecution(Base):
    __tablename__ = "agent_executions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    investigation_id: Mapped[str] = mapped_column(String(36), ForeignKey("investigations.id"), nullable=False)
    agent_name: Mapped[str] = mapped_column(String(60), nullable=False)
    agent_role: Mapped[str] = mapped_column(String(120), nullable=False)
    status: Mapped[str] = mapped_column(String(30), default="PENDING")
    model_used: Mapped[str | None] = mapped_column(String(100), nullable=True)
    used_real_llm: Mapped[bool] = mapped_column(Boolean, default=False)
    permitted_tools: Mapped[list | None] = mapped_column(JSON, default=list)
    input_summary: Mapped[dict | None] = mapped_column(JSON, default=dict)
    output_payload: Mapped[dict | None] = mapped_column(JSON, default=dict)
    decision_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    evidence_references: Mapped[list | None] = mapped_column(JSON, default=list)
    duration_ms: Mapped[float] = mapped_column(Float, default=0.0)
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class Hypothesis(Base):
    __tablename__ = "hypotheses"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    investigation_id: Mapped[str] = mapped_column(String(36), ForeignKey("investigations.id"), nullable=False)
    code: Mapped[str] = mapped_column(String(20), nullable=False)
    title: Mapped[str] = mapped_column(String(220), nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(String(60), default="logic")
    status: Mapped[str] = mapped_column(String(30), default="PROPOSED")
    # Phase 6A/6B explicit causal claim & hypothesis-vs-evidence matrix fields
    causal_claim: Mapped[str | None] = mapped_column(Text, nullable=True)
    predicted_behavior: Mapped[str | None] = mapped_column(Text, nullable=True)
    expected_supporting: Mapped[list | None] = mapped_column(JSON, default=list)
    expected_contradicting: Mapped[list | None] = mapped_column(JSON, default=list)
    evidence_matrix_row: Mapped[dict | None] = mapped_column(JSON, default=dict)
    supporting_evidence: Mapped[list | None] = mapped_column(JSON, default=list)
    contradicting_evidence: Mapped[list | None] = mapped_column(JSON, default=list)
    required_experiments: Mapped[list | None] = mapped_column(JSON, default=list)
    experiment_outcomes: Mapped[list | None] = mapped_column(JSON, default=list)
    evidence_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    score_method: Mapped[str | None] = mapped_column(Text, nullable=True)
    decision_rationale: Mapped[str | None] = mapped_column(Text, nullable=True)
    status_history: Mapped[list | None] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)


class Experiment(Base):
    __tablename__ = "experiments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    investigation_id: Mapped[str] = mapped_column(String(36), ForeignKey("investigations.id"), nullable=False)
    hypothesis_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("hypotheses.id"), nullable=True)
    probe_id: Mapped[str] = mapped_column(String(80), nullable=False)
    name: Mapped[str] = mapped_column(String(180), nullable=False)
    experiment_type: Mapped[str] = mapped_column(String(40), default="api_probe")
    target_endpoint: Mapped[str] = mapped_column(String(200), default="")
    purpose: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(30), default="PENDING")
    attempt_number: Mapped[int] = mapped_column(Integer, default=1)
    is_reexecution: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class TestResult(Base):
    __tablename__ = "test_results"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    investigation_id: Mapped[str] = mapped_column(String(36), ForeignKey("investigations.id"), nullable=False)
    experiment_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("experiments.id"), nullable=True)
    candidate_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("recovery_candidates.id"), nullable=True)
    phase: Mapped[str] = mapped_column(String(40), default="experiment")
    probe_id: Mapped[str] = mapped_column(String(80), nullable=False)
    name: Mapped[str] = mapped_column(String(180), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    outcome: Mapped[str | None] = mapped_column(String(40), nullable=True)
    commit_sha: Mapped[str | None] = mapped_column(String(40), nullable=True)
    http_method: Mapped[str] = mapped_column(String(10), default="GET")
    endpoint: Mapped[str] = mapped_column(String(200), default="/health")
    http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    request_payload: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    expected_summary: Mapped[str] = mapped_column(Text, default="")
    actual_summary: Mapped[str] = mapped_column(Text, default="")
    response_body: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    assertion_details: Mapped[list | None] = mapped_column(JSON, default=list)
    duration_ms: Mapped[float] = mapped_column(Float, default=0.0)
    evidence_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class Evidence(Base):
    __tablename__ = "evidence"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    investigation_id: Mapped[str] = mapped_column(String(36), ForeignKey("investigations.id"), nullable=False)
    phase: Mapped[str] = mapped_column(String(40), default="investigation")
    kind: Mapped[str] = mapped_column(String(60), nullable=False)
    title: Mapped[str] = mapped_column(String(220), nullable=False)
    source: Mapped[str] = mapped_column(String(80), nullable=False)
    rel_path: Mapped[str] = mapped_column(String(400), nullable=False)
    media_type: Mapped[str] = mapped_column(String(80), default="application/json")
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    metadata_json: Mapped[dict | None] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class Conflict(Base):
    __tablename__ = "conflicts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    investigation_id: Mapped[str] = mapped_column(String(36), ForeignKey("investigations.id"), nullable=False)
    conflict_type: Mapped[str] = mapped_column(String(80), nullable=False)
    title: Mapped[str] = mapped_column(String(220), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_refs: Mapped[list | None] = mapped_column(JSON, default=list)
    hypothesis_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("hypotheses.id"), nullable=True)
    impact: Mapped[str] = mapped_column(String(30), default="HIGH")
    reexecution_requested: Mapped[str | None] = mapped_column(String(120), nullable=True)
    reexecution_count: Mapped[int] = mapped_column(Integer, default=0)
    resolution_status: Mapped[str] = mapped_column(String(40), default="OPEN")
    final_decision: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Candidate-specific scoping (INVESTIGATION vs CANDIDATE; unknown/missing scope fails closed)
    scope: Mapped[str] = mapped_column(String(30), default="INVESTIGATION", nullable=False)
    candidate_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("recovery_candidates.id"), nullable=True)
    candidate_commit_sha: Mapped[str | None] = mapped_column(String(40), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class RecoveryCandidate(Base):
    __tablename__ = "recovery_candidates"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    investigation_id: Mapped[str] = mapped_column(String(36), ForeignKey("investigations.id"), nullable=False)
    current_commit_sha: Mapped[str] = mapped_column(String(40), nullable=False)
    candidate_commit_sha: Mapped[str] = mapped_column(String(40), nullable=False)
    candidate_short_sha: Mapped[str] = mapped_column(String(12), nullable=False)
    candidate_tag: Mapped[str | None] = mapped_column(String(60), nullable=True)
    candidate_message: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(40), default=RecoveryStatus.CANDIDATE_FOUND)
    diff_summary: Mapped[str | None] = mapped_column(Text, nullable=True)

    repro_fixed: Mapped[bool] = mapped_column(Boolean, default=False)
    health_ok: Mapped[bool] = mapped_column(Boolean, default=False)
    regression_passed: Mapped[int] = mapped_column(Integer, default=0)
    regression_failed: Mapped[int] = mapped_column(Integer, default=0)
    regression_total: Mapped[int] = mapped_column(Integer, default=0)
    new_regressions: Mapped[list | None] = mapped_column(JSON, default=list)
    comparison_matrix: Mapped[list | None] = mapped_column(JSON, default=list)
    evidence_digest: Mapped[str | None] = mapped_column(String(64), nullable=True)
    verification_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    block_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    eligible_for_approval: Mapped[bool] = mapped_column(Boolean, default=False)
    # Phase 6D explicit regression coverage fields
    independent_regression_count: Mapped[int] = mapped_column(Integer, default=0)
    missing_coverage: Mapped[list | None] = mapped_column(JSON, default=list)

    verified_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class RecoveryApproval(Base):
    __tablename__ = "recovery_approvals"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    investigation_id: Mapped[str] = mapped_column(String(36), ForeignKey("investigations.id"), nullable=False)
    candidate_id: Mapped[str] = mapped_column(String(36), ForeignKey("recovery_candidates.id"), nullable=False)
    bound_commit_sha: Mapped[str] = mapped_column(String(40), nullable=False)
    bound_current_commit_sha: Mapped[str | None] = mapped_column(String(40), nullable=True)
    bound_evidence_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    decision: Mapped[str] = mapped_column(String(20), nullable=False)
    approver_name: Mapped[str] = mapped_column(String(120), default="human-operator")
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_valid: Mapped[bool] = mapped_column(Boolean, default=True)
    invalidated_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    decided_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class RecoveryResult(Base):
    __tablename__ = "recovery_results"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    investigation_id: Mapped[str] = mapped_column(String(36), ForeignKey("investigations.id"), nullable=False)
    candidate_id: Mapped[str] = mapped_column(String(36), ForeignKey("recovery_candidates.id"), nullable=False)
    approval_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("recovery_approvals.id"), nullable=True)
    status: Mapped[str] = mapped_column(String(40), nullable=False)
    previous_commit_sha: Mapped[str | None] = mapped_column(String(40), nullable=True)
    restored_commit_sha: Mapped[str | None] = mapped_column(String(40), nullable=True)
    deploy_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    post_health_ok: Mapped[bool] = mapped_column(Boolean, default=False)
    post_repro_fixed: Mapped[bool] = mapped_column(Boolean, default=False)
    post_regression_passed: Mapped[int] = mapped_column(Integer, default=0)
    post_regression_total: Mapped[int] = mapped_column(Integer, default=0)
    deployment_before_sha: Mapped[str | None] = mapped_column(String(40), nullable=True)
    deployment_after_sha: Mapped[str | None] = mapped_column(String(40), nullable=True)
    restored_on_failure: Mapped[bool] = mapped_column(Boolean, default=False)
    summary: Mapped[str] = mapped_column(Text, default="")
    verification_details: Mapped[dict | None] = mapped_column(JSON, default=dict)
    executed_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class AuditEvent(Base):
    __tablename__ = "audit_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    investigation_id: Mapped[str] = mapped_column(String(36), ForeignKey("investigations.id"), nullable=False)
    source: Mapped[str] = mapped_column(String(60), nullable=False)
    level: Mapped[str] = mapped_column(String(20), default="INFO")
    event_type: Mapped[str] = mapped_column(String(60), default="log")
    message: Mapped[str] = mapped_column(Text, nullable=False)
    details: Mapped[dict | None] = mapped_column(JSON, default=dict)
    timestamp: Mapped[datetime] = mapped_column(DateTime, default=_now)


class Finding(Base):
    """Unified investigation finding across browser discovery, functional tests, API probes, static scan, and agents."""
    __tablename__ = "findings"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    investigation_id: Mapped[str] = mapped_column(String(36), ForeignKey("investigations.id"), nullable=False)
    title: Mapped[str] = mapped_column(String(250), nullable=False)
    source: Mapped[str] = mapped_column(String(50), nullable=False)
    severity: Mapped[str] = mapped_column(String(20), default="medium")
    category: Mapped[str] = mapped_column(String(60), default="functional")
    affected_target: Mapped[str] = mapped_column(String(300), default="/")
    affected_file: Mapped[str | None] = mapped_column(String(300), nullable=True)
    observed_behavior: Mapped[str] = mapped_column(Text, default="")
    expected_behavior: Mapped[str] = mapped_column(Text, default="")
    expected_provenance: Mapped[str] = mapped_column(String(60), default="runtime_observation")
    functional_impact: Mapped[str] = mapped_column(String(200), default="Review recommended")
    reproduction_status: Mapped[str] = mapped_column(String(40), default="inconclusive")
    reproduction_count: Mapped[int] = mapped_column(Integer, default=1)
    reproduction_total: Mapped[int] = mapped_column(Integer, default=1)
    evidence_refs: Mapped[list | None] = mapped_column(JSON, default=list)
    verification_status: Mapped[str] = mapped_column(String(40), default="unverified")
    root_cause_status: Mapped[str | None] = mapped_column(String(40), nullable=True)
    signature: Mapped[str | None] = mapped_column(String(400), nullable=True)
    test_count: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
