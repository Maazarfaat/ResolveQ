import React from "react";
import { humanStatus, statusTone } from "../lib/format";

export const Badge: React.FC<{
  value: string | null | undefined;
  label?: string;
  title?: string;
}> = ({ value, label, title }) => {
  const tone = statusTone(value);
  const text = label || humanStatus(value);
  return (
    <span className={`status ${tone}`} title={title || value || undefined}>
      <i />
      {text}
    </span>
  );
};
