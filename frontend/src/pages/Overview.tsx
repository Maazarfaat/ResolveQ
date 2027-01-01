import React, { lazy, Suspense, useMemo, useState } from "react";
import {
  Activity,
  ArrowRight,
  ArrowUpRight,
  CheckCircle2,
  Download,
  FolderGit2,
  Layers,
  Play,
  Plus,
  Search,
  ShieldAlert,
  ShieldCheck,
} from "lucide-react";
import { Bar, BarChart, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Badge } from "../components/Badge";
import { Empty, Reveal, WordReveal } from "../components/ui";
import { reportHtmlUrl } from "../lib/api";
import { formatDate, formatDuration, humanRepo, shortId } from "../lib/format";
import type { DemoScenario, Investigation, SystemStatus } from "../lib/types";

const Sculpture = lazy(() => import("../components/Sculpture"));

interface Props {
  status: SystemStatus | undefined;
  investigations: Investigation[];
  scenarios: DemoScenario[];
  frontendOnly?: boolean;
  onSelectInvestigation: (id: string) => void;
  onReplayInvestigation: (id: string) => void;
  onStartNew: (scenario?: DemoScenario) => void;
}

export const Overview: React.FC<Props> = ({
  status,
  investigations,
  frontendOnly = false,
  onSelectInvestigation,
  onReplayInvestigation,
  onStartNew,
}) => {
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("ALL");
  const [recoveryFilter, setRecoveryFilter] = useState("ALL");
  const [dateFilter, setDateFilter] = useState("ALL");
  const [sortBy, setSortBy] = useState<"newest" | "duration">("newest");

  const filteredInvestigations = useMemo(() => {
    const q = search.trim().toLowerCase();
    const now = Date.now();
    const list = investigations.filter((inv) => {
      if (q && !inv.title.toLowerCase().includes(q) && !inv.repo_slug.toLowerCase().includes(q) && !humanRepo(inv.repo_slug).toLowerCase().includes(q)) {
        return false;
      }
      if (statusFilter !== "ALL" && inv.status !== statusFilter) return false;
      if (recoveryFilter !== "ALL" && inv.recovery_status !== recoveryFilter) return false;
      if (dateFilter !== "ALL") {
        const ageMs = now - new Date(inv.created_at).getTime();
        if (dateFilter === "24H" && ageMs > 86400 * 1000) return false;
        if (dateFilter === "7D" && ageMs > 7 * 86400 * 1000) return false;
      }
      return true;
    });
    if (sortBy === "duration") {
      return [...list].sort((a, b) => (b.active_duration_ms || 0) - (a.active_duration_ms || 0));
    }
    return list;
  }, [investigations, search, statusFilter, recoveryFilter, dateFilter, sortBy]);
  const m = status?.metrics || {
    total_investigations: 0,
    diagnosed_incidents: 0,
    verified_recoveries: 0,
    prevented_unsafe_rollbacks: 0,
    awaiting_approval: 0,
  };

  const activeCount = investigations.filter(
    (inv) =>
      !["COMPLETED", "FAILED", "CANCELLED", "HUMAN_INTERVENTION_REQUIRED", "AWAITING_APPROVAL"].includes(
        inv.status
      )
  ).length;

  // Mutually exclusive outcome categories derived strictly from real persisted records.
  const outcomeCounts = {
    recovered: investigations.filter((i) => i.recovery_status === "ROLLBACK_SUCCESSFUL").length,
    blocked: investigations.filter((i) => i.recovery_status === "ROLLBACK_BLOCKED").length,
    approval: investigations.filter((i) => i.status === "AWAITING_APPROVAL").length,
    review: investigations.filter(
      (i) => i.status === "HUMAN_INTERVENTION_REQUIRED" && i.recovery_status !== "ROLLBACK_BLOCKED"
    ).length,
    inProgress: activeCount,
  };

  const outcomeData = [
    { name: "Recovered", value: outcomeCounts.recovered, fill: "#456447" },
    { name: "Blocked", value: outcomeCounts.blocked, fill: "#a44028" },
    { name: "Approval", value: outcomeCounts.approval, fill: "#966526" },
    { name: "Review", value: outcomeCounts.review, fill: "#7d6852" },
    { name: "Active", value: outcomeCounts.inProgress, fill: "#6a8564" },
  ];

  const systemHealthy = Boolean(status?.docker_available && status?.ai?.ready);

  return (
    <>
      <Reveal className="page-heading">
        <div>
          <span className="eyebrow">Your incident workspace</span>
          <h1>
            <WordReveal text="A clearer recovery." />
          </h1>
          <p>From the first symptom to verified recovery.</p>
        </div>
        <button className="button primary" onClick={() => onStartNew()}>
          <Plus size={16} />
          New Investigation
        </button>
      </Reveal>

      <Reveal className="hero-card">
        <div className="hero-copy">
          <span className="eyebrow">
            <span className="tiny-star">✳</span> Evidence before action
          </span>
          <h2>
            Recover with
            <br />
            <em>certainty.</em>
          </h2>
          <p>
            Reproduce incidents in isolated sandboxes, test competing
            hypotheses, and block unsafe rollbacks automatically.
          </p>
          <div className="hero-actions">
            <button className="button primary" onClick={() => onStartNew()}>
              Start Investigation
              <ArrowUpRight size={15} />
            </button>
          </div>
          <div className="hero-foot">
            <span>
              <ShieldCheck size={13} />
              Sandboxed execution
            </span>
            <span>
              <span className={`live-dot ${systemHealthy ? "" : "offline"}`} />
              {frontendOnly ? "Backend offline" : systemHealthy ? "System ready" : "Check system status"}
            </span>
          </div>
        </div>
        <div className="hero-art">
          <div className="orbit" />
          <div className="orbit orbit-two" />
          <span className="art-index">Fig. 01 / Verify</span>
          <Suspense fallback={<div className="sculpture-fallback" />}>
            <Sculpture />
          </Suspense>
          <span className="art-caption">Safe recovery, from every angle.</span>
        </div>
      </Reveal>

      <Reveal className="stats-grid stats-grid-5" delay={0.06}>
        {[
          {
            label: "Total Investigations",
            value: m.total_investigations,
            icon: Layers,
            caption: "Recorded in workspace",
          },
          {
            label: "Successfully Diagnosed",
            value: m.diagnosed_incidents,
            icon: CheckCircle2,
            caption: "Supported root cause",
          },
          {
            label: "Verified Recoveries",
            value: m.verified_recoveries,
            icon: ShieldCheck,
            caption: "Passed post-recovery checks",
          },
          {
            label: "Unsafe Rollbacks Prevented",
            value: m.prevented_unsafe_rollbacks,
            icon: ShieldAlert,
            caption: "Blocked by regression gate",
          },
          {
            label: "Active Investigations",
            value: activeCount,
            icon: Activity,
            caption: m.awaiting_approval ? `${m.awaiting_approval} awaiting approval` : "All queues clear",
          },
        ].map((item) => (
          <div className="stat-card" key={item.label}>
            <div>
              <span>{item.label}</span>
              <item.icon size={16} />
            </div>
            <strong>{item.value}</strong>
            <small>{item.caption}</small>
          </div>
        ))}
      </Reveal>

      <Reveal className="panel panel-pad" delay={0.1} style={{ marginBottom: 20 } as never}>
        <div style={{ display: "grid", gridTemplateColumns: "minmax(260px, 1.8fr) minmax(240px, 1fr)", gap: 24, alignItems: "center" }} className="overview-chart-row">
          <div>
            <div style={{ marginBottom: 10 }}>
              <h2 style={{ fontSize: 16 }}>Final outcomes</h2>
              <p style={{ fontSize: 12, marginTop: 3 }}>
                Mutually exclusive status across recorded investigations.
              </p>
            </div>
            <div style={{ height: 170, width: "100%" }}>
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={outcomeData} margin={{ top: 8, right: 6, left: -26, bottom: 0 }}>
                  <XAxis
                    dataKey="name"
                    tick={{ fill: "#606654", fontSize: 11 }}
                    axisLine={{ stroke: "#e6e6df" }}
                    tickLine={false}
                  />
                  <YAxis
                    allowDecimals={false}
                    tick={{ fill: "#606654", fontSize: 11 }}
                    axisLine={false}
                    tickLine={false}
                  />
                  <Tooltip
                    cursor={{ fill: "#f2f3ec" }}
                    contentStyle={{
                      background: "#fffefa",
                      border: "1px solid #e6e6df",
                      borderRadius: 8,
                      fontSize: 12,
                      color: "#292c26",
                    }}
                  />
                  <Bar dataKey="value" radius={[5, 5, 0, 0]} maxBarSize={46}>
                    {outcomeData.map((entry) => (
                      <Cell key={entry.name} fill={entry.fill} />
                    ))}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>

          <div style={{ display: "grid", gap: 8, fontSize: 12, borderLeft: "1px solid var(--line)", paddingLeft: 20 }}>
            <span className="eyebrow">System health details</span>
            <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
              <span className="muted">Execution sandbox</span>
              <Badge
                value={status?.docker_available && status?.sandbox_image_ready ? "READY" : "FAILED"}
                label={status?.docker_available ? "Available" : "Offline"}
              />
            </div>
            <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
              <span className="muted">AI assistant</span>
              <Badge value={status?.ai?.ready ? "READY" : "DEGRADED"} label={status?.ai?.ready ? "Online" : "Unavailable"} />
            </div>
            <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
              <span className="muted">Configured model</span>
              <span className="mono" style={{ fontSize: 11 }}>{status?.ai?.model || "—"}</span>
            </div>
            <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
              <span className="muted">Sandbox image</span>
              <span className="mono" style={{ fontSize: 11 }}>{status?.sandbox_image || "—"}</span>
            </div>
          </div>
        </div>
      </Reveal>

      <Reveal className="panel" delay={0.14}>
        <div className="section-heading">
          <div>
            <h2>
              Investigation history <span className="count">{filteredInvestigations.length}</span>
            </h2>
            <p>Search, filter, replay, or export any recorded investigation.</p>
          </div>
          <button className="text-link" onClick={() => onStartNew()}>
            Start new <ArrowRight size={15} />
          </button>
        </div>

        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))",
            gap: 8,
            padding: "0 20px 14px",
          }}
        >
          <div style={{ position: "relative" }}>
            <Search size={13} style={{ position: "absolute", left: 10, top: 11, color: "var(--muted)" }} />
            <input
              aria-label="Search investigations"
              placeholder="Search title or repo…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              style={{ paddingLeft: 30, fontSize: 12 }}
            />
          </div>
          <select aria-label="Filter by status" value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)} style={{ fontSize: 12 }}>
            <option value="ALL">All statuses</option>
            <option value="COMPLETED">Completed</option>
            <option value="AWAITING_APPROVAL">Approval required</option>
            <option value="NEEDS_CLARIFICATION">Needs clarification</option>
            <option value="HUMAN_INTERVENTION_REQUIRED">Human review</option>
            <option value="FAILED">Failed</option>
          </select>
          <select aria-label="Filter by recovery" value={recoveryFilter} onChange={(e) => setRecoveryFilter(e.target.value)} style={{ fontSize: 12 }}>
            <option value="ALL">All outcomes</option>
            <option value="ROLLBACK_SUCCESSFUL">Recovered</option>
            <option value="ROLLBACK_BLOCKED">Blocked</option>
            <option value="ALREADY_AT_TARGET">Already at target</option>
            <option value="NO_SAFE_CANDIDATE">No safe candidate</option>
            <option value="INSUFFICIENT_EVIDENCE">Insufficient evidence</option>
            <option value="INSUFFICIENT_REGRESSION_COVERAGE">Needs coverage</option>
            <option value="RECOVERY_UNSUPPORTED">Recovery unsupported</option>
            <option value="AWAITING_APPROVAL">Awaiting approval</option>
            <option value="NOT_REQUIRED">Not required</option>
          </select>
          <select aria-label="Filter by date" value={dateFilter} onChange={(e) => setDateFilter(e.target.value)} style={{ fontSize: 12 }}>
            <option value="ALL">Any time</option>
            <option value="24H">Last 24h</option>
            <option value="7D">Last 7 days</option>
          </select>
          <select aria-label="Sort investigations" value={sortBy} onChange={(e) => setSortBy(e.target.value as "newest" | "duration")} style={{ fontSize: 12 }}>
            <option value="newest">Newest first</option>
            <option value="duration">Longest duration</option>
          </select>
        </div>

        {filteredInvestigations.length === 0 ? (
          <Empty
            title={
              investigations.length === 0
                ? frontendOnly
                  ? "No backend connected."
                  : "Start your first investigation"
                : "No matching investigations."
            }
            text={
              investigations.length === 0
                ? frontendOnly
                  ? "Connect a ResolveQ backend running locally to execute investigations, view real-time evidence, and export reports."
                  : "Paste a public GitHub repository URL or register an approved local repository to run autonomous analysis or incident investigation."
                : "Try adjusting your search or filter criteria."
            }
            actionLabel={investigations.length === 0 ? "New Investigation" : undefined}
            onAction={investigations.length === 0 ? () => onStartNew() : undefined}
          />
        ) : (
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>Investigation</th>
                  <th>Status</th>
                  <th>Recovery</th>
                  <th>Duration</th>
                  <th>Started</th>
                  <th style={{ textAlign: "right" }}>Actions</th>
                </tr>
              </thead>
              <tbody>
                {filteredInvestigations.map((inv) => {
                  const durMs = inv.active_duration_ms ?? (inv.started_at && inv.finished_at ? new Date(inv.finished_at).getTime() - new Date(inv.started_at).getTime() : null);
                  return (
                  <tr
                    key={inv.id}
                    onClick={() => onSelectInvestigation(inv.id)}
                    style={{ cursor: "pointer" }}
                  >
                    <td>
                      <div className="run-name">
                        <span className="repo-icon">
                          <FolderGit2 size={15} />
                        </span>
                        <div style={{ minWidth: 0 }}>
                          <strong style={{ display: "block", whiteSpace: "normal", lineHeight: 1.35, maxWidth: 320 }}>{inv.title}</strong>
                          <small style={{ whiteSpace: "nowrap" }}>
                            <span>{humanRepo(inv.repo_slug)}</span> · <span className="mono">{shortId(inv.current_commit_sha || inv.id)}</span>
                          </small>
                        </div>
                      </div>
                    </td>
                    <td>
                      <Badge value={inv.status} />
                    </td>
                    <td>
                      <Badge value={inv.recovery_status} />
                    </td>
                    <td className="mono muted" style={{ whiteSpace: "nowrap", fontSize: 11 }}>
                      {formatDuration(durMs)}
                    </td>
                    <td className="muted" style={{ whiteSpace: "nowrap", fontSize: 12 }}>
                      {formatDate(inv.created_at)}
                    </td>
                    <td style={{ whiteSpace: "nowrap", textAlign: "right" }}>
                      <div style={{ display: "inline-flex", gap: 4 }}>
                        <button
                          className="icon-button"
                          title="Replay recorded timeline"
                          aria-label={`Replay ${inv.title}`}
                          onClick={(e) => {
                            e.stopPropagation();
                            onReplayInvestigation(inv.id);
                          }}
                        >
                          <Play size={14} />
                        </button>
                        <a
                          className="icon-button"
                          title="Download HTML report"
                          aria-label={`Download report for ${inv.title}`}
                          href={reportHtmlUrl(inv.id, true)}
                          onClick={(e) => e.stopPropagation()}
                        >
                          <Download size={14} />
                        </a>
                        <button
                          className="icon-button"
                          title="View investigation"
                          aria-label={`Open ${inv.title}`}
                          onClick={(e) => {
                            e.stopPropagation();
                            onSelectInvestigation(inv.id);
                          }}
                        >
                          <ArrowUpRight size={15} />
                        </button>
                      </div>
                    </td>
                  </tr>
                );
                })}
              </tbody>
            </table>
          </div>
        )}
      </Reveal>
    </>
  );
};
