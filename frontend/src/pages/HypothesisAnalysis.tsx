import React, { useState } from "react";
import { CheckCircle2, Info, ShieldCheck, X, XCircle } from "lucide-react";
import { Badge } from "../components/Badge";
import { Empty, Reveal } from "../components/ui";
import { humanProbe, humanStatus } from "../lib/format";
import type { EvidenceMatrixCell, InvestigationBundle } from "../lib/types";

const CELL_STYLES: Record<string, { bg: string; fg: string; border: string; label: string }> = {
  SUPPORTING: { bg: "#eaf3ea", fg: "#2e5a33", border: "#b9d5bb", label: "Supporting" },
  CONTRADICTING: { bg: "#fbece9", fg: "#9a3420", border: "#e7beb6", label: "Contradicting" },
  NEUTRAL: { bg: "#f4f4ef", fg: "#5f6457", border: "#dedfd7", label: "Neutral" },
  INCONCLUSIVE: { bg: "#fbf3e3", fg: "#825a12", border: "#e6cfa0", label: "Inconclusive" },
  NOT_EXECUTED: { bg: "#fafaf6", fg: "#7b7f73", border: "#e6e6df", label: "Not run" },
};

export const HypothesisAnalysis: React.FC<{ bundle: InvestigationBundle | undefined }> = ({ bundle }) => {
  const [selectedCell, setSelectedCell] = useState<{
    hypCode: string;
    hypTitle: string;
    probeId: string;
    cell: EvidenceMatrixCell;
  } | null>(null);

  if (!bundle) {
    return (
      <div className="panel">
        <Empty
          title="No hypotheses yet."
          text="Select an investigation to review competing explanations and supporting proof."
        />
      </div>
    );
  }

  const { hypotheses, investigation, evidence_matrix } = bundle;
  const audit = investigation.verification_audit;
  const sorted = [...hypotheses].sort((a, b) => {
    const order = (s: string) =>
      s === "SUPPORTED" ? 0 : s === "CONFLICTING" ? 1 : s === "INCONCLUSIVE" ? 2 : s === "REJECTED" ? 3 : 4;
    return order(a.status) - order(b.status);
  });

  return (
    <>
      <Reveal className="page-heading">
        <div>
          <span className="eyebrow">Evidence-based reasoning</span>
          <h1>Hypotheses</h1>
          <p>Competing causal claims evaluated strictly against discriminating executable checks.</p>
        </div>
      </Reveal>

      {investigation.diagnosis_summary && (
        <Reveal className="banner-good" style={{ marginBottom: 20 } as never}>
          <strong>Verified diagnosis</strong>
          <p>{investigation.diagnosis_summary}</p>
        </Reveal>
      )}

      {/* Phase 6C: Independent Verification Audit Strip */}
      {audit && (
        <Reveal className="panel panel-pad" delay={0.02}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <ShieldCheck size={16} style={{ color: audit.evidence_integrity_ok ? "var(--good-fg)" : "var(--bad-fg)" }} />
              <strong style={{ fontSize: 13 }}>Independent verification audit</strong>
            </div>
            <div style={{ display: "flex", gap: 14, flexWrap: "wrap", fontSize: 12, color: "var(--muted)" }}>
              <span>
                Integrity:{" "}
                <strong style={{ color: audit.evidence_integrity_ok ? "var(--good-fg)" : "var(--bad-fg)" }}>
                  {audit.evidence_valid}/{audit.evidence_total} valid
                </strong>
              </span>
              <span>Duplicates filtered: <strong>{audit.duplicate_observations_filtered}</strong></span>
              <span>Unresolved conflicts: <strong>{audit.unresolved_conflict_count}</strong></span>
              {audit.inconsistent_probes?.length > 0 && (
                <span style={{ color: "var(--bad-fg)" }}>
                  Inconsistent probes: <strong>{audit.inconsistent_probes.join(", ")}</strong>
                </span>
              )}
            </div>
          </div>
          {audit.overlap_refinements?.length > 0 && (
            <p className="muted" style={{ fontSize: 12, marginTop: 8 }}>
              {audit.overlap_refinements.join(" ")}
            </p>
          )}
        </Reveal>
      )}

      {/* Phase 6B: Hypothesis-vs-Evidence Matrix (Phase 7F legacy guard) */}
      {evidence_matrix && evidence_matrix.is_legacy_matrix ? (
        <Reveal className="panel panel-pad" delay={0.04}>
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12, flexWrap: "wrap" }}>
            <div>
              <h2 style={{ fontSize: 16 }}>Hypothesis vs. evidence matrix</h2>
              <p className="muted" style={{ fontSize: 13, marginTop: 4 }}>
                Detailed evidence matrix unavailable for legacy run. Re-run this investigation to capture cell-level discriminating observations.
              </p>
            </div>
            <Badge value="PENDING" label="Legacy record" />
          </div>
        </Reveal>
      ) : evidence_matrix && evidence_matrix.columns.length > 0 && evidence_matrix.rows.length > 0 && (
        <Reveal className="panel" delay={0.04}>
          <div className="section-heading">
            <div>
              <h2>Hypothesis vs. evidence matrix</h2>
              <p>Click any cell to inspect the request, expected vs. actual response, assertions, and Git diff.</p>
            </div>
          </div>
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th style={{ minWidth: 200 }}>Hypothesis</th>
                  {evidence_matrix.columns.map((col) => (
                    <th key={col.probe_id} style={{ minWidth: 120, textAlign: "center" }} title={`${col.method} ${col.endpoint}`}>
                      <div style={{ fontSize: 11, fontWeight: 600, color: "var(--ink)" }}>
                        {humanProbe(col.probe_id, col.name)}
                      </div>
                      <div className="mono muted" style={{ fontSize: 10, fontWeight: 400 }}>
                        {col.method} {col.endpoint}
                      </div>
                    </th>
                  ))}
                  <th style={{ textAlign: "center" }}>Status</th>
                </tr>
              </thead>
              <tbody>
                {evidence_matrix.rows.map((row) => (
                  <tr key={row.hypothesis_id}>
                    <td>
                      <div style={{ display: "flex", gap: 8, alignItems: "flex-start" }}>
                        <span className="hyp-code" style={{ fontSize: 14, minWidth: 24 }}>{row.code}</span>
                        <div>
                          <div style={{ fontWeight: 500, fontSize: 13 }}>{row.title}</div>
                          <div className="muted" style={{ fontSize: 11 }}>{row.mechanism.replace(/_/g, " ")}</div>
                        </div>
                      </div>
                    </td>
                    {evidence_matrix.columns.map((col) => {
                      const cell = row.cells[col.probe_id];
                      const st = CELL_STYLES[cell?.status || "NOT_EXECUTED"] || CELL_STYLES.NOT_EXECUTED;
                      const isSel =
                        selectedCell?.hypCode === row.code && selectedCell?.probeId === col.probe_id;
                      return (
                        <td key={col.probe_id} style={{ textAlign: "center", padding: "8px 6px" }}>
                          <button
                            type="button"
                            onClick={() =>
                              setSelectedCell({
                                hypCode: row.code,
                                hypTitle: row.title,
                                probeId: col.probe_id,
                                cell,
                              })
                            }
                            title={cell?.rationale || st.label}
                            style={{
                              display: "inline-flex",
                              alignItems: "center",
                              justifyContent: "center",
                              width: "100%",
                              minWidth: 96,
                              padding: "6px 8px",
                              borderRadius: 6,
                              fontSize: 11,
                              fontWeight: 600,
                              background: st.bg,
                              color: st.fg,
                              border: `1px solid ${isSel ? "var(--accent)" : st.border}`,
                              boxShadow: isSel ? "0 0 0 2px rgba(172,76,42,0.18)" : "none",
                              cursor: "pointer",
                            }}
                          >
                            {st.label}
                          </button>
                        </td>
                      );
                    })}
                    <td style={{ textAlign: "center" }}>
                      <Badge value={row.status} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {selectedCell && (
            <div
              style={{
                borderTop: "1px solid var(--line)",
                padding: "18px 24px",
                background: "#fafbf6",
              }}
            >
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 12 }}>
                <div>
                  <span className="eyebrow">
                    Evidence inspection · {selectedCell.hypCode} × {selectedCell.cell.probe_name || selectedCell.probeId}
                  </span>
                  <h3 style={{ fontSize: 15, marginTop: 4 }}>{selectedCell.cell.rationale}</h3>
                </div>
                <button
                  type="button"
                  className="icon-button"
                  style={{ width: 28, height: 28 }}
                  aria-label="Close evidence inspector"
                  onClick={() => setSelectedCell(null)}
                >
                  <X size={15} />
                </button>
              </div>

              <div className="grid-2" style={{ marginTop: 14, gap: 12, fontSize: 12 }}>
                <div style={{ padding: 12, background: "#fffefa", border: "1px solid var(--line)", borderRadius: 8 }}>
                  <strong style={{ display: "block", marginBottom: 4 }}>Request & Expected</strong>
                  <div className="mono muted" style={{ fontSize: 11, marginBottom: 6 }}>
                    {selectedCell.cell.http_method || "—"} {selectedCell.cell.endpoint || "—"}
                    {selectedCell.cell.http_status ? ` → HTTP ${selectedCell.cell.http_status}` : ""}
                  </div>
                  <div style={{ marginBottom: 6 }}>
                    <span className="muted">Expected: </span>
                    <span>{selectedCell.cell.expected_summary || "—"}</span>
                  </div>
                  {selectedCell.cell.request_payload && (
                    <pre className="code-block" style={{ marginTop: 6, maxHeight: 140 }}>
                      {JSON.stringify(selectedCell.cell.request_payload, null, 2)}
                    </pre>
                  )}
                </div>

                <div style={{ padding: 12, background: "#fffefa", border: "1px solid var(--line)", borderRadius: 8 }}>
                  <strong style={{ display: "block", marginBottom: 4 }}>Actual Response & Assertions</strong>
                  <div style={{ marginBottom: 6 }}>
                    <span className="muted">Outcome: </span>
                    <strong>{humanStatus(selectedCell.cell.outcome || selectedCell.cell.status)}</strong>
                  </div>
                  <div style={{ marginBottom: 6 }}>{selectedCell.cell.actual_summary || "Not executed."}</div>
                  {selectedCell.cell.response_body && (
                    <pre className="code-block" style={{ marginTop: 6, maxHeight: 140 }}>
                      {JSON.stringify(selectedCell.cell.response_body, null, 2)}
                    </pre>
                  )}
                </div>
              </div>

              {selectedCell.cell.assertion_details?.length > 0 && (
                <div style={{ marginTop: 12, fontSize: 12 }}>
                  <strong>Assertion results:</strong>
                  <div style={{ display: "flex", flexWrap: "wrap", gap: 6, marginTop: 6 }}>
                    {selectedCell.cell.assertion_details.map((a, idx) => (
                      <span key={idx} className={`evidence-pill ${a.passed ? "sup" : "con"}`}>
                        {a.passed ? <CheckCircle2 size={11} /> : <XCircle size={11} />}
                        {a.check}: got {String(a.actual)}
                      </span>
                    ))}
                  </div>
                </div>
              )}

              <div style={{ display: "flex", gap: 16, flexWrap: "wrap", marginTop: 12, fontSize: 11, color: "var(--muted)" }}>
                <span>Reference: <code className="mono">{selectedCell.cell.evidence_ref || "—"}</code></span>
                {selectedCell.cell.evidence_id && <span>Evidence ID: <code className="mono">{selectedCell.cell.evidence_id.slice(0, 8)}</code></span>}
                {selectedCell.cell.timestamp && <span>Timestamp: {new Date(selectedCell.cell.timestamp).toLocaleString()}</span>}
              </div>

              {selectedCell.cell.git_diff_excerpt && (
                <details className="disclosure" style={{ marginTop: 10 }}>
                  <summary>Relevant Git changes</summary>
                  <div className="disclosure-body">
                    <pre className="code-block">{selectedCell.cell.git_diff_excerpt}</pre>
                  </div>
                </details>
              )}
            </div>
          )}
        </Reveal>
      )}

      {sorted.length === 0 ? (
        <div className="panel">
          <Empty
            title="Waiting for hypotheses."
            text="Competing explanations appear once reproduction completes."
          />
        </div>
      ) : (
        <div style={{ display: "grid", gap: 16 }}>
          {sorted.map((h) => {
            const supCount = h.supporting_evidence?.length || 0;
            const conCount = h.contradicting_evidence?.length || 0;
            const isSupported = h.status === "SUPPORTED";

            return (
              <Reveal key={h.id} className={`hyp-card ${isSupported ? "is-supported" : ""}`}>
                <div className="hyp-header">
                  <div style={{ display: "flex", gap: 14, alignItems: "flex-start", minWidth: 0, flex: 1 }}>
                    <span className="hyp-code">{h.code}</span>
                    <div style={{ minWidth: 0 }}>
                      <h2 style={{ fontSize: 17, fontWeight: 500, color: "var(--ink)" }}>{h.title}</h2>
                      <p style={{ marginTop: 4, fontSize: 13 }}>{h.causal_claim || h.explanation}</p>
                    </div>
                  </div>
                  <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                    {isSupported && (
                      <span className="evidence-pill sup" title="Backed by discriminating executable evidence">
                        Supported cause
                      </span>
                    )}
                    <Badge value={h.status} />
                  </div>
                </div>

                <div className="evidence-pills">
                  <span className={`evidence-pill ${supCount > 0 ? "sup" : "neutral"}`}>
                    <CheckCircle2 size={12} />
                    {supCount} supporting
                  </span>
                  <span className={`evidence-pill ${conCount > 0 ? "con" : "neutral"}`}>
                    <XCircle size={12} />
                    {conCount} contradicting
                  </span>
                  {h.evidence_score !== null && (
                    <span
                      className="evidence-pill neutral"
                      title="Heuristic evidence score S / (S + C + 1) — NOT a calibrated probability or AI confidence percentage."
                      style={{ cursor: "help" }}
                    >
                      <Info size={12} />
                      Heuristic evidence score: {h.evidence_score.toFixed(2)}
                    </span>
                  )}
                </div>

                <div style={{ marginTop: 14 }}>
                  <details className="disclosure" open={isSupported}>
                    <summary>View causal claim, evidence & decision rationale</summary>
                    <div className="disclosure-body" style={{ display: "grid", gap: 12, fontSize: 12 }}>
                      {h.predicted_behavior && (
                        <div>
                          <strong style={{ color: "var(--ink)" }}>Predicted observable behaviour</strong>
                          <p style={{ marginTop: 2 }}>{h.predicted_behavior}</p>
                        </div>
                      )}

                      {h.decision_rationale && (
                        <div>
                          <strong style={{ color: "var(--ink)" }}>Decision rationale</strong>
                          <p style={{ marginTop: 2 }}>{h.decision_rationale}</p>
                        </div>
                      )}

                      {supCount > 0 && (
                        <div>
                          <strong style={{ color: "var(--good-fg)" }}>Supporting evidence</strong>
                          <ul style={{ margin: "6px 0 0", paddingLeft: 18, color: "var(--ink)", display: "grid", gap: 4 }}>
                            {h.supporting_evidence.map((e, i) => (
                              <li key={i}>{e.summary}</li>
                            ))}
                          </ul>
                        </div>
                      )}

                      {conCount > 0 && (
                        <div>
                          <strong style={{ color: "var(--bad-fg)" }}>Contradicting evidence</strong>
                          <ul style={{ margin: "6px 0 0", paddingLeft: 18, color: "var(--ink)", display: "grid", gap: 4 }}>
                            {h.contradicting_evidence.map((e, i) => (
                              <li key={i}>{e.summary}</li>
                            ))}
                          </ul>
                        </div>
                      )}

                      {supCount === 0 && conCount === 0 && (
                        <p className="muted">No discriminating evidence items were linked to this hypothesis.</p>
                      )}

                      {h.required_experiments?.length > 0 && (
                        <div>
                          <strong style={{ color: "var(--ink)" }}>Related checks: </strong>
                          <span className="muted">
                            {h.required_experiments.map((p) => humanProbe(p)).join(" · ")}
                          </span>
                        </div>
                      )}
                    </div>
                  </details>

                  {isSupported && investigation.diff_summary && (
                    <details className="disclosure">
                      <summary>Inspect relevant Git changes</summary>
                      <div className="disclosure-body">
                        <pre className="code-block">{investigation.diff_summary}</pre>
                      </div>
                    </details>
                  )}
                </div>
              </Reveal>
            );
          })}
        </div>
      )}

      {hypotheses[0]?.score_method && (
        <div
          style={{
            marginTop: 18,
            display: "flex",
            alignItems: "flex-start",
            gap: 8,
            fontSize: 11,
            color: "var(--muted)",
          }}
        >
          <Info size={14} style={{ marginTop: 2 }} />
          <span>
            Heuristic evidence score reflects S / (S + C + 1) — it is NOT a calibrated probability or AI confidence score.
          </span>
        </div>
      )}
    </>
  );
};
