import React, { useState } from "react";
import {
  ArrowUpRight,
  ChevronDown,
  ChevronUp,
  Copy,
  FolderGit2,
  GitBranch,
  Globe,
  Plus,
  SearchCheck,
  ShieldCheck,
  Trash2,
} from "lucide-react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Badge } from "../components/Badge";
import { Reveal } from "../components/ui";
import {
  FRONTEND_ONLY,
  getProfiles,
  inspectGitHubRepository,
  registerRepository,
  type ProfileInfo,
} from "../lib/api";
import type {
  CustomProbeInputPayload,
  DemoScenario,
  GitHubInspectInfo,
  RepositoryInfo,
  SystemStatus,
} from "../lib/types";

interface RegressionDraft {
  uid: string;
  name: string;
  method: string;
  path: string;
  queryJson: string;
  payloadJson: string;
  expectedStatus: string;
  expectedJson: string;
}

function makeDraft(partial?: Partial<RegressionDraft>): RegressionDraft {
  return {
    uid: `reg-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
    name: "",
    method: "GET",
    path: "",
    queryJson: "",
    payloadJson: "",
    expectedStatus: "200",
    expectedJson: "",
    ...partial,
  };
}

interface Props {
  repositories: RepositoryInfo[];
  scenarios: DemoScenario[];
  systemStatus?: SystemStatus;
  initialScenario?: DemoScenario | null;
  submitting: boolean;
  onSubmit: (payload: {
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
    custom_probe?: CustomProbeInputPayload;
    additional_regression_probes?: CustomProbeInputPayload[];
  }) => void;
}

export const NewInvestigation: React.FC<Props> = ({
  repositories,
  systemStatus,
  submitting,
  onSubmit,
}) => {
  const qc = useQueryClient();
  const { data: profilesData } = useQuery({
    queryKey: ["profiles"],
    queryFn: getProfiles,
    enabled: !FRONTEND_ONLY,
    staleTime: 30000,
  });
  const profiles: ProfileInfo[] = profilesData?.profiles || [];

  // Only show user-registered approved local repositories (never internal demo fixtures)
  const approvedLocalRepos = repositories.filter((r) => r.source_type === "approved_local");

  const [sourceKind, setSourceKind] = useState<"github" | "local">("github");
  const [mode, setMode] = useState<"repo_analysis" | "report_incident">("repo_analysis");

  // GitHub source state
  const [githubUrl, setGithubUrl] = useState("");
  const [branch, setBranch] = useState("");
  const [inspecting, setInspecting] = useState(false);
  const [inspectInfo, setInspectInfo] = useState<GitHubInspectInfo | null>(null);
  const [inspectErr, setInspectErr] = useState<string | null>(null);

  // Local source state
  const [localSlug, setLocalSlug] = useState(approvedLocalRepos[0]?.id || "");
  const [regPath, setRegPath] = useState("");
  const [regLabel, setRegLabel] = useState("");
  const [regMsg, setRegMsg] = useState<string | null>(null);

  // Investigation inputs (strictly blank by default — zero hardcoded sample incidents)
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [expected, setExpected] = useState("");
  const [autoRecover, setAutoRecover] = useState(true);

  // Collapsed Advanced Settings
  const [advancedOpen, setAdvancedOpen] = useState(false);
  const [profileId, setProfileId] = useState("auto");
  const [maxCandidates, setMaxCandidates] = useState(5);
  const [probeMethod, setProbeMethod] = useState("POST");
  const [probePath, setProbePath] = useState("");
  const [probeQuery, setProbeQuery] = useState("");
  const [probePayload, setProbePayload] = useState("");
  const [probeStatus, setProbeStatus] = useState(200);
  const [probeExpected, setProbeExpected] = useState("");
  const [regDrafts, setRegDrafts] = useState<RegressionDraft[]>([]);
  const [formErr, setFormErr] = useState<string | null>(null);

  const handleInspectGitHub = async () => {
    setInspectErr(null);
    setInspectInfo(null);
    if (!githubUrl.trim()) {
      setInspectErr("Enter a public GitHub HTTPS URL (e.g. https://github.com/owner/repository).");
      return;
    }
    setInspecting(true);
    try {
      const res = await inspectGitHubRepository(githubUrl.trim(), branch.trim() || undefined);
      setInspectInfo(res.repository);
      if (!branch.trim()) setBranch(res.repository.default_branch);
      if (!title.trim()) setTitle(`Analyze ${res.repository.repository_owner}/${res.repository.repository_name}`);
    } catch (err) {
      setInspectErr(err instanceof Error ? err.message : "Could not inspect repository.");
    } finally {
      setInspecting(false);
    }
  };

  const handleRegisterLocal = async () => {
    setRegMsg(null);
    if (!regPath.trim()) {
      setRegMsg("Provide an absolute path to an approved local Git repository.");
      return;
    }
    try {
      const res = await registerRepository({
        local_path: regPath.trim(),
        label: regLabel.trim() || undefined,
      });
      await qc.invalidateQueries({ queryKey: ["repositories"] });
      setLocalSlug(res.repository.id);
      setRegPath("");
      setRegLabel("");
      setRegMsg(`Registered local repository: ${res.repository.label || res.repository.id}`);
    } catch (err) {
      setRegMsg(err instanceof Error ? err.message : "Registration failed.");
    }
  };

  const parseOptionalJson = (label: string, raw: string): Record<string, unknown> | undefined => {
    const t = raw.trim();
    if (!t) return undefined;
    const parsed = JSON.parse(t);
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
      throw new Error(`${label} must be a JSON object.`);
    }
    return parsed as Record<string, unknown>;
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    setFormErr(null);

    if (sourceKind === "github" && !githubUrl.trim()) {
      setFormErr("Enter a public GitHub repository URL.");
      return;
    }
    if (sourceKind === "local" && !localSlug) {
      setFormErr("Register or select an approved local repository first.");
      return;
    }
    if (mode === "report_incident" && description.trim().length < 5) {
      setFormErr("Describe the incident in natural language (at least 5 characters).");
      return;
    }

    let custom_probe: CustomProbeInputPayload | undefined;
    let additional_regression_probes: CustomProbeInputPayload[] | undefined;
    try {
      if (probePath.trim()) {
        custom_probe = {
          method: probeMethod,
          path: probePath.trim(),
          query: parseOptionalJson("Probe query JSON", probeQuery),
          payload: parseOptionalJson("Probe payload JSON", probePayload),
          expected_status: Number(probeStatus) || 200,
          expected_response: parseOptionalJson("Expected response JSON", probeExpected),
        };
      }
      const extras: CustomProbeInputPayload[] = [];
      for (const d of regDrafts) {
        if (!d.path.trim()) continue;
        extras.push({
          name: d.name.trim() || undefined,
          method: d.method,
          path: d.path.trim(),
          query: parseOptionalJson(`Regression '${d.name || d.path}' query JSON`, d.queryJson),
          payload: parseOptionalJson(`Regression '${d.name || d.path}' payload JSON`, d.payloadJson),
          expected_status: Number(d.expectedStatus) || 200,
          expected_response: parseOptionalJson(`Regression '${d.name || d.path}' expected JSON`, d.expectedJson),
        });
      }
      if (extras.length > 0) additional_regression_probes = extras;
    } catch (err) {
      setFormErr(err instanceof Error ? err.message : "Invalid JSON in Advanced Settings.");
      return;
    }

    const fallbackTitle =
      sourceKind === "github"
        ? title.trim() || "Autonomous Repository Investigation"
        : title.trim() || `Investigate ${localSlug}`;

    onSubmit({
      mode,
      github_url: sourceKind === "github" ? githubUrl.trim() : undefined,
      branch: sourceKind === "github" ? branch.trim() || undefined : undefined,
      repo_slug: sourceKind === "local" ? localSlug : undefined,
      title: fallbackTitle,
      incident_description: description.trim(),
      expected_behavior: expected.trim(),
      scenario_type: "custom",
      auto_evaluate_recovery: mode === "report_incident" ? autoRecover : false,
      profile_id: profileId !== "auto" ? profileId : undefined,
      max_recovery_candidates: maxCandidates,
      custom_probe,
      additional_regression_probes,
    });
  };

  return (
    <>
      <Reveal className="page-heading">
        <div>
          <span className="eyebrow">Autonomous investigation</span>
          <h1>New Investigation</h1>
          <p>Point ResolveQ at a public GitHub repository or an approved local project.</p>
        </div>
      </Reveal>

      <form
        onSubmit={handleSubmit}
        style={{ display: "grid", gridTemplateColumns: "minmax(0, 1.75fr) minmax(260px, 0.85fr)", gap: 20, alignItems: "start" }}
      >
        <div style={{ display: "grid", gap: 16 }}>
          {/* STEP 1: Repository Source */}
          <Reveal className="panel" style={{ padding: 20, display: "grid", gap: 14 }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
              <div>
                <span className="eyebrow">Step 1 · Repository</span>
                <h2 style={{ margin: "2px 0 0", fontSize: 18 }}>Select target source</h2>
              </div>
              <div className="detail-tabs" style={{ margin: 0 }}>
                <button
                  type="button"
                  className={sourceKind === "github" ? "selected" : ""}
                  onClick={() => setSourceKind("github")}
                >
                  <Globe size={13} style={{ marginRight: 5 }} />
                  GitHub URL
                </button>
                <button
                  type="button"
                  className={sourceKind === "local" ? "selected" : ""}
                  onClick={() => setSourceKind("local")}
                >
                  <FolderGit2 size={13} style={{ marginRight: 5 }} />
                  Approved Local
                </button>
              </div>
            </div>

            {sourceKind === "github" ? (
              <div style={{ display: "grid", gap: 10 }}>
                <label style={{ display: "grid", gap: 5, fontSize: 12 }}>
                  <span>GitHub Repository URL</span>
                  <div style={{ display: "flex", gap: 8 }}>
                    <input
                      type="url"
                      placeholder="https://github.com/owner/repository"
                      value={githubUrl}
                      onChange={(e) => {
                        setGithubUrl(e.target.value);
                        setInspectInfo(null);
                        setInspectErr(null);
                      }}
                      style={{ flex: 1 }}
                    />
                    <button
                      type="button"
                      className="button"
                      onClick={handleInspectGitHub}
                      disabled={FRONTEND_ONLY || inspecting}
                      title={FRONTEND_ONLY ? "Connect a local ResolveQ backend to check repositories." : undefined}
                    >
                      <SearchCheck size={14} />
                      {inspecting ? "Checking…" : "Check"}
                    </button>
                  </div>
                </label>

                <label style={{ display: "grid", gap: 5, fontSize: 12, maxWidth: 280 }}>
                  <span>Branch <span className="muted">(optional — defaults to repo default)</span></span>
                  {inspectInfo && inspectInfo.branches.length > 0 ? (
                    <select value={branch} onChange={(e) => setBranch(e.target.value)}>
                      {inspectInfo.branches.map((b) => (
                        <option key={b} value={b}>
                          {b}{b === inspectInfo.default_branch ? " (default)" : ""}
                        </option>
                      ))}
                    </select>
                  ) : (
                    <input
                      type="text"
                      placeholder="main"
                      value={branch}
                      onChange={(e) => setBranch(e.target.value)}
                    />
                  )}
                </label>

                {inspectErr && (
                  <div style={{ fontSize: 12, color: "#9a3420", background: "#fbece9", padding: "8px 10px", borderRadius: 8 }}>
                    {inspectErr}
                  </div>
                )}

                {inspectInfo && (
                  <div
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      flexWrap: "wrap",
                      gap: 8,
                      fontSize: 12,
                      background: "#eaf3ea",
                      color: "#2e5a33",
                      padding: "10px 12px",
                      borderRadius: 8,
                    }}
                  >
                    <span>
                      <strong>{inspectInfo.repository_owner}/{inspectInfo.repository_name}</strong> · accessible
                    </span>
                    <span className="mono" style={{ fontSize: 11 }}>
                      <GitBranch size={12} style={{ verticalAlign: "middle", marginRight: 4 }} />
                      {inspectInfo.selected_branch} · {(inspectInfo.head_commit || "").slice(0, 8)}
                    </span>
                  </div>
                )}
              </div>
            ) : (
              <div style={{ display: "grid", gap: 12 }}>
                {approvedLocalRepos.length > 0 ? (
                  <label style={{ display: "grid", gap: 5, fontSize: 12 }}>
                    <span>Registered local repository</span>
                    <select value={localSlug} onChange={(e) => setLocalSlug(e.target.value)}>
                      {approvedLocalRepos.map((r) => (
                        <option key={r.id} value={r.id}>
                          {r.label || r.name} ({r.commit_count} commits)
                        </option>
                      ))}
                    </select>
                  </label>
                ) : (
                  <div className="muted" style={{ fontSize: 12 }}>
                    No local repositories registered yet. Register an approved local Git directory below.
                  </div>
                )}

                <div style={{ display: "grid", gap: 8, paddingTop: 8, borderTop: "1px solid var(--line)" }}>
                  <span className="eyebrow">Register approved local repository</span>
                  <div style={{ display: "grid", gridTemplateColumns: "1.4fr 1fr auto", gap: 8 }}>
                    <input
                      placeholder="Absolute path to local Git repo"
                      value={regPath}
                      onChange={(e) => setRegPath(e.target.value)}
                    />
                    <input
                      placeholder="Display label (optional)"
                      value={regLabel}
                      onChange={(e) => setRegLabel(e.target.value)}
                    />
                    <button
                      type="button"
                      className="button"
                      onClick={handleRegisterLocal}
                      disabled={FRONTEND_ONLY}
                      title={FRONTEND_ONLY ? "Connect a local ResolveQ backend to register repositories." : undefined}
                    >
                      Register
                    </button>
                  </div>
                  {regMsg && <div style={{ fontSize: 12, color: "var(--muted)" }}>{regMsg}</div>}
                </div>
              </div>
            )}
          </Reveal>

          {/* STEP 2: Mode Selection */}
          <Reveal className="panel" style={{ padding: 20, display: "grid", gap: 14 }}>
            <div>
              <span className="eyebrow">Step 2 · Investigation mode</span>
              <h2 style={{ margin: "2px 0 0", fontSize: 18 }}>How should ResolveQ investigate?</h2>
            </div>

            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
              <button
                type="button"
                onClick={() => setMode("repo_analysis")}
                style={{
                  textAlign: "left",
                  padding: "14px 16px",
                  borderRadius: 10,
                  border: mode === "repo_analysis" ? "1.5px solid var(--accent)" : "1px solid var(--line)",
                  background: mode === "repo_analysis" ? "var(--surface-warm)" : "var(--surface)",
                  cursor: "pointer",
                  display: "grid",
                  gap: 4,
                }}
              >
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <strong style={{ fontSize: 13 }}>Mode A — Repository Analysis</strong>
                  {mode === "repo_analysis" && <Badge value="ACTIVE" />}
                </div>
                <span className="muted" style={{ fontSize: 12 }}>
                  Automatically inspect files, detect framework, launch in Docker, discover UI/API routes, and run functional tests.
                </span>
              </button>

              <button
                type="button"
                onClick={() => setMode("report_incident")}
                style={{
                  textAlign: "left",
                  padding: "14px 16px",
                  borderRadius: 10,
                  border: mode === "report_incident" ? "1.5px solid var(--accent)" : "1px solid var(--line)",
                  background: mode === "report_incident" ? "var(--surface-warm)" : "var(--surface)",
                  cursor: "pointer",
                  display: "grid",
                  gap: 4,
                }}
              >
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <strong style={{ fontSize: 13 }}>Mode B — Report an Incident</strong>
                  {mode === "report_incident" && <Badge value="ACTIVE" />}
                </div>
                <span className="muted" style={{ fontSize: 12 }}>
                  Describe a problem in plain language. ResolveQ runs multi-agent investigation and evaluates Git recovery candidates.
                </span>
              </button>
            </div>

            <label style={{ display: "grid", gap: 5, fontSize: 12 }}>
              <span>Investigation Title <span className="muted">(optional)</span></span>
              <input
                type="text"
                placeholder={mode === "repo_analysis" ? "Auto-derived from repository name" : "Brief summary of the incident"}
                value={title}
                onChange={(e) => setTitle(e.target.value)}
              />
            </label>

            {mode === "report_incident" && (
              <>
                <label style={{ display: "grid", gap: 5, fontSize: 12 }}>
                  <span>Incident Description</span>
                  <textarea
                    rows={3}
                    placeholder="Describe the observed bug, error, or unexpected behavior in natural language…"
                    value={description}
                    onChange={(e) => setDescription(e.target.value)}
                  />
                </label>

                <label style={{ display: "grid", gap: 5, fontSize: 12 }}>
                  <span>Expected Behaviour <span className="muted">(optional when trusted specs exist)</span></span>
                  <textarea
                    rows={2}
                    placeholder="Describe what should happen instead…"
                    value={expected}
                    onChange={(e) => setExpected(e.target.value)}
                  />
                </label>

                <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 12 }}>
                  <input type="checkbox" checked={autoRecover} onChange={(e) => setAutoRecover(e.target.checked)} />
                  <span>Evaluate previous Git commits as verified recovery candidates (human approval still mandatory)</span>
                </label>
              </>
            )}
          </Reveal>

          {/* Collapsed Advanced Settings (all manual endpoints/probes strictly optional) */}
          <Reveal className="panel" style={{ padding: 16 }}>
            <button
              type="button"
              onClick={() => setAdvancedOpen((v) => !v)}
              style={{
                width: "100%",
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                background: "transparent",
                border: "none",
                cursor: "pointer",
                padding: 0,
                color: "var(--ink)",
              }}
            >
              <div style={{ textAlign: "left" }}>
                <span className="eyebrow">Optional</span>
                <div style={{ fontWeight: 600, fontSize: 14 }}>Advanced Settings</div>
                <div className="muted" style={{ fontSize: 11 }}>
                  Manual HTTP probe, expected JSON assertions, test profile, regression builder & candidate limit
                </div>
              </div>
              {advancedOpen ? <ChevronUp size={18} /> : <ChevronDown size={18} />}
            </button>

            {advancedOpen && (
              <div style={{ display: "grid", gap: 14, marginTop: 16, paddingTop: 14, borderTop: "1px solid var(--line)" }}>
                <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 10 }}>
                  <label style={{ display: "grid", gap: 4, fontSize: 12 }}>
                    <span>Application profile</span>
                    <select value={profileId} onChange={(e) => setProfileId(e.target.value)}>
                      <option value="auto">Auto-detect</option>
                      <option value="none">None (generic only)</option>
                      {profiles.map((p) => (
                        <option key={p.profile_id} value={p.profile_id}>
                          {p.name} ({p.probe_count} probes)
                        </option>
                      ))}
                    </select>
                  </label>

                  <label style={{ display: "grid", gap: 4, fontSize: 12 }}>
                    <span>Max Git recovery candidates (1–5)</span>
                    <input
                      type="number"
                      min={1}
                      max={5}
                      value={maxCandidates}
                      onChange={(e) => setMaxCandidates(Math.max(1, Math.min(5, Number(e.target.value) || 5)))}
                    />
                  </label>
                </div>

                <div style={{ display: "grid", gap: 8 }}>
                  <span className="eyebrow">Optional manual reproduction probe</span>
                  <div style={{ display: "grid", gridTemplateColumns: "110px 1fr 100px", gap: 8 }}>
                    <select value={probeMethod} onChange={(e) => setProbeMethod(e.target.value)}>
                      {["GET", "POST", "PUT", "PATCH", "DELETE"].map((m) => (
                        <option key={m} value={m}>{m}</option>
                      ))}
                    </select>
                    <input placeholder="/relative/endpoint" value={probePath} onChange={(e) => setProbePath(e.target.value)} />
                    <input
                      type="number"
                      placeholder="Status"
                      value={probeStatus}
                      onChange={(e) => setProbeStatus(Number(e.target.value) || 200)}
                    />
                  </div>
                  <input placeholder='Optional query JSON (e.g. {"code":"SAVE10"})' value={probeQuery} onChange={(e) => setProbeQuery(e.target.value)} />
                  <input placeholder='Optional request body JSON' value={probePayload} onChange={(e) => setProbePayload(e.target.value)} />
                  <input placeholder='Optional expected JSON fields' value={probeExpected} onChange={(e) => setProbeExpected(e.target.value)} />
                </div>

                <div style={{ display: "grid", gap: 8 }}>
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                    <span className="eyebrow">Optional independent regression checks ({regDrafts.length})</span>
                    <button
                      type="button"
                      className="button"
                      style={{ fontSize: 11, padding: "5px 10px" }}
                      onClick={() => setRegDrafts((prev) => [...prev, makeDraft()])}
                    >
                      <Plus size={12} /> Add Check
                    </button>
                  </div>
                  {regDrafts.map((d) => (
                    <div
                      key={d.uid}
                      style={{ border: "1px solid var(--line)", borderRadius: 8, padding: 10, display: "grid", gap: 6 }}
                    >
                      <div style={{ display: "grid", gridTemplateColumns: "1fr 90px 1fr 80px auto auto", gap: 6 }}>
                        <input
                          placeholder="Check name"
                          value={d.name}
                          onChange={(e) => setRegDrafts((p) => p.map((x) => (x.uid === d.uid ? { ...x, name: e.target.value } : x)))}
                        />
                        <select
                          value={d.method}
                          onChange={(e) => setRegDrafts((p) => p.map((x) => (x.uid === d.uid ? { ...x, method: e.target.value } : x)))}
                        >
                          {["GET", "POST", "PUT", "PATCH", "DELETE"].map((m) => (
                            <option key={m} value={m}>{m}</option>
                          ))}
                        </select>
                        <input
                          placeholder="/endpoint"
                          value={d.path}
                          onChange={(e) => setRegDrafts((p) => p.map((x) => (x.uid === d.uid ? { ...x, path: e.target.value } : x)))}
                        />
                        <input
                          placeholder="200"
                          value={d.expectedStatus}
                          onChange={(e) => setRegDrafts((p) => p.map((x) => (x.uid === d.uid ? { ...x, expectedStatus: e.target.value } : x)))}
                        />
                        <button
                          type="button"
                          className="icon-button"
                          title="Duplicate check"
                          onClick={() => setRegDrafts((p) => [...p, makeDraft({ ...d, uid: undefined })])}
                        >
                          <Copy size={13} />
                        </button>
                        <button
                          type="button"
                          className="icon-button"
                          title="Remove check"
                          onClick={() => setRegDrafts((p) => p.filter((x) => x.uid !== d.uid))}
                        >
                          <Trash2 size={13} />
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </Reveal>

          {formErr && (
            <div style={{ fontSize: 12, color: "#9a3420", background: "#fbece9", padding: "10px 14px", borderRadius: 8 }}>
              {formErr}
            </div>
          )}

          <div style={{ display: "flex", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
            <button
              type="submit"
              className="button primary"
              disabled={FRONTEND_ONLY || submitting}
              title={FRONTEND_ONLY ? "Backend execution is offline in frontend-only mode." : undefined}
              style={{ padding: "12px 22px", fontSize: 14 }}
            >
              {submitting ? "Starting…" : mode === "repo_analysis" ? "Analyze Repository" : "Start Investigation"}
              <ArrowUpRight size={15} />
            </button>
            {FRONTEND_ONLY && (
              <span className="muted" style={{ fontSize: 12 }}>
                Backend offline — connect a local ResolveQ server to run investigations.
              </span>
            )}
          </div>
        </div>

        {/* Right-hand Summary Card */}
        <Reveal className="panel" style={{ padding: 18, display: "grid", gap: 12, position: "sticky", top: 76 }}>
          <span className="eyebrow">Investigation summary</span>
          <div style={{ display: "grid", gap: 8, fontSize: 12 }}>
            <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
              <span className="muted">Source</span>
              <strong style={{ textAlign: "right" }}>
                {sourceKind === "github"
                  ? inspectInfo
                    ? `${inspectInfo.repository_owner}/${inspectInfo.repository_name}`
                    : githubUrl.trim() || "Not specified"
                  : localSlug || "None registered"}
              </strong>
            </div>
            <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
              <span className="muted">Mode</span>
              <strong>{mode === "repo_analysis" ? "Repository Analysis" : "Report Incident"}</strong>
            </div>
            <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
              <span className="muted">Branch</span>
              <span className="mono" style={{ fontSize: 11 }}>{branch.trim() || "Default"}</span>
            </div>
            <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
              <span className="muted">Git history</span>
              <span>Full history retained</span>
            </div>
            <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
              <span className="muted">Sandbox</span>
              <Badge
                value={systemStatus?.docker_available ? "READY" : "FAILED"}
                label={systemStatus?.docker_available ? "Docker Online" : "Offline"}
              />
            </div>
            <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
              <span className="muted">Local AI</span>
              <Badge
                value={systemStatus?.ai?.ready ? "READY" : FRONTEND_ONLY ? "FAILED" : "DEGRADED"}
                label={systemStatus?.ai?.ready ? systemStatus.ai.model : FRONTEND_ONLY ? "Offline" : "Fallback"}
              />
            </div>
          </div>

          <div
            style={{
              borderTop: "1px solid var(--line)",
              paddingTop: 10,
              fontSize: 11,
              color: "var(--muted)",
              display: "flex",
              gap: 6,
              alignItems: "flex-start",
            }}
          >
            <ShieldCheck size={14} style={{ flexShrink: 0, marginTop: 1 }} />
            <span>
              Untrusted repositories run inside non-root, loopback-isolated containers. ResolveQ never runs cloned code on your host or auto-approves rollbacks.
            </span>
          </div>
        </Reveal>
      </form>
    </>
  );
};
