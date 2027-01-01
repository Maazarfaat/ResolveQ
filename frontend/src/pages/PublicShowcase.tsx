import React, { useState } from "react";
import { Download, ExternalLink, Lock, ShieldCheck } from "lucide-react";
import { Badge } from "../components/Badge";
import type { ShowcaseItem, ShowcaseManifest } from "../lib/api";

interface Props {
  manifest: ShowcaseManifest;
  onBackWelcome: () => void;
  onOpenLogin?: () => void;
}

export const PublicShowcase: React.FC<Props> = ({ manifest, onBackWelcome, onOpenLogin }) => {
  const [selectedSlug, setSelectedSlug] = useState<string>(manifest.items[0]?.slug || "");
  const active: ShowcaseItem | undefined =
    manifest.items.find((i) => i.slug === selectedSlug) || manifest.items[0];

  return (
    <div style={{ minHeight: "100vh", background: "var(--paper)", color: "var(--ink)", padding: "24px 16px 48px" }}>
      <div style={{ maxWidth: 1180, margin: "0 auto" }}>
        {/* Header */}
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            gap: 12,
            flexWrap: "wrap",
            marginBottom: 16,
            paddingBottom: 14,
            borderBottom: "1px solid var(--line)",
          }}
        >
          <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
            <button
              type="button"
              onClick={onBackWelcome}
              style={{ display: "inline-flex", alignItems: "center", gap: 8, background: "transparent", border: 0, cursor: "pointer", padding: 0, color: "var(--ink)", fontWeight: 600, fontSize: 17 }}
            >
              <img src="/favicon.svg" alt="" width={28} height={28} />
              ResolveQ
            </button>
            <Badge value="INCONCLUSIVE" label="Read-Only Showcase" />
          </div>
          <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
            <button type="button" className="button secondary sm" onClick={onBackWelcome}>
              Welcome
            </button>
            {onOpenLogin && (
              <button type="button" className="button primary sm" onClick={onOpenLogin}>
                <Lock size={13} />
                Sign in (live host)
              </button>
            )}
          </div>
        </div>

        {/* Honest Read-Only Banner */}
        <div
          className="banner-warn"
          style={{ marginBottom: 18, padding: "12px 16px", display: "flex", gap: 10, alignItems: "flex-start" }}
        >
          <ShieldCheck size={18} style={{ marginTop: 2, flexShrink: 0 }} />
          <div>
            <strong>Read-Only Public Demo Showcase — Sanitized Verified Reports (Not Live Execution)</strong>
            <p style={{ fontSize: 12, marginTop: 3 }}>
              {manifest.notice} Local host paths, private records, credentials, Docker controls, and administrative recovery actions are strictly excluded from public access.
            </p>
          </div>
        </div>

        {/* Report Selector Cards */}
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(240px, 1fr))",
            gap: 12,
            marginBottom: 18,
          }}
        >
          {manifest.items.map((item) => {
            const isActive = active?.slug === item.slug;
            return (
              <button
                key={item.slug}
                type="button"
                onClick={() => setSelectedSlug(item.slug)}
                className="panel panel-pad"
                style={{
                  textAlign: "left",
                  cursor: "pointer",
                  marginBottom: 0,
                  border: isActive ? "2px solid var(--accent)" : "1px solid var(--line)",
                  background: isActive ? "#fffefa" : "var(--surface)",
                }}
              >
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 6, marginBottom: 6 }}>
                  <span className="eyebrow" style={{ fontSize: 10 }}>{item.mode === "repo_analysis" ? "Mode A" : "Mode B"}</span>
                  <Badge value={item.recovery_status === "ROLLBACK_SUCCESSFUL" ? "ROLLBACK_SUCCESSFUL" : item.status} />
                </div>
                <strong style={{ display: "block", fontSize: 14, color: "var(--ink)", marginBottom: 4 }}>{item.label}</strong>
                <div className="muted" style={{ fontSize: 11 }}>{item.repository} · rev {item.commit_short}</div>
                <div style={{ fontSize: 11, color: "var(--muted)", marginTop: 8 }}>
                  {item.initial.passed_executions ?? 0}/{item.initial.total_executions ?? 0} initial passed ·{" "}
                  {item.evidence_valid}/{item.evidence_total} SHA-256 valid
                  {item.requirement_coverage ? ` · ${item.requirement_coverage.coverage_pct}% reqs` : ""}
                </div>
              </button>
            );
          })}
        </div>

        {/* Embedded Verified Report Viewer */}
        {active && (
          <div className="panel panel-pad">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 12, flexWrap: "wrap", marginBottom: 12 }}>
              <div>
                <h2 style={{ fontSize: 19, margin: 0 }}>{active.label}</h2>
                <p className="muted" style={{ fontSize: 12, marginTop: 3 }}>
                  {active.repository} · Revision <code className="mono">{active.commit_short}</code> · Report ID <code className="mono">{active.investigation_id}</code> · {Math.round(active.html_size_bytes / 1024)} KB offline HTML
                </p>
              </div>
              <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                <a className="button secondary sm" href={active.report_html_url} target="_blank" rel="noreferrer">
                  <ExternalLink size={14} />
                  Open Full Report
                </a>
                <a className="button primary sm" href={active.report_html_url} download={`resolveq-${active.slug}.html`}>
                  <Download size={14} />
                  Download HTML
                </a>
              </div>
            </div>

            <iframe
              key={active.slug}
              src={active.report_html_url}
              title={`ResolveQ verified report: ${active.label}`}
              sandbox="allow-scripts"
              style={{
                width: "100%",
                height: "78vh",
                minHeight: 620,
                border: "1px solid var(--line)",
                borderRadius: 10,
                background: "#f7f6f2",
              }}
            />
          </div>
        )}

        <footer className="page-footer" style={{ marginTop: 22 }}>
          <span>ResolveQ v{manifest.version} — Investigate. Verify. Recover.</span>
          <span>Sanitized read-only showcase · Source: github.com/Maazarfaat/ResolveQ</span>
        </footer>
      </div>
    </div>
  );
};
