// ResolveQ Welcome Page — faithfully following TestQ/frontend/src/pages/Welcome.tsx
import { lazy, Suspense, useState, type PointerEvent } from "react";
import { motion, useMotionValue, useSpring } from "motion/react";
import {
  ArrowRight,
  ArrowUpRight,
  FileSearch,
  FlaskConical,
  GitBranch,
  Layers,
  Pause,
  Play,
  ShieldCheck,
} from "lucide-react";
import { Reveal } from "../components/ui";
import { useMotionPreference } from "../lib/motion";

const Sculpture = lazy(() => import("../components/Sculpture"));

const capabilities = [
  "Sandboxed reproduction",
  "Competing hypotheses",
  "Conflict detection",
  "Verified rollback",
];

function EvidenceStack() {
  const reduced = useMotionPreference();
  const x = useMotionValue(0);
  const y = useMotionValue(0);
  const rotateX = useSpring(x, { stiffness: 130, damping: 22 });
  const rotateY = useSpring(y, { stiffness: 130, damping: 22 });

  function move(event: PointerEvent<HTMLDivElement>) {
    if (reduced || event.pointerType !== "mouse") return;
    const rect = event.currentTarget.getBoundingClientRect();
    x.set((0.5 - (event.clientY - rect.top) / rect.height) * 12);
    y.set(((event.clientX - rect.left) / rect.width - 0.5) * 14);
  }

  return (
    <div
      className="evidence-stage"
      onPointerMove={move}
      onPointerLeave={() => {
        x.set(0);
        y.set(0);
      }}
    >
      <motion.div
        className="evidence-stack"
        style={{
          rotateX: reduced ? 0 : rotateX,
          rotateY: reduced ? 0 : rotateY,
        }}
      >
        <div className="evidence-sheet sheet-back" aria-hidden="true" />
        <div className="evidence-sheet sheet-middle" aria-hidden="true" />
        <div className="evidence-sheet sheet-front">
          <span className="eyebrow">The anatomy of a recovery</span>
          <FileSearch size={32} strokeWidth={1.3} />
          <h3>Evidence before action.</h3>
          <div>
            <span>01</span> Reproduced behavior <FlaskConical size={16} />
          </div>
          <div>
            <span>02</span> Competing hypotheses <GitBranch size={16} />
          </div>
          <div>
            <span>03</span> Verified rollback trail <Layers size={16} />
          </div>
          <small>Every conclusion linked to executable proof</small>
        </div>
      </motion.div>
    </div>
  );
}

export default function Welcome({
  onStartInvestigation,
  onViewDashboard,
}: {
  onStartInvestigation: () => void;
  onViewDashboard: () => void;
}) {
  const [paused, setPaused] = useState(false);
  const reduced = useMotionPreference();

  return (
    <div className="welcome">
      <nav>
        <div className="brand">
          <img src="/favicon.svg" alt="" />
          ResolveQ<span>Investigate. Verify. Recover.</span>
        </div>
        <button className="button secondary" onClick={onViewDashboard}>
          View Dashboard
          <ArrowUpRight size={15} />
        </button>
      </nav>

      <section className="welcome-hero">
        <Reveal className="welcome-copy">
          <span className="eyebrow">Verifiable incident resolution</span>
          <h1>
            Investigate.
            <br />
            Verify.
            <br />
            <em>Recover.</em>
          </h1>
          <p>
            An intelligent multi-agent platform for investigating software
            incidents and verifying safe recovery.
          </p>
          <div style={{ display: "flex", gap: "12px", flexWrap: "wrap", alignItems: "center" }}>
            <button className="button primary" onClick={onStartInvestigation}>
              Start Investigation
              <ArrowUpRight size={17} />
            </button>
            <button className="button secondary" onClick={onViewDashboard}>
              View Dashboard
              <ArrowRight size={16} />
            </button>
          </div>
        </Reveal>

        <div className="welcome-art">
          <Suspense fallback={<div className="sculpture-fallback" />}>
            <Sculpture />
          </Suspense>
          <span className="eyebrow">Move your cursor. Change your perspective.</span>
        </div>
      </section>

      <section className="feature-ribbon" aria-label="ResolveQ capabilities">
        <div className="ribbon-window">
          <div
            className="ribbon-track"
            style={{ animationPlayState: paused || reduced ? "paused" : "running" }}
          >
            {[0, 1].map((copy) => (
              <div
                className="ribbon-group"
                key={copy}
                aria-hidden={copy === 1 ? true : undefined}
              >
                {capabilities.map((label) => (
                  <span key={label}>
                    <i aria-hidden="true">✳</i>
                    {label}
                  </span>
                ))}
              </div>
            ))}
          </div>
        </div>
        <button
          className="icon-button"
          aria-label={paused ? "Resume capability ribbon" : "Pause capability ribbon"}
          aria-pressed={paused}
          disabled={Boolean(reduced)}
          onClick={() => setPaused((p) => !p)}
        >
          {paused || reduced ? <Play size={15} /> : <Pause size={15} />}
        </button>
      </section>

      <section className="welcome-story">
        <Reveal className="story-copy">
          <span className="eyebrow">From symptom to safe recovery</span>
          <h2>
            Less guessing.
            <br />
            <em>More proof.</em>
          </h2>
          <p>
            ResolveQ reproduces reported incidents inside isolated containers,
            tests competing root-cause hypotheses with real probes, and flags
            contradictory logs before acting.
          </p>
          <p>
            Before any rollback is offered for approval, the candidate revision
            must pass regression verification independently.
          </p>
          <button className="text-link" onClick={onStartInvestigation}>
            Start an investigation <ArrowUpRight size={16} />
          </button>
        </Reveal>
        <Reveal>
          <EvidenceStack />
        </Reveal>
      </section>

      <section className="welcome-approach">
        <Reveal>
          <span className="eyebrow">Thoughtful by design</span>
          <h2>
            Recovery isn’t a leap.
            <br />
            <em>It’s something you verify.</em>
          </h2>
        </Reveal>
        <div className="workflow-grid">
          {[
            {
              icon: ShieldCheck,
              title: "Isolated sandboxes.",
              text: "Reproduce bugs in non-root containers with loopback-only networking and automatic cleanup.",
            },
            {
              icon: FlaskConical,
              title: "Evidence over guesswork.",
              text: "Compete multiple hypotheses against executable tests and reject unsupported claims.",
            },
            {
              icon: GitBranch,
              title: "Safe, approved rollbacks.",
              text: "Block candidates that introduce new failures and bind approval to the verified commit.",
            },
          ].map((item, i) => (
            <Reveal className="workflow-step" key={item.title} delay={i * 0.08}>
              <item.icon size={24} style={{ color: "var(--accent-mark)" }} />
              <h3>{item.title}</h3>
              <p>{item.text}</p>
            </Reveal>
          ))}
        </div>
      </section>

      <Reveal className="welcome-cta">
        <span className="eyebrow">Ready when incidents strike</span>
        <h2>
          Investigate clearly.
          <br />
          <em>Recover safely.</em>
        </h2>
        <button className="button primary" onClick={onStartInvestigation}>
          Start Investigation
          <ArrowUpRight size={16} />
        </button>
      </Reveal>

      <footer className="page-footer">
        <div className="brand" style={{ fontSize: 18 }}>
          ResolveQ
        </div>
        <span>Built to verify before you recover.</span>
      </footer>
    </div>
  );
}
