import React, { useMemo, useState } from "react";
import { Camera, ExternalLink, FileJson, FileText, ShieldAlert, ShieldCheck } from "lucide-react";
import { ApiVisualCompare } from "../components/ApiVisualCompare";
import { Badge } from "../components/Badge";
import { CodeDiffCompare } from "../components/CodeDiffCompare";
import { Empty, Reveal } from "../components/ui";
import { evidenceDownloadUrl, reportHtmlUrl, reportJsonUrl, reportPdfUrl } from "../lib/api";
import { formatDuration, humanAgent, humanConflict, humanProbe, humanRepo, humanStatus, shortId } from "../lib/format";
import type { EvidenceItem, InvestigationBundle, TestResult } from "../lib/types";

const FRIENDLY_TEST_LABELS: Record<string, { label: string; why: string }> = {
  "HOME-001": { label: "Homepage loading test", why: "Confirms the main page opens cleanly with no runtime errors." },
  "UI-BTN-001": { label: "Button interaction test", why: "Checks that buttons respond without JavaScript errors." },
  "UI-CTRL-001": { label: "Form control input test", why: "Verifies form inputs accept user data as expected." },
  "UI-PERSIST-001": { label: "Saved information persistence test", why: "Confirms browser-stored information survives reload." },
  "UI-IMG-001": { label: "Image interaction test", why: "Checks that clicking the image responds and updates its source." },
  "UI-RESP-001": { label: "Responsive layout test", why: "Ensures desktop layout fits without horizontal overflow." },
  "BRW-LOAD-001": { label: "Initial page load test", why: "Confirms the page renders without HTTP or JS errors." },
  "BRW-KBD-001": { label: "Keyboard interaction test", why: "Checks arrow keys produce observable state changes." },
  "BRW-CALC-001": { label: "Change in numerical value test", why: "Observes numeric state changes after interaction." },
  "BRW-RESET-001": { label: "Reset action test", why: "Verifies starting a new game resets active state." },
  "BRW-PERSIST-001": { label: "State persistence test", why: "Confirms saved browser state survives reload." },
  "BRW-REG-001": { label: "Responsive layout regression test", why: "Checks desktop viewport fits cleanly." },
};

function friendlyTest(t: TestResult) {
  return FRIENDLY_TEST_LABELS[t.probe_id] || {
    label: humanProbe(t.probe_id, t.name),
    why: "Verifies expected runtime behaviour in the sandbox.",
  };
}

function isAutoError(t: TestResult) {
  const st = (t.status || "").toUpperCase();
  const out = (t.outcome || "").toUpperCase();
  return ["ERROR", "TIMEOUT", "CANCELLED"].includes(st) || ["ERROR", "TIMEOUT", "CANCELLED", "AUTOMATION_ERROR", "CONNECTION_ERROR"].includes(out);
}

function normalizeUiRoute(raw: string | undefined): string {
  const s = String(raw || "").trim();
  if (!s) return "/";
  try {
    if (s.startsWith("http://") || s.startsWith("https://")) {
      const p = new URL(s).pathname;
      return p.replace(/\/+$/, "") || "/";
    }
  } catch {
    // ignore invalid URL
  }
  const clean = s.split("?")[0].split("#")[0];
  const withSlash = clean.startsWith("/") ? clean : `/${clean}`;
  return withSlash.replace(/\/+$/, "") || "/";
}

