import React from "react";
import { Badge } from "./Badge";
import type { ApiVisualComparison } from "../lib/types";

export const ApiVisualCompare: React.FC<{ comparisons: ApiVisualComparison[] }> = ({ comparisons }) => {
  if (!comparisons || comparisons.length === 0) return null;

  return (
    <div style={{ display: "grid", gap: 14 }}>
      {comparisons.slice(0, 4).map((comp) => (
        <div key={comp.probe_id} className="panel panel-pad">
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 12, flexWrap: "wrap", marginBottom: 8 }}>
            <div>
              <span className="eyebrow">API &amp; business logic evidence</span>
              <h3 style={{ fontSize: 16, marginTop: 2 }}>{comp.name}</h3>
              <div className="muted" style={{ fontSize: 12, marginTop: 2 }}>
                <code className="mono">{comp.method} {comp.endpoint}</code> · HTTP {comp.before_http ?? "—"}
              </div>
            </div>
            <Badge
              value={comp.post_status === "PASS" ? "ROLLBACK_SUCCESSFUL" : comp.before_status || "INCONCLUSIVE"}
              label={comp.post_status === "PASS" ? "Restored & Verified" : undefined}
            />
          </div>

          <p style={{ fontSize: 13, color: "var(--ink)", marginBottom: 12 }}>{comp.plain_explanation}</p>

          {comp.numeric_bars.length > 0 && (
            <div style={{ display: "grid", gap: 10, marginBottom: 14 }}>
              {comp.numeric_bars.map((nb) => {
                const maxV = Math.max(nb.expected ?? 0, nb.actual ?? 0, nb.restored ?? 0, 1);
                const rows = [
                  nb.expected !== null ? { lbl: "Expected", val: nb.expected, color: "#55644c" } : null,
                  nb.actual !== null ? { lbl: "Actual (faulty)", val: nb.actual, color: "#9a3420" } : null,
                  nb.restored !== null ? { lbl: nb.is_restored_verified ? "Verified restored" : "Candidate preview", val: nb.restored, color: "#2e5a33" } : null,
                ].filter(Boolean) as Array<{ lbl: string; val: number; color: string }>;
                return (
                  <div key={nb.field} style={{ padding: "10px 12px", background: "#fafbf6", border: "1px solid var(--line)", borderRadius: 8 }}>
                    <div style={{ fontSize: 12, fontWeight: 600, marginBottom: 6 }}>{nb.label}</div>
                    <div style={{ display: "grid", gap: 5 }}>
                      {rows.map((r) => (
                        <div key={r.lbl} style={{ display: "grid", gridTemplateColumns: "130px 1fr 56px", gap: 10, alignItems: "center", fontSize: 12 }}>
                          <span className="muted">{r.lbl}</span>
                          <div style={{ height: 10, background: "#ecece4", borderRadius: 999, overflow: "hidden" }}>
                            <div style={{ width: `${Math.max(3, (r.val / maxV) * 100)}%`, height: "100%", background: r.color, borderRadius: 999 }} />
                          </div>
                          <strong className="mono" style={{ textAlign: "right" }}>{r.val}</strong>
                        </div>
                      ))}
                    </div>
                  </div>
                );
              })}
            </div>
          )}

          {comp.fields.some((f) => f.expected !== null || f.mismatch) && (
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>Field</th>
                    <th>Expected</th>
                    <th>Actual (Faulty)</th>
                    <th>Candidate</th>
                    <th>Restored</th>
                  </tr>
                </thead>
                <tbody>
                  {comp.fields
                    .filter((f) => f.expected !== null || f.mismatch)
                    .map((f) => (
                      <tr key={f.field} style={{ background: f.mismatch && !f.corrected ? "#fdf3f0" : f.mismatch ? "#fcf7eb" : undefined }}>
                        <td><code className="mono">{f.field}</code></td>
                        <td>{f.expected !== null && f.expected !== undefined ? String(f.expected) : "—"}</td>
                        <td style={{ color: f.mismatch ? "#9a3420" : undefined, fontWeight: 600 }}>
                          {f.actual !== null && f.actual !== undefined ? String(f.actual) : "—"}
                        </td>
                        <td>{f.candidate !== null && f.candidate !== undefined ? String(f.candidate) : "—"}</td>
                        <td style={{ color: f.corrected ? "#2e5a33" : undefined, fontWeight: 600 }}>
                          {f.restored !== null && f.restored !== undefined ? String(f.restored) : "—"}
                        </td>
                      </tr>
                    ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      ))}
    </div>
  );
};
