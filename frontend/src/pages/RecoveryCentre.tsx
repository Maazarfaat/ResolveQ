import React, { useEffect, useState } from "react";
import { AlertTriangle, Check, CheckCircle2, Copy, RotateCcw, ShieldCheck, XCircle } from "lucide-react";
import { Badge } from "../components/Badge";
import { BeforeAfterCompare } from "../components/BeforeAfterCompare";
import { GitRecoveryTimeline } from "../components/GitRecoveryTimeline";
import { Empty, Reveal } from "../components/ui";
import { humanProbe, shortId } from "../lib/format";
import type { InvestigationBundle } from "../lib/types";

interface Props {
  bundle: InvestigationBundle | undefined;
  busy: boolean;
  onApprove: (candidateId: string, approver: string, comment: string) => void;
  onReject: (candidateId: string, approver: string, comment: string) => void;
  onExecute: (candidateId: string, approver: string, comment: string) => void;
}

export const RecoveryCentre: React.FC<Props> = ({
  bundle,
  busy,
  onApprove,
  onReject,
  onExecute,
}) => {
  const [approver, setApprover] = useState("");
  const [comment, setComment] = useState("");
  const [copiedHash, setCopiedHash] = useState<string | null>(null);
  const [formHint, setFormHint] = useState<string | null>(null);
  const [selectedCandId, setSelectedCandId] = useState<string | null>(null);

  const investigationId = bundle?.investigation.id ?? null;

  // Strictly isolate form state whenever the user switches investigations or recovery candidates.
  // Prevents stale approval notes from one investigation leaking into another!
  useEffect(() => {
    setApprover("");
    setComment("");
    setFormHint(null);
    setSelectedCandId(null);
  }, [investigationId]);

  useEffect(() => {
    setComment("");
    setFormHint(null);
  }, [selectedCandId]);

  if (!bundle) {
    return (
      <div className="panel">
        <Empty
          title="No recovery candidate."
          text="Select an investigation to compare versions and review recovery eligibility."
        />
      </div>
    );
  }

  const { investigation: inv, recovery_candidates, recovery_approvals, recovery_results, evidence } = bundle;
  const managedDeploy = bundle.managed_deployment;
  const validEvidenceCount = (evidence || []).filter((e) => e.integrity?.valid).length;
  const preferredCand =
    recovery_candidates.find((c) => c.eligible_for_approval) || recovery_candidates[0];
  const cand =
    recovery_candidates.find((c) => c.id === selectedCandId) || preferredCand;
  const latestResult = recovery_results.find((r) => !cand || r.candidate_id === cand.id) || recovery_results[0];

  const suggestedNote = (() => {
    if (!cand) return "";
    const tagOrSha = cand.candidate_tag ? `${cand.candidate_tag} (${shortId(cand.candidate_commit_sha)})` : shortId(cand.candidate_commit_sha);
    // Identify affected browser pages vs API endpoints strictly from recorded test_results / comparison_matrix
    const matrixIds = new Set((cand.comparison_matrix || []).filter((r) => r.before_status !== "PASS").map((r) => r.probe_id));
    const failedTests = (bundle.test_results || []).filter(
      (t) => t.phase !== "candidate_verification" && t.phase !== "post_recovery" && (t.status === "FAIL" || matrixIds.has(t.probe_id))
    );
    const isBrowser = failedTests.some((t) => String(t.http_method || "").toUpperCase() === "UI");
    const targets = Array.from(
      new Set(
        failedTests
          .map((t) => {
            const ep = String(t.endpoint || "").trim();
            if (!ep) return "";
            if (isBrowser) return ep;
            return `${String(t.http_method || "HTTP").toUpperCase()} ${ep}`;
          })
          .filter(Boolean)
      )
    ).slice(0, 3);
    const targetPhrase = targets.length > 0
      ? `${isBrowser ? "affected page(s)" : "affected endpoint(s)"} ${targets.join(", ")}`
      : "the reported incident";

    if (cand.status === "INSUFFICIENT_REGRESSION_COVERAGE") {
      return `Held ${tagOrSha}: insufficient independent regression coverage for ${targetPhrase}. Add checks for unaffected behavior before approval.`;
    }
    if (!cand.eligible_for_approval) {
      const regCount = cand.new_regressions?.length || 0;
      if (cand.repro_fixed && regCount > 0) {
        return `Rejected ${tagOrSha}: resolves ${targetPhrase} but introduces ${regCount} regression failure${regCount === 1 ? "" : "s"} (${cand.regression_passed}/${cand.regression_total} passed).`;
      }
      return `Rejected ${tagOrSha}: ${cand.block_reason || "candidate failed mandatory verification checks."} (${cand.regression_passed}/${cand.regression_total} passed).`;
    }
    return `Approved rollback to ${tagOrSha} after verifying ${targetPhrase} and ${cand.regression_passed}/${cand.regression_total} mandatory checks passed.`;
  })();

  const auditBlocked = Boolean(inv.verification_audit?.blocks_recovery_approval);

  const handleDecision = (kind: "approve" | "reject" | "execute") => {
    if (!cand) return;
    if (kind === "approve" && !cand.eligible_for_approval) {
      setFormHint("Blocked candidates cannot be approved.");
      return;
    }
    if (kind !== "execute" && (!approver.trim() || !comment.trim())) {
      setFormHint("Enter both a reviewer name and a decision note before recording your decision.");
      return;
    }
    setFormHint(null);
    const reviewer = approver.trim() || "verified-operator";
    const note = comment.trim() || suggestedNote;
    if (kind === "approve") onApprove(cand.id, reviewer, note);
    else if (kind === "reject") onReject(cand.id, reviewer, note);
    else onExecute(cand.id, reviewer, note);
  };

  const copyHash = (hash: string) => {
    navigator.clipboard?.writeText(hash).catch(() => {});
    setCopiedHash(hash);
    window.setTimeout(() => setCopiedHash(null), 2000);
  };

  const steps = (() => {
    if (!cand) {
      return [
        { label: "Candidate selected", sub: "Pending", state: "" },
        { label: "Incident retested", sub: "Pending", state: "" },
        { label: "Regression verified", sub: "Pending", state: "" },
        { label: "Approval required", sub: "Pending", state: "" },
        { label: "Recovery completed", sub: "Pending", state: "" },
      ];
    }
    const blocked = !cand.eligible_for_approval;
    const approved = cand.status === "APPROVED" || cand.status === "ROLLBACK_SUCCESSFUL";
    const completed = latestResult?.status === "ROLLBACK_SUCCESSFUL";
    return [
      { label: "Candidate selected", sub: shortId(cand.candidate_commit_sha), state: "done" },
      { label: "Incident retested", sub: cand.repro_fixed ? "Fixed" : "Still failing", state: cand.repro_fixed ? "done" : "blocked" },
      {
        label: "Regression verified",
        sub: `${cand.regression_passed}/${cand.regression_total} passed`,
        state: cand.regression_failed === 0 ? "done" : "blocked",
      },
      {
        label: "Approval required",
        sub: blocked ? "Blocked" : approved ? "Approved" : cand.status === "REJECTED" ? "Rejected" : "Waiting",
        state: blocked || cand.status === "REJECTED" ? "blocked" : approved ? "done" : "current",
      },
      {
        label: "Recovery completed",
        sub: completed ? "Verified" : blocked ? "Stopped" : "Pending",
        state: completed ? "done" : blocked ? "blocked" : "",
      },
    ];
  })();

  const conciseBlockMessage = (() => {
    if (!cand || cand.eligible_for_approval) return "";
    const count = cand.new_regressions?.length || 0;
    if (cand.repro_fixed && count > 0) {
      return `The candidate resolves the reported incident, but introduces ${count} new regression failure${count === 1 ? "" : "s"}.`;
    }
    return cand.block_reason || "Mandatory verification checks did not pass.";
  })();

  return (
    <>
      <Reveal className="page-heading">
        <div>
          <span className="eyebrow">Safe version rollback</span>
          <h1>Recovery</h1>
          <p>Compare the current release with the earlier candidate before approving changes.</p>
        </div>
        <Badge value={inv.recovery_status} />
      </Reveal>

      {!cand ? (
        <div className="panel">
          <Empty
            title={
              inv.recovery_status === "INSUFFICIENT_EVIDENCE"
                ? "Insufficient evidence for recovery."
                : inv.recovery_status === "RECOVERY_UNSUPPORTED"
                  ? "Recovery unsupported for this repository."
                  : inv.recovery_status === "NO_SAFE_CANDIDATE"
                    ? "No safe recovery candidate found."
                    : "No recovery required."
            }
            text={
              inv.recovery_status !== "NOT_REQUIRED" && inv.diagnosis_summary
                ? inv.diagnosis_summary
                : "No confirmed defects requiring rollback candidate evaluation were recorded for this investigation."
            }
          />
        </div>
      ) : (
        <>
          {/* Verification Sequence Stepper */}
          <Reveal className="panel">
            <div className="recovery-stepper">
              {steps.map((s) => (
                <div key={s.label} className={`rec-step ${s.state}`}>
                  {s.state === "done" ? (
                    <CheckCircle2 size={15} />
                  ) : s.state === "blocked" ? (
                    <XCircle size={15} />
                  ) : (
                    <AlertTriangle size={15} />
                  )}
                  <div>
                    <strong>{s.label}</strong>
                    <small>{s.sub}</small>
                  </div>
                </div>
              ))}
            </div>
          </Reveal>

          {/* Phase 7B: Interactive Git Recovery Timeline */}
          <Reveal delay={0.025}>
            <GitRecoveryTimeline
              investigation={inv}
              commits={bundle.repository_commits || []}
              candidates={recovery_candidates}
              testResults={bundle.test_results || []}
              selectedCandidateId={cand.id}
              onSelectCandidate={(id) => setSelectedCandId(id)}
            />
          </Reveal>

          {/* Phase 7C: Side-by-Side Before & After Comparison */}
          <Reveal delay={0.03}>
            <BeforeAfterCompare
              investigation={inv}
              candidate={cand}
              testResults={bundle.test_results || []}
              recoveryResult={latestResult}
            />
          </Reveal>

          {/* Multi-Candidate Comparison Table */}
          {recovery_candidates.length > 0 && (
            <Reveal className="panel" delay={0.03}>
              <div className="section-heading">
                <div>
                  <h2>
                    Evaluated candidates <span className="count">{recovery_candidates.length}</span>
                  </h2>
                  <p>Ancestor commits tested independently in isolated sandboxes. Nearest safe revision is preferred.</p>
                </div>
              </div>
              <div className="table-scroll">
                <table>
                  <thead>
                    <tr>
                      <th>Commit</th>
                      <th>Version</th>
                      <th>Health</th>
                      <th>Incident</th>
                      <th>Regressions</th>
                      <th>Independent</th>
                      <th>New failures</th>
                      <th>Recommendation</th>
                    </tr>
                  </thead>
                  <tbody>
                    {recovery_candidates.map((c) => (
                      <tr
                        key={c.id}
                        onClick={() => setSelectedCandId(c.id)}
                        className={!c.eligible_for_approval ? "row-alert" : ""}
                        style={{
                          cursor: "pointer",
                          outline: cand?.id === c.id ? "2px solid var(--accent)" : "none",
                          outlineOffset: "-2px",
                        }}
                      >
                        <td>
                          <code style={{ color: "var(--accent-warm)", fontSize: 12 }}>{shortId(c.candidate_commit_sha)}</code>
                          <div className="muted" style={{ fontSize: 11, maxWidth: 200, overflow: "hidden", textOverflow: "ellipsis" }}>
                            {c.candidate_message}
                          </div>
                        </td>
                        <td>{c.candidate_tag || "—"}</td>
                        <td><Badge value={c.health_ok ? "PASS" : "FAIL"} label={c.health_ok ? "Healthy" : "Failed"} /></td>
                        <td><Badge value={c.repro_fixed ? "FIXED" : "STILL_FAILING"} /></td>
                        <td className="mono">{c.regression_passed}/{c.regression_total}</td>
                        <td className="mono">{c.independent_regression_count ?? 0}</td>
                        <td className="mono">{c.new_regressions?.length || 0}</td>
                        <td>
                          <Badge
                            value={c.status}
                            label={
                              c.status === "INSUFFICIENT_REGRESSION_COVERAGE"
                                ? "Needs coverage"
                                : c.eligible_for_approval
                                  ? "Safe candidate"
                                  : c.status === "ROLLBACK_SUCCESSFUL"
                                    ? "Recovered"
                                    : c.status === "APPROVED"
                                      ? "Approved"
                                      : "Blocked"
                            }
                          />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Reveal>
          )}

          {/* Status Banner */}
          <Reveal
            delay={0.04}
            className={
              cand.eligible_for_approval && !auditBlocked
                ? "banner-good"
                : cand.status === "INSUFFICIENT_REGRESSION_COVERAGE"
                  ? "banner-warn"
                  : "banner-bad"
            }
            style={{ marginBottom: 20 }}
          >
            <div style={{ display: "flex", alignItems: "flex-start", gap: 10 }}>
              {cand.eligible_for_approval && !auditBlocked ? (
                <ShieldCheck size={18} style={{ marginTop: 2 }} />
              ) : cand.status === "INSUFFICIENT_REGRESSION_COVERAGE" ? (
                <AlertTriangle size={18} style={{ marginTop: 2 }} />
              ) : (
                <XCircle size={18} style={{ marginTop: 2 }} />
              )}
              <div>
                <strong>
                  {latestResult?.status === "ROLLBACK_SUCCESSFUL"
                    ? "Recovery successful"
                    : cand.status === "REJECTED"
                      ? "Candidate rejected"
                      : cand.status === "INSUFFICIENT_REGRESSION_COVERAGE"
                        ? "Insufficient regression coverage"
                        : auditBlocked
                          ? "Approval blocked by verification audit"
                          : cand.eligible_for_approval
                            ? "Ready for approval"
                            : "Rollback blocked"}
                </strong>
                <p>
                  {latestResult?.status === "ROLLBACK_SUCCESSFUL"
                    ? `Managed deployment restored to ${cand.candidate_tag || shortId(cand.candidate_commit_sha)} and verified (${latestResult.post_regression_passed}/${latestResult.post_regression_total} checks passed).`
                    : cand.status === "REJECTED"
                      ? "This candidate was rejected during human review and no rollback was executed."
                      : cand.status === "INSUFFICIENT_REGRESSION_COVERAGE"
                        ? "Health check and reproduction fix passed, but independent regression checks covering unaffected behavior are missing."
                        : auditBlocked
                          ? "Unresolved material conflicts, inconsistent probe results, or tampered evidence prevent recovery approval."
                          : cand.eligible_for_approval
                            ? `All ${cand.regression_passed}/${cand.regression_total} verification checks passed and the reported incident is fixed.`
                            : conciseBlockMessage}
                </p>
                {cand.missing_coverage && cand.missing_coverage.length > 0 && (
                  <ul style={{ margin: "8px 0 0", paddingLeft: 18, fontSize: 12 }}>
                    {cand.missing_coverage.map((m, idx) => (
                      <li key={idx}>{m}</li>
                    ))}
                  </ul>
                )}
              </div>
            </div>
          </Reveal>

          {/* Side-by-side Version Comparison */}
          <Reveal className="grid-2" delay={0.06} style={{ marginBottom: 22 } as never}>
            <div className="panel panel-pad" style={{ marginBottom: 0 }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 10 }}>
                <span className="eyebrow">Current version</span>
                <Badge value="FAIL" label="Faulty" />
              </div>
              <div style={{ fontSize: 22, fontWeight: 500, letterSpacing: "-0.5px" }}>
                v{inv.app_version || "1.1.0"}
              </div>
              <div style={{ display: "flex", alignItems: "center", gap: 8, marginTop: 8, fontSize: 12 }}>
                <code style={{ color: "var(--muted)" }}>{shortId(cand.current_commit_sha)}</code>
                <button
                  className="icon-button"
                  style={{ width: 26, height: 26 }}
                  title="Copy full commit hash"
                  onClick={() => copyHash(cand.current_commit_sha)}
                >
                  {copiedHash === cand.current_commit_sha ? <Check size={13} /> : <Copy size={13} />}
                </button>
              </div>
              <p style={{ marginTop: 10, fontSize: 12 }}>
                Incident reproduced {inv.reproduction_failures} of {inv.reproduction_attempts} times.
              </p>
            </div>

            <div className="panel panel-pad" style={{ marginBottom: 0 }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 10 }}>
                <span className="eyebrow">Candidate version</span>
                <Badge value={cand.status} />
              </div>
              <div style={{ fontSize: 22, fontWeight: 500, letterSpacing: "-0.5px" }}>
                {cand.candidate_tag || "Previous commit"}
              </div>
              <div style={{ display: "flex", alignItems: "center", gap: 8, marginTop: 8, fontSize: 12 }}>
                <code style={{ color: "var(--accent-warm)" }}>{shortId(cand.candidate_commit_sha)}</code>
                <button
                  className="icon-button"
                  style={{ width: 26, height: 26 }}
                  title="Copy full commit hash"
                  onClick={() => copyHash(cand.candidate_commit_sha)}
                >
                  {copiedHash === cand.candidate_commit_sha ? <Check size={13} /> : <Copy size={13} />}
                </button>
              </div>
              <p style={{ marginTop: 10, fontSize: 12 }}>{cand.candidate_message}</p>
            </div>
          </Reveal>

          {/* Before / After Verification Matrix */}
          <Reveal className="panel" delay={0.08}>
            <div className="section-heading">
              <div>
                <h2>Before & after checks</h2>
                <p>Same mandatory test suite executed against both revisions.</p>
              </div>
              <span className="count">{cand.regression_passed}/{cand.regression_total} passed</span>
            </div>
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>Test</th>
                    <th>Current</th>
                    <th>Candidate</th>
                    <th>Outcome</th>
                    <th>Candidate detail</th>
                  </tr>
                </thead>
                <tbody>
                  {(cand.comparison_matrix || []).map((row) => (
                    <tr key={row.probe_id} className={row.outcome === "REGRESSION" ? "row-alert" : ""}>
                      <td>
                        <strong style={{ fontWeight: 500 }} title={row.probe_id}>
                          {humanProbe(row.probe_id, row.name)}
                        </strong>
                      </td>
                      <td>
                        <Badge value={row.before_status} />
                      </td>
                      <td>
                        <Badge value={row.after_status} />
                      </td>
                      <td>
                        <Badge value={row.outcome} />
                      </td>
                      <td style={{ maxWidth: 340, whiteSpace: "normal", fontSize: 11, color: "var(--muted)" }}>
                        {row.after_summary}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Reveal>

          {/* Approval Controls */}
          <Reveal className="panel panel-pad" delay={0.1}>
            <h2 style={{ fontSize: 16, marginBottom: 4 }}>Approval & recovery action</h2>
            <p style={{ fontSize: 12, marginBottom: 16 }}>
              Approvals are bound strictly to this verified revision and test matrix.
            </p>
            <div className="grid-2" style={{ marginBottom: 14 }}>
              <div>
                <label htmlFor="rq-approver" className="field-label">Reviewer name *</label>
                <input
                  id="rq-approver"
                  placeholder="e.g. Alex Rivera"
                  value={approver}
                  onChange={(e) => { setApprover(e.target.value); setFormHint(null); }}
                />
              </div>
              <div>
                <label htmlFor="rq-comment" className="field-label">Decision note *</label>
                <input
                  id="rq-comment"
                  placeholder={suggestedNote}
                  value={comment}
                  onChange={(e) => { setComment(e.target.value); setFormHint(null); }}
                />
              </div>
            </div>
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 10, flexWrap: "wrap", marginBottom: 14, fontSize: 12 }}>
              <span className="muted">
                Derived summary: <strong style={{ color: "var(--ink)", fontWeight: 500 }}>{suggestedNote}</strong>
              </span>
              <button
                type="button"
                className="text-link"
                style={{ fontSize: 11, color: "var(--accent-warm)" }}
                onClick={() => { setComment(suggestedNote); setFormHint(null); }}
              >
                Use derived summary
              </button>
            </div>
            {formHint && (
              <div className="banner-warn" style={{ marginBottom: 14, padding: "10px 14px" }} role="alert">
                <p style={{ marginTop: 0 }}>{formHint}</p>
              </div>
            )}
            <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
              <button
                className="button good-btn"
                disabled={
                  busy ||
                  auditBlocked ||
                  !cand.eligible_for_approval ||
                  cand.status === "INSUFFICIENT_REGRESSION_COVERAGE" ||
                  cand.status === "ROLLBACK_SUCCESSFUL" ||
                  cand.status === "APPROVED" ||
                  cand.status === "REJECTED" ||
                  !approver.trim() ||
                  !comment.trim()
                }
                onClick={() => handleDecision("approve")}
              >
                <CheckCircle2 size={15} />
                Approve {cand.candidate_tag || shortId(cand.candidate_commit_sha)}
              </button>
              <button
                className="button danger-btn"
                disabled={
                  busy ||
                  cand.status === "ROLLBACK_SUCCESSFUL" ||
                  cand.status === "REJECTED" ||
                  !approver.trim() ||
                  !comment.trim()
                }
                onClick={() => handleDecision("reject")}
              >
                <XCircle size={15} />
                Reject candidate
              </button>
              <button
                className="button primary"
                disabled={busy || !cand.eligible_for_approval || cand.status !== "APPROVED"}
                onClick={() => handleDecision("execute")}
              >
                <RotateCcw size={15} />
                Execute rollback & verify
              </button>
            </div>

            {recovery_approvals.length > 0 && (
              <details className="disclosure" style={{ marginTop: 18 }}>
                <summary>Approval audit history ({recovery_approvals.length})</summary>
                <div className="disclosure-body" style={{ display: "grid", gap: 8, fontSize: 12 }}>
                  {recovery_approvals.map((a) => (
                    <div key={a.id} style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
                      <Badge value={a.decision} />
                      <strong>{a.approver_name}</strong>
                      <code style={{ fontSize: 11, color: "var(--muted)" }}>{shortId(a.bound_commit_sha)}</code>
                      <span className="muted">{new Date(a.decided_at).toLocaleString()}</span>
                    </div>
                  ))}
                </div>
              </details>
            )}

            {cand.diff_summary && (
              <details className="disclosure" style={{ marginTop: 8 }}>
                <summary>View Git diff between revisions</summary>
                <div className="disclosure-body">
                  <pre className="code-block">{cand.diff_summary}</pre>
                </div>
              </details>
            )}
          </Reveal>

          {latestResult && (
            <Reveal
              className={
                latestResult.status === "ROLLBACK_SUCCESSFUL"
                  ? "banner-good"
                  : latestResult.status === "ALREADY_AT_TARGET"
                    ? "banner-warn"
                    : "banner-bad"
              }
            >
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
                <strong>Post-recovery verification</strong>
                <Badge value={latestResult.status} />
              </div>
              <p>{latestResult.summary}</p>
              <div
                style={{
                  display: "grid",
                  gridTemplateColumns: "repeat(auto-fit, minmax(190px, 1fr))",
                  gap: 8,
                  marginTop: 12,
                  fontSize: 12,
                }}
              >
                <div>
                  <span className="muted" style={{ display: "block", fontSize: 11 }}>Original source commit</span>
                  <code className="mono">{shortId(cand.current_commit_sha)}</code>
                </div>
                <div>
                  <span className="muted" style={{ display: "block", fontSize: 11 }}>Managed deploy before</span>
                  <code className="mono">{shortId(latestResult.deployment_before_sha || latestResult.previous_commit_sha)}</code>
                </div>
                <div>
                  <span className="muted" style={{ display: "block", fontSize: 11 }}>Approved target commit</span>
                  <code className="mono">{shortId(cand.candidate_commit_sha)}</code>
                </div>
                <div>
                  <span className="muted" style={{ display: "block", fontSize: 11 }}>Managed deploy after</span>
                  <code className="mono">{shortId(latestResult.deployment_after_sha || latestResult.restored_commit_sha)}</code>
                </div>
                <div>
                  <span className="muted" style={{ display: "block", fontSize: 11 }}>Post-recovery checks</span>
                  <strong className="mono">{latestResult.post_regression_passed}/{latestResult.post_regression_total} passed</strong>
                </div>
                <div>
                  <span className="muted" style={{ display: "block", fontSize: 11 }}>Evidence integrity</span>
                  <strong className="mono">{validEvidenceCount}/{evidence.length} valid</strong>
                </div>
                <div>
                  <span className="muted" style={{ display: "block", fontSize: 11 }}>Executed at</span>
                  <span className="mono">{new Date(latestResult.executed_at).toLocaleString()}</span>
                </div>
                {latestResult.restored_on_failure && (
                  <div>
                    <span className="muted" style={{ display: "block", fontSize: 11 }}>Failure safeguard</span>
                    <strong>Restored previous HEAD</strong>
                  </div>
                )}
              </div>
            </Reveal>
          )}

          {managedDeploy && (
            <Reveal className="panel panel-pad" delay={0.11}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 10, flexWrap: "wrap", marginBottom: 10 }}>
                <div>
                  <h2 style={{ fontSize: 15 }}>Isolated managed deployment state</h2>
                  <p style={{ fontSize: 12 }}>Scoped strictly to this investigation — original source repository is never modified.</p>
                </div>
                <Badge value={managedDeploy.exists ? "READY" : "PENDING"} label={managedDeploy.exists ? "Isolated copy ready" : "Not initialized yet"} />
              </div>
              <div
                style={{
                  display: "grid",
                  gridTemplateColumns: "repeat(auto-fit, minmax(210px, 1fr))",
                  gap: 10,
                  fontSize: 12,
                }}
              >
                <div style={{ padding: "8px 10px", background: "#fafbf6", border: "1px solid var(--line)", borderRadius: 6 }}>
                  <span className="muted" style={{ display: "block", fontSize: 11 }}>Original source commit</span>
                  <code className="mono">{shortId(cand.current_commit_sha)}</code>
                </div>
                <div style={{ padding: "8px 10px", background: "#fafbf6", border: "1px solid var(--line)", borderRadius: 6 }}>
                  <span className="muted" style={{ display: "block", fontSize: 11 }}>Deployment folder</span>
                  <code className="mono">{managedDeploy.folder}</code>
                </div>
                <div style={{ padding: "8px 10px", background: "#fafbf6", border: "1px solid var(--line)", borderRadius: 6 }}>
                  <span className="muted" style={{ display: "block", fontSize: 11 }}>Live deployment HEAD</span>
                  <code className="mono">{managedDeploy.head_commit ? shortId(managedDeploy.head_commit) : "—"}</code>
                </div>
                <div style={{ padding: "8px 10px", background: "#fafbf6", border: "1px solid var(--line)", borderRadius: 6 }}>
                  <span className="muted" style={{ display: "block", fontSize: 11 }}>Evidence integrity</span>
                  <strong className="mono">{validEvidenceCount}/{evidence.length} SHA-256 verified</strong>
                </div>
              </div>
            </Reveal>
          )}
        </>
      )}
    </>
  );
};
