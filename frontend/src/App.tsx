import React, { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { motion, useScroll, useSpring } from "motion/react";
import {
  Activity,
  BookOpen,
  ChevronRight,
  FileText,
  FlaskConical,
  GitBranch,
  LayoutDashboard,
  Menu,
  Plus,
  RotateCcw,
  Settings2,
  X,
} from "lucide-react";
import {
  approveRecovery,
  cancelInvestigation,
  clarifyInvestigation,
  createInvestigation,
  eventsStreamUrl,
  executeRecovery,
  getDemoScenarios,
  getInvestigationBundle,
  getInvestigations,
  getRepositories,
  getSystemStatus,
  rejectRecovery,
} from "./lib/api";
import { shortId } from "./lib/format";
import type { DemoScenario } from "./lib/types";
import Welcome from "./pages/Welcome";
import { Overview } from "./pages/Overview";
import { NewInvestigation } from "./pages/NewInvestigation";
import { LiveInvestigation } from "./pages/LiveInvestigation";
import { HypothesisAnalysis } from "./pages/HypothesisAnalysis";
import { EvidenceConflicts, type EvidenceSubTab } from "./pages/EvidenceConflicts";
import { RecoveryCentre } from "./pages/RecoveryCentre";
import { InvestigationReport } from "./pages/InvestigationReport";

type ViewKey = "welcome" | "overview" | "new" | "live" | "hypotheses" | "evidence" | "recovery" | "report";

const NAV_ITEMS: Array<{ key: ViewKey; label: string; icon: React.ElementType }> = [
  { key: "overview", label: "Overview", icon: LayoutDashboard },
  { key: "new", label: "New Investigation", icon: Plus },
  { key: "live", label: "Live Investigation", icon: Activity },
  { key: "hypotheses", label: "Hypotheses", icon: GitBranch },
  { key: "evidence", label: "Evidence", icon: FlaskConical },
  { key: "recovery", label: "Recovery", icon: RotateCcw },
  { key: "report", label: "Reports", icon: FileText },
];

const VIEW_TITLES: Record<ViewKey, string> = {
  welcome: "Welcome",
  overview: "Overview",
  new: "New Investigation",
  live: "Live Investigation",
  hypotheses: "Hypotheses",
  evidence: "Evidence",
  recovery: "Recovery",
  report: "Reports",
};

export default function App() {
  const qc = useQueryClient();
  const [view, setView] = useState<ViewKey>("welcome");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [openReplayOnLoad, setOpenReplayOnLoad] = useState(false);
  const [evidenceSubTab, setEvidenceSubTab] = useState<EvidenceSubTab>("overview");
  const [presetScenario, setPresetScenario] = useState<DemoScenario | null>(null);
  const [actionBusy, setActionBusy] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [toast, setToast] = useState<{ kind: "ok" | "err"; text: string } | null>(null);
  const [motionOff, setMotionOff] = useState(
    () => typeof window !== "undefined" && localStorage.getItem("resolveq-reduce-motion") === "true"
  );

  const { scrollYProgress } = useScroll();
  const scaleX = useSpring(scrollYProgress, { stiffness: 100, damping: 30 });

  useEffect(() => {
    document.documentElement.dataset.motion = motionOff ? "off" : "on";
    localStorage.setItem("resolveq-reduce-motion", String(motionOff));
    window.dispatchEvent(new Event("resolveq-motion-change"));
  }, [motionOff]);

  useEffect(() => {
    setMobileOpen(false);
    window.scrollTo({ top: 0, behavior: "instant" });
    document.title = `${VIEW_TITLES[view]} · ResolveQ`;
  }, [view]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setMobileOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const showToast = (kind: "ok" | "err", text: string) => {
    setToast({ kind, text });
    window.setTimeout(() => setToast(null), 5000);
  };

  const { data: status } = useQuery({
    queryKey: ["system-status"],
    queryFn: getSystemStatus,
    refetchInterval: 10000,
  });

  const { data: reposData } = useQuery({
    queryKey: ["repositories"],
    queryFn: getRepositories,
    staleTime: 30000,
  });

  const { data: scenariosData } = useQuery({
    queryKey: ["demo-scenarios"],
    queryFn: getDemoScenarios,
    staleTime: 60000,
  });

  const { data: invList } = useQuery({
    queryKey: ["investigations"],
    queryFn: getInvestigations,
    refetchInterval: 4000,
  });

  const investigations = invList?.investigations || [];

  useEffect(() => {
    if (!selectedId && investigations.length > 0) {
      setSelectedId(investigations[0].id);
    }
  }, [investigations, selectedId]);

  const { data: bundle, refetch: refetchBundle } = useQuery({
    queryKey: ["investigation-bundle", selectedId],
    queryFn: () => getInvestigationBundle(selectedId!),
    enabled: Boolean(selectedId),
    refetchInterval: 2500,
  });

  // Live SSE updates
  useEffect(() => {
    if (!selectedId) return;
    const es = new EventSource(eventsStreamUrl(selectedId));
    const refresh = () => {
      qc.invalidateQueries({ queryKey: ["investigation-bundle", selectedId] });
      qc.invalidateQueries({ queryKey: ["investigations"] });
      qc.invalidateQueries({ queryKey: ["system-status"] });
    };
    es.addEventListener("stage", refresh);
    es.addEventListener("agent", refresh);
    es.addEventListener("audit", refresh);
    es.addEventListener("done", refresh);
    return () => es.close();
  }, [selectedId, qc]);

  const handleStartInvestigation = async (payload: {
    mode?: "repo_analysis" | "report_incident";
    github_url?: string;
    branch?: string;
    repo_slug?: string;
    title: string;
    incident_description: string;
    expected_behavior: string;
    scenario_type: string;
    auto_evaluate_recovery: boolean;
    profile_id?: string;
    max_recovery_candidates?: number;
    custom_probe?: {
      name?: string;
      method: string;
      path: string;
      query?: Record<string, unknown>;
      payload?: Record<string, unknown>;
      expected_status: number;
      expected_response?: Record<string, unknown>;
    };
    additional_regression_probes?: Array<{
      name?: string;
      method: string;
      path: string;
      query?: Record<string, unknown>;
      payload?: Record<string, unknown>;
      expected_status: number;
      expected_response?: Record<string, unknown>;
    }>;
  }) => {
    setActionBusy(true);
    try {
      const created = await createInvestigation(payload);
      setSelectedId(created.id);
      setOpenReplayOnLoad(false);
      setView("live");
      qc.invalidateQueries({ queryKey: ["investigations"] });
      qc.invalidateQueries({ queryKey: ["system-status"] });
      showToast("ok", `Investigation started (${shortId(created.id)}).`);
    } catch (err) {
      showToast("err", err instanceof Error ? err.message : "Could not start investigation.");
    } finally {
      setActionBusy(false);
    }
  };

  const handleCancel = async () => {
    if (!selectedId) return;
    try {
      await cancelInvestigation(selectedId);
      refetchBundle();
      showToast("ok", "Cancellation requested.");
    } catch (err) {
      showToast("err", err instanceof Error ? err.message : "Cancellation failed.");
    }
  };

  const handleClarify = async (payload: {
    expected_result: string;
    selected_method?: string;
    selected_path?: string;
    additional_context?: string;
  }) => {
    if (!selectedId) return;
    setActionBusy(true);
    try {
      const created = await clarifyInvestigation(selectedId, payload);
      await qc.invalidateQueries({ queryKey: ["investigations"] });
      setOpenReplayOnLoad(false);
      setSelectedId(created.id);
      setView("live");
      showToast("ok", "Launched clarified investigation.");
    } catch (err) {
      showToast("err", err instanceof Error ? err.message : "Clarification submission failed.");
    } finally {
      setActionBusy(false);
    }
  };

  const handleApprove = async (candId: string, approver: string, comment: string) => {
    if (!selectedId) return;
    setActionBusy(true);
    try {
      await approveRecovery(selectedId, candId, approver, comment);
      await refetchBundle();
      qc.invalidateQueries({ queryKey: ["system-status"] });
      showToast("ok", "Recovery candidate approved.");
    } catch (err) {
      showToast("err", err instanceof Error ? err.message : "Approval failed.");
    } finally {
      setActionBusy(false);
    }
  };

  const handleReject = async (candId: string, approver: string, comment: string) => {
    if (!selectedId) return;
    setActionBusy(true);
    try {
      await rejectRecovery(selectedId, candId, approver, comment);
      await refetchBundle();
      qc.invalidateQueries({ queryKey: ["system-status"] });
      showToast("ok", "Recovery candidate rejected.");
    } catch (err) {
      showToast("err", err instanceof Error ? err.message : "Rejection failed.");
    } finally {
      setActionBusy(false);
    }
  };

  const handleExecute = async (candId: string, approver: string, comment: string) => {
    if (!selectedId) return;
    setActionBusy(true);
    try {
      await executeRecovery(selectedId, candId, approver, comment);
      await refetchBundle();
      qc.invalidateQueries({ queryKey: ["system-status"] });
      qc.invalidateQueries({ queryKey: ["investigations"] });
      showToast("ok", "Verified recovery applied and re-checked.");
    } catch (err) {
      showToast("err", err instanceof Error ? err.message : "Rollback failed.");
    } finally {
      setActionBusy(false);
    }
  };

  const systemOk = Boolean(status?.docker_available && status?.ai?.ready);

  if (view === "welcome") {
    return (
      <>
        <a className="skip-link" href="#main">Skip to content</a>
        {!motionOff && <motion.div className="scroll-progress" style={{ scaleX }} />}
        <main id="main">
          <Welcome
            onStartInvestigation={() => setView("new")}
            onViewDashboard={() => setView("overview")}
          />
        </main>
      </>
    );
  }

  return (
    <div className="app-shell">
      <a className="skip-link" href="#main">Skip to content</a>
      {!motionOff && <motion.div className="scroll-progress" style={{ scaleX }} />}

      {mobileOpen && (
        <button
          className="sidebar-backdrop"
          aria-label="Close navigation"
          onClick={() => setMobileOpen(false)}
        />
      )}

      <aside className={`sidebar ${mobileOpen ? "is-open" : ""}`} aria-label="Workspace navigation">
        <div className="sidebar-brand">
          <button
            className="brand"
            style={{ background: "transparent", padding: 0 }}
            onClick={() => setView("welcome")}
          >
            <img src="/favicon.svg" alt="" />
            ResolveQ
          </button>
          <button
            className="icon-button mobile-only"
            aria-label="Close navigation"
            onClick={() => setMobileOpen(false)}
          >
            <X size={19} />
          </button>
        </div>

        <div className="active-inv-picker">
          <label htmlFor="rq-active-inv">Active investigation</label>
          <select
            id="rq-active-inv"
            value={selectedId || ""}
            onChange={(e) => {
              setSelectedId(e.target.value || null);
              setOpenReplayOnLoad(false);
            }}
          >
            <option value="">None selected</option>
            {investigations.map((inv) => (
              <option key={inv.id} value={inv.id}>
                {inv.title.length > 26 ? inv.title.slice(0, 26) + "…" : inv.title}
              </option>
            ))}
          </select>
        </div>

        <span className="nav-label">Workspace</span>
        <nav className="side-nav">
          {NAV_ITEMS.map(({ key, label, icon: Icon }) => {
            const active = view === key;
            const awaiting = key === "recovery" && (status?.metrics?.awaiting_approval || 0) > 0;
            return (
              <button
                key={key}
                type="button"
                className={active ? "active" : ""}
                onClick={() => setView(key)}
              >
                <Icon size={17} />
                <span>{label}</span>
                {awaiting ? (
                  <span className="nav-badge-count">{status?.metrics?.awaiting_approval}</span>
                ) : (
                  <span className="nav-active-dot" />
                )}
              </button>
            );
          })}
        </nav>

        <div className="sidebar-divider" />
        <nav className="side-nav">
          <button type="button" onClick={() => setView("welcome")}>
            <BookOpen size={17} />
            <span>Welcome</span>
          </button>
          <button type="button" onClick={() => setMotionOff((m) => !m)}>
            <Settings2 size={17} />
            <span>{motionOff ? "Enable motion" : "Reduce motion"}</span>
          </button>
        </nav>

        <div className="sidebar-bottom">
          <div className="sidebar-note">
            <span className="mini-mark">✳</span>
            <h3>
              Verify first.
              <br />
              Recover safely.
            </h3>
            <button onClick={() => { setPresetScenario(null); setView("new"); }}>
              Start investigation
              <Plus size={14} />
            </button>
          </div>

          <div className="local-status-box">
            <div className="local-status-row">
              <i className={`live-dot ${systemOk ? "" : "offline"}`} />
              <strong>{systemOk ? "System ready" : "Check services"}</strong>
            </div>
            <div style={{ display: "flex", justifyContent: "space-between", fontSize: 10 }}>
              <span>Sandbox: {status?.docker_available ? "Online" : "Offline"}</span>
              <span>AI: {status?.ai?.ready ? "Online" : "Fallback"}</span>
            </div>
          </div>
        </div>
      </aside>

      <div className="workspace-main">
        <header className="topbar">
          <div>
            <button
              className="icon-button mobile-only"
              aria-label="Open navigation"
              onClick={() => setMobileOpen(true)}
            >
              <Menu size={20} />
            </button>
            <span className="topbar-crumb">Workspace</span>
            <ChevronRight size={13} style={{ color: "var(--muted)" }} />
            <strong>{VIEW_TITLES[view]}</strong>
          </div>
          <div>
            <span className="environment">
              <i className={`live-dot ${systemOk ? "" : "offline"}`} />
              Local environment
            </span>
            <button
              className="quick-add"
              aria-label="New investigation"
              onClick={() => { setPresetScenario(null); setView("new"); }}
            >
              <Plus size={18} />
            </button>
          </div>
        </header>

        <main id="main" className="main-content">
          {toast && (
            <div className={`toast ${toast.kind}`} role="status">
              <span>{toast.text}</span>
              <button
                className="icon-button"
                style={{ width: 24, height: 24 }}
                onClick={() => setToast(null)}
                aria-label="Dismiss notification"
              >
                <X size={14} />
              </button>
            </div>
          )}

          {view === "overview" && (
            <Overview
              status={status}
              investigations={investigations}
              scenarios={scenariosData?.scenarios || []}
              onSelectInvestigation={(id) => {
                setSelectedId(id);
                setOpenReplayOnLoad(false);
                setView("live");
              }}
              onReplayInvestigation={(id) => {
                setSelectedId(id);
                setOpenReplayOnLoad(true);
                setView("live");
              }}
              onStartNew={(s) => {
                setPresetScenario(s || null);
                setView("new");
              }}
            />
          )}

          {view === "new" && (
            <NewInvestigation
              repositories={reposData?.repositories || []}
              scenarios={scenariosData?.scenarios || []}
              systemStatus={status}
              initialScenario={presetScenario}
              submitting={actionBusy}
              onSubmit={handleStartInvestigation}
            />
          )}

          {view === "live" && (
            <LiveInvestigation
              bundle={bundle}
              initialReplay={openReplayOnLoad}
              onReplayToggle={setOpenReplayOnLoad}
              onCancel={handleCancel}
              onClarify={handleClarify}
              clarifyBusy={actionBusy}
              onNavigate={(tab, subTab) => {
                if (tab === "evidence" && subTab) {
                  setEvidenceSubTab(subTab as EvidenceSubTab);
                } else if (tab === "evidence") {
                  setEvidenceSubTab("overview");
                }
                setView(tab as ViewKey);
              }}
            />
          )}

          {view === "hypotheses" && <HypothesisAnalysis bundle={bundle} />}

          {view === "evidence" && (
            <EvidenceConflicts bundle={bundle} initialSubTab={evidenceSubTab} />
          )}

          {view === "recovery" && (
            <RecoveryCentre
              bundle={bundle}
              busy={actionBusy}
              onApprove={handleApprove}
              onReject={handleReject}
              onExecute={handleExecute}
            />
          )}

          {view === "report" && <InvestigationReport bundle={bundle} />}

          <footer className="page-footer">
            <span>ResolveQ — Investigate. Verify. Recover.</span>
            <span>All decisions backed by isolated execution evidence.</span>
          </footer>
        </main>
      </div>
    </div>
  );
}
