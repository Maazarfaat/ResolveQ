import React, { useMemo, useState } from "react";
import { AlertTriangle, CheckCircle2, FileCode2, GitCommitHorizontal, ShieldAlert, XCircle } from "lucide-react";
import { Badge } from "./Badge";
import { formatDate, shortId } from "../lib/format";
import type { CommitInfo, Investigation, RecoveryCandidate, TestResult } from "../lib/types";

interface Props {
  investigation: Investigation;
  commits: CommitInfo[];
  candidates: RecoveryCandidate[];
  testResults: TestResult[];
  selectedCandidateId: string | null;
  onSelectCandidate: (candidateId: string) => void;
}

function parseChangedFiles(diff: string | null | undefined): string[] {
  if (!diff) return [];
  const files = new Set<string>();
  for (const line of diff.split("\n")) {
    const m = line.match(/^diff --git a\/(.+?) b\/(.+?)$/);
    if (m) files.add(m[2]);
    else if (line.startsWith("+++ b/")) files.add(line.slice(6).trim());
  }
  return Array.from(files);
}

type RevKind = "faulty" | "suspected" | "blocked" | "awaiting" | "coverage" | "safe" | "unevaluated";

const KIND_STYLE: Record<RevKind, { border: string; bg: string; label: string; badge: string }> = {
  faulty: { border: "#ac4c2a", bg: "#fdf3ef", label: "Confirmed faulty", badge: "FAIL" },
  suspected: { border: "#c66b47", bg: "#fcf4f0", label: "Suspected bug-introducer", badge: "HIGH" },
  blocked: { border: "#a44028", bg: "#fbece9", label: "Blocked candidate", badge: "ROLLBACK_BLOCKED" },
  awaiting: { border: "#966526", bg: "#fbf3e3", label: "Awaiting approval", badge: "AWAITING_APPROVAL" },
  coverage: { border: "#966526", bg: "#fbf3e3", label: "Needs coverage", badge: "INSUFFICIENT_REGRESSION_COVERAGE" },
  safe: { border: "#456447", bg: "#eaf3ea", label: "Verified recovery", badge: "ROLLBACK_SUCCESSFUL" },
  unevaluated: { border: "#e6e6df", bg: "#fafaf6", label: "Unevaluated", badge: "PENDING" },
};