function classifyUiScreenshot(
  ev: EvidenceItem & { metadata_json?: Record<string, unknown> },
  bundle: InvestigationBundle
): { label: string; tone: string; note: string; phase: string; testId: string; route: string; commitSha: string; candidateId: string; isAmbiguous: boolean; httpStatus?: number } {
  const meta = (ev.metadata_json || {}) as Record<string, unknown>;
  const hasFull = Boolean(meta.execution_phase && (meta.captured_at || meta.screenshot_type));
  const phase = String(meta.execution_phase || ev.phase || "");
  const testId = String(meta.test_id || "");
  const pageUrl = String(meta.page_url || "");
  const route = normalizeUiRoute(pageUrl);
  const commitSha = String(meta.commit_sha || "");
  const candidateId = String(meta.candidate_id || "");
  const hasRecovery = bundle.recovery_candidates.length > 0 || bundle.recovery_results.length > 0;

  if (hasFull) {
    const hs = meta.http_status as number | undefined;
    const revShort = commitSha.slice(0, 8);
    if (phase === "post_recovery") {
      return { label: "Post-recovery", tone: "ROLLBACK_SUCCESSFUL", note: `${testId ? `${testId} · ` : ""}${route} · Restored ${revShort || "revision"}`, phase, testId, route, commitSha, candidateId, isAmbiguous: false, httpStatus: hs };
    }
    if (phase === "candidate_verification") {
      return { label: "Candidate preview", tone: "AWAITING_APPROVAL", note: `${testId ? `${testId} · ` : ""}${route} · Candidate ${revShort} (not deployed)`, phase, testId, route, commitSha, candidateId, isAmbiguous: false, httpStatus: hs };
    }
    if (hs && hs >= 400) {
      return { label: `HTTP ${hs}`, tone: "FAIL", note: `${testId ? `${testId} · ` : ""}${route} · Rev ${revShort || "current"}`, phase, testId, route, commitSha, candidateId, isAmbiguous: false, httpStatus: hs };
    }
    if (phase === "browser_discovery") {
      return { label: "Observed", tone: "PENDING", note: `${route} · Discovery capture`, phase, testId, route, commitSha, candidateId, isAmbiguous: false, httpStatus: hs };
    }
    return { label: String(meta.test_result || "Captured"), tone: String(meta.test_result || "PENDING"), note: `${testId ? `${testId} · ` : ""}${route} · Rev ${revShort || "current"}`, phase, testId, route, commitSha, candidateId, isAmbiguous: false, httpStatus: hs };
  }
  if (phase === "browser_discovery") {
    const pages = ((bundle.investigation.browser_map as { pages?: Array<{ url?: string; status?: number }> } | null)?.pages) || [];
    const match = pages.find((p) => p.url && normalizeUiRoute(p.url) === route);
    if (match?.status && match.status >= 400) {
      return { label: `HTTP ${match.status}`, tone: "FAIL", note: `Error page on ${route}`, phase, testId, route, commitSha: bundle.investigation.current_commit_sha || "", candidateId: "", isAmbiguous: false, httpStatus: match.status };
    }
    return { label: "Observed", tone: "PENDING", note: `${route} · Historical discovery`, phase, testId, route, commitSha: bundle.investigation.current_commit_sha || "", candidateId: "", isAmbiguous: false, httpStatus: match?.status };
  }
  if (hasRecovery) {
    return { label: "Unverified legacy", tone: "INCONCLUSIVE", note: "Lacks revision/phase provenance (may reflect later recovery run)", phase, testId, route, commitSha: "", candidateId: "", isAmbiguous: true };
  }
  return { label: "End-of-test", tone: "PENDING", note: "Historical screenshot", phase, testId, route, commitSha: bundle.investigation.current_commit_sha || "", candidateId: "", isAmbiguous: false };
}

function shaMatches(a: string, b: string): boolean {
  if (!b) return true;
  if (!a) return false;
  const la = a.toLowerCase();
  const lb = b.toLowerCase();
  return la === lb || la.startsWith(lb.slice(0, 8)) || lb.startsWith(la.slice(0, 8));
}

