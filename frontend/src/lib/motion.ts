// Reduced motion preference hook adapted from TestQ frontend/src/lib/motion.ts.
import { useEffect, useState } from "react";

export function useMotionPreference() {
  const [system, setSystem] = useState(
    () => typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches,
  );
  useEffect(() => {
    const media = window.matchMedia("(prefers-reduced-motion: reduce)");
    const update = () => setSystem(media.matches);
    media.addEventListener("change", update);
    return () => media.removeEventListener("change", update);
  }, []);
  const [local, setLocal] = useState(
    () => typeof window !== "undefined" && localStorage.getItem("resolveq-reduce-motion") === "true",
  );
  useEffect(() => {
    const update = () =>
      setLocal(localStorage.getItem("resolveq-reduce-motion") === "true");
    window.addEventListener("resolveq-motion-change", update);
    return () => window.removeEventListener("resolveq-motion-change", update);
  }, []);
  return system || local;
}
