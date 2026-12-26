"""Bounded source-code inspector & generic AST validation extractor for ResolveQ (Iterations 2 & 3).

Uses Python AST (never executes target code!) and safe JS/TS regex scanning to extract:
1. Relevant route handlers & business functions with exact file paths and line numbers.
2. Existing test file excerpts for expectation provenance.
3. Generic FastAPI validation guards (e.g., `if req.<field> <= 0: raise HTTPException(status_code=400)`)
   for evidence-backed negative/boundary regression coverage (zero domain hardcoding).
"""
from __future__ import annotations

import ast
import os
import re
from pathlib import Path
from typing import Any

SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", ".next", "dist", "build", ".pytest_cache"}
TOKEN_RE = re.compile(r"[a-zA-Z0-9_]{3,}")
STOP_WORDS = {
    "the", "and", "for", "with", "from", "that", "this", "when", "into", "instead",
    "should", "returns", "return", "error", "failed", "failing", "bug", "issue",
    "app", "api", "http", "get", "post", "put", "delete", "patch", "json", "true", "false",
}


def _tokens(text: str) -> set[str]:
    return {t.lower() for t in TOKEN_RE.findall(text or "") if t.lower() not in STOP_WORDS}


def extract_source_snippets(
    repo_path: str | Path,
    *,
    query_text: str = "",
    target_paths: list[str] | None = None,
    max_snippets: int = 8,
    max_chars_per_snippet: int = 1200,
) -> list[dict[str, Any]]:
    """Return bounded, exact file:line source snippets ranked by relevance to incident/routes."""
    root = Path(repo_path).resolve()
    if not root.is_dir():
        return []

    q_tokens = _tokens(query_text + " " + " ".join(target_paths or []))
    candidates: list[dict[str, Any]] = []

    for dirpath, dirs, files in os.walk(root, followlinks=False):
        dp = Path(dirpath)
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not (dp / d).is_symlink())
        for fname in sorted(files):
            fp = dp / fname
            ext = fp.suffix.lower()
            if ext not in (".py", ".js", ".ts", ".jsx", ".tsx", ".mjs"):
                continue
            try:
                if fp.stat().st_size > 256 * 1024:
                    continue
                src = fp.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            rel = fp.relative_to(root).as_posix()
            lines = src.splitlines()

            if ext == ".py":
                try:
                    tree = ast.parse(src)
                except SyntaxError:
                    continue
                for node in ast.walk(tree):
                    if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        continue
                    start = getattr(node, "lineno", 1)
                    end = getattr(node, "end_lineno", start)
                    decs = []
                    for d in node.decorator_list:
                        try:
                            decs.append(ast.unparse(d))
                        except Exception:
                            pass
                    dec_start = min((getattr(d, "lineno", start) for d in node.decorator_list), default=start)
                    excerpt = "\n".join(lines[dec_start - 1 : min(end, dec_start + 45)])[:max_chars_per_snippet]
                    hay = f"{rel} {node.name} {' '.join(decs)} {excerpt}"
                    overlap = len(q_tokens & _tokens(hay))
                    is_route = any(re.search(r"\.(get|post|put|patch|delete)\(", d) for d in decs)
                    score = overlap * 3 + (2 if is_route else 0) + (1 if re.search(r"[\+\-\*/]", excerpt) else 0)
                    candidates.append({
                        "file": rel,
                        "line_start": dec_start,
                        "line_end": end,
                        "symbol": node.name,
                        "decorators": decs[:3],
                        "is_route": is_route,
                        "relevance_score": score,
                        "snippet": excerpt,
                    })
            else:
                pattern = re.compile(
                    r"(?:(?:app|router)\.(?:get|post|put|patch|delete)\s*\([^)]+|(?:export\s+)?(?:async\s+)?function\s+(\w+)\s*\([^)]*\))",
                )
                for m in pattern.finditer(src):
                    line_no = src.count("\n", 0, m.start()) + 1
                    end_line = min(len(lines), line_no + 24)
                    excerpt = "\n".join(lines[line_no - 1 : end_line])[:max_chars_per_snippet]
                    sym = m.group(1) or m.group(0)[:48]
                    overlap = len(q_tokens & _tokens(f"{rel} {excerpt}"))
                    candidates.append({
                        "file": rel,
                        "line_start": line_no,
                        "line_end": end_line,
                        "symbol": sym,
                        "decorators": [],
                        "is_route": ".get(" in m.group(0) or ".post(" in m.group(0),
                        "relevance_score": overlap * 3 + (1 if ".get(" in m.group(0) or ".post(" in m.group(0) else 0),
                        "snippet": excerpt,
                    })

    candidates.sort(key=lambda c: (-c["relevance_score"], not c["is_route"], c["file"], c["line_start"]))
    selected: list[dict[str, Any]] = []
    seen_spans: set[tuple[str, int]] = set()
    for c in candidates:
        key = (c["file"], c["line_start"] // 8)
        if key in seen_spans:
            continue
        seen_spans.add(key)
        selected.append(c)
        if len(selected) >= max_snippets:
            break
    return selected


def extract_existing_test_refs(repo_path: str | Path, max_files: int = 12) -> list[dict[str, Any]]:
    root = Path(repo_path).resolve()
    refs: list[dict[str, Any]] = []
    if not root.is_dir():
        return refs
    for dirpath, dirs, files in os.walk(root, followlinks=False):
        dp = Path(dirpath)
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not (dp / d).is_symlink())
        for fname in sorted(files):
            low = fname.lower()
            if not (low.startswith("test_") or ".test." in low or ".spec." in low or low.endswith("_test.py")):
                continue
            fp = dp / fname
            if fp.suffix.lower() not in (".py", ".js", ".ts", ".jsx", ".tsx"):
                continue
            try:
                content = fp.read_text(encoding="utf-8", errors="ignore")[:1800]
            except OSError:
                continue
            refs.append({
                "file": fp.relative_to(root).as_posix(),
                "excerpt": content[:800],
            })
            if len(refs) >= max_files:
                return refs
    return refs


