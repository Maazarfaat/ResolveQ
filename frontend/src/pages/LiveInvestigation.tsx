import React, { useEffect, useState } from "react";
import {
  ArrowRight,
  CheckCircle2,
  Clock,
  Download,
  FileCheck2,
  FileText,
  FlaskConical,
  Loader2,
  Play,
  Plus,
  Search,
  StopCircle,
} from "lucide-react";
import { AGENT_DEFS, AgentGraph } from "../components/AgentGraph";
import { Badge } from "../components/Badge";
import { InvestigationReplay } from "../components/InvestigationReplay";
import { Empty, Reveal } from "../components/ui";
import { reportHtmlUrl } from "../lib/api";
import { formatDuration, humanAgent, humanRepo, humanStatus, shortId } from "../lib/format";
import type { InvestigationBundle } from "../lib/types";

interface Props {
  bundle: InvestigationBundle | undefined;
  initialReplay?: boolean;
  onReplayToggle?: (open: boolean) => void;
  onCancel: () => void;
  onClarify?: (payload: {
    expected_result: string;
    selected_method?: string;
    selected_path?: string;
    additional_context?: string;
  }) => void;
  clarifyBusy?: boolean;
  onNavigate: (tab: string, subTab?: string) => void;
}

const AGENT_DEPS: Record<string, { dependsOn: string[]; responsibility: string; produces: string }> = {
  reproduction_agent: {
    dependsOn: ["Isolated Docker sandbox", "OpenAPI route discovery"],
    responsibility: "Understand reported incident, select reproduction probes, and verify repeatability up to 3 attempts.",
    produces: "Structured reproduction outcomes and runtime logs",
  },
  hypothesis_agent: {
    dependsOn: ["Reproduction Agent", "Git diff & runtime logs"],
    responsibility: "Formulate distinct, falsifiable competing root-cause hypotheses with causal claims and predicted behavior.",
    produces: "Competing hypotheses (H1–H5) linked to diagnostic probes",
  },
  experiment_agent: {
    dependsOn: ["Hypothesis Agent", "Active declarative probe registry"],
    responsibility: "Select and execute permitted read-only/HTTP diagnostic probes strictly inside the network-isolated sandbox.",
    produces: "Executable test results and SHA-256 probe evidence",
  },
  verification_agent: {
    dependsOn: ["Experiment Agent", "Conflict detection & SHA-256 audit"],
    responsibility: "Independently audit evidence relevance, duplicates, contradictions, and integrity; override unsupported claims.",
    produces: "Verified hypothesis verdicts and factual diagnosis",
  },
  recovery_agent: {
    dependsOn: ["Verification Agent", "Multi-commit rollback engine"],
    responsibility: "Review isolated ancestor-commit test matrices and issue advisory recommendations guarded by safety gates.",
    produces: "Candidate safety recommendation (never auto-executes)",
  },
};

const MODE_A_STEPS = [
  { key: "clone", label: "Repository cloning" },
  { key: "inspect", label: "Source inspection" },
  { key: "static", label: "Static analysis" },
  { key: "sandbox", label: "Sandbox preparation" },
  { key: "discovery", label: "Application discovery" },
  { key: "functional_tests", label: "Functional testing" },
  { key: "findings", label: "Findings & report" },
];

const MODE_B_STEPS = [
  { key: "sandbox", label: "Sandbox" },
  { key: "reproduction", label: "Reproduction" },
  { key: "hypotheses", label: "Hypotheses" },
  { key: "experiments", label: "Experiments" },
  { key: "verification", label: "Verification" },
  { key: "recovery_eval", label: "Recovery check" },
];

const TIMING_LABELS: Record<string, string> = {
  clone_ms: "Git cloning",
  inspect_ms: "Repository inspection",
  static_ms: "Static analysis",
  sandbox_create_ms: "Docker container creation",
  install_deps_ms: "Dependency installation",
  build_ms: "Application build",
  app_start_ms: "Application startup",
  readiness_ms: "Readiness checking",
  openapi_discovery_ms: "OpenAPI discovery",
  browser_discovery_ms: "Browser initialization & discovery",
  functional_tests_ms: "Functional test execution",
  agent_handoff_ms: "Multi-agent analysis",
  cleanup_ms: "Sandbox cleanup",
  evidence_finalize_ms: "Evidence generation",
  total_ms: "Total measured runtime",
};

const STALE_ACTION_RE = /Generating and executing|Starting |Cloning |Running headless Chromium|Preparing dependencies/i;

