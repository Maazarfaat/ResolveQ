import React, { useEffect, useMemo, useState } from "react";
import { CheckCircle2, ExternalLink, Search, ShieldCheck } from "lucide-react";
import { Badge } from "../components/Badge";
import { Empty, Reveal } from "../components/ui";
import { evidenceDownloadUrl } from "../lib/api";
import { formatBytes, formatDuration, humanConflict, humanProbe } from "../lib/format";
import type { InvestigationBundle } from "../lib/types";

export type EvidenceSubTab = "overview" | "findings" | "conflicts" | "tests" | "files" | "logs";

export const EvidenceConflicts: React.FC<{
  bundle: InvestigationBundle | undefined;
  initialSubTab?: EvidenceSubTab;
}> = ({ bundle, initialSubTab = "overview" }) => {
  const [subTab, setSubTab] = useState<EvidenceSubTab>(initialSubTab);
  const [query, setQuery] = useState("");
  const [phaseFilter, setPhaseFilter] = useState("all");

  useEffect(() => {
    setSubTab(initialSubTab);
  }, [initialSubTab, bundle?.investigation.id]);

  if (!bundle) {
    return (
      <div className="panel">
        <Empty
          title="No evidence loaded."
          text="Select an investigation to review test results, conflicts, and retained files."
        />
      </div>
    );
  }

  const { investigation: inv, conflicts, test_results, evidence } = bundle;
  const findings = bundle.findings || [];

  const phases = useMemo(
    () => ["all", ...Array.from(new Set(test_results.map((t) => t.phase)))],
    [test_results]
  );

  const filteredTests = useMemo(() => {
    const q = query.trim().toLowerCase();
    return test_results.filter((t) => {
      if (phaseFilter !== "all" && t.phase !== phaseFilter) return false;
      if (!q) return true;
      return (
        humanProbe(t.probe_id, t.name).toLowerCase().includes(q) ||
        t.endpoint.toLowerCase().includes(q) ||
        t.actual_summary.toLowerCase().includes(q)
      );
    });
  }, [test_results, phaseFilter, query]);

  const passedTests = test_results.filter((t) => t.status === "PASS").length;
  const failedTests = test_results.length - passedTests;
  const verifiedFiles = evidence.filter((e) => e.integrity?.valid).length;
  const logs = inv.runtime_observations || [];

  return (
    <>
      <Reveal className="page-heading">
        <div>
          <span className="eyebrow">Audit trail & contradictions</span>
          <h1>Evidence</h1>
          <p>Review executable checks, conflicting observations, and verified artifacts.</p>
        </div>
      </Reveal>

      {inv.analysis_scope === "limited_health_only" && (
        <div
          className="panel"
          style={{
            marginBottom: 16,
            padding: "14px 18px",
            borderColor: "#d9b97e",
            background: "#fbf3e3",
            color: "#6e4c10",
            fontSize: 13,
          }}
        >
          <strong>Limited Investigation — Health Checks Only:</strong>{" "}
          {inv.scope_warning || "Only health endpoints were executed. Business endpoints and UI workflows were not tested."}
          {inv.clarification_prompt && (
            <div style={{ marginTop: 6, fontSize: 12 }}>
              <strong>Next step:</strong> {inv.clarification_prompt}
            </div>
          )}
        </div>
      )}

      {inv.repo_summary && (
        <div className="panel" style={{ marginBottom: 16, padding: "14px 18px" }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12, flexWrap: "wrap", marginBottom: 8 }}>
            <div>
              <span className="eyebrow">Automatic repository summary</span>
              <h3 style={{ margin: "2px 0 0", fontSize: 16 }}>
                {String((inv.repo_summary as Record<string, unknown>).repository_owner || inv.repository_owner || "local")}/
                {String((inv.repo_summary as Record<string, unknown>).repository_name || inv.repository_name || inv.repo_slug)}
              </h3>
            </div>
            <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
              <Badge value={String((inv.repo_summary as Record<string, unknown>).execution_support || "unknown").toUpperCase()} />
              <Badge value={inv.selected_branch || inv.branch || "main"} />
              <Badge value={`${inv.commit_count || (inv.repo_summary as Record<string, unknown>).commit_count || 0} commits`} />
            </div>
          </div>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))", gap: 10, fontSize: 12 }}>
            <div>
              <span className="muted">Frameworks:</span>{" "}
              <strong>{((inv.repo_summary as Record<string, unknown>).frameworks as string[] | undefined)?.join(", ") || "None detected"}</strong>
            </div>
            <div>
              <span className="muted">Source files:</span>{" "}
              <strong>{String((inv.repo_summary as Record<string, unknown>).source_file_count ?? "—")}</strong>
            </div>
            <div>
              <span className="muted">Languages:</span>{" "}
              <strong>
                {(((inv.repo_summary as Record<string, unknown>).languages as Array<{ language: string; files: number }> | undefined) || [])
                  .slice(0, 3)
                  .map((l) => `${l.language} (${l.files})`)
                  .join(", ") || "—"}
              </strong>
            </div>
            <div>
              <span className="muted">Existing tests:</span>{" "}
              <strong>{(inv.repo_summary as Record<string, unknown>).has_existing_tests ? "Detected" : "None found"}</strong>
            </div>
          </div>
        </div>
      )}

      <div className="detail-tabs" role="tablist" aria-label="Evidence sections">
        {[
          { key: "overview", label: "Overview" },
          { key: "findings", label: `Findings (${findings.length})` },
          { key: "conflicts", label: `Conflicts (${conflicts.length})` },
          { key: "tests", label: `Test Results (${test_results.length})` },
          { key: "files", label: `Evidence Files (${evidence.length})` },
          { key: "logs", label: `Execution Logs (${logs.length})` },
        ].map((t) => (
          <button
            key={t.key}
            role="tab"
            aria-selected={subTab === t.key}
            className={subTab === t.key ? "selected" : ""}
            onClick={() => setSubTab(t.key as EvidenceSubTab)}
          >
            {t.label}
          </button>
        ))}
      </div>

      {subTab === "overview" && (
        <Reveal>
          <div className="stats-grid" style={{ marginTop: 0 }}>
            <div className="stat-card">
              <div><span>Conflicts detected</span></div>
              <strong>{conflicts.length}</strong>
              <small>{inv.unresolved_conflicts} unresolved</small>
            </div>
            <div className="stat-card">
              <div><span>Checks passed</span></div>
              <strong>{passedTests}</strong>
              <small>of {test_results.length} executed</small>
            </div>
            <div className="stat-card">
              <div><span>Checks failed</span></div>
              <strong>{failedTests}</strong>
              <small>includes reproduction replays</small>
            </div>
            <div className="stat-card">
              <div><span>Integrity verified</span></div>
              <strong>{verifiedFiles}/{evidence.length}</strong>
              <small>SHA-256 checksum matches</small>
            </div>
          </div>

          {conflicts.length > 0 && (
            <div className="panel panel-pad">
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 14 }}>
                <h2 style={{ fontSize: 16 }}>Key conflicts</h2>
                <button className="text-link" onClick={() => setSubTab("conflicts")}>View all</button>
              </div>
              <div style={{ display: "grid", gap: 12 }}>
                {conflicts.slice(0, 3).map((c) => (
                  <div
                    key={c.id}
                    style={{
                      padding: "12px 14px",
                      border: "1px solid var(--line)",
                      borderRadius: 8,
                      background: "#fafbf6",
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      gap: 12,
                      flexWrap: "wrap",
                    }}
                  >
                    <div>
                      <strong style={{ fontSize: 13 }}>{humanConflict(c.conflict_type)}</strong>
                      <p style={{ fontSize: 12, marginTop: 2 }}>{c.title}</p>
                    </div>
                    <Badge value={c.resolution_status} />
                  </div>
                ))}
              </div>
            </div>
          )}
        </Reveal>
      )}

      {subTab === "findings" && (
        <div className="panel" style={{ padding: 18 }}>
          {findings.length === 0 ? (
            <Empty
              title="No unified findings recorded."
              text="Autonomous repository analyses and browser functional tests populate unified findings here."
            />
          ) : (
            <div style={{ display: "grid", gap: 10 }}>
              {findings.map((f) => (
                <div
                  key={f.id}
                  style={{
                    border: "1px solid var(--line)",
                    borderRadius: 10,
                    padding: "12px 14px",
                    background: "var(--surface)",
                    display: "grid",
                    gap: 6,
                  }}
                >
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                    <strong style={{ fontSize: 13 }}>{f.title}</strong>
                    <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                      <Badge value={f.severity.toUpperCase()} />
                      <Badge value={f.verification_status.toUpperCase()} />
                      <Badge value={f.source.replace(/_/g, " ")} />
                    </div>
                  </div>
                  <div style={{ fontSize: 12, color: "var(--ink-2)" }}>
                    <strong>Observed:</strong> {f.observed_behavior}
                  </div>
                  <div style={{ fontSize: 12, color: "var(--muted)" }}>
                    <strong>Expected:</strong> {f.expected_behavior} <span>({f.expected_provenance})</span>
                  </div>
                  <div style={{ display: "flex", gap: 14, fontSize: 11, color: "var(--muted)", flexWrap: "wrap" }}>
                    <span>Target: <code className="mono">{f.affected_target}</code></span>
                    {f.affected_file && <span>File: <code className="mono">{f.affected_file}</code></span>}
                    <span>Reproduction: {f.reproduction_status}</span>
                    {f.test_count > 1 && <span>Deduplicated across {f.test_count} checks</span>}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {subTab === "conflicts" && (
        <div style={{ display: "grid", gap: 14 }}>
          {conflicts.length === 0 ? (
            <div className="panel">
              <Empty
                title="No conflicts detected."
                text="Runtime logs, test outputs, and recovery checks were consistent."
              />
            </div>
          ) : (
            conflicts.map((c) => (
              <Reveal key={c.id} className="panel panel-pad">
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 12, flexWrap: "wrap" }}>
                  <div>
                    <span className="eyebrow" style={{ color: "var(--accent-warm)" }}>
                      {humanConflict(c.conflict_type)}
                    </span>
                    <h3 style={{ fontSize: 16, marginTop: 4 }}>{c.title}</h3>
                  </div>
                  <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                    <Badge value={c.impact} />
                    <Badge value={c.resolution_status} />
                  </div>
                </div>
                <p style={{ marginTop: 10, fontSize: 13, color: "var(--ink)" }}>{c.description}</p>
                {c.final_decision && (
                  <div
                    className={c.resolution_status === "RESOLVED" ? "banner-good" : "banner-warn"}
                    style={{ marginTop: 14, padding: "12px 15px" }}
                  >
                    <strong>Resolution decision</strong>
                    <p>{c.final_decision}</p>
                  </div>
                )}
                <details className="disclosure" style={{ marginTop: 14 }}>
                  <summary>Technical details & references</summary>
                  <div className="disclosure-body" style={{ display: "grid", gap: 6, fontSize: 12 }}>
                    <div>
                      <span className="muted">Conflict code: </span>
                      <code style={{ fontSize: 11 }}>{c.conflict_type}</code>
                    </div>
                    {c.reexecution_requested && (
                      <div>
                        <span className="muted">Re-executed check: </span>
                        <strong>{humanProbe(c.reexecution_requested)}</strong> ({c.reexecution_count}×)
                      </div>
                    )}
                    <div>
                      <span className="muted">Evidence references: </span>
                      <span className="mono" style={{ fontSize: 11 }}>{(c.evidence_refs || []).join(", ") || "—"}</span>
                    </div>
                  </div>
                </details>
              </Reveal>
            ))
          )}
        </div>
      )}

      {subTab === "tests" && (
        <Reveal className="panel">
          <div
            style={{
              padding: "16px 20px",
              display: "flex",
              gap: 12,
              flexWrap: "wrap",
              alignItems: "center",
              justifyContent: "space-between",
            }}
          >
            <div style={{ position: "relative", flex: "1 1 240px", maxWidth: 360 }}>
              <Search
                size={15}
                style={{
                  position: "absolute",
                  left: 12,
                  top: "50%",
                  transform: "translateY(-50%)",
                  color: "var(--muted)",
                  pointerEvents: "none",
                }}
              />
              <input
                type="search"
                placeholder="Filter checks…"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                style={{ paddingLeft: 36 }}
              />
            </div>
            <select
              value={phaseFilter}
              onChange={(e) => setPhaseFilter(e.target.value)}
              style={{ width: "auto", minWidth: 170 }}
            >
              {phases.map((p) => (
                <option key={p} value={p}>
                  {p === "all" ? "All phases" : p.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase())}
                </option>
              ))}
            </select>
          </div>
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>Check</th>
                  <th>Phase</th>
                  <th>Endpoint</th>
                  <th>Result</th>
                  <th>Observed detail</th>
                  <th style={{ textAlign: "right" }}>Time</th>
                </tr>
              </thead>
              <tbody>
                {filteredTests.map((tr) => (
                  <tr key={tr.id}>
                    <td>
                      <strong title={tr.probe_id} style={{ fontWeight: 500 }}>
                        {humanProbe(tr.probe_id, tr.name)}
                      </strong>
                    </td>
                    <td className="muted" style={{ textTransform: "capitalize" }}>
                      {tr.phase.replace(/_/g, " ")}
                    </td>
                    <td className="mono" style={{ fontSize: 11 }}>
                      {tr.http_method} {tr.endpoint}
                    </td>
                    <td>
                      <Badge value={tr.outcome || tr.status} />
                    </td>
                    <td style={{ maxWidth: 340, whiteSpace: "normal", fontSize: 11, color: "var(--muted)" }}>
                      {tr.actual_summary}
                    </td>
                    <td className="mono muted" style={{ textAlign: "right" }}>
                      {formatDuration(tr.duration_ms)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Reveal>
      )}

      {subTab === "files" && (
        <Reveal className="panel">
          <div className="section-heading">
            <div>
              <h2>Retained artifacts</h2>
              <p>Every artifact is checked against its recorded SHA-256 digest.</p>
            </div>
            <span className="evidence-pill sup">
              <ShieldCheck size={13} />
              {verifiedFiles} of {evidence.length} verified
            </span>
          </div>
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>Artifact</th>
                  <th>Integrity</th>
                  <th>Size</th>
                  <th>Digest</th>
                  <th aria-label="Download" />
                </tr>
              </thead>
              <tbody>
                {evidence.map((ev) => (
                  <tr key={ev.id}>
                    <td>
                      <strong style={{ fontWeight: 500 }}>{ev.title}</strong>
                      <div className="muted" style={{ fontSize: 10, marginTop: 2 }}>{ev.phase.replace(/_/g, " ")}</div>
                    </td>
                    <td>
                      {ev.integrity?.valid ? (
                        <span className="evidence-pill sup">
                          <CheckCircle2 size={12} /> Verified
                        </span>
                      ) : (
                        <Badge value="FAIL" label="Check failed" />
                      )}
                    </td>
                    <td className="mono muted">{formatBytes(ev.size_bytes)}</td>
                    <td className="mono muted" style={{ fontSize: 11 }} title={ev.sha256}>
                      {ev.sha256.slice(0, 12)}…
                    </td>
                    <td>
                      <a
                        className="icon-button"
                        href={evidenceDownloadUrl(inv.id, ev.id)}
                        target="_blank"
                        rel="noreferrer"
                        aria-label={`Download ${ev.title}`}
                      >
                        <ExternalLink size={15} />
                      </a>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Reveal>
      )}

      {subTab === "logs" && (
        <Reveal className="panel">
          <div className="section-heading">
            <div>
              <h2>Execution logs</h2>
              <p>Captured server output and diagnostic warnings from the sandbox run.</p>
            </div>
          </div>
          <div className="log-viewer">
            {logs.length === 0 ? (
              <div style={{ color: "#aab79d" }}>No abnormal runtime logs captured.</div>
            ) : (
              logs.map((obs) => (
                <div
                  key={obs.id}
                  className={`log-line ${obs.severity === "error" ? "log-error" : obs.severity === "warning" ? "log-warn" : ""}`}
                >
                  <time>{obs.id}</time>
                  <span className="log-source">{obs.source}</span>
                  <span>{obs.message}</span>
                </div>
              ))
            )}
          </div>
        </Reveal>
      )}
    </>
  );
};
