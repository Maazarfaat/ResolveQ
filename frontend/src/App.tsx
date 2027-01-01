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
  SHOWCASE_ONLY,
  approveRecovery,
  cancelInvestigation,
  clarifyInvestigation,
  createInvestigation,
  eventsStreamUrl,
  executeRecovery,
  getAuthMode,
  getDemoScenarios,
  getInvestigationBundle,
  getInvestigations,
  getMe,
  getRepositories,
  getShowcaseManifest,
  getStoredToken,
  getSystemStatus,
  loginUser,
  rejectRecovery,
  setStoredToken,
  type AuthModeInfo,
  type AuthUser,
  type ShowcaseManifest,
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
import { PublicShowcase } from "./pages/PublicShowcase";

type ViewKey = "welcome" | "showcase" | "login" | "overview" | "new" | "live" | "hypotheses" | "evidence" | "recovery" | "report";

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
  showcase: "Demo Showcase",
  login: "Sign In",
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
  const [authMode, setAuthMode] = useState<AuthModeInfo | null>(null);
  const [authUser, setAuthUser] = useState<AuthUser | null>(null);
  const [backendOffline, setBackendOffline] = useState<boolean>(SHOWCASE_ONLY);
  const [showcaseManifest, setShowcaseManifest] = useState<ShowcaseManifest | null>(null);
  const [loginUserIn, setLoginUserIn] = useState("");
  const [loginPassIn, setLoginPassIn] = useState("");
  const [loginErr, setLoginErr] = useState<string | null>(null);
  const [loginBusy, setLoginBusy] = useState(false);

  // Detect live backend mode (local offline vs protected public mode vs read-only showcase fallback)
  useEffect(() => {
    let alive = true;
    getShowcaseManifest()
      .then((m) => { if (alive) setShowcaseManifest(m); })
      .catch(() => {});

    if (SHOWCASE_ONLY) {
      setBackendOffline(true);
      return;
    }
    getAuthMode()
      .then(async (mode) => {
        if (!alive) return;
        setAuthMode(mode);
        setBackendOffline(false);
        if (mode.public_mode && getStoredToken()) {
          try {
            const me = await getMe();
            if (alive) setAuthUser(me);
          } catch {
            setStoredToken(null);
            if (alive) setAuthUser(null);
          }
        }
      })
      .catch(() => {
        if (alive) setBackendOffline(true);
      });
    return () => { alive = false; };
  }, []);

  const canQueryLive = !backendOffline && (!authMode?.public_mode || Boolean(authUser));

  const openWorkspace = (target: ViewKey) => {
    if (backendOffline && showcaseManifest) {
      setView("showcase");
      return;
    }
    if (authMode?.public_mode && !authUser) {
      setView("login");
      return;
    }
    setView(target);
  };

  const handleLoginSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoginBusy(true);
    setLoginErr(null);
    try {
      const res = await loginUser(loginUserIn.trim(), loginPassIn);
      setStoredToken(res.access_token);
      setAuthUser(res.user);
      setLoginPassIn("");
      qc.invalidateQueries();
      setView("overview");
      showToast("ok", `Signed in as ${res.user.username} (${res.user.role}).`);
    } catch (err) {
      setLoginErr(err instanceof Error ? err.message : "Sign-in failed.");
    } finally {
      setLoginBusy(false);
    }
  };

  const handleLogout = () => {
    setStoredToken(null);
    setAuthUser(null);
    setSelectedId(null);
    qc.clear();
    setView("welcome");
  };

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
    enabled: canQueryLive,
    refetchInterval: 10000,
  });

  const { data: reposData } = useQuery({
    queryKey: ["repositories"],
    queryFn: getRepositories,
    enabled: canQueryLive,
    staleTime: 30000,
  });

  const { data: scenariosData } = useQuery({
    queryKey: ["demo-scenarios"],
    queryFn: getDemoScenarios,
    enabled: canQueryLive,
    staleTime: 60000,
  });

  const { data: invList } = useQuery({
    queryKey: ["investigations"],
    queryFn: getInvestigations,
    enabled: canQueryLive,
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
    enabled: canQueryLive && Boolean(selectedId),
    refetchInterval: 2500,
  });

  // Live SSE updates
  useEffect(() => {
    if (!canQueryLive || !selectedId) return;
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

  if (view === "showcase" && showcaseManifest) {
    return (
      <PublicShowcase
        manifest={showcaseManifest}
        onBackWelcome={() => setView("welcome")}
        onOpenLogin={!backendOffline && authMode?.public_mode ? () => setView("login") : undefined}
      />
    );
  }

  if (view === "login") {
    return (
      <div style={{ minHeight: "100vh", background: "var(--paper)", display: "flex", alignItems: "center", justifyContent: "center", padding: 20 }}>
        <form onSubmit={handleLoginSubmit} className="panel panel-pad" style={{ width: "100%", maxWidth: 420 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 12 }}>
            <img src="/favicon.svg" alt="" width={28} height={28} />
            <strong style={{ fontSize: 18 }}>ResolveQ Sign In</strong>
          </div>
          <p className="muted" style={{ fontSize: 12, marginBottom: 16 }}>
            This backend runs in protected public mode. Sign in to run isolated GitHub investigations or access your private reports.
          </p>
          <label className="field-label" htmlFor="rq-login-user">Username</label>
          <input id="rq-login-user" value={loginUserIn} onChange={(e) => setLoginUserIn(e.target.value)} required autoComplete="username" style={{ marginBottom: 12 }} />
          <label className="field-label" htmlFor="rq-login-pass">Password</label>
          <input id="rq-login-pass" type="password" value={loginPassIn} onChange={(e) => setLoginPassIn(e.target.value)} required autoComplete="current-password" style={{ marginBottom: 12 }} />
          {loginErr && <div className="banner-bad" style={{ marginBottom: 12, padding: "8px 12px" }}><p style={{ fontSize: 12, margin: 0 }}>{loginErr}</p></div>}
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            <button type="submit" className="button primary" disabled={loginBusy}>{loginBusy ? "Signing in…" : "Sign in"}</button>
            {showcaseManifest && (
              <button type="button" className="button secondary" onClick={() => setView("showcase")}>Read-only demo</button>
            )}
            <button type="button" className="button secondary" onClick={() => setView("welcome")}>Back</button>
          </div>
        </form>
      </div>
    );
  }

  if (view === "welcome") {
    return (
      <>
        <a className="skip-link" href="#main">Skip to content</a>
        {!motionOff && <motion.div className="scroll-progress" style={{ scaleX }} />}
        <main id="main">
          <Welcome
            onStartInvestigation={() => openWorkspace("new")}
            onViewDashboard={() => openWorkspace("overview")}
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
            {authMode?.public_mode && authUser && (
              <button type="button" className="button secondary sm" onClick={handleLogout} style={{ marginRight: 8 }}>
                Sign out ({authUser.username})
              </button>
            )}
            <span className="environment">
              <i className={`live-dot ${systemOk ? "" : "offline"}`} />
              {authMode?.public_mode ? "Protected public host" : "Local environment"}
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