export const LiveInvestigation: React.FC<Props> = ({
  bundle,
  initialReplay = false,
  onReplayToggle,
  onCancel,
  onClarify,
  clarifyBusy = false,
  onNavigate,
}) => {
  const [selectedAgentId, setSelectedAgentId] = useState<string | null>(null);
  const [replayMode, setReplayMode] = useState(initialReplay);
  const [nowMs, setNowMs] = useState(() => Date.now());
  const [clarifyOp, setClarifyOp] = useState("");
  const [clarifyExpected, setClarifyExpected] = useState("");
  const [clarifyNote, setClarifyNote] = useState("");

  useEffect(() => {
    setReplayMode(initialReplay);
  }, [initialReplay, bundle?.investigation.id]);

  useEffect(() => {
    setClarifyOp("");
    setClarifyExpected("");
    setClarifyNote("");
  }, [bundle?.investigation.id]);

  const invStatus = bundle?.investigation.status;
  const isRunningCheck = Boolean(
    invStatus &&
      !["COMPLETED", "NEEDS_CLARIFICATION", "FAILED", "CANCELLED", "HUMAN_INTERVENTION_REQUIRED", "AWAITING_APPROVAL"].includes(invStatus)
  );

  useEffect(() => {
    if (!isRunningCheck) return;
    const id = window.setInterval(() => setNowMs(Date.now()), 1000);
    return () => window.clearInterval(id);
  }, [isRunningCheck]);

  if (!bundle) {
    return (
      <div className="panel">
        <Empty
          title="No investigation selected."
          text="Open an investigation from Overview or start a new one to follow live execution."
        />
      </div>
    );
  }

  const { investigation: inv, agents, audit_events, evidence, test_results, recovery_candidates } = bundle;
  const testPlan = bundle.test_plan;
  const findings = bundle.findings || [];
  const isRunning = isRunningCheck;
  const isModeA = inv.mode === "repo_analysis";
  const activeSteps = isModeA ? MODE_A_STEPS : MODE_B_STEPS;
  const needsClarification = !isRunning && !isModeA && inv.status === "NEEDS_CLARIFICATION";

  const outcomeLabel = (() => {
    if (isRunning) return null;
    if (inv.status === "FAILED") return { tone: "bad", text: "Investigation failed" };
    if (inv.analysis_scope === "ai_planner_unavailable") return { tone: "active", text: "AI planner unavailable — not tested" };
    if (inv.analysis_scope === "limited_health_only") return { tone: "active", text: "Only health checks available — not tested" };
    if (needsClarification || inv.analysis_scope === "insufficient_reproduction_coverage") {
      return { tone: "active", text: "Incident not tested — clarification required" };
    }
    if (!isModeA && inv.reproduced) return { tone: "bad", text: `Incident reproduced (${inv.reproduction_failures}/${inv.reproduction_attempts})` };
    if (!isModeA && inv.reproduction_attempts > 0) return { tone: "good", text: "Incident tested — not reproduced" };
    if (isModeA && inv.status === "COMPLETED" && findings.filter((f) => f.verification_status?.toUpperCase() === "CONFIRMED").length === 0) {
      return { tone: "good", text: "Repository analysis completed — no confirmed defects" };
    }
    return null;
  })();

  const discoveredOps = testPlan?.discovered_operations || [];

  // Real elapsed duration derived strictly from persisted backend timestamps.
  const startedMs = inv.started_at ? new Date(inv.started_at).getTime() : null;
  const finishedMs = inv.finished_at ? new Date(inv.finished_at).getTime() : null;
  const elapsedMs =
    startedMs !== null ? Math.max(0, (finishedMs ?? (isRunning ? nowMs : startedMs)) - startedMs) : null;

  // Test & finding counts computed directly from actual persisted results.
  const totalTests = test_results.length;
  const passedTests = test_results.filter((t) => t.status.toUpperCase() === "PASS").length;
  const failedTests = totalTests - passedTests;
  const confirmedDefects = findings.filter((f) => f.verification_status?.toUpperCase() === "CONFIRMED").length;
  const suspectedFindings = findings.filter((f) =>
    ["SUSPECTED", "UNVERIFIED", "STATIC_FINDING"].includes((f.verification_status || "").toUpperCase())
  ).length;

  // Progress strictly reflects actual backend stage states — never hardcoded to 100%.
  const progress = inv.progress || {};
  const doneCount = activeSteps.filter((s) => progress[s.key] === "done").length;
  const skippedCount = activeSteps.filter((s) => progress[s.key] === "skipped").length;
  const failedStageCount = activeSteps.filter((s) => progress[s.key] === "failed").length;
  const pct = activeSteps.length > 0 ? Math.round((doneCount / activeSteps.length) * 100) : 0;

  // Historical-safe display for terminal Mode A records without mutating database or evidence.
  const displayCurrentAction = (() => {
    const raw = inv.current_action || "";
    if (!isRunning && isModeA && inv.status === "COMPLETED" && (!raw || STALE_ACTION_RE.test(raw))) {
      if (confirmedDefects === 0) {
        const testWord = passedTests === 1 ? "test" : "tests";
        return totalTests > 0
          ? `Repository analysis completed. ${passedTests} ${testWord} passed. No confirmed defects detected.`
          : "Repository analysis completed. No confirmed defects detected.";
      }
      const defectWord = confirmedDefects === 1 ? "defect" : "defects";
      return `Repository analysis completed. ${passedTests} passed, ${failedTests} failed. ${confirmedDefects} confirmed ${defectWord} detected.`;
    }
    return raw || humanStatus(inv.status);
  })();

  const displayAiStatus = (() => {
    if (!isRunning && inv.ai_status === "PENDING") {
      if (agents.some((a) => a.used_real_llm)) return "REAL_OLLAMA_ACTIVE";
      if (agents.length > 0) return "DEGRADED";
      if (isModeA) return "NOT_REQUIRED";
    }
    return inv.ai_status;
  })();

  const terminalNoAgentsReason = (() => {
    if (isRunning || agents.length > 0) return undefined;
    if (isModeA && inv.status === "COMPLETED") {
      if (inv.analysis_scope === "unsupported" || inv.analysis_scope === "static_only") {
        return "Incident investigation not required. Repository execution was skipped after static inspection.";
      }
      return "Incident investigation not required. No confirmed functional defects were detected.";
    }
    if (isModeA && inv.analysis_scope === "startup_failed") {
      return "Incident investigation skipped because the application failed to start in the sandbox.";
    }
    if (isModeA && (inv.status === "FAILED" || inv.status === "CANCELLED")) {
      return `Incident investigation did not run because repository analysis ended as ${humanStatus(inv.status).toLowerCase()}.`;
    }
    return undefined;
  })();

  const showRecoveryHighlight =
    inv.recovery_status !== "NOT_REQUIRED" || recovery_candidates.length > 0;

  // Real per-stage timings recorded by repo_analysis_pipeline into audit_events
  const timingEvent = [...audit_events]
    .reverse()
    .find((ev) => ev.details && typeof ev.details.stage_timings_ms === "object" && ev.details.stage_timings_ms !== null);
  const stageTimings = timingEvent?.details?.stage_timings_ms as Record<string, number> | undefined;

  const chosenAgentId = selectedAgentId || inv.active_agent || agents.at(-1)?.agent_name || AGENT_DEFS[0].id;
  const chosenAgent = agents.find((a) => a.agent_name === chosenAgentId);
  const chosenDef = AGENT_DEFS.find((d) => d.id === chosenAgentId);

  const progressBarColor =
    failedStageCount > 0 || inv.status === "FAILED"
      ? "var(--bad-fg)"
      : isRunning
        ? "var(--accent)"
        : inv.status === "COMPLETED" && skippedCount === 0
          ? "var(--good-fg)"
          : "var(--active-fg)";

  const stageSummaryNote = [
    `${doneCount}/${activeSteps.length} completed`,
    skippedCount > 0 ? `${skippedCount} skipped` : null,
    failedStageCount > 0 ? `${failedStageCount} failed` : null,
  ]
    .filter(Boolean)
    .join(" · ");

  return (
    <>
      <Reveal className="page-heading">
        <div>
          <span className="eyebrow">
            {isModeA ? "Mode A · Repository Analysis" : "Mode B · Incident Investigation"} ·{" "}
            {humanRepo(inv.repo_slug)} · Revision {shortId(inv.current_commit_sha || inv.id)}
          </span>
          <h1 style={{ fontSize: 28 }}>{inv.title}</h1>
          <div style={{ display: "flex", alignItems: "center", gap: 8, marginTop: 10, flexWrap: "wrap" }}>
            <Badge value={inv.status} />
            {inv.recovery_status !== "NOT_REQUIRED" && <Badge value={inv.recovery_status} />}
            <Badge
              value={displayAiStatus}
              label={displayAiStatus === "NOT_REQUIRED" ? "AI: Not required" : undefined}
            />
            <Badge value={inv.sandbox_status} />
          </div>
        </div>
        <div className="heading-actions">
          {!isRunning && (
            <button
              className={`button sm ${replayMode ? "primary" : "secondary"}`}
              onClick={() => {
                const next = !replayMode;
                setReplayMode(next);
                onReplayToggle?.(next);
              }}
            >
              <Play size={14} />
              {replayMode ? "Exit Replay" : "Replay"}
            </button>
          )}
          {isRunning && (
            <button className="button danger-btn sm" onClick={onCancel}>
              <StopCircle size={14} />
              Cancel
            </button>
          )}
          {showRecoveryHighlight ? (
            <button className="button primary sm" onClick={() => onNavigate("recovery")}>
              Open Recovery <ArrowRight size={14} />
            </button>
          ) : (
            <button className="button secondary sm" onClick={() => onNavigate("report")}>
              View Report <ArrowRight size={14} />
            </button>
          )}
        </div>
      </Reveal>

      {replayMode ? (
        <InvestigationReplay
          events={audit_events}
          agents={agents}
          mode={inv.mode}
          terminalNoAgentsReason={terminalNoAgentsReason}
        />
      ) : (
      <>

      {/* Completion Summary Card (prominent terminal overview with working actions) */}
      {!isRunning && (
        <Reveal className="panel panel-pad">
          <div
            style={{
              display: "flex",
              justifyContent: "space-between",
              alignItems: "flex-start",
              gap: 14,
              flexWrap: "wrap",
              marginBottom: 14,
            }}
          >
            <div>
              <span className="eyebrow" style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                {inv.status === "COMPLETED" && confirmedDefects === 0 && (
                  <CheckCircle2 size={13} style={{ color: "var(--good-fg)" }} />
                )}
                {isModeA ? "Analysis summary" : "Investigation summary"}
              </span>
              <h2 style={{ fontSize: 19, marginTop: 4, fontWeight: 500 }}>{displayCurrentAction}</h2>
            </div>
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
              {outcomeLabel && <Badge value={inv.status} label={outcomeLabel.text} />}
              {!outcomeLabel && <Badge value={inv.status} />}
              <Badge value={inv.sandbox_status} />
            </div>
          </div>

          {/* Interactive Clarification Card when incident could not be tested */}
          {needsClarification && (
            <div
              style={{
                marginBottom: 16,
                padding: "16px 18px",
                background: "#fbf3e3",
                border: "1px solid #e6cfa0",
                borderRadius: 10,
                display: "grid",
                gap: 12,
              }}
            >
              <div>
                <strong style={{ fontSize: 14, color: "#6e4c10", display: "block" }}>
                  {inv.analysis_scope === "ai_planner_unavailable"
                    ? "AI planner unavailable — confirmation needed"
                    : inv.analysis_scope === "limited_health_only"
                      ? "Only health/metadata endpoints discovered"
                      : "Clarification needed to reproduce this incident"}
                </strong>
                <p style={{ fontSize: 13, color: "#6e4c10", marginTop: 4 }}>
                  {inv.clarification_prompt || inv.scope_warning}
                </p>
              </div>

              {discoveredOps.length > 0 && (
                <div style={{ display: "grid", gap: 6 }}>
                  <span style={{ fontSize: 12, fontWeight: 600, color: "#6e4c10" }}>
                    Select the affected operation (optional)
                  </span>
                  <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                    {discoveredOps.map((op) => {
                      const key = `${op.method} ${op.path}`;
                      const selected = clarifyOp === key;
                      return (
                        <button
                          key={key}
                          type="button"
                          className={`button sm ${selected ? "primary" : "secondary"}`}
                          onClick={() => setClarifyOp(selected ? "" : key)}
                        >
                          <span className="mono">{op.method} {op.path}</span>
                        </button>
                      );
                    })}
                  </div>
                </div>
              )}

              {onClarify && (
                <div style={{ display: "grid", gap: 8 }}>
                  <label style={{ display: "grid", gap: 4, fontSize: 12, color: "#6e4c10" }}>
                    <span>What should happen instead? (plain language — no JSON required)</span>
                    <input
                      type="text"
                      value={clarifyExpected}
                      onChange={(e) => setClarifyExpected(e.target.value)}
                      placeholder="e.g., Submitting 10 for item X should deduct 10 and leave 40."
                    />
                  </label>
                  <label style={{ display: "grid", gap: 4, fontSize: 12, color: "#6e4c10" }}>
                    <span>Additional details (optional)</span>
                    <input
                      type="text"
                      value={clarifyNote}
                      onChange={(e) => setClarifyNote(e.target.value)}
                      placeholder="Optional example input or context"
                    />
                  </label>
                  <div>
                    <button
                      type="button"
                      className="button primary sm"
                      disabled={clarifyBusy || clarifyExpected.trim().length < 3}
                      onClick={() => {
                        const [m, ...rest] = clarifyOp ? clarifyOp.split(" ") : [];
                        onClarify({
                          expected_result: clarifyExpected.trim(),
                          selected_method: m || undefined,
                          selected_path: rest.length ? rest.join(" ") : undefined,
                          additional_context: clarifyNote.trim() || undefined,
                        });
                      }}
                    >
                      {clarifyBusy ? "Launching…" : "Continue Investigation"}
                    </button>
                  </div>
                </div>
              )}
            </div>
          )}

          <div
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(auto-fit, minmax(210px, 1fr))",
              gap: 10,
              marginBottom: 16,
            }}
          >
            <div style={{ padding: "10px 12px", background: "#fafbf6", border: "1px solid var(--line)", borderRadius: 8 }}>
              <span className="muted" style={{ fontSize: 11, display: "block" }}>Total tests</span>
              <strong className="mono" style={{ fontSize: 18 }}>{totalTests}</strong>
            </div>
            <div style={{ padding: "10px 12px", background: "#fafbf6", border: "1px solid var(--line)", borderRadius: 8 }}>
              <span className="muted" style={{ fontSize: 11, display: "block" }}>Passed tests</span>
              <strong className="mono" style={{ fontSize: 18, color: "var(--good-fg)" }}>{passedTests}</strong>
            </div>
            <div style={{ padding: "10px 12px", background: "#fafbf6", border: "1px solid var(--line)", borderRadius: 8 }}>
              <span className="muted" style={{ fontSize: 11, display: "block" }}>Failed tests</span>
              <strong
                className="mono"
                style={{ fontSize: 18, color: failedTests > 0 ? "var(--bad-fg)" : "var(--ink)" }}
              >
                {failedTests}
              </strong>
            </div>
            <div style={{ padding: "10px 12px", background: "#fafbf6", border: "1px solid var(--line)", borderRadius: 8 }}>
              <span className="muted" style={{ fontSize: 11, display: "block" }}>Confirmed defects</span>
              <strong
                className="mono"
                style={{ fontSize: 18, color: confirmedDefects > 0 ? "var(--bad-fg)" : "var(--good-fg)" }}
              >
                {confirmedDefects}
              </strong>
            </div>
            <div style={{ padding: "10px 12px", background: "#fafbf6", border: "1px solid var(--line)", borderRadius: 8 }}>
              <span className="muted" style={{ fontSize: 11, display: "block" }}>Suspected / static</span>
              <strong className="mono" style={{ fontSize: 18 }}>{suspectedFindings}</strong>
            </div>
            <div style={{ padding: "10px 12px", background: "#fafbf6", border: "1px solid var(--line)", borderRadius: 8 }}>
              <span className="muted" style={{ fontSize: 11, display: "block" }}>Evidence</span>
              <strong className="mono" style={{ fontSize: 18 }}>{evidence.length}</strong>
            </div>
            <div style={{ padding: "10px 12px", background: "#fafbf6", border: "1px solid var(--line)", borderRadius: 8 }}>
              <span className="muted" style={{ fontSize: 11, display: "block" }}>Duration</span>
              <strong className="mono" style={{ fontSize: 18 }}>
                {formatDuration(bundle.timing_breakdown?.active_duration_ms ?? elapsedMs)}
              </strong>
            </div>
            <div style={{ padding: "10px 12px", background: "#fafbf6", border: "1px solid var(--line)", borderRadius: 8 }}>
              <span className="muted" style={{ fontSize: 11, display: "block" }}>Sandbox cleanup</span>
              <strong style={{ fontSize: 13 }}>{humanStatus(inv.sandbox_status)}</strong>
            </div>
          </div>

          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            <button className="button primary sm" onClick={() => onNavigate("evidence", "findings")}>
              <Search size={14} />
              View Findings
            </button>
            <button className="button secondary sm" onClick={() => onNavigate("evidence", "tests")}>
              <FlaskConical size={14} />
              View Test Results
            </button>
            <button className="button secondary sm" onClick={() => onNavigate("report")}>
              <FileText size={14} />
              View Report
            </button>
            <a className="button secondary sm" href={reportHtmlUrl(inv.id, true)}>
              <Download size={14} />
              Download HTML
            </a>
            <button className="button secondary sm" onClick={() => onNavigate("new")}>
              <Plus size={14} />
              Start New Investigation
            </button>
            {showRecoveryHighlight && (
              <button className="button secondary sm" onClick={() => onNavigate("recovery")}>
                Open Recovery <ArrowRight size={14} />
              </button>
            )}
          </div>
        </Reveal>
      )}

      {/* Mode-Aware Progress */}
      <Reveal className="panel panel-pad">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 16, flexWrap: "wrap" }}>
          <div>
            <div className="muted" style={{ fontSize: 12, display: "flex", alignItems: "center", gap: 6 }}>
              {isRunning && <Loader2 size={13} className="spin" style={{ color: "var(--accent)" }} />}
              {isRunning
                ? isModeA
                  ? "Running autonomous repository analysis"
                  : `Active: ${humanAgent(inv.active_agent)}`
                : `${isModeA ? "Mode A stages" : "Mode B stages"} · ${stageSummaryNote}`}
            </div>
            <strong style={{ fontSize: 15, fontWeight: 500, display: "block", marginTop: 3 }}>
              {displayCurrentAction}
            </strong>
          </div>
          <div style={{ display: "flex", alignItems: "center", gap: 18, flexWrap: "wrap", fontSize: 12 }}>
            <span className="muted" style={{ display: "inline-flex", alignItems: "center", gap: 5 }}>
              <Clock size={14} />
              <span className="mono">{elapsedMs !== null ? formatDuration(elapsedMs) : "—"}</span>
            </span>
            <span className="muted" style={{ display: "inline-flex", alignItems: "center", gap: 5 }}>
              <FileCheck2 size={14} />
              <span>{evidence.length} evidence artifact{evidence.length === 1 ? "" : "s"}</span>
            </span>
            <span
              className="mono"
              style={{
                fontSize: 14,
                fontWeight: 600,
                color: failedStageCount > 0 ? "var(--bad-fg)" : "var(--accent-warm)",
              }}
            >
              {pct}%
            </span>
          </div>
        </div>
        <div
          style={{
            height: 6,
            borderRadius: 999,
            background: "#eaebe3",
            overflow: "hidden",
            marginTop: 12,
          }}
        >
          <div
            style={{
              height: "100%",
              width: `${pct === 0 ? 0 : Math.max(4, pct)}%`,
              background: progressBarColor,
              transition: "width 0.45s ease",
              borderRadius: 999,
            }}
          />
        </div>
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))",
            gap: 10,
            marginTop: 14,
            paddingTop: 12,
            borderTop: "1px solid var(--line)",
            fontSize: 12,
          }}
        >
          <div>
            <span className="muted" style={{ display: "block", fontSize: 11 }}>Active execution</span>
            <strong className="mono">{formatDuration(bundle.timing_breakdown?.active_duration_ms ?? elapsedMs)}</strong>
          </div>
          <div>
            <span className="muted" style={{ display: "block", fontSize: 11 }}>AI inference</span>
            <strong className="mono">{formatDuration(bundle.timing_breakdown?.ai_inference_duration_ms ?? 0)}</strong>
          </div>
          <div>
            <span className="muted" style={{ display: "block", fontSize: 11 }}>Approval waiting</span>
            <strong className="mono">{formatDuration(bundle.timing_breakdown?.approval_wait_duration_ms ?? 0)}</strong>
          </div>
          <div>
            <span className="muted" style={{ display: "block", fontSize: 11 }}>Recovery verification</span>
            <strong className="mono">{formatDuration(bundle.timing_breakdown?.recovery_verify_duration_ms ?? 0)}</strong>
          </div>
          <div>
            <span className="muted" style={{ display: "block", fontSize: 11 }}>Total elapsed</span>
            <strong className="mono">{formatDuration(bundle.timing_breakdown?.total_elapsed_ms ?? elapsedMs)}</strong>
          </div>
        </div>
        <div
          style={{
            display: "flex",
            gap: 14,
            marginTop: 12,
            flexWrap: "wrap",
            fontSize: 11,
            color: "var(--muted)",
          }}
        >
          {activeSteps.map((s) => {
            const st = progress[s.key] || "pending";
            const glyph =
              st === "done"
                ? "✓ "
                : st === "failed"
                  ? "✗ "
                  : st === "in_progress"
                    ? "● "
                    : st === "skipped"
                      ? "— "
                      : "○ ";
            const color =
              st === "done"
                ? "var(--good-fg)"
                : st === "failed"
                  ? "var(--bad-fg)"
                  : st === "in_progress"
                    ? "var(--active-fg)"
                    : "var(--muted)";
            return (
              <span
                key={s.key}
                style={{
                  color,
                  fontWeight: st === "in_progress" || st === "done" || st === "failed" ? 600 : 400,
                }}
              >
                {glyph}
                {s.label}
                {st === "skipped" ? " (skipped)" : ""}
                {st === "failed" ? " (failed)" : ""}
              </span>
            );
          })}
        </div>

        {testPlan && (
          <details className="disclosure" style={{ marginTop: 14 }} open={needsClarification || (testPlan.probes || []).length > 0}>
            <summary>
              Generated test plan & expectation provenance ({(testPlan.probes || []).length} probe{(testPlan.probes || []).length === 1 ? "" : "s"} · source: {testPlan.planner_source || (testPlan.used_llm ? "llm" : "none")})
            </summary>
            <div className="disclosure-body" style={{ display: "grid", gap: 10 }}>
              <div style={{ display: "flex", gap: 10, flexWrap: "wrap", fontSize: 12 }}>
                <span className="muted">
                  Planner: <strong>{testPlan.planner_source || (testPlan.used_llm ? "llm" : "none")}</strong>
                </span>
                <span className="muted">
                  LLM attempts: <strong className="mono">{testPlan.llm_attempts ?? (testPlan.used_llm ? 1 : 0)}</strong>
                </span>
                {testPlan.extracted_expectations?.expectation_provenance && (
                  <span className="muted">
                    Expectation provenance: <strong>{humanStatus(testPlan.extracted_expectations.expectation_provenance)}</strong>
                  </span>
                )}
                {testPlan.ai_unavailable && <Badge value="UNAVAILABLE" label="AI planner unavailable" />}
              </div>

              {testPlan.probes && testPlan.probes.length > 0 ? (
                <div className="table-scroll">
                  <table>
                    <thead>
                      <tr>
                        <th>Operation</th>
                        <th>Role</th>
                        <th>Request / Payload</th>
                        <th>Expected & Assertions</th>
                        <th>Provenance</th>
                        <th>Actual</th>
                        <th>Reason</th>
                      </tr>
                    </thead>
                    <tbody>
                      {testPlan.probes.map((p) => {
                        const actualRow = test_results.find((t) => t.probe_id === p.probe_id);
                        return (
                          <tr key={p.probe_id}>
                            <td className="mono" style={{ whiteSpace: "nowrap" }}>
                              {p.method || "GET"} {p.path}
                            </td>
                            <td><Badge value={p.role === "reproduction" ? "TESTING" : "PASS"} label={p.role} /></td>
                            <td className="mono" style={{ fontSize: 11, maxWidth: 200, whiteSpace: "normal", wordBreak: "break-word" }}>
                              {p.payload ? JSON.stringify(p.payload) : p.query && Object.keys(p.query).length ? JSON.stringify(p.query) : "—"}
                            </td>
                            <td style={{ fontSize: 11, whiteSpace: "normal", maxWidth: 220 }}>
                              HTTP {(p.expected_status || [200]).join("/")}
                              {(p.assertions || []).length > 0 && (
                                <div className="mono" style={{ marginTop: 2 }}>
                                  {(p.assertions || []).map((a) => `${a.field} ${a.op} ${JSON.stringify(a.value)}`).join("; ")}
                                </div>
                              )}
                            </td>
                            <td><Badge value="PENDING" label={humanStatus(p.provenance)} /></td>
                            <td style={{ fontSize: 11, whiteSpace: "normal", maxWidth: 200 }}>
                              {actualRow ? (
                                <>
                                  <Badge value={actualRow.outcome || actualRow.status} />{" "}
                                  <span>{actualRow.actual_summary}</span>
                                </>
                              ) : (
                                <span className="muted">Not executed</span>
                              )}
                            </td>
                            <td style={{ fontSize: 11, whiteSpace: "normal", maxWidth: 220, color: "var(--muted)" }}>
                              {p.rationale}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              ) : (
                <div className="muted" style={{ fontSize: 12 }}>No validated business probes were generated.</div>
              )}

              {(testPlan.rejected_probes || []).length > 0 && (
                <div style={{ fontSize: 12, padding: "8px 10px", background: "#fbece9", borderRadius: 6, color: "#9a3420" }}>
                  <strong>Rejected planner proposals ({testPlan.rejected_probes!.length}):</strong>
                  <ul style={{ margin: "4px 0 0 18px" }}>
                    {testPlan.rejected_probes!.map((rp, i) => (
                      <li key={i}>
                        <span className="mono">{rp.probe}</span>: {rp.reason}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          </details>
        )}

        {stageTimings && Object.keys(stageTimings).length > 0 && (
          <details className="disclosure" style={{ marginTop: 14 }}>
            <summary>Per-stage execution timings</summary>
            <div className="disclosure-body">
              <div
                style={{
                  display: "grid",
                  gridTemplateColumns: "repeat(auto-fit, minmax(210px, 1fr))",
                  gap: 8,
                  fontSize: 12,
                }}
              >
                {Object.entries(stageTimings).map(([k, ms]) => (
                  <div
                    key={k}
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      gap: 8,
                      padding: "6px 10px",
                      background: "#fafbf6",
                      border: "1px solid var(--line)",
                      borderRadius: 6,
                    }}
                  >
                    <span className="muted">{TIMING_LABELS[k] || k}</span>
                    <strong className="mono">{formatDuration(ms)}</strong>
                  </div>
                ))}
              </div>
            </div>
          </details>
        )}
      </Reveal>

      {/* Five-Agent Pipeline */}
      <Reveal className="panel" delay={0.05}>
        <div className="section-heading" style={{ paddingBottom: 4 }}>
          <div>
            <h2>Agent workflow</h2>
            <p>
              {terminalNoAgentsReason
                ? terminalNoAgentsReason
                : "Select any stage to inspect its decision, execution mode (AI vs deterministic), and supporting context."}
            </p>
          </div>
        </div>
        {terminalNoAgentsReason && (
          <div
            style={{
              margin: "8px 24px 12px",
              padding: "10px 14px",
              borderRadius: 8,
              border: "1px solid var(--line)",
              background: "#fafbf6",
              fontSize: 13,
              color: "var(--ink)",
            }}
          >
            <strong>{terminalNoAgentsReason}</strong>{" "}
            <span className="muted">
              No LLM calls or speculative agent steps were executed for this run.
            </span>
          </div>
        )}
        <AgentGraph
          activeAgent={isRunning ? inv.active_agent : null}
          agents={agents}
          selectedAgent={chosenAgentId}
          onSelectAgent={setSelectedAgentId}
          terminalNoAgentsReason={terminalNoAgentsReason}
          isTerminal={!isRunning}
        />

        {/* Selected Agent Inspector */}
        <div style={{ borderTop: "1px solid var(--line)", padding: "18px 24px", background: "#fafbf6" }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
            <div>
              <strong style={{ fontSize: 14, fontWeight: 600 }}>
                {chosenDef?.fullName || humanAgent(chosenAgentId)}
              </strong>
              <span className="muted" style={{ fontSize: 12, marginLeft: 10 }}>
                {chosenDef?.role}
              </span>
            </div>
            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              {chosenAgent && chosenAgent.duration_ms > 0 && (
                <span className="mono muted" style={{ fontSize: 11 }}>{formatDuration(chosenAgent.duration_ms)}</span>
              )}
              <Badge
                value={
                  chosenAgent?.status ||
                  (!isRunning && terminalNoAgentsReason
                    ? "NOT_REQUIRED"
                    : !isRunning
                      ? "SKIPPED"
                      : inv.active_agent === chosenAgentId
                        ? "RUNNING"
                        : "PENDING")
                }
              />
            </div>
          </div>

          <p style={{ marginTop: 10, fontSize: 13, color: "var(--ink)" }}>
            {chosenAgent?.decision_summary ||
              terminalNoAgentsReason ||
              (!isRunning
                ? "This agent did not execute during this run."
                : "This stage has not produced output yet.")}
          </p>

          {chosenAgent && (
            <>
              <div
                style={{
                  display: "grid",
                  gridTemplateColumns: "repeat(auto-fit, minmax(210px, 1fr))",
                  gap: 10,
                  marginTop: 14,
                  fontSize: 12,
                }}
              >
                <div style={{ padding: "10px 12px", background: "#fffefa", border: "1px solid var(--line)", borderRadius: 8 }}>
                  <span className="muted" style={{ fontSize: 11, display: "block" }}>Responsibility</span>
                  <span>{AGENT_DEPS[chosenAgentId]?.responsibility || chosenDef?.role}</span>
                </div>
                <div style={{ padding: "10px 12px", background: "#fffefa", border: "1px solid var(--line)", borderRadius: 8 }}>
                  <span className="muted" style={{ fontSize: 11, display: "block" }}>Dependencies & handoff</span>
                  <span>{(AGENT_DEPS[chosenAgentId]?.dependsOn || []).join(" → ")}</span>
                </div>
                <div style={{ padding: "10px 12px", background: "#fffefa", border: "1px solid var(--line)", borderRadius: 8 }}>
                  <span className="muted" style={{ fontSize: 11, display: "block" }}>Execution mode & model</span>
                  <strong style={{ fontWeight: 500 }}>
                    {chosenAgent.status === "SKIPPED" || chosenAgent.status === "NOT_REQUIRED"
                      ? "Not executed"
                      : chosenAgent.used_real_llm
                        ? `LLM · ${chosenAgent.model_used || inv.ai_model}`
                        : `Deterministic · ${chosenAgent.model_used || "rule-based"}`}
                  </strong>
                  <div className="mono muted" style={{ fontSize: 11 }}>
                    {chosenAgent.used_real_llm
                      ? `${chosenAgent.prompt_tokens} in / ${chosenAgent.output_tokens} out · ${formatDuration(chosenAgent.duration_ms)}`
                      : formatDuration(chosenAgent.duration_ms)}
                  </div>
                </div>
                <div style={{ padding: "10px 12px", background: "#fffefa", border: "1px solid var(--line)", borderRadius: 8 }}>
                  <span className="muted" style={{ fontSize: 11, display: "block" }}>Evidence generated / consumed</span>
                  <span className="mono" style={{ fontSize: 11 }}>
                    {chosenAgent.evidence_references?.length
                      ? chosenAgent.evidence_references.join(", ")
                      : AGENT_DEPS[chosenAgentId]?.produces || "Recorded pipeline state"}
                  </span>
                </div>
              </div>

              <details className="disclosure" style={{ marginTop: 12 }}>
                <summary>Tools & input summary</summary>
                <div className="disclosure-body" style={{ display: "grid", gap: 8, fontSize: 12 }}>
                  {chosenAgent.permitted_tools?.length > 0 && (
                    <div>
                      <span className="muted">Permitted tools: </span>
                      <span className="mono">{chosenAgent.permitted_tools.join(", ")}</span>
                    </div>
                  )}
                  {chosenAgent.input_summary && Object.keys(chosenAgent.input_summary).length > 0 && (
                    <pre className="code-block">{JSON.stringify(chosenAgent.input_summary, null, 2)}</pre>
                  )}
                </div>
              </details>
              <details className="disclosure">
                <summary>Structured output payload</summary>
                <div className="disclosure-body">
                  <pre className="code-block">{JSON.stringify(chosenAgent.output_payload, null, 2)}</pre>
                </div>
              </details>
            </>
          )}
        </div>
      </Reveal>

      {/* Execution Timeline (TestQ dark-olive terminal viewer) */}
      <Reveal className="panel" delay={0.08}>
        <div className="section-heading">
          <div>
            <h2>
              Execution timeline <span className="count">{audit_events.length}</span>
            </h2>
            <p>Chronological record streamed directly from the investigation sandbox.</p>
          </div>
        </div>
        <div className="log-viewer">
          {audit_events.length === 0 ? (
            <div style={{ color: "#aab79d" }}>Waiting for execution events…</div>
          ) : (
            audit_events.map((ev) => (
              <div
                key={ev.id}
                className={`log-line ${ev.level === "ERROR" ? "log-error" : ev.level === "WARN" ? "log-warn" : ""}`}
              >
                <time>
                  {new Date(ev.timestamp).toLocaleTimeString([], {
                    hour: "2-digit",
                    minute: "2-digit",
                    second: "2-digit",
                  })}
                </time>
                <span className="log-source">{humanAgent(ev.source)}</span>
                <span>{ev.message}</span>
              </div>
            ))
          )}
        </div>
      </Reveal>
      </>
      )}
    </>
  );
};