def _extract_http_status(raise_node: ast.Raise) -> int | None:
    exc = raise_node.exc
    if not isinstance(exc, ast.Call):
        return None
    fn = exc.func
    name = fn.id if isinstance(fn, ast.Name) else (fn.attr if isinstance(fn, ast.Attribute) else "")
    if name != "HTTPException":
        return None
    for kw in exc.keywords:
        if kw.arg == "status_code" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, int):
            return kw.value.value
    if exc.args and isinstance(exc.args[0], ast.Constant) and isinstance(exc.args[0].value, int):
        return exc.args[0].value
    return None


def extract_validation_constraints(
    repo_path: str | Path,
    *,
    target_paths: list[str] | None = None,
    max_constraints: int = 12,
) -> list[dict[str, Any]]:
    """Generic Python AST extractor for FastAPI route validation guards (zero domain hardcoding)."""
    root = Path(repo_path).resolve()
    if not root.is_dir():
        return []
    wanted = set(target_paths or [])
    constraints: list[dict[str, Any]] = []

    for dirpath, dirs, files in os.walk(root, followlinks=False):
        dp = Path(dirpath)
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not (dp / d).is_symlink())
        for fname in sorted(files):
            if not fname.endswith(".py"):
                continue
            fp = dp / fname
            try:
                if fp.stat().st_size > 256 * 1024:
                    continue
                src = fp.read_text(encoding="utf-8", errors="ignore")
                tree = ast.parse(src)
            except (OSError, SyntaxError):
                continue
            rel = fp.relative_to(root).as_posix()

            for node in ast.walk(tree):
                if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                route_method = None
                route_path = None
                for dec in node.decorator_list:
                    if isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute):
                        m = dec.func.attr.upper()
                        if m in ("GET", "POST", "PUT", "PATCH", "DELETE") and dec.args:
                            a0 = dec.args[0]
                            if isinstance(a0, ast.Constant) and isinstance(a0.value, str):
                                route_method = m
                                route_path = a0.value
                                break
                if not route_path or (wanted and route_path not in wanted):
                    continue

                for stmt in ast.walk(node):
                    if not isinstance(stmt, ast.If):
                        continue
                    status_code = None
                    for b in stmt.body:
                        if isinstance(b, ast.Raise):
                            status_code = _extract_http_status(b)
                            if status_code is not None:
                                break
                    if status_code is None or status_code < 400 or status_code >= 500:
                        continue

                    test = stmt.test
                    if (
                        isinstance(test, ast.Compare)
                        and len(test.ops) == 1
                        and len(test.comparators) == 1
                        and isinstance(test.left, ast.Attribute)
                    ):
                        field_name = test.left.attr
                        op = test.ops[0]
                        comp = test.comparators[0]
                        if isinstance(comp, ast.Constant) and isinstance(comp.value, (int, float)):
                            bound = comp.value
                            if isinstance(op, (ast.LtE, ast.Lt, ast.Eq)):
                                constraints.append({
                                    "method": route_method,
                                    "path": route_path,
                                    "field": field_name,
                                    "kind": "numeric_lower_bound",
                                    "op": type(op).__name__,
                                    "bound": bound,
                                    "invalid_value": bound - 1 if isinstance(op, ast.Lt) else bound,
                                    "expected_status": status_code,
                                    "source_file": rel,
                                    "line": stmt.lineno,
                                })
                        elif isinstance(op, ast.NotIn):
                            constraints.append({
                                "method": route_method,
                                "path": route_path,
                                "field": field_name,
                                "kind": "unknown_key",
                                "invalid_value": "__resolveq_nonexistent__",
                                "expected_status": status_code,
                                "source_file": rel,
                                "line": stmt.lineno,
                            })
                    elif isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not) and isinstance(test.operand, ast.Attribute):
                        constraints.append({
                            "method": route_method,
                            "path": route_path,
                            "field": test.operand.attr,
                            "kind": "empty_value",
                            "invalid_value": "",
                            "expected_status": status_code,
                            "source_file": rel,
                            "line": stmt.lineno,
                        })

                    if len(constraints) >= max_constraints:
                        return constraints
    return constraints


