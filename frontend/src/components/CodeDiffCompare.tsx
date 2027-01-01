import React from "react";
import { Badge } from "./Badge";
import type { SourceCodeEvidenceEntry } from "../lib/types";

export const CodeDiffCompare: React.FC<{ entries: SourceCodeEvidenceEntry[] }> = ({ entries }) => {
  if (!entries || entries.length === 0) return null;

  return (
    <div style={{ display: "grid", gap: 14 }}>
      {entries.map((entry) => (
        <div key={entry.candidate_id} className="panel panel-pad">
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 10, flexWrap: "wrap", marginBottom: 8 }}>
            <div>
              <span className="eyebrow">Source code evidence &amp; Git comparison</span>
              <h3 style={{ fontSize: 15, marginTop: 2 }}>
                Current <code className="mono">{entry.current_short_sha}</code> vs.{" "}
                {entry.is_restored ? "Verified restored" : "Candidate"}{" "}
                <code className="mono">{entry.candidate_short_sha}</code> {entry.candidate_tag}
              </h3>
              {entry.verified_file_hint && (
                <div className="muted" style={{ fontSize: 11, marginTop: 2 }}>
                  Verified source reference: <code className="mono">{entry.verified_file_hint}</code>
                </div>
              )}
            </div>
            <Badge
              value={entry.is_restored ? "PASS" : entry.status === "AWAITING_APPROVAL" ? "AWAITING_APPROVAL" : "ROLLBACK_BLOCKED"}
              label={entry.certainty}
            />
          </div>

          {entry.files.slice(0, 4).map((f) => (
            <div key={f.file} style={{ marginTop: 10 }}>
              <div style={{ fontSize: 12, marginBottom: 4 }}>
                <code className="mono">{f.file}</code>{" "}
                <span className="muted">(-{f.removed_count} current / +{f.added_count} restored)</span>
              </div>
              {f.note && <p className="muted" style={{ fontSize: 11, marginBottom: 4 }}>{f.note}</p>}
              <div className="table-scroll">
                <table style={{ fontFamily: "ui-monospace, SFMono-Regular, Menlo, monospace", fontSize: 11, tableLayout: "fixed" }}>
                  <colgroup>
                    <col style={{ width: 38 }} />
                    <col style={{ width: "calc(50% - 38px)" }} />
                    <col style={{ width: 38 }} />
                    <col style={{ width: "calc(50% - 38px)" }} />
                  </colgroup>
                  <thead>
                    <tr>
                      <th colSpan={2}>Current revision ({entry.current_short_sha})</th>
                      <th colSpan={2}>{entry.is_restored ? "Verified earlier revision" : "Candidate revision"} ({entry.candidate_short_sha})</th>
                    </tr>
                  </thead>
                  <tbody>
                    {f.rows.slice(0, 50).map((r, i) => (
                      <tr key={i}>
                        <td style={{ width: 34, color: "#7a8072", textAlign: "right", background: "#f4f4ee" }}>{r.curr_line ?? ""}</td>
                        <td style={{ whiteSpace: "pre-wrap", wordBreak: "break-word", background: r.kind === "removed" ? "#fbece9" : undefined, color: r.kind === "removed" ? "#7d2514" : undefined }}>
                          {r.curr_code}
                        </td>
                        <td style={{ width: 34, color: "#7a8072", textAlign: "right", background: "#f4f4ee" }}>{r.cand_line ?? ""}</td>
                        <td style={{ whiteSpace: "pre-wrap", wordBreak: "break-word", background: r.kind === "restored" ? "#eaf3ea" : undefined, color: r.kind === "restored" ? "#1f4724" : undefined }}>
                          {r.cand_code}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          ))}
        </div>
      ))}
    </div>
  );
};
