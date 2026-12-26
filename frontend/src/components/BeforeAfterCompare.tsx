import React, { useMemo, useState } from "react";
import { AlertTriangle, CheckCircle2, ShieldCheck } from "lucide-react";
import { Badge } from "./Badge";
import { humanProbe, shortId } from "../lib/format";
import type { Investigation, RecoveryCandidate, RecoveryResult, TestResult } from "../lib/types";

interface Props {
  investigation: Investigation;
  candidate: RecoveryCandidate;
  testResults: TestResult[];
  recoveryResult?: RecoveryResult;
}

type StageKey = "before" | "candidate" | "post";

function changedKeys(a: Record<string, unknown> | null | undefined, b: Record<string, unknown> | null | undefined): Set<string> {
  const keys = new Set<string>([...Object.keys(a || {}), ...Object.keys(b || {})]);
  const diff = new Set<string>();
  for (const k of keys) {
    if (JSON.stringify((a || {})[k]) !== JSON.stringify((b || {})[k])) diff.add(k);
  }
  return diff;
}

export const BeforeAfterCompare: React.FC<Props> = ({
  investigation: inv,
  candidate: cand,
  testResults,
  recoveryResult,
}) => {
  const [stage, setStage] = useState<StageKey>(recoveryResult ? "post" : "candidate");
  const [selectedProbeId, setSelectedProbeId] = useState<string | null>(null);

  const byPhase = useMemo(() => {
    const before: Record<string, TestResult> = {};
    const after: Record<string, TestResult> = {};
    const post: Record<string, TestResult> = {};
    for (const tr of testResults) {
      if (tr.phase === "reproduction" || tr.phase === "experiment") {
        before[tr.probe_id] = tr;
      } else if (tr.phase === "candidate_verification" && tr.candidate_id === cand.id) {
        after[tr.probe_id] = tr;
      } else if (tr.phase === "post_recovery" && tr.candidate_id === cand.id) {
        post[tr.probe_id] = tr;
      }
    }
    return { before, after, post };
  }, [testResults, cand.id]);

  const probes = useMemo(() => {
    const ids = (cand.comparison_matrix || []).map((m) => m.probe_id);
    if (ids.length > 0) return ids;
    return Array.from(new Set([...Object.keys(byPhase.before), ...Object.keys(byPhase.after)]));
  }, [cand.comparison_matrix, byPhase]);

  const activeProbeId = selectedProbeId || probes.find((p) => {
    const m = (cand.comparison_matrix || []).find((x) => x.probe_id === p);
    return m?.outcome === "FIXED" || m?.outcome === "REGRESSION";
  }) || probes[0];

  const bRes = activeProbeId ? byPhase.before[activeProbeId] : undefined;
  const rightMap = stage === "post" ? byPhase.post : byPhase.after;
  const aRes = activeProbeId ? rightMap[activeProbeId] : undefined;
  const diffs = changedKeys(bRes?.response_body, aRes?.response_body);

  return (
    <div className="panel panel-pad">
      <div className="section-heading" style={{ padding: 0, marginBottom: 14 }}>
        <div>
          <h2>Before & after comparison</h2>
          <p>Actual recorded HTTP responses compared side-by-side with changed JSON fields highlighted.</p>
        </div>
        <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
          {[
            { key: "before" as StageKey, label: "1. Before recovery" },
            { key: "candidate" as StageKey, label: "2. Candidate verification" },
            { key: "post" as StageKey, label: "3. Post-recovery", disabled: !recoveryResult },
          ].map((tab) => (
            <button
              key={tab.key}
              type="button"
              disabled={tab.disabled}
              className={`button sm ${stage === tab.key ? "primary" : "secondary"}`}
              onClick={() => setStage(tab.key)}
            >
              {tab.label}
            </button>
          ))}
        </div>
      </div>

      {stage === "candidate" && !recoveryResult && (
        <div className="banner-warn" style={{ marginBottom: 14, padding: "10px 14px", fontSize: 12 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <AlertTriangle size={14} />
            <span>
              <strong>Isolated candidate verification</strong> — tested in a disposable sandbox only. Rollback has <strong>not</strong> been applied yet.
            </span>
          </div>
        </div>
      )}

      {stage === "post" && recoveryResult && (
        <div className={recoveryResult.status === "ROLLBACK_SUCCESSFUL" ? "banner-good" : "banner-bad"} style={{ marginBottom: 14, padding: "10px 14px", fontSize: 12 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <ShieldCheck size={14} />
            <span>
              <strong>Actual post-recovery verification</strong> — {recoveryResult.summary}
            </span>
          </div>
        </div>
      )}

      {/* Side-by-side summary cards */}
      <div className="grid-2" style={{ gap: 12, marginBottom: 14 }}>
        <div style={{ padding: 14, borderRadius: 8, background: "#fdf3ef", border: "1px solid #e7beb6", fontSize: 12, display: "grid", gap: 6 }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <span className="eyebrow" style={{ color: "#9a3420" }}>Current faulty application</span>
            <Badge value="FAIL" label="Faulty" />
          </div>
          <div style={{ fontWeight: 600, fontSize: 15 }}>
            v{inv.app_version || "—"} <code className="mono" style={{ fontSize: 11, color: "var(--muted)" }}>{shortId(cand.current_commit_sha)}</code>
          </div>
          <div style={{ display: "flex", gap: 12, flexWrap: "wrap" }}>
            <span>Health: <strong>OK</strong></span>
            <span>Incident: <strong>{inv.reproduced ? `Reproduced ${inv.reproduction_failures}/${inv.reproduction_attempts}` : "No"}</strong></span>
          </div>
        </div>

        <div
          style={{
            padding: 14,
            borderRadius: 8,
            background: stage === "before" ? "#f7f6f2" : cand.eligible_for_approval || recoveryResult?.status === "ROLLBACK_SUCCESSFUL" ? "#eaf3ea" : "#fbf3e3",
            border: `1px solid ${stage === "before" ? "var(--line)" : cand.eligible_for_approval || recoveryResult?.status === "ROLLBACK_SUCCESSFUL" ? "#b9d5bb" : "#e6cfa0"}`,
            fontSize: 12,
            display: "grid",
            gap: 6,
          }}
        >
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <span className="eyebrow">
              {stage === "post" ? "Restored deployment" : "Proposed recovery candidate"}
            </span>
            <Badge value={stage === "post" && recoveryResult ? recoveryResult.status : cand.status} />
          </div>
          <div style={{ fontWeight: 600, fontSize: 15 }}>
            {cand.candidate_tag || "Ancestor"} <code className="mono" style={{ fontSize: 11, color: "var(--accent-warm)" }}>{shortId(cand.candidate_commit_sha)}</code>
          </div>
          <div style={{ display: "flex", gap: 12, flexWrap: "wrap" }}>
            <span>Health: <strong>{(stage === "post" && recoveryResult ? recoveryResult.post_health_ok : cand.health_ok) ? "OK" : "Fail"}</strong></span>
            <span>Tests: <strong className="mono">{stage === "post" && recoveryResult ? `${recoveryResult.post_regression_passed}/${recoveryResult.post_regression_total}` : `${cand.regression_passed}/${cand.regression_total}`}</strong></span>
            <span>Indep: <strong>{cand.independent_regression_count ?? 0}</strong></span>
            <span>New fail: <strong>{cand.new_regressions?.length || 0}</strong></span>
          </div>
        </div>
      </div>

      {/* Probe selector & JSON diff */}
      {probes.length > 0 && (
        <>
          <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginBottom: 12 }}>
            {probes.map((pid) => {
              const m = (cand.comparison_matrix || []).find((x) => x.probe_id === pid);
              return (
                <button
                  key={pid}
                  type="button"
                  onClick={() => setSelectedProbeId(pid)}
                  className={`button sm ${activeProbeId === pid ? "primary" : "secondary"}`}
                  style={{ fontSize: 11 }}
                >
                  {humanProbe(pid, m?.name)}
                </button>
              );
            })}
          </div>

          <div className="grid-2" style={{ gap: 12, fontSize: 12 }}>
            <div style={{ padding: 12, background: "#fffefa", border: "1px solid var(--line)", borderRadius: 8 }}>
              <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 6 }}>
                <strong>Before ({shortId(cand.current_commit_sha)})</strong>
                <Badge value={bRes?.outcome || bRes?.status || "PENDING"} />
              </div>
              <div className="muted" style={{ fontSize: 11, marginBottom: 6 }}>
                Expected: {bRes?.expected_summary || "—"}
              </div>
              <div style={{ marginBottom: 6 }}>Actual: {bRes?.actual_summary || "Not recorded"}</div>
              {bRes?.response_body && (
                <div style={{ background: "#fafbf6", border: "1px solid var(--line)", borderRadius: 6, padding: 8, fontFamily: "ui-monospace, monospace", fontSize: 11 }}>
                  {Object.entries(bRes.response_body).map(([k, v]) => (
                    <div
                      key={k}
                      style={{
                        background: diffs.has(k) ? "#fbece9" : "transparent",
                        padding: "1px 4px",
                        borderRadius: 3,
                      }}
                    >
                      <span style={{ color: "var(--muted)" }}>{k}:</span> {JSON.stringify(v)}
                    </div>
                  ))}
                </div>
              )}
            </div>

            <div style={{ padding: 12, background: "#fffefa", border: "1px solid var(--line)", borderRadius: 8 }}>
              <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 6 }}>
                <strong>
                  {stage === "before"
                    ? "Candidate (not compared yet)"
                    : stage === "post"
                      ? `Post-recovery (${shortId(recoveryResult?.restored_commit_sha || cand.candidate_commit_sha)})`
                      : `Candidate (${shortId(cand.candidate_commit_sha)})`}
                </strong>
                {stage !== "before" && <Badge value={aRes?.outcome || aRes?.status || "PENDING"} />}
              </div>
              {stage === "before" ? (
                <p className="muted">Switch to Candidate Verification or Post-Recovery to compare side-by-side HTTP responses.</p>
              ) : (
                <>
                  <div className="muted" style={{ fontSize: 11, marginBottom: 6 }}>
                    Expected: {aRes?.expected_summary || bRes?.expected_summary || "—"}
                  </div>
                  <div style={{ marginBottom: 6 }}>Actual: {aRes?.actual_summary || "Not recorded"}</div>
                  {aRes?.response_body && (
                    <div style={{ background: "#fafbf6", border: "1px solid var(--line)", borderRadius: 6, padding: 8, fontFamily: "ui-monospace, monospace", fontSize: 11 }}>
                      {Object.entries(aRes.response_body).map(([k, v]) => (
                        <div
                          key={k}
                          style={{
                            background: diffs.has(k) ? "#eaf3ea" : "transparent",
                            padding: "1px 4px",
                            borderRadius: 3,
                            fontWeight: diffs.has(k) ? 600 : 400,
                          }}
                        >
                          <span style={{ color: "var(--muted)" }}>{k}:</span> {JSON.stringify(v)}
                        </div>
                      ))}
                    </div>
                  )}
                  {diffs.size > 0 && (
                    <div style={{ marginTop: 8, fontSize: 11, color: "var(--good-fg)", display: "flex", alignItems: "center", gap: 5 }}>
                      <CheckCircle2 size={12} />
                      Changed fields highlighted: {Array.from(diffs).join(", ")}
                    </div>
                  )}
                </>
              )}
            </div>
          </div>
        </>
      )}
    </div>
  );
};
