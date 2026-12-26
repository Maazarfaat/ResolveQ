import React from "react";
import {
  AlertTriangle,
  CheckCircle2,
  FlaskConical,
  GitBranch,
  Loader2,
  MinusCircle,
  RotateCcw,
  ShieldCheck,
  XCircle,
} from "lucide-react";
import type { AgentExecution } from "../lib/types";
import { formatDuration, humanStatus } from "../lib/format";

export const AGENT_DEFS = [
  {
    id: "reproduction_agent",
    label: "Reproduction",
    fullName: "Reproduction Agent",
    role: "Replays incident in sandbox",
    icon: FlaskConical,
  },
  {
    id: "hypothesis_agent",
    label: "Hypothesis",
    fullName: "Hypothesis Agent",
    role: "Proposes competing causes",
    icon: GitBranch,
  },
  {
    id: "experiment_agent",
    label: "Experiment",
    fullName: "Experiment Agent",
    role: "Runs safe verification probes",
    icon: CheckCircle2,
  },
  {
    id: "verification_agent",
    label: "Verification",
    fullName: "Verification Agent",
    role: "Audits conflicts & evidence",
    icon: ShieldCheck,
  },
  {
    id: "recovery_agent",
    label: "Recovery",
    fullName: "Recovery Agent",
    role: "Checks candidate safety gate",
    icon: RotateCcw,
  },
];

export const AgentGraph: React.FC<{
  activeAgent: string | null;
  agents: AgentExecution[];
  selectedAgent: string | null;
  onSelectAgent: (agentId: string) => void;
  terminalNoAgentsReason?: string;
  isTerminal?: boolean;
}> = ({ activeAgent, agents, selectedAgent, onSelectAgent, terminalNoAgentsReason, isTerminal }) => {
  const byName: Record<string, AgentExecution> = {};
  for (const a of agents) byName[a.agent_name] = a;

  return (
    <div className="agent-flow-wrap" role="list" aria-label="Five-agent investigation pipeline">
      {AGENT_DEFS.map((def, i) => {
        const exec = byName[def.id];
        const isActive = !isTerminal && activeAgent === def.id && !exec;
        const isSkippedOrNotReq =
          exec?.status === "SKIPPED" ||
          exec?.status === "NOT_REQUIRED" ||
          (!exec && !isActive && Boolean(terminalNoAgentsReason));
        const stateClass = isActive
          ? "state-active"
          : exec?.status === "COMPLETED"
            ? "state-completed"
            : exec?.status === "DEGRADED"
              ? "state-degraded"
              : exec?.status === "FAILED"
                ? "state-failed"
                : "";
        const Icon = def.icon;
        const prevDone = exec?.status === "COMPLETED" || exec?.status === "DEGRADED";
        const nextActive = !isTerminal && i < AGENT_DEFS.length - 1 && activeAgent === AGENT_DEFS[i + 1].id;

        const statusLabel = exec
          ? humanStatus(exec.status)
          : isActive
            ? "Working…"
            : terminalNoAgentsReason
              ? "Not required"
              : isTerminal
                ? "Skipped"
                : "Waiting";

        const kindTag = exec
          ? exec.status === "SKIPPED" || exec.status === "NOT_REQUIRED"
            ? ""
            : exec.used_real_llm
              ? "LLM"
              : "Deterministic"
          : "";

        return (
          <React.Fragment key={def.id}>
            <button
              type="button"
              role="listitem"
              onClick={() => onSelectAgent(def.id)}
              className={`agent-node ${stateClass} ${selectedAgent === def.id ? "is-selected" : ""}`}
              aria-pressed={selectedAgent === def.id}
              style={isSkippedOrNotReq ? { opacity: 0.78 } : undefined}
            >
              <div className="agent-node-top">
                <span className="agent-icon-circle">
                  <Icon size={14} />
                </span>
                {isActive && <Loader2 size={14} className="spin" style={{ color: "var(--active-fg)" }} />}
                {!isActive && exec?.status === "COMPLETED" && (
                  <CheckCircle2 size={14} style={{ color: "var(--good-fg)" }} />
                )}
                {!isActive && exec?.status === "DEGRADED" && (
                  <AlertTriangle size={14} style={{ color: "var(--active-fg)" }} />
                )}
                {!isActive && exec?.status === "FAILED" && (
                  <XCircle size={14} style={{ color: "var(--bad-fg)" }} />
                )}
                {!isActive && isSkippedOrNotReq && (
                  <MinusCircle size={14} style={{ color: "var(--muted)" }} />
                )}
              </div>
              <div>
                <strong>{i + 1}. {def.label}</strong>
                <small>
                  {exec?.decision_summary || (terminalNoAgentsReason ? "Not required for this run" : def.role)}
                </small>
              </div>
              <div
                style={{
                  marginTop: "auto",
                  paddingTop: 6,
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  gap: 6,
                  fontSize: 10,
                  color: "var(--muted)",
                }}
              >
                <span>{statusLabel}{kindTag ? ` · ${kindTag}` : ""}</span>
                {exec && exec.duration_ms > 0 && <span className="mono">{formatDuration(exec.duration_ms)}</span>}
              </div>
            </button>

            {i < AGENT_DEFS.length - 1 && (
              <div
                className={`agent-connector ${prevDone ? "done" : ""} ${nextActive ? "active" : ""}`}
                aria-hidden="true"
              >
                <div className="agent-connector-line" />
              </div>
            )}
          </React.Fragment>
        );
      })}
    </div>
  );
};
