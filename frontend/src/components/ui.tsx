// Reusable UI primitives adapted from TestQ frontend/src/components/ui.tsx.
import type { CSSProperties, ReactNode } from "react";
import { motion } from "motion/react";
import { FolderGit2, Plus } from "lucide-react";
import { useMotionPreference } from "../lib/motion";

export function Reveal({
  children,
  className = "",
  delay = 0,
  style,
}: {
  children: ReactNode;
  className?: string;
  delay?: number;
  style?: CSSProperties;
}) {
  const reduced = useMotionPreference();
  return (
    <motion.div
      className={className}
      style={style}
      initial={reduced ? false : { opacity: 0, y: 12 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.42, delay: Math.min(delay, 0.25), ease: [0.22, 1, 0.36, 1] }}
    >
      {children}
    </motion.div>
  );
}

export function WordReveal({ text }: { text: string }) {
  const reduced = useMotionPreference();
  return (
    <span className="word-reveal">
      <span className="sr-only">{text}</span>
      <span aria-hidden="true">
        {text.split(" ").map((word, index) => (
          <span className="word-mask" key={index}>
            <motion.span
              initial={reduced ? false : { y: "110%", opacity: 0 }}
              animate={{ y: 0, opacity: 1 }}
              transition={{
                duration: 0.55,
                delay: index * 0.06,
                ease: [0.22, 1, 0.36, 1],
              }}
            >
              {word}
            </motion.span>{" "}
          </span>
        ))}
      </span>
    </span>
  );
}

export function Empty({
  title = "Nothing here yet.",
  text = "Start an investigation to populate this view.",
  actionLabel,
  onAction,
}: {
  title?: string;
  text?: string;
  actionLabel?: string;
  onAction?: () => void;
}) {
  return (
    <div className="empty">
      <div className="empty-icon">
        <FolderGit2 size={24} />
      </div>
      <h3>{title}</h3>
      <p>{text}</p>
      {actionLabel && onAction && (
        <button className="button secondary" onClick={onAction}>
          <Plus size={15} />
          {actionLabel}
        </button>
      )}
    </div>
  );
}

export function Loading() {
  return (
    <div className="skeleton" role="status" aria-label="Loading content">
      <span />
      <span />
      <span />
    </div>
  );
}
