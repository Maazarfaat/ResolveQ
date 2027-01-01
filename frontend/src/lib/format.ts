/**
 * Human-readable presentation labels & formatters for ResolveQ.
 * Raw backend enum values and technical identifiers are preserved in tooltips/expandable details.
 */

export const STATUS_LABELS: Record<string, string> = {
  QUEUED: "Queued",
  INITIALIZING_SANDBOX: "Preparing sandbox",
  REPRODUCING: "Reproducing issue",
  HYPOTHESIZING: "Forming hypotheses",
  EXPERIMENTING: "Running tests",
  VERIFYING: "Verifying evidence",
  EVALUATING_RECOVERY: "Testing recovery",
  AWAITING_APPROVAL: "Approval required",
  ROLLBACK_IN_PROGRESS: "Applying recovery",
  COMPLETED: "Completed",
  NEEDS_CLARIFICATION: "Needs clarification",
  HUMAN_INTERVENTION_REQUIRED: "Human review required",
  FAILED: "Failed",
  CANCELLED: "Cancelled",
  UNAVAILABLE: "AI unavailable",

  NOT_REQUIRED: "Not required",
  INSUFFICIENT_EVIDENCE: "Insufficient evidence",
  RECOVERY_UNSUPPORTED: "Recovery unsupported",
  NO_SAFE_CANDIDATE: "No safe candidate",
  CANDIDATE_FOUND: "Candidate found",
  VERIFIED: "Verified",
  APPROVED: "Approved",
  REJECTED: "Rejected",
  ROLLBACK_SUCCESSFUL: "Recovery successful",
  ROLLBACK_BLOCKED: "Recovery blocked because required checks failed",
  ALREADY_AT_TARGET: "Already at target",
  INSUFFICIENT_REGRESSION_COVERAGE: "Insufficient coverage",
  INSUFFICIENT_INVESTIGATION_COVERAGE: "Some requirements could not be fully verified",
  POST_RECOVERY_FAILED: "Post-recovery failed",

  PROPOSED: "Proposed",
  PENDING: "Pending",
  TESTING: "Testing",
  RUNNING: "Running",
  SUPPORTED: "Supported",
  INCONCLUSIVE: "Inconclusive",
  CONFLICTING: "Conflicting",
  DEGRADED: "Fallback used",

  SUPPORTING: "Supporting",
  CONTRADICTING: "Contradicting",
  NEUTRAL: "Neutral",
  NOT_EXECUTED: "Not run",

  PASS: "Passed",
  FAIL: "Failed",
  ASSERTION_FAILED: "Assertion failed",
  ENDPOINT_NOT_FOUND: "Endpoint not found",
  CONNECTION_ERROR: "Connection error",
  TIMEOUT: "Timed out",
  INVALID_RESPONSE: "Invalid response",
  UNSUPPORTED: "Unsupported",
  FIXED: "Fixed",
  STABLE_PASS: "Passed",
  REGRESSION: "New failure",
  STILL_FAILING: "Still failing",
  MISSING: "Missing",

  OPEN: "Open",
  RESOLVED: "Resolved",
  ESCALATED_TO_HUMAN: "Escalated to review",

  REAL_OLLAMA_ACTIVE: "AI online",
  READY: "Ready",
  CLEANED: "Sandbox cleaned",
  CLEANED_UP: "Sandbox closed",
  FAILED_CLEANED: "Failed (cleaned)",
  SKIPPED: "Skipped",
  NOT_STARTED: "Not started",

  SANDBOX_RESTRICTION: "Sandbox restriction",
  EXPECTED_BEHAVIOUR: "Expected behaviour",
  CRITICAL: "Critical",
  HIGH: "High",
  MEDIUM: "Medium",
  LOW: "Low",
};

export function humanStatus(value: string | null | undefined): string {
  if (!value) return "Pending";
  const key = value.toUpperCase();
  return STATUS_LABELS[key] || value.replace(/_/g, " ").toLowerCase().replace(/^\w/, (c) => c.toUpperCase());
}

export function statusTone(value: string | null | undefined): "good" | "bad" | "active" | "muted" {
  const key = (value || "").toUpperCase();
  if (
    [
      "SUPPORTED",
      "PASS",
      "FIXED",
      "STABLE_PASS",
      "ROLLBACK_SUCCESSFUL",
      "COMPLETED",
      "RESOLVED",
      "APPROVED",
      "READY",
      "REAL_OLLAMA_ACTIVE",
      "VERIFIED",
    ].includes(key)
  ) {
    return "good";
  }
  if (
    [
      "REJECTED",
      "FAIL",
      "REGRESSION",
      "ROLLBACK_BLOCKED",
      "FAILED",
      "POST_RECOVERY_FAILED",
      "CRITICAL",
      "STILL_FAILING",
    ].includes(key)
  ) {
    return "bad";
  }
  if (
    [
      "CONFLICTING",
      "NEEDS_CLARIFICATION",
      "AWAITING_APPROVAL",
      "INSUFFICIENT_REGRESSION_COVERAGE",
      "INSUFFICIENT_EVIDENCE",
      "NO_SAFE_CANDIDATE",
      "RECOVERY_UNSUPPORTED",
      "ALREADY_AT_TARGET",
      "HUMAN_INTERVENTION_REQUIRED",
      "ESCALATED_TO_HUMAN",
      "DEGRADED",
      "UNAVAILABLE",
      "HIGH",
      "REPRODUCING",
      "HYPOTHESIZING",
      "EXPERIMENTING",
      "VERIFYING",
      "EVALUATING_RECOVERY",
      "INITIALIZING_SANDBOX",
      "TESTING",
      "RUNNING",
      "ROLLBACK_IN_PROGRESS",
      "QUEUED",
    ].includes(key)
  ) {
    return "active";
  }
  return "muted";
}

