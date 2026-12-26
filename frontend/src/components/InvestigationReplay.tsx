import React, { useEffect, useMemo, useState } from "react";
import { ChevronLeft, ChevronRight, Pause, Play, RotateCcw } from "lucide-react";
import { AgentGraph } from "./AgentGraph";
import { Badge } from "./Badge";
import { humanAgent } from "../lib/format";
import type { AgentExecution, AuditEvent } from "../lib/types";

interface Props {
  events: AuditEvent[];
  agents: AgentExecution[];
  mode?: string;
  terminalNoAgentsReason?: string;
}

export const InvestigationReplay: React.FC<Props> = ({ events, agents, mode, terminalNoAgentsReason }) => {
  const isModeA = mode === "repo_analysis";
  const ordered = useMemo(
    () => [...events].sort((a, b) => new Date(a.timestamp).getTime() - new Date(b.timestamp).getTime()),
    [events]
  );
  const [cursor, setCursor] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState<1 | 2 | 4>(1);

  useEffect(() => {
    setCursor(0);
    setPlaying(false);
  }, [ordered.length]);

  useEffect(() => {
    if (!playing || ordered.length <= 1) return;
    const delayMs = Math.max(250, Math.round(1200 / speed));
    const timer = window.setInterval(() => {
      setCursor((prev) => {
        if (prev + 1 >= ordered.length) {
          setPlaying(false);
          return prev;
        }
        return prev + 1;
      });
    }, delayMs);
    return () => window.clearInterval(timer);
  }, [playing, speed, ordered.length]);

  const currentEvent = ordered[cursor];
  const visibleEvents = ordered.slice(0, cursor + 1);

  // Synchronize AgentGraph strictly with recorded agent events up to cursor!
  const seenAgentSources = new Set(
    visibleEvents
      .map((e) => e.source)
      .filter((s) =>
        ["reproduction_agent", "hypothesis_agent", "experiment_agent", "verification_agent", "recovery_agent"].includes(s)
      )
  );
  const visibleAgents = agents.filter((a) => seenAgentSources.has(a.agent_name));
  const activeAgent = currentEvent && ["reproduction_agent", "hypothesis_agent", "experiment_agent", "verification_agent", "recovery_agent"].includes(currentEvent.source)
    ? currentEvent.source
    : null;

  if (ordered.length === 0) {
    return (
      <div className="panel panel-pad">
        <Badge
          value="PENDING"
          label={isModeA ? "Recorded Mode A Repository Analysis Replay" : "Recorded Investigation Replay"}
        />
        <p className="muted" style={{ marginTop: 10, fontSize: 13 }}>
          No persisted execution events are available to replay for this investigation.
        </p>
      </div>
    );
  }

  return (
    <div style={{ display: "grid", gap: 16 }}>
      <div className="panel panel-pad">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12, flexWrap: "wrap", marginBottom: 14 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
            <Badge
              value="AWAITING_APPROVAL"
              label={isModeA ? "Recorded Mode A Repository Analysis Replay" : "Recorded Investigation Replay"}
            />
            <span className="muted" style={{ fontSize: 12 }}>
              Read-only playback from persisted events — no containers, AI calls, or changes executed.
            </span>
          </div>
          <span className="mono muted" style={{ fontSize: 12 }}>
            Event {cursor + 1} / {ordered.length}
          </span>
        </div>

        {/* Playback Controls */}
        <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap", marginBottom: 12 }}>
          <button
            type="button"
            className="button primary sm"
            onClick={() => {
              if (cursor >= ordered.length - 1 && !playing) setCursor(0);
              setPlaying((p) => !p);
            }}
          >
            {playing ? <Pause size={14} /> : <Play size={14} />}
            {playing ? "Pause" : "Play"}
          </button>
          <button
            type="button"
            className="button secondary sm"
            onClick={() => { setPlaying(false); setCursor(0); }}
          >
            <RotateCcw size={13} />
            Restart
          </button>
          <button
            type="button"
            className="button secondary sm"
            disabled={cursor === 0}
            aria-label="Previous event"
            onClick={() => { setPlaying(false); setCursor((c) => Math.max(0, c - 1)); }}
          >
            <ChevronLeft size={14} />
            Prev
          </button>
          <button
            type="button"
            className="button secondary sm"
            disabled={cursor >= ordered.length - 1}
            aria-label="Next event"
            onClick={() => { setPlaying(false); setCursor((c) => Math.min(ordered.length - 1, c + 1)); }}
          >
            Next
            <ChevronRight size={14} />
          </button>

          <div style={{ display: "flex", gap: 4, marginLeft: "auto" }} role="group" aria-label="Playback speed">
            {([1, 2, 4] as const).map((s) => (
              <button
                key={s}
                type="button"
                className={`button sm ${speed === s ? "primary" : "secondary"}`}
                onClick={() => setSpeed(s)}
              >
                {s}x
              </button>
            ))}
          </div>
        </div>

        {/* Timeline Scrubber */}
        <input
          type="range"
          min={0}
          max={Math.max(0, ordered.length - 1)}
          value={cursor}
          aria-label="Replay timeline scrubber"
          onChange={(e) => { setPlaying(false); setCursor(Number(e.target.value)); }}
          style={{ width: "100%", accentColor: "var(--accent)", cursor: "pointer" }}
        />

        {currentEvent && (
          <div style={{ marginTop: 12, padding: "12px 14px", background: "#fafbf6", border: "1px solid var(--line)", borderRadius: 8, fontSize: 13 }}>
            <div style={{ display: "flex", justifyContent: "space-between", gap: 8, flexWrap: "wrap", fontSize: 11, color: "var(--muted)" }}>
              <strong>{humanAgent(currentEvent.source)}</strong>
              <span className="mono">{new Date(currentEvent.timestamp).toLocaleString()}</span>
            </div>
            <div style={{ marginTop: 4 }}>{currentEvent.message}</div>
          </div>
        )}
      </div>

      {/* Synchronized Agent Pipeline */}
      <div className="panel">
        <div className="section-heading" style={{ paddingBottom: 4 }}>
          <div>
            <h2>{isModeA && agents.length === 0 ? "Repository analysis pipeline" : "Synchronised agent workflow"}</h2>
            <p>
              {isModeA && agents.length === 0
                ? terminalNoAgentsReason || "Incident investigation not required. No confirmed functional defects were detected."
                : `Reflects agents reached at event #${cursor + 1} of the recorded timeline.`}
            </p>
          </div>
        </div>
        <AgentGraph
          activeAgent={playing ? activeAgent : null}
          agents={visibleAgents}
          selectedAgent={activeAgent}
          onSelectAgent={() => {}}
          isTerminal
          terminalNoAgentsReason={
            agents.length === 0
              ? terminalNoAgentsReason || (isModeA ? "Incident investigation not required. No confirmed functional defects were detected." : undefined)
              : undefined
          }
        />
      </div>

      {/* Replayed Event Log */}
      <div className="panel">
        <div className="log-viewer">
          {visibleEvents.map((ev, i) => (
            <div
              key={ev.id}
              onClick={() => { setPlaying(false); setCursor(i); }}
              className={`log-line ${ev.level === "ERROR" ? "log-error" : ev.level === "WARN" ? "log-warn" : ""}`}
              style={{
                cursor: "pointer",
                background: i === cursor ? "rgba(198, 107, 71, 0.22)" : "transparent",
                borderRadius: 4,
                padding: "3px 8px",
              }}
            >
              <time>
                {new Date(ev.timestamp).toLocaleTimeString([], {
                  hour: "2-digit",
                  minute: "2-digit",
                  second: "2-digit",
                })}
              </time>
              <span className="log-source">{humanAgent(ev.source)}</span>
              <span>{ev.message}</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
};
