"""Read-only static analysis service for ResolveQ (Iteration 1).

Adapted from TestQ backend/app/services/static_analyzer.py.
Keeps static findings strictly distinct from confirmed runtime bugs.
Never runs untrusted scripts or host-level npm commands against cloned repos.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

SKIP_DIRS = {"node_modules", ".git", "venv", ".venv", ".next", "dist", "build", "__pycache__"}
EXTENSIONS = {".js", ".jsx", ".ts", ".tsx", ".mjs", ".py"}

RULES = [
    (
        re.compile(r"(?:jwt-token-xyz|mock-jwt-token|secret[_-]?key\s*=\s*['\"][^'\"]{6,}['\"]|api[_-]?key\s*=\s*['\"][A-Za-z0-9_\-]{12,}['\"])", re.I),
        "Possible hardcoded credential or secret token in source",
        "security_credential",
        "high",
        "hardcoded-credential",
    ),
    (
        re.compile(r"\beval\s*\("),
        "Unsafe eval() invocation detected",
        "code_injection",
        "high",
        "no-eval",
    ),
    (
        re.compile(r"\binnerHTML\s*="),
        "Direct innerHTML assignment (potential XSS sink)",
        "security_xss",
        "medium",
        "no-inner-html",
    ),
    (
        re.compile(r"dangerouslySetInnerHTML"),
        "dangerouslySetInnerHTML usage detected",
        "security_xss",
        "medium",
        "react-dangerous-html",
    ),
    (
        re.compile(r"subprocess\.(?:run|Popen|call)\([^)]*shell\s*=\s*True"),
        "Subprocess called with shell=True",
        "command_injection",
        "high",
        "python-shell-true",
    ),
    (
        re.compile(r"http://localhost:\d+"),
        "Hardcoded localhost URL in application source",
        "configuration",
        "low",
        "hardcoded-localhost",
    ),
]


def analyze_repository_static(repo_path: str | Path, max_findings: int = 40) -> dict[str, Any]:
    root = Path(repo_path).resolve()
    findings: list[dict[str, Any]] = []
    if not root.is_dir():
        return {"tool": "ResolveQ Static Analyzer", "total": 0, "summary": "Directory missing", "findings": []}

    for dirpath, dirs, files in os.walk(root, followlinks=False):
        dp = Path(dirpath)
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not (dp / d).is_symlink())
        for fname in files:
            fp = dp / fname
            if fp.suffix.lower() not in EXTENSIONS:
                continue
            try:
                if fp.stat().st_size > 512 * 1024:
                    continue
                content = fp.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            rel = fp.relative_to(root).as_posix()
            for regex, message, category, severity, rule in RULES:
                m = regex.search(content)
                if not m:
                    continue
                line_no = content.count("\n", 0, m.start()) + 1
                findings.append({
                    "rule": rule,
                    "category": category,
                    "severity": severity,
                    "title": f"{message} ({fname}:{line_no})",
                    "file": rel,
                    "line": line_no,
                    "message": message,
                    "source": "static_analysis",
                    "verification_status": "static_finding",
                })
                if len(findings) >= max_findings:
                    break
            if len(findings) >= max_findings:
                break
        if len(findings) >= max_findings:
            break

    return {
        "tool": "ResolveQ Static Analyzer (read-only pattern scan)",
        "total": len(findings),
        "summary": f"{len(findings)} static finding(s) identified (distinct from confirmed runtime bugs)",
        "findings": findings,
    }
