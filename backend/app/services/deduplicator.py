"""Deterministic finding deduplication for ResolveQ (Iteration 1).

Adapted from TestQ backend/app/services/deduplicator.py.
Pure deterministic signature normalization — no LLM used for deduplication.
"""
from __future__ import annotations

import re
from typing import Any, Sequence


def normalize_message(message: str | None) -> str:
    if not message:
        return "Unknown observation"
    msg = re.sub(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", "<UUID>", message, flags=re.I)
    msg = re.sub(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z?", "<TIME>", msg)
    msg = re.sub(r"127\.0\.0\.1:\d+", "127.0.0.1:<PORT>", msg)
    msg = re.sub(r"localhost:\d+", "localhost:<PORT>", msg)
    msg = re.sub(r"\s+", " ", msg).strip()
    return msg[:240]


def compute_finding_signature(source: str, target: str, title: str, observed: str) -> str:
    norm_target = (target or "/").rstrip("/") or "/"
    norm_obs = normalize_message(observed)[:100]
    norm_title = normalize_message(title)[:80]
    return f"{source}::{norm_target}::{norm_title}::{norm_obs}"


def deduplicate_findings(items: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    groups: dict[str, dict[str, Any]] = {}
    for item in items:
        sig = item.get("signature") or compute_finding_signature(
            str(item.get("source") or "unknown"),
            str(item.get("affected_target") or "/"),
            str(item.get("title") or ""),
            str(item.get("observed_behavior") or ""),
        )
        if sig in groups:
            g = groups[sig]
            g["test_count"] = int(g.get("test_count", 1)) + 1
            refs = set(g.get("evidence_refs") or [])
            refs.update(item.get("evidence_refs") or [])
            g["evidence_refs"] = sorted(refs)
        else:
            copy_item = dict(item)
            copy_item["signature"] = sig
            copy_item["test_count"] = int(copy_item.get("test_count", 1))
            groups[sig] = copy_item
    return list(groups.values())