def build_source_index(
    repo_path: str | Path,
    *,
    query_text: str = "",
    max_entries: int = 24,
    max_chars_per_snippet: int = 700,
) -> list[dict[str, Any]]:
    """Build a structured, bounded source index for Python, JS, and TS repositories.

    Detects (without executing target code!):
    - Functions, classes, and JS prototype methods (`Foo.prototype.bar = ...`)
    - Event listeners (`addEventListener('keydown'|'click'|...)`, `bindButtonPress`)
    - DOM selectors (`querySelector`, `getElementById`, `getElementsByClassName`)
    - Storage keys (`localStorage`/`sessionStorage` get/set/remove)
    - Arithmetic / state-transition expressions (`+=`, `*=`, `score`, etc.)
    """
    root = Path(repo_path).resolve()
    if not root.is_dir():
        return []

    q_toks = _tokens(query_text)
    entries: list[dict[str, Any]] = []

    js_symbol_re = re.compile(
        r"(?:([A-Za-z_$][\w$]*)\.prototype\.([A-Za-z_$][\w$]*)\s*=\s*function"
        r"|(?:export\s+)?class\s+([A-Za-z_$][\w$]*)"
        r"|(?:export\s+)?(?:async\s+)?function\s+([A-Za-z_$][\w$]*)\s*\("
        r"|(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?\([^)]*\)\s*=>)"
    )
    event_re = re.compile(r"addEventListener\s*\(\s*['\"]([a-zA-Z]+)['\"]|keydown|keyup|keypress|bindButtonPress", re.I)
    selector_re = re.compile(r"(?:querySelector(?:All)?|getElementById|getElementsByClassName)\s*\(\s*['\"]([^'\"]{1,80})['\"]")
    storage_re = re.compile(r"(?:localStorage|sessionStorage)\.(?:getItem|setItem|removeItem)\s*\(\s*['\"]([^'\"]{1,80})['\"]|this\.key\s*=\s*['\"]([^'\"]{1,80})['\"]")

    for dirpath, dirs, files in os.walk(root, followlinks=False):
        dp = Path(dirpath)
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not (dp / d).is_symlink())
        for fname in sorted(files):
            fp = dp / fname
            ext = fp.suffix.lower()
            if ext not in (".py", ".js", ".ts", ".jsx", ".tsx", ".mjs"):
                continue
            if "polyfill" in fname.lower() or fname.endswith(".min.js"):
                continue
            try:
                if fp.stat().st_size > 256 * 1024:
                    continue
                src = fp.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            rel = fp.relative_to(root).as_posix()
            lines = src.splitlines()

            if ext == ".py":
                try:
                    tree = ast.parse(src)
                except SyntaxError:
                    continue
                for node in ast.walk(tree):
                    if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                        continue
                    start = getattr(node, "lineno", 1)
                    end = getattr(node, "end_lineno", start)
                    excerpt = "\n".join(lines[start - 1 : min(end, start + 24)])[:max_chars_per_snippet]
                    tags: list[str] = []
                    if re.search(r"[\+\-\*/]=|return\s+.*[\+\-\*/]", excerpt):
                        tags.append("arithmetic")
                    if re.search(r"raise\s+HTTPException|if\s+.*(?:<=|<|>=|>)", excerpt):
                        tags.append("validation")
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        try:
                            if any(re.search(r"\.(get|post|put|patch|delete)\(", ast.unparse(d)) for d in node.decorator_list):
                                tags.append("api_route")
                        except Exception:
                            pass
                    overlap = len(q_toks & _tokens(f"{rel} {node.name} {excerpt}"))
                    score = overlap * 3 + len(tags) * 2
                    entries.append({
                        "file": rel,
                        "symbol": node.name,
                        "line_start": start,
                        "line_end": end,
                        "behavior_tags": tags,
                        "events": [],
                        "selectors": [],
                        "storage_keys": [],
                        "relevance_score": score,
                        "snippet": excerpt,
                    })
            else:
                for m in js_symbol_re.finditer(src):
                    sym = (
                        f"{m.group(1)}.{m.group(2)}" if m.group(1) and m.group(2)
                        else (m.group(3) or m.group(4) or m.group(5) or "symbol")
                    )
                    line_no = src.count("\n", 0, m.start()) + 1
                    end_line = min(len(lines), line_no + 22)
                    excerpt = "\n".join(lines[line_no - 1 : end_line])[:max_chars_per_snippet]
                    events = sorted({(em.group(1) or em.group(0)).lower() for em in event_re.finditer(excerpt)})
                    sels = sorted({sm.group(1) for sm in selector_re.finditer(excerpt)})[:8]
                    skeys = sorted({(km.group(1) or km.group(2)) for km in storage_re.finditer(excerpt) if (km.group(1) or km.group(2))})[:6]
                    tags = []
                    if any("key" in e for e in events):
                        tags.append("keyboard_handler")
                    if any(e in ("click", "bindbuttonpress", "touchstart") for e in events):
                        tags.append("click_handler")
                    if skeys or "localstorage" in excerpt.lower() or "sessionstorage" in excerpt.lower():
                        tags.append("storage_rw")
                    if sels:
                        tags.append("dom_selector")
                    if re.search(r"(\+=|-=|\*=|/=|\bscore\b|\bmerge\b|\btotal\b|\*\s*2\b)", excerpt, re.I):
                        tags.append("arithmetic")
                    if re.search(r"\b(restart|reset|newgame|clear)\b", f"{sym} {excerpt}", re.I):
                        tags.append("state_transition")
                    if re.search(r"\b(if\s*\(|throw\s+|invalid|required)\b", excerpt, re.I):
                        tags.append("validation")
                    overlap = len(q_toks & _tokens(f"{rel} {sym} {' '.join(tags)} {excerpt}"))
                    score = overlap * 3 + len(tags) * 2
                    entries.append({
                        "file": rel,
                        "symbol": sym,
                        "line_start": line_no,
                        "line_end": end_line,
                        "behavior_tags": tags,
                        "events": events,
                        "selectors": sels,
                        "storage_keys": skeys,
                        "relevance_score": score,
                        "snippet": excerpt,
                    })

    entries.sort(key=lambda e: (-e["relevance_score"], -len(e["behavior_tags"]), e["file"], e["line_start"]))
    deduped: list[dict[str, Any]] = []
    seen_sym: set[tuple[str, str]] = set()
    for e in entries:
        key = (e["file"], e["symbol"])
        if key in seen_sym:
            continue
        seen_sym.add(key)
        deduped.append(e)
        if len(deduped) >= max_entries:
            break
    return deduped
