import React from "react";
import { ExternalLink, FileJson, FileText, ShieldCheck } from "lucide-react";
import { Badge } from "../components/Badge";
import { Empty, Reveal } from "../components/ui";
import { reportHtmlUrl, reportJsonUrl, reportPdfUrl } from "../lib/api";
import { formatDuration, humanAgent, humanConflict, humanRepo, shortId } from "../lib/format";
import type { InvestigationBundle } from "../lib/types";

export const InvestigationReport: React.FC<{ bundle: InvestigationBundle | undefined }> = ({ bundle }) => {
  if (!bundle) {
    return (
      <div className="panel">
        <Empty
          title="No report ready."
          text="Select a completed investigation to preview or export its report."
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
  } = bundle;

  const supported = hypotheses.find((h) => h.status === "SUPPORTED");
  const latestRec = recovery_results[0];
  const verifiedFiles = evidence.filter((e) => e.integrity?.valid).length;

  return (
    <>
      <Reveal className="page-heading">
        <div>
          <span className="eyebrow">
            {humanRepo(inv.repo_slug)} · Revision {shortId(inv.current_commit_sha || inv.id)}
          </span>
          <h1>Investigation report</h1>
          <p>Plain-language summary backed by executable test evidence.</p>
        </div>
        <div className="heading-actions">
          <a className="button secondary sm" href={reportHtmlUrl(inv.id, false)} target="_blank" rel="noreferrer">
            <ExternalLink size={14} />
            Preview Report
          </a>
          <a className="button secondary sm" href={reportJsonUrl(inv.id, true)}>
            <FileJson size={14} />
            Download JSON
          </a>
          <a className="button secondary sm" href={reportHtmlUrl(inv.id, true)}>
            <FileText size={14} />
            Download HTML
          </a>
          <a className="button primary sm" href={reportPdfUrl(inv.id)} target="_blank" rel="noreferrer">
            <FileText size={14} />
            Print / Save as PDF
          </a>
        </div>
      </Reveal>

      {/* Executive Summary */}
      <Reveal className="panel panel-pad">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 12, flexWrap: "wrap", marginBottom: 16 }}>
          <div>
            <span className="eyebrow">Executive summary</span>
            <h2 style={{ fontSize: 22, marginTop: 4 }}>{inv.title}</h2>
          </div>
          <div style={{ display: "flex", gap: 8 }}>
            <Badge value={inv.status} />
            <Badge value={inv.recovery_status} />
          </div>
        </div>

        <div className="grid-2" style={{ marginBottom: 16 }}>
          <div style={{ padding: "14px 16px", background: "#fafbf6", border: "1px solid var(--line)", borderRadius: 8 }}>
            <strong style={{ fontSize: 11, color: "var(--muted)", display: "block", marginBottom: 4 }}>Reported incident</strong>
            <p style={{ color: "var(--ink)", fontSize: 13 }}>{inv.incident_description}</p>
          </div>
          <div style={{ padding: "14px 16px", background: "#fafbf6", border: "1px solid var(--line)", borderRadius: 8 }}>
            <strong style={{ fontSize: 11, color: "var(--muted)", display: "block", marginBottom: 4 }}>Expected behaviour</strong>
            <p style={{ color: "var(--ink)", fontSize: 13 }}>
              {inv.expected_behavior || "Not explicitly provided (see extracted expectations in test plan)."}
            </p>
          </div>
        </div>

        {(inv.status === "NEEDS_CLARIFICATION" || inv.analysis_scope === "limited_health_only" || inv.analysis_scope === "insufficient_reproduction_coverage" || inv.analysis_scope === "ai_planner_unavailable") && (
          <div className="banner-warn" style={{ marginBottom: 12, padding: "12px 14px", borderRadius: 8, background: "#fbf3e3", border: "1px solid #e6cfa0", color: "#6e4c10" }}>
            <strong>
              {inv.analysis_scope === "ai_planner_unavailable"
                ? "AI planner unavailable — business incident not tested"
                : inv.analysis_scope === "limited_health_only"
                  ? "Only health/metadata checks available — business incident not tested"
                  : "Insufficient testing — clarification required"}
            </strong>
            <p style={{ fontSize: 13, marginTop: 4 }}>{inv.scope_warning || inv.clarification_prompt}</p>
          </div>
        )}

        <div className="banner-good">
          <strong>{inv.status === "NEEDS_CLARIFICATION" ? "Testing status" : "Verified root cause"}</strong>
          <p style={{ fontSize: 13, fontWeight: 500, marginTop: 4 }}>
            {inv.status === "NEEDS_CLARIFICATION"
              ? "Incident was not tested against a relevant business operation."
              : supported
                ? `${supported.code}: ${supported.title}`
                : "No single hypothesis conclusively supported."}
          </p>
          {inv.diagnosis_summary && <p>{inv.diagnosis_summary}</p>}
        </div>
      </Reveal>

      {/* Investigation Results Snapshot */}
      <Reveal className="stats-grid" delay={0.04} style={{ marginTop: 0 } as never}>
        <div className="stat-card">
          <div><span>Reproduction</span></div>
          <strong>
            {inv.reproduced
              ? `${inv.reproduction_failures}/${inv.reproduction_attempts}`
              : (inv.reproduction_attempts === 0 && inv.mode !== "repo_analysis")
                ? "Not tested"
                : "Not reproduced"}
          </strong>
          <small>
            {inv.reproduced
              ? "replays confirmed issue"
              : (inv.reproduction_attempts === 0 && inv.mode !== "repo_analysis")
                ? "clarification needed"
                : "business probe executed"}
          </small>
        </div>
        <div className="stat-card">
          <div><span>Agents completed</span></div>
          <strong>{agents.length}/5</strong>
          <small>multi-agent pipeline</small>
        </div>
        <div className="stat-card">
          <div><span>Conflicts found</span></div>
          <strong>{conflicts.length}</strong>
          <small>{inv.unresolved_conflicts} unresolved</small>
        </div>
        <div className="stat-card">
          <div><span>Evidence integrity</span></div>
          <strong>{verifiedFiles}/{evidence.length}</strong>
          <small>SHA-256 verified</small>
        </div>
      </Reveal>

      {/* Agent Decisions */}
      <Reveal className="panel" delay={0.06}>
        <div className="section-heading">
          <div>
            <h2>Agent decisions</h2>
            <p>Each stage’s summary, outcome, and execution time.</p>
          </div>
        </div>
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
                  <td><Badge value={a.status} /></td>
                  <td style={{ whiteSpace: "normal", fontSize: 12, color: "var(--muted)", maxWidth: 520 }}>
                    {a.decision_summary}
                  </td>
                  <td className="mono muted" style={{ textAlign: "right" }}>{formatDuration(a.duration_ms)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Reveal>

      {/* Conflicting Evidence & Recovery Outcome */}
      <div className="grid-2" style={{ marginBottom: 22 }}>
        <Reveal className="panel panel-pad" delay={0.08} style={{ marginBottom: 0 } as never}>
          <h2 style={{ fontSize: 16, marginBottom: 12 }}>Conflicting evidence</h2>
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
        </Reveal>

        <Reveal className="panel panel-pad" delay={0.1} style={{ marginBottom: 0 } as never}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 12 }}>
            <h2 style={{ fontSize: 16 }}>Recovery outcome</h2>
            <Badge value={inv.recovery_status} />
          </div>
          <p style={{ color: "var(--ink)", fontSize: 13 }}>
            {latestRec
              ? latestRec.summary
              : recovery_candidates[0]?.verification_summary || "No rollback was executed for this investigation."}
          </p>
          <div style={{ marginTop: 16, display: "flex", alignItems: "center", gap: 6, fontSize: 12, color: "var(--good-fg)" }}>
            <ShieldCheck size={15} />
            {verifiedFiles} of {evidence.length} evidence artifacts passed SHA-256 verification.
          </div>
        </Reveal>
      </div>
    </>
  );
};