export const InvestigationReport: React.FC<{ bundle: InvestigationBundle | undefined }> = ({ bundle }) => {
  // Privacy-conscious default: screenshots excluded until explicitly opted in.
  const [includeScreenshots, setIncludeScreenshots] = useState(false);

  const summaryData = useMemo(() => {
    if (!bundle) return null;
    const { investigation: inv, test_results, findings = [], recovery_results, evidence, agents } = bundle;
    const currentTests = test_results.filter((t) => t.phase !== "candidate_verification" && t.phase !== "post_recovery");
    const passed = currentTests.filter((t) => t.status === "PASS");
    const autoErrors = currentTests.filter(isAutoError);
    const failed = currentTests.filter((t) => t.status !== "PASS" && !isAutoError(t));
    const confirmed = findings.filter((f) => ["CONFIRMED", "VERIFIED"].includes((f.verification_status || "").toUpperCase()));
    const sandboxNotes = findings.filter((f) => (f.verification_status || "").toUpperCase() === "SANDBOX_RESTRICTION");
    const validEv = evidence.filter((e) => e.integrity?.valid).length;
    const pngEvidence = evidence.filter(
      (e) => (e.media_type || "").toLowerCase() === "image/png" || (e.rel_path || "").toLowerCase().endsWith(".png")
    );
    const dedupPng = Array.from(
      pngEvidence.reduce((map, item) => {
        if (item.integrity?.valid && !map.has(item.sha256)) map.set(item.sha256, item);
        return map;
      }, new Map<string, (typeof pngEvidence)[number]>()).values()
    );

    const audit = (inv.verification_audit || {}) as {
      requirement_coverage?: {
        verdict?: string;
        total_requirements?: number;
        verified_requirements?: number;
        passed?: number;
        partially_verified?: number;
        not_executed?: number;
        unsupported?: number;
        coverage_pct?: number;
      };
    };
    const reqCov = audit.requirement_coverage;
    const reqTotal = Number(reqCov?.total_requirements || 0);
    const reqVerified = Number(reqCov?.verified_requirements ?? reqCov?.passed ?? 0);
    const reqPct = reqTotal > 0 ? Number(reqCov?.coverage_pct ?? 0) : null;
    const testPassPct = currentTests.length > 0 ? Math.round((passed.length / currentTests.length) * 100) : null;
    const evPct = evidence.length > 0 ? Math.round((validEv / evidence.length) * 100) : null;
    const hasSuccessfulRecovery = recovery_results.some((r) => r.status === "ROLLBACK_SUCCESSFUL");
    const uniqueDefectCount = bundle.insights?.defect_summary.unique_defect_count ?? confirmed.length;
    const supportingCount = bundle.insights?.defect_summary.supporting_finding_count ?? confirmed.length;
    const isCleanModeA =
      inv.mode === "repo_analysis" &&
      currentTests.length > 0 &&
      failed.length === 0 &&
      autoErrors.length === 0 &&
      uniqueDefectCount === 0;

    return {
      currentTests,
      passed,
      failed,
      autoErrors,
      confirmed,
      uniqueDefectCount,
      supportingCount,
      sandboxNotes,
      validEv,
      pngEvidence,
      dedupPng,
      reqTotal,
      reqVerified,
      reqPct,
      testPassPct,
      evPct,
      hasSuccessfulRecovery,
      isCleanModeA,
      agentsRan: agents.length,
    };
  }, [bundle]);

  if (!bundle || !summaryData) {
    return (
      <div className="panel">
        <Empty
          title="No report ready."
          text="Select a completed investigation to preview or export its visual evidence report."
        />
      </div>
    );
  }

  const {
    investigation: inv,
    agents,
    hypotheses,
    conflicts,
    recovery_candidates,
    recovery_results,
    evidence,
    timing_breakdown,
    insights,
  } = bundle;

  const {
    currentTests,
    passed,
    failed,
    autoErrors,
    uniqueDefectCount,
    supportingCount,
    sandboxNotes,
    validEv,
    pngEvidence,
    dedupPng,
    reqTotal,
    reqVerified,
    reqPct,
    testPassPct,
    evPct,
    hasSuccessfulRecovery,
    isCleanModeA,
  } = summaryData;

  const supported = hypotheses.find((h) => h.status === "SUPPORTED");
  const latestRec = recovery_results[0];
  const activeMs = timing_breakdown?.active_duration_ms ?? bundle.stage_timings?.total_ms ?? inv.active_duration_ms;
  const aiGrounding = insights?.ai_grounding;
  const phaseMetrics = insights?.phase_metrics;

  const whatTested = currentTests.length > 0
    ? `${inv.mode === "repo_analysis" ? "Repository analysis" : "Incident investigation"} executed ${currentTests.length} run(s) across ${phaseMetrics?.initial.unique_checks ?? currentTests.length} unique check(s).`
    : "Repository was inspected, but no automated functional checks completed.";

  const whatHappened = currentTests.length === 0
    ? (inv.diagnosis_summary || inv.error_message || "No functional test outcomes recorded.")
    : failed.length === 0 && autoErrors.length === 0
      ? `All ${passed.length}/${currentTests.length} executed check(s) passed.${reqTotal > 0 && reqVerified < reqTotal ? ` Only ${reqVerified}/${reqTotal} requirement(s) (${reqPct}%) were fully verified.` : ""}`
      : `Initial phase: ${passed.length}/${currentTests.length} passed, ${failed.length} failed.${hasSuccessfulRecovery && latestRec ? ` Post-recovery: ${latestRec.post_regression_passed}/${latestRec.post_regression_total} verification checks passed.` : ""}`;

  const confirmedSummary = uniqueDefectCount > 0
    ? `${uniqueDefectCount} unique defect(s)${supportingCount > uniqueDefectCount ? ` (${supportingCount} supporting findings grouped)` : ""}.`
    : failed.length > 0
      ? `${failed.length} failed execution(s) recorded.`
      : "No functional defects were confirmed within the tested scope.";

  const recommendedAction = hasSuccessfulRecovery
    ? "Recovery verified inside an isolated managed deployment. Original source repository remains unchanged."
    : inv.recovery_status === "AWAITING_APPROVAL"
      ? "Review the verified recovery candidate comparison before approving or rejecting rollback."
      : inv.recovery_status === "NO_SAFE_CANDIDATE"
        ? "No safe previous revision qualified. Fix the defect directly in source code."
        : reqTotal > 0 && reqVerified < reqTotal
          ? "Add targeted tests or manual verification for partially verified requirements."
          : isCleanModeA
            ? "No recovery action is required. Retain this report as verified baseline evidence."
            : uniqueDefectCount > 0
              ? "Inspect confirmed defects and evaluate a source fix or verified recovery."
              : "Review recorded evidence details for next steps.";

  return (
    <>
      <Reveal className="page-heading">
        <div>
          <span className="eyebrow">
            {humanRepo(inv.repo_slug)} · Revision {shortId(inv.current_commit_sha || inv.id)}
          </span>
          <h1>Investigation report</h1>
          <p>Visual, evidence-grounded summary with SHA-256-verified artifacts.</p>
        </div>
        <div className="heading-actions" style={{ alignItems: "center" }}>
          <label
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: 6,
              fontSize: 12,
              padding: "6px 10px",
              borderRadius: 6,
              border: "1px solid var(--line)",
              background: includeScreenshots ? "#eaf3ea" : "#fafbf6",
              cursor: "pointer",
            }}
            title="Privacy-conscious default: unchecked. When enabled, SHA-256-verified PNG screenshots are embedded offline in exported HTML reports."
          >
            <input type="checkbox" checked={includeScreenshots} onChange={(ev) => setIncludeScreenshots(ev.target.checked)} />
            <Camera size={13} />
            Include screenshots ({pngEvidence.length})
          </label>
          <a className="button secondary sm" href={reportHtmlUrl(inv.id, false, includeScreenshots)} target="_blank" rel="noreferrer">
            <ExternalLink size={14} />
            Preview Report
          </a>
          <a className="button secondary sm" href={reportJsonUrl(inv.id, true)}>
            <FileJson size={14} />
            Download JSON
          </a>
          <a className="button secondary sm" href={reportHtmlUrl(inv.id, true, includeScreenshots)}>
            <FileText size={14} />
            Download HTML
          </a>
          <a className="button primary sm" href={reportPdfUrl(inv.id, includeScreenshots)} target="_blank" rel="noreferrer">
            <FileText size={14} />
            Print / Save as PDF
          </a>
        </div>
      </Reveal>

      {/* Executive Summary */}
      <Reveal className="panel panel-pad">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 12, flexWrap: "wrap", marginBottom: 14 }}>
          <div>
            <span className="eyebrow">Executive summary · {inv.mode === "repo_analysis" ? "Mode A Repository Analysis" : "Mode B Incident Investigation"}</span>
            <h2 style={{ fontSize: 22, marginTop: 4 }}>{inv.title}</h2>
          </div>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            <Badge value={inv.status} />
            <Badge value={inv.recovery_status} label={humanStatus(inv.recovery_status)} />
          </div>
        </div>

        <div className="grid-2" style={{ marginBottom: 12 }}>
          <div style={{ padding: "12px 14px", background: "#fafbf6", border: "1px solid var(--line)", borderRadius: 8 }}>
            <strong style={{ fontSize: 11, color: "var(--accent)", display: "block", marginBottom: 4 }}>1. What was tested?</strong>
            <p style={{ color: "var(--ink)", fontSize: 13 }}>{whatTested}</p>
          </div>
          <div style={{ padding: "12px 14px", background: "#fafbf6", border: "1px solid var(--line)", borderRadius: 8 }}>
            <strong style={{ fontSize: 11, color: "var(--accent)", display: "block", marginBottom: 4 }}>2. What happened?</strong>
            <p style={{ color: "var(--ink)", fontSize: 13 }}>{whatHappened}</p>
          </div>
          <div style={{ padding: "12px 14px", background: "#fafbf6", border: "1px solid var(--line)", borderRadius: 8 }}>
            <strong style={{ fontSize: 11, color: "var(--accent)", display: "block", marginBottom: 4 }}>3. Unique confirmed defects</strong>
            <p style={{ color: "var(--ink)", fontSize: 13 }}>
              {confirmedSummary}
              {sandboxNotes.length > 0 && ` (${sandboxNotes.length} blocked external request(s) separated as sandbox restrictions.)`}
            </p>
          </div>
          <div style={{ padding: "12px 14px", background: "#fafbf6", border: "1px solid var(--line)", borderRadius: 8 }}>
            <strong style={{ fontSize: 11, color: "var(--accent)", display: "block", marginBottom: 4 }}>4. Recommended action</strong>
            <p style={{ color: "var(--ink)", fontSize: 13 }}>{recommendedAction}</p>
          </div>
        </div>

        {aiGrounding?.has_conflicts && (
          <div style={{ marginBottom: 12, padding: "11px 14px", borderRadius: 8, background: "#fbf3e3", border: "1px solid #e6cfa0", color: "#5f410d", fontSize: 12 }}>
            <strong>Deterministic Evidence Grounding Notice:</strong>{" "}
            {aiGrounding.notes[0]?.issue} Deterministic results remain authoritative; original AI text is retained in the exported HTML technical audit.
          </div>
        )}

        {reqTotal > 0 && testPassPct !== null && reqPct !== null && Math.abs(testPassPct - reqPct) >= 1 && (
          <div style={{ marginBottom: 12, padding: "11px 14px", borderRadius: 8, background: "#fbf3e3", border: "1px solid #e6cfa0", color: "#5f410d", fontSize: 12 }}>
            <strong>Test Pass % ({testPassPct}%) ≠ Requirement Coverage % ({reqPct}%):</strong>{" "}
            {passed.length}/{currentTests.length} executed checks passed, while only {reqVerified}/{reqTotal} tracked requirements were fully verified.
          </div>
        )}

        {isCleanModeA ? (
          <div className="banner-good">
            <strong>Baseline verification clean</strong>
            <p style={{ fontSize: 13, marginTop: 4 }}>All executed functional checks passed. Additional incident investigation was unnecessary.</p>
          </div>
        ) : (
          <div className={uniqueDefectCount > 0 ? "banner-bad" : "banner-good"}>
            <strong>{inv.status === "NEEDS_CLARIFICATION" ? "Testing status" : "Authoritative assessment"}</strong>
            <p style={{ fontSize: 13, fontWeight: 500, marginTop: 4 }}>
              {aiGrounding?.diagnosis_overridden
                ? aiGrounding.authoritative_diagnosis
                : supported
                  ? `${supported.code}: ${supported.title}`
                  : inv.diagnosis_summary || "No single hypothesis conclusively supported."}
            </p>
          </div>
        )}
      </Reveal>

      {/* Separated Initial vs Post-Recovery Verification Panels */}
      {phaseMetrics?.post_recovery && (
        <Reveal className="grid-2" delay={0.03} style={{ marginBottom: 18 } as never}>
          <div className="panel panel-pad" style={{ borderTop: "3px solid #9a3420", marginBottom: 0 }}>
            <span className="eyebrow">Phase 1 · Initial investigation</span>
            <h3 style={{ fontSize: 16, margin: "4px 0 8px" }}>Before recovery</h3>
            <p style={{ fontSize: 13, color: "var(--ink)" }}>
              Revision <code className="mono">{shortId(phaseMetrics.initial.commit_sha)}</code> ·{" "}
              <strong>{phaseMetrics.initial.passed_executions}/{phaseMetrics.initial.total_executions}</strong> executions passed ({phaseMetrics.initial.unique_checks} unique checks) ·{" "}
              <strong>{phaseMetrics.initial.unique_confirmed_defects}</strong> unique defect(s).
            </p>
          </div>
          <div className="panel panel-pad" style={{ borderTop: `3px solid ${phaseMetrics.post_recovery.is_successful ? "#2e5a33" : "#9a3420"}`, marginBottom: 0 }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
              <span className="eyebrow">Phase 2 · Post-recovery verification</span>
              <Badge value={phaseMetrics.post_recovery.status} label={humanStatus(phaseMetrics.post_recovery.status)} />
            </div>
            <h3 style={{ fontSize: 16, margin: "4px 0 8px" }}>After recovery</h3>
            <p style={{ fontSize: 13, color: "var(--ink)" }}>
              Restored <code className="mono">{shortId(phaseMetrics.post_recovery.restored_commit_sha)}</code> ·{" "}
              <strong>{phaseMetrics.post_recovery.checks_passed}/{phaseMetrics.post_recovery.checks_total}</strong> verification checks passed ·{" "}
              Approval: <strong>{humanStatus(phaseMetrics.post_recovery.approval_status)}</strong>
              {phaseMetrics.post_recovery.approver_name ? ` (${phaseMetrics.post_recovery.approver_name})` : ""}.
            </p>
          </div>
        </Reveal>
      )}

      {/* Distinct Visual Metrics */}
      <Reveal className="stats-grid" delay={0.04} style={{ marginTop: 0 } as never}>
        <div className="stat-card">
          <div><span>Initial test pass</span></div>
          <strong>{currentTests.length > 0 ? `${passed.length}/${currentTests.length}` : "—"}</strong>
          <small>{testPassPct !== null ? `${testPassPct}% of initial runs` : "no runs"}</small>
        </div>
        <div className="stat-card">
          <div><span>Unique defects</span></div>
          <strong>{uniqueDefectCount}</strong>
          <small>{supportingCount} supporting finding(s)</small>
        </div>
        <div className="stat-card">
          <div><span>Requirement coverage</span></div>
          <strong>{reqTotal > 0 ? `${reqVerified}/${reqTotal}` : "N/A"}</strong>
          <small>{reqPct !== null ? `${reqPct}% fully verified` : "no formal requirements"}</small>
        </div>
        <div className="stat-card">
          <div><span>Evidence integrity</span></div>
          <strong>{validEv}/{evidence.length}</strong>
          <small>{evPct !== null ? `${evPct}% valid · ${formatDuration(activeMs)}` : "no artifacts"}</small>
        </div>
      </Reveal>

      {/* Generic Visual API & Business Logic Evidence */}
      {insights && insights.api_comparisons.length > 0 && (
        <Reveal delay={0.045} style={{ marginBottom: 18 } as never}>
          <ApiVisualCompare comparisons={insights.api_comparisons} />
        </Reveal>
      )}

      {/* Side-by-Side Source Code Evidence & Git Comparison */}
      {insights && insights.source_evidence.length > 0 && (
        <Reveal delay={0.048} style={{ marginBottom: 18 } as never}>
          <CodeDiffCompare entries={insights.source_evidence} />
        </Reveal>
      )}

      {/* Provenance-Aware Screenshot Preview & Strict Before / Candidate / After Strip */}
      {pngEvidence.length > 0 && (() => {
        const allValidMeta = pngEvidence
          .filter((e) => e.integrity?.valid)
          .map((ev) => ({ ev, prov: classifyUiScreenshot(ev as EvidenceItem & { metadata_json?: Record<string, unknown> }, bundle) }))
          .filter((x) => !x.prov.isAmbiguous);
        const restoredRec = recovery_results.find((r) => r.status === "ROLLBACK_SUCCESSFUL");
        const targetCand =
          (restoredRec ? recovery_candidates.find((c) => c.id === restoredRec.candidate_id) : undefined) ||
          recovery_candidates.find((c) => c.status === "ROLLBACK_SUCCESSFUL") ||
          recovery_candidates.find((c) => c.eligible_for_approval);
        const targetSha = restoredRec?.restored_commit_sha || targetCand?.candidate_commit_sha || "";
        const failedInit = [...currentTests]
          .filter((t) => t.status === "FAIL" && !isAutoError(t))
          .sort((a, b) => (a.probe_id.startsWith("NAV-") || a.probe_id.startsWith("repro") ? 0 : 1) - (b.probe_id.startsWith("NAV-") || b.probe_id.startsWith("repro") ? 0 : 1));
        const targetTest = failedInit[0];
        const targetTestId = targetTest?.probe_id || "";
        const targetRoute = normalizeUiRoute(targetTest?.endpoint);
        const beforeSlot = targetTest
          ? allValidMeta.find((x) => x.prov.phase === "reproduction" && x.prov.testId === targetTestId && x.prov.route === targetRoute && ["FAIL", "ASSERTION_FAILED", "HTTP_ERROR"].includes(x.prov.tone)) ||
            allValidMeta.find((x) => x.prov.phase === "functional_tests" && x.prov.testId === targetTestId && x.prov.route === targetRoute && ["FAIL", "ASSERTION_FAILED", "HTTP_ERROR"].includes(x.prov.tone)) ||
            allValidMeta.find((x) => x.prov.phase === "browser_discovery" && x.prov.route === targetRoute && (x.prov.httpStatus || 0) >= 400)
          : undefined;
        const candSlot = targetCand && targetTest
          ? allValidMeta.find((x) => x.prov.phase === "candidate_verification" && x.prov.testId === targetTestId && x.prov.route === targetRoute && (x.prov.candidateId ? x.prov.candidateId === targetCand.id : shaMatches(x.prov.commitSha, targetSha)) && shaMatches(x.prov.commitSha, targetSha))
          : undefined;
        const postSlot = restoredRec && targetCand && targetTest
          ? allValidMeta.find((x) => x.prov.phase === "post_recovery" && x.prov.testId === targetTestId && x.prov.route === targetRoute && (x.prov.candidateId ? x.prov.candidateId === targetCand.id : shaMatches(x.prov.commitSha, targetSha)) && shaMatches(x.prov.commitSha, targetSha))
          : undefined;
        const showRecoveryStrip = includeScreenshots && (recovery_candidates.length > 0 || recovery_results.length > 0) && Boolean(beforeSlot || candSlot || postSlot);

        return (
          <Reveal className="panel panel-pad" delay={0.05}>
            <h2 style={{ fontSize: 16 }}>Visual screenshot evidence</h2>
            <p className="muted" style={{ fontSize: 12, marginTop: 4 }}>
              {includeScreenshots
                ? `Showing ${dedupPng.length} unique SHA-256-verified PNG capture(s) from ${pngEvidence.length} stored reference(s). Discovery errors and ambiguous legacy captures are labeled honestly.`
                : `${pngEvidence.length} verified screenshot reference(s) stored. Hidden by privacy-conscious default — toggle "Include screenshots" above to view or embed in exports.`}
            </p>
            {showRecoveryStrip && (
              <div style={{ marginTop: 12, padding: 12, borderRadius: 8, background: "#fafbf6", border: "1px solid var(--line)" }}>
                <div style={{ fontSize: 12, fontWeight: 600, marginBottom: 4 }}>Visual recovery comparison (matched on {targetTestId} · {targetRoute})</div>
                <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: 10 }}>
                  {[
                    { heading: "Before recovery", slot: beforeSlot, empty: "No verified initial failure capture matched this test and route." },
                    { heading: "Candidate preview (not deployed)", slot: candSlot, empty: "No matching candidate-phase capture for the eligible/restored revision." },
                    { heading: "After recovery", slot: postSlot, empty: "No matching post-recovery capture for the restored revision." },
                  ].map((col) => (
                    <div key={col.heading} style={{ border: "1px solid var(--line)", borderRadius: 8, background: "#fffefa", padding: 8 }}>
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 6, marginBottom: 6 }}>
                        <strong style={{ fontSize: 11 }}>{col.heading}</strong>
                        <Badge value={col.slot ? col.slot.prov.tone : "MISSING"} label={col.slot ? col.slot.prov.label : "Unavailable"} />
                      </div>
                      {col.slot ? (
                        <a href={evidenceDownloadUrl(inv.id, col.slot.ev.id)} target="_blank" rel="noreferrer" style={{ display: "block" }}>
                          <img src={evidenceDownloadUrl(inv.id, col.slot.ev.id)} alt={col.heading} style={{ width: "100%", height: 150, objectFit: "contain", background: "#f4f3ee", borderRadius: 4, display: "block" }} loading="lazy" />
                          <div className="muted" style={{ fontSize: 11, marginTop: 4 }}>{col.slot.prov.note}</div>
                        </a>
                      ) : (
                        <p className="muted" style={{ fontSize: 11 }}>{col.empty}</p>
                      )}
                    </div>
                  ))}
                </div>
              </div>
            )}
            {includeScreenshots && (
              <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(250px, 1fr))", gap: 12, marginTop: 12 }}>
                {dedupPng.map((ev) => {
                  const prov = classifyUiScreenshot(ev as EvidenceItem & { metadata_json?: Record<string, unknown> }, bundle);
                  return (
                    <a
                      key={ev.id}
                      href={evidenceDownloadUrl(inv.id, ev.id)}
                      target="_blank"
                      rel="noreferrer"
                      style={{ border: "1px solid var(--line)", borderRadius: 8, overflow: "hidden", background: "#fffefa", display: "block" }}
                    >
                      <img
                        src={evidenceDownloadUrl(inv.id, ev.id)}
                        alt={ev.title}
                        style={{ width: "100%", height: 170, objectFit: "contain", background: "#f4f3ee", display: "block" }}
                        loading="lazy"
                      />
                      <div style={{ padding: "8px 10px", fontSize: 12 }}>
                        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 6 }}>
                          <strong style={{ color: "var(--ink)", fontSize: 12 }}>{ev.title}</strong>
                          <Badge value={prov.tone} label={prov.label} />
                        </div>
                        <div className="muted" style={{ fontSize: 11, marginTop: 2 }}>{prov.note}</div>
                      </div>
                    </a>
                  );
                })}
              </div>
            )}
          </Reveal>
        );
      })()}

      {/* Functional Test Results */}
      {currentTests.length > 0 && (
        <Reveal className="panel" delay={0.055}>
          <div className="section-heading">
            <div>
              <h2>Initial functional test results</h2>
              <p>Plain-English descriptions of checks executed before any recovery.</p>
            </div>
          </div>
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>Check</th>
                  <th>Status</th>
                  <th>Observed detail</th>
                  <th style={{ textAlign: "right" }}>Time</th>
                </tr>
              </thead>
              <tbody>
                {currentTests.map((t) => {
                  const info = friendlyTest(t);
                  return (
                    <tr key={t.id}>
                      <td>
                        <strong style={{ fontSize: 13 }}>{info.label}</strong>
                        <div className="muted" style={{ fontSize: 11 }}>{info.why}</div>
                        <code className="mono" style={{ fontSize: 10, color: "var(--muted)" }}>{t.probe_id}</code>
                      </td>
                      <td><Badge value={t.outcome || t.status} label={humanStatus(t.outcome || t.status)} /></td>
                      <td style={{ whiteSpace: "normal", fontSize: 12, color: "var(--muted)", maxWidth: 420 }}>
                        {t.actual_summary === "status=PASS" ? "Passed" : t.actual_summary === "status=FAIL" ? "Failed" : t.actual_summary}
                      </td>
                      <td className="mono muted" style={{ textAlign: "right" }}>{formatDuration(t.duration_ms)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </Reveal>
      )}

      {/* Agent Decisions (honest Timing unavailable for historical 0ms rows!) */}
      <Reveal className="panel" delay={0.06}>
        <div className="section-heading">
          <div>
            <h2>Agent decisions</h2>
            <p>
              {isCleanModeA && agents.length === 0
                ? "All executed functional checks passed. Additional incident investigation was unnecessary."
                : "Each stage’s summary, outcome, and recorded duration."}
            </p>
          </div>
        </div>
        {agents.length > 0 && (
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>Agent</th>
                  <th>Status</th>
                  <th>Summary</th>
                  <th style={{ textAlign: "right" }}>Time</th>
                </tr>
              </thead>
              <tbody>
                {agents.map((a) => (
                  <tr key={a.id}>
                    <td style={{ whiteSpace: "nowrap", fontWeight: 500 }}>{humanAgent(a.agent_name)}</td>
                    <td><Badge value={a.status} label={humanStatus(a.status)} /></td>
                    <td style={{ whiteSpace: "normal", fontSize: 12, color: "var(--muted)", maxWidth: 520 }}>
                      {a.decision_summary}
                    </td>
                    <td className="mono muted" style={{ textAlign: "right", whiteSpace: "nowrap" }}>
                      {formatDuration(a.duration_ms, a.status.toUpperCase() === "COMPLETED")}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Reveal>

      {/* Conflicting Evidence & Recovery Outcome */}
      <div className="grid-2" style={{ marginBottom: 22 }}>
        <Reveal className="panel panel-pad" delay={0.08} style={{ marginBottom: 0 } as never}>
          <h2 style={{ fontSize: 16, marginBottom: 12 }}>Conflicting evidence &amp; sandbox notes</h2>
          {conflicts.length === 0 ? (
            <p>No conflicting observations were detected.</p>
          ) : (
            <div style={{ display: "grid", gap: 10 }}>
              {conflicts.map((c) => (
                <div key={c.id} style={{ borderTop: "1px solid var(--line)", paddingTop: 10 }}>
                  <div style={{ display: "flex", justifyContent: "space-between", gap: 8, alignItems: "center" }}>
                    <strong style={{ fontSize: 12 }}>{humanConflict(c.conflict_type)}</strong>
                    <Badge value={c.resolution_status} />
                  </div>
                  <p style={{ fontSize: 12, marginTop: 4 }}>{c.final_decision || c.description}</p>
                </div>
              ))}
            </div>
          )}
          {sandboxNotes.length > 0 && (
            <div style={{ marginTop: 12, padding: "10px 12px", borderRadius: 7, background: "#fbf3e3", border: "1px solid #e6cfa0", fontSize: 12, display: "flex", gap: 8, alignItems: "flex-start" }}>
              <ShieldAlert size={15} style={{ marginTop: 1 }} />
              <span>{sandboxNotes.length} blocked external network request(s) were isolated by the sandbox and are not counted as application defects.</span>
            </div>
          )}
        </Reveal>

        <Reveal className="panel panel-pad" delay={0.1} style={{ marginBottom: 0 } as never}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 12 }}>
            <h2 style={{ fontSize: 16 }}>Recovery outcome</h2>
            <Badge value={inv.recovery_status} label={humanStatus(inv.recovery_status)} />
          </div>
          <p style={{ color: "var(--ink)", fontSize: 13 }}>
            {latestRec
              ? `${latestRec.summary} Original source repository remains unchanged.`
              : recovery_candidates[0]?.verification_summary || "No rollback was executed for this investigation."}
          </p>
          <div style={{ marginTop: 16, display: "flex", alignItems: "center", gap: 6, fontSize: 12, color: "var(--good-fg)" }}>
            <ShieldCheck size={15} />
            {validEv} of {evidence.length} evidence artifacts passed SHA-256 verification.
          </div>
        </Reveal>
      </div>
    </>
  );
};