export const AGENT_LABELS: Record<string, string> = {
  reproduction_agent: "Reproduction Agent",
  hypothesis_agent: "Hypothesis Agent",
  experiment_agent: "Experiment Agent",
  verification_agent: "Verification Agent",
  recovery_agent: "Recovery Agent",
};

export function humanAgent(name: string | null | undefined): string {
  if (!name) return "Pipeline";
  return AGENT_LABELS[name] || name.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

export const CONFLICT_LABELS: Record<string, string> = {
  LOG_VS_TRACE_CONTRADICTION: "Log and Trace Mismatch",
  HEALTH_VS_FUNCTIONAL_FAILURE: "Healthy Status vs Failed Checks",
  HYPOTHESIS_VS_PROBE_CONTRADICTION: "Hypothesis Contradicted by Tests",
  FLAKY_REPRODUCTION: "Inconsistent Test Results",
  FIX_VS_REGRESSION_CONFLICT: "Recovery Introduces New Failures",
};

export function humanConflict(code: string): string {
  return CONFLICT_LABELS[code] || code.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

export const PROBE_LABELS: Record<string, string> = {
  health_check: "Application Health Check",
  version_check: "Running Version Check",
  catalog_db_check: "Catalog & Database Read",
  diagnostics_log_check: "Runtime Diagnostics Check",
  price_no_discount: "Standard Price Calculation",
  price_save10_repro: "SAVE10 Discount Calculation",
  checkout_save10_repro: "SAVE10 Checkout Flow",
  price_save20_check: "SAVE20 Discount Calculation",
  checkout_no_discount: "Standard Checkout Flow",
  qty_negative_regression: "Negative Quantity Validation",
  qty_zero_regression: "Zero Quantity Validation",
  unknown_product_check: "Unknown Product Handling",
};

export function humanProbe(probeId: string, fallbackName?: string): string {
  return PROBE_LABELS[probeId] || fallbackName || probeId.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

export function formatDuration(ms: number | null | undefined, allowUnavailable = false): string {
  if (ms === null || ms === undefined || Number.isNaN(ms)) return allowUnavailable ? "Timing unavailable" : "—";
  if (ms === 0 && allowUnavailable) return "Timing unavailable";
  if (ms < 1000) return `${Math.round(ms)}ms`;
  const s = ms / 1000;
  if (s < 60) return `${s.toFixed(1)}s`;
  const m = Math.floor(s / 60);
  const rem = Math.round(s % 60);
  return `${m}m ${rem}s`;
}

export function formatDate(iso: string | null | undefined): string {
  if (!iso) return "—";
  try {
    return new Date(iso).toLocaleString(undefined, {
      month: "short",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return iso;
  }
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export function shortId(id: string | null | undefined): string {
  return id ? id.slice(0, 7) : "—";
}

export function humanRepo(slug: string): string {
  if (slug === "shop-stable-rollback") return "Demo Storefront (Stable History)";
  if (slug === "shop-unsafe-candidate") return "Demo Storefront (Regression Candidate)";
  if (slug === "shipping-fee-app") return "ParcelRate Shipping Service";
  if (slug === "hotel-booking-app") return "Hotel Booking Service";
  if (slug === "inventory-manager-app") return "Inventory Manager Service";
  return slug;
}

export const DEMO_DISPLAY: Record<string, { title: string; subtitle: string; badge: string }> = {
  demo_1_diagnosis: {
    title: "Root Cause Investigation",
    subtitle: "Reproduce a checkout pricing defect and narrow competing explanations using tests.",
    badge: "Controlled demo",
  },
  demo_2_conflict: {
    title: "Conflicting Evidence",
    subtitle: "Investigate a pricing discrepancy accompanied by alarming diagnostic log messages.",
    badge: "Controlled demo",
  },
  demo_3_safe_rollback: {
    title: "Verified Recovery",
    subtitle: "Evaluate an earlier version in an isolated sandbox before deciding on recovery.",
    badge: "Controlled demo",
  },
  demo_4_unsafe_block: {
    title: "Unsafe Recovery Prevention",
    subtitle: "Run full regression checks on a candidate revision before permitting rollback.",
    badge: "Controlled demo",
  },
};