export const GitRecoveryTimeline: React.FC<Props> = ({
  investigation: inv,
  commits,
  candidates,
  testResults,
  selectedCandidateId,
  onSelectCandidate,
}) => {
  const [selectedSha, setSelectedSha] = useState<string | null>(inv.current_commit_sha);

  const candBySha = useMemo(() => {
    const map: Record<string, RecoveryCandidate> = {};
    for (const c of candidates) map[c.candidate_commit_sha] = c;
    return map;
  }, [candidates]);

  // Display chronological oldest -> newest (Git timeline)
  const ordered = useMemo(() => {
    if (commits.length > 0) return [...commits].reverse();
    const synth: CommitInfo[] = [];
    const seen = new Set<string>();
    for (const c of [...candidates].reverse()) {
      if (!seen.has(c.candidate_commit_sha)) {
        seen.add(c.candidate_commit_sha);
        synth.push({
          commit_sha: c.candidate_commit_sha,
          short_sha: c.candidate_short_sha,
          message: c.candidate_message,
          author: "",
          committed_at: c.verified_at || "",
          tags: c.candidate_tag ? [c.candidate_tag] : [],
        });
      }
    }
    if (inv.current_commit_sha && !seen.has(inv.current_commit_sha)) {
      synth.push({
        commit_sha: inv.current_commit_sha,
        short_sha: shortId(inv.current_commit_sha),
        message: "Current investigated revision",
        author: "",
        committed_at: inv.started_at || "",
        tags: inv.app_version ? [`v${inv.app_version}`] : [],
      });
    }
    return synth;
  }, [commits, candidates, inv]);

  // Determine suspected bug-introducing commit ONLY with genuine comparative evidence:
  // oldest failing commit whose immediate parent passed the reproduction check!
  const suspectedIntroducerSha = useMemo(() => {
    for (let i = 1; i < ordered.length; i++) {
      const prev = ordered[i - 1];
      const curr = ordered[i];
      const prevCand = candBySha[prev.commit_sha];
      const currCand = candBySha[curr.commit_sha];
      const prevFixed = prevCand?.repro_fixed === true;
      const currFails =
        (currCand && currCand.repro_fixed === false) ||
        (curr.commit_sha === inv.current_commit_sha && inv.reproduced);
      if (prevFixed && currFails) return curr.commit_sha;
    }
    return null;
  }, [ordered, candBySha, inv]);

  const activeSha = selectedSha || candidates.find((c) => c.eligible_for_approval)?.candidate_commit_sha || inv.current_commit_sha;
  const activeCommit = ordered.find((c) => c.commit_sha === activeSha) || ordered[ordered.length - 1];
  const activeCand = activeCommit ? candBySha[activeCommit.commit_sha] : undefined;
  const isCurrent = activeCommit?.commit_sha === inv.current_commit_sha;
  const activeDiff = activeCand?.diff_summary || (isCurrent ? inv.diff_summary : null);
  const changedFiles = parseChangedFiles(activeDiff);

  const commitTests = useMemo(() => {
    if (!activeCommit) return [];
    if (activeCand) {
      return testResults.filter((t) => t.candidate_id === activeCand.id && t.phase === "candidate_verification");
    }
    if (isCurrent) {
      return testResults.filter((t) => t.phase === "experiment" || t.phase === "reproduction");
    }
    return [];
  }, [activeCommit, activeCand, isCurrent, testResults]);

  const passedTests = commitTests.filter((t) => t.status === "PASS");
  const failedTests = commitTests.filter((t) => t.status !== "PASS");

  if (ordered.length === 0) return null;

  return (
    <div className="panel panel-pad">
      <div className="section-heading" style={{ padding: 0, marginBottom: 14 }}>
        <div>
          <h2>Git recovery timeline</h2>
          <p>Chronological revision history. Select any commit to inspect changed files, diff, and test evidence.</p>
        </div>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", fontSize: 10 }}>
          <span className="evidence-pill" style={{ background: "#fdf3ef", color: "#ac4c2a", border: "1px solid #e7beb6" }}>Faulty</span>
          <span className="evidence-pill" style={{ background: "#fbece9", color: "#a44028", border: "1px solid #e7beb6" }}>Blocked</span>
          <span className="evidence-pill" style={{ background: "#fbf3e3", color: "#966526", border: "1px solid #e6cfa0" }}>Approval / Coverage</span>
          <span className="evidence-pill" style={{ background: "#eaf3ea", color: "#456447", border: "1px solid #b9d5bb" }}>Verified</span>
        </div>
      </div>

      {/* Horizontal / responsive chronological timeline */}
      <div
        style={{
          display: "grid",
          gridTemplateColumns: `repeat(auto-fit, minmax(210px, 1fr))`,
          gap: 12,
        }}
      >
        {ordered.map((c, idx) => {
          const cand = candBySha[c.commit_sha];
          const curr = c.commit_sha === inv.current_commit_sha;
          let kind: RevKind = "unevaluated";
          if (curr && inv.reproduced) kind = "faulty";
          else if (cand?.status === "ROLLBACK_SUCCESSFUL" || cand?.status === "APPROVED" || cand?.eligible_for_approval) {
            kind = cand.status === "ROLLBACK_SUCCESSFUL" ? "safe" : "awaiting";
          } else if (cand?.status === "INSUFFICIENT_REGRESSION_COVERAGE") kind = "coverage";
          else if (cand?.status === "ROLLBACK_BLOCKED" || cand?.status === "REJECTED") kind = "blocked";
          if (kind === "blocked" && suspectedIntroducerSha === c.commit_sha && !curr) {
            kind = "suspected";
          }
          const st = KIND_STYLE[kind];
          const isSelected = activeCommit?.commit_sha === c.commit_sha;
          const isChosenCand = cand && cand.id === selectedCandidateId;
          const verTag = c.tags?.[0] || cand?.candidate_tag || (curr && inv.app_version ? `v${inv.app_version}` : null);

          return (
            <button
              key={c.commit_sha}
              type="button"
              onClick={() => {
                setSelectedSha(c.commit_sha);
                if (cand) onSelectCandidate(cand.id);
              }}
              style={{
                textAlign: "left",
                background: st.bg,
                border: `${isSelected || isChosenCand ? 2 : 1}px solid ${isSelected ? "#292c26" : st.border}`,
                borderRadius: 10,
                padding: "12px 14px",
                cursor: "pointer",
                display: "grid",
                gap: 6,
                transition: "transform 0.12s ease, box-shadow 0.12s ease",
                boxShadow: isChosenCand ? "0 0 0 2px rgba(172,76,42,0.18)" : "none",
              }}
            >
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 6 }}>
                <span style={{ display: "inline-flex", alignItems: "center", gap: 5, fontSize: 11, fontWeight: 600, color: "var(--muted)" }}>
                  <GitCommitHorizontal size={13} />
                  #{idx + 1} · <code className="mono" style={{ color: "var(--accent-warm)" }}>{c.short_sha}</code>
                </span>
                {verTag && <span className="count">{verTag}</span>}
              </div>

              <div style={{ fontSize: 12, fontWeight: 600, color: "var(--ink)", lineHeight: 1.35 }}>
                {c.message}
              </div>

              <div style={{ display: "flex", flexWrap: "wrap", gap: 6, alignItems: "center" }}>
                <Badge value={st.badge} label={curr ? "Confirmed faulty" : st.label} />
                {suspectedIntroducerSha === c.commit_sha && (
                  <span style={{ fontSize: 10, color: "#9a3420", fontWeight: 600 }}>
                    First failing revision
                  </span>
                )}
              </div>

              <div style={{ fontSize: 11, color: "var(--muted)", display: "flex", justifyContent: "space-between", gap: 6, flexWrap: "wrap" }}>
                <span>{c.author || "Git author"}</span>
                <span>{c.committed_at ? formatDate(c.committed_at) : "—"}</span>
              </div>

              {cand ? (
                <div style={{ fontSize: 11, paddingTop: 6, borderTop: "1px solid rgba(41,44,38,0.1)", display: "grid", gap: 2 }}>
                  <span>
                    Health: <strong>{cand.health_ok ? "OK" : "Fail"}</strong> · Incident: <strong>{cand.repro_fixed ? "Fixed" : "Fails"}</strong>
                  </span>
                  <span>
                    Tests: <strong className="mono">{cand.regression_passed}/{cand.regression_total}</strong> · Indep: <strong>{cand.independent_regression_count ?? 0}</strong> · {cand.eligible_for_approval ? "Eligible" : "Ineligible"}
                  </span>
                </div>
              ) : curr ? (
                <div style={{ fontSize: 11, paddingTop: 6, borderTop: "1px solid rgba(41,44,38,0.1)" }}>
                  Reproduced: <strong>{inv.reproduced ? `${inv.reproduction_failures}/${inv.reproduction_attempts}` : "No"}</strong> · Current HEAD
                </div>
              ) : (
                <div style={{ fontSize: 11, paddingTop: 6, borderTop: "1px solid rgba(41,44,38,0.1)", color: "var(--muted)" }}>
                  Not evaluated in sandbox
                </div>
              )}
            </button>
          );
        })}
      </div>

      {/* Selected Revision Inspector */}
      {activeCommit && (
        <div
          style={{
            marginTop: 16,
            padding: "16px 18px",
            background: "#fafbf6",
            border: "1px solid var(--line)",
            borderRadius: 10,
            display: "grid",
            gap: 12,
          }}
        >
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 12, flexWrap: "wrap" }}>
            <div>
              <span className="eyebrow">Revision detail · {activeCommit.short_sha}</span>
              <h3 style={{ fontSize: 15, marginTop: 2 }}>{activeCommit.message}</h3>
              <p className="muted" style={{ fontSize: 12, marginTop: 2 }}>
                {isCurrent
                  ? "Confirmed faulty revision investigated in the primary sandbox."
                  : activeCand
                    ? activeCand.eligible_for_approval
                      ? "Verified safe revision eligible for human-approved rollback."
                      : activeCand.verification_summary
                    : "Unevaluated revision (not tested because a nearer safe ancestor was selected or candidate limit reached)."}
              </p>
            </div>
            {activeCand && <Badge value={activeCand.status} />}
          </div>

          {activeCand?.block_reason && (
            <div className="banner-bad" style={{ padding: "10px 14px" }}>
              <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                <ShieldAlert size={15} />
                <strong style={{ fontSize: 12 }}>Blocking reason</strong>
              </div>
              <p style={{ fontSize: 12, marginTop: 3 }}>{activeCand.block_reason}</p>
            </div>
          )}

          {activeCand?.new_regressions && activeCand.new_regressions.length > 0 && (
            <div style={{ fontSize: 12 }}>
              <strong style={{ color: "var(--bad-fg)" }}>New regressions introduced:</strong>
              <ul style={{ margin: "4px 0 0", paddingLeft: 18 }}>
                {activeCand.new_regressions.map((r) => (
                  <li key={r.probe_id}>
                    <strong>{r.name}</strong> ({r.probe_id}) — {r.detail}
                  </li>
                ))}
              </ul>
            </div>
          )}

          <div className="grid-2" style={{ gap: 12, fontSize: 12 }}>
            <div>
              <strong style={{ display: "inline-flex", alignItems: "center", gap: 5, color: "var(--good-fg)" }}>
                <CheckCircle2 size={13} /> Passed checks ({passedTests.length})
              </strong>
              {passedTests.length === 0 ? (
                <p className="muted" style={{ marginTop: 4 }}>None recorded for this revision.</p>
              ) : (
                <ul style={{ margin: "4px 0 0", paddingLeft: 18 }}>
                  {passedTests.slice(0, 8).map((t) => (
                    <li key={t.id}>{t.name} <span className="mono muted">({t.http_method} {t.endpoint})</span></li>
                  ))}
                </ul>
              )}
            </div>
            <div>
              <strong style={{ display: "inline-flex", alignItems: "center", gap: 5, color: "var(--bad-fg)" }}>
                <XCircle size={13} /> Failed checks ({failedTests.length})
              </strong>
              {failedTests.length === 0 ? (
                <p className="muted" style={{ marginTop: 4 }}>Zero failed checks.</p>
              ) : (
                <ul style={{ margin: "4px 0 0", paddingLeft: 18 }}>
                  {failedTests.slice(0, 8).map((t) => (
                    <li key={t.id}>{t.name} — <span className="muted">{t.actual_summary}</span></li>
                  ))}
                </ul>
              )}
            </div>
          </div>

          {changedFiles.length > 0 && (
            <div style={{ fontSize: 12 }}>
              <strong style={{ display: "inline-flex", alignItems: "center", gap: 5 }}>
                <FileCode2 size={13} /> Changed files ({changedFiles.length})
              </strong>
              <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginTop: 6 }}>
                {changedFiles.map((f) => (
                  <code key={f} className="mono" style={{ background: "#f1f1eb", padding: "2px 7px", borderRadius: 4, fontSize: 11 }}>
                    {f}
                  </code>
                ))}
              </div>
            </div>
          )}

          {activeDiff && (
            <details className="disclosure">
              <summary>Inspect actual Git diff</summary>
              <div className="disclosure-body">
                <pre className="code-block">{activeDiff}</pre>
              </div>
            </details>
          )}

          {suspectedIntroducerSha === activeCommit.commit_sha && !isCurrent && (
            <div style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 11, color: "#825a12" }}>
              <AlertTriangle size={13} />
              Comparative evidence indicates the immediate parent revision passed the reproduction probe while this revision failed.
            </div>
          )}
        </div>
      )}
    </div>
  );
};
