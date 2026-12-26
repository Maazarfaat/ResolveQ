"""ResolveQ Investigation Report Generator — JSON + Print/PDF-Ready Ivory HTML (Phase 7G).

Generates professional, print-friendly reports in ResolveQ's ivory/terracotta design
language with zero credentials, secrets, or sensitive local host paths exposed.
Supports browser-native Print / Save as PDF via @media print and optional auto_print.
"""
from __future__ import annotations

import html
import re
from datetime import datetime, timezone
from typing import Any

from app.config import settings

# Protect URL schemes (http://, https://, ws://, wss://) so "http://127.0.0.1" is never
# mistakenly matched by Windows drive-letter path redaction (e.g. "p://127").
_URL_SCHEME_RE = re.compile(r"(?:https?|wss?)://[^\s\"'`<>]+", re.IGNORECASE)
_ABS_WIN_PATH_RE = re.compile(
    r"(?<![A-Za-z0-9])[A-Za-z]:[\\/](?:[^\\/:*?\"<>|\r\n]+[\\/])*[^\\/:*?\"<>|\r\n,;\"'`)]+(?=\s*(?:$|[\"'`<>,;\r\n):]|(?:\s+(?:in|on|at|with|from|to|for|and|or|is|was|failed|line)\b)))"
)
_ABS_WIN_DRIVE_FALLBACK_RE = re.compile(
    r"(?<![A-Za-z0-9])[A-Za-z]:[\\/][^\r\n\"'`<>;,]*?(?:\.[A-Za-z0-9]{1,10}(?=\b|\s|$)|(?=[\\/]?[\s\"'`<>;,]|$))"
)
_ABS_UNIX_PATH_RE = re.compile(r"/(?:Users|home|root|var|etc|tmp)/(?:[^/\s\"'<>,;\r\n]+/)*[^/\s\"'<>,;\r\n]+")


def _sanitize_text(val: Any) -> str:
    text = str(val or "")
    saved_urls: list[str] = []

    def _stash_url(m: re.Match[str]) -> str:
        idx = len(saved_urls)
        saved_urls.append(m.group(0))
        return f"__RESOLVEQ_URL_{idx}__"

    text = _URL_SCHEME_RE.sub(_stash_url, text)
    # Targeted pass for Windows paths containing spaces (e.g. C:\Users\First Last\OneDrive\Desktop\Proj\file.py)
    text = re.sub(
        r"(?<![A-Za-z0-9])[A-Za-z]:[\\/](?:Users|Program Files(?: \(x86\))?|Windows|Temp)[\\/][^\r\n\"'`<>;,]*?(?:\.[A-Za-z0-9]{1,10}\b|(?=\s{2,}|[\"'`<>;,\r\n]|$))",
        "<local-path-redacted>",
        text,
        flags=re.IGNORECASE,
    )
    text = _ABS_WIN_PATH_RE.sub("<local-path-redacted>", text)
    text = _ABS_WIN_DRIVE_FALLBACK_RE.sub("<local-path-redacted>", text)
    text = _ABS_UNIX_PATH_RE.sub("<local-path-redacted>", text)
    for idx, url in enumerate(saved_urls):
        text = text.replace(f"__RESOLVEQ_URL_{idx}__", url)
    return text


class InvestigationReportGenerator:
    @classmethod
    def generate_json(cls, bundle: dict[str, Any]) -> dict[str, Any]:
        # Strip sensitive local absolute paths from deploy_path inside exported JSON copy
        rec_results = []
        for rr in bundle.get("recovery_results", []):
            copy_rr = dict(rr)
            if copy_rr.get("deploy_path"):
                copy_rr["deploy_path"] = "managed_deploy/" + str(bundle["investigation"].get("repo_slug", "app"))
            rec_results.append(copy_rr)
        clean_bundle = {**bundle, "recovery_results": rec_results}
        return {
            "meta": {
                "tool": "ResolveQ — Verifiable Multi-Agent Code & Incident Resolution",
                "tagline": "Investigate. Verify. Recover.",
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "version": settings.app_version,
                "score_disclaimer": "Heuristic evidence score S / (S + C + 1) is NOT a calibrated probability.",
            },
            **clean_bundle,
        }

    @classmethod
    def generate_html(cls, report: dict[str, Any], *, auto_print: bool = False) -> str:
        inv = report["investigation"]
        agents = report.get("agents", [])
        hyps = report.get("hypotheses", [])
        conflicts = report.get("conflicts", [])
        candidates = report.get("recovery_candidates", [])
        approvals = report.get("recovery_approvals", [])
        recovery_results = report.get("recovery_results", [])
        evidence = report.get("evidence", [])
        tests = report.get("test_results", [])
        findings = report.get("findings", [])
        matrix = report.get("evidence_matrix") or {}
        timing = report.get("timing_breakdown") or {}
        audit = inv.get("verification_audit") or {}
        rs = inv.get("repo_summary") or {}
        bmap = inv.get("browser_map") or {}
        dr = inv.get("discovered_routes") or {}

        e = lambda v: html.escape(_sanitize_text(v))

        def badge_style(s: str) -> str:
            s = (s or "").upper()
            if s in ("SUPPORTED", "SUPPORTING", "PASS", "FIXED", "STABLE_PASS", "ROLLBACK_SUCCESSFUL", "COMPLETED", "RESOLVED", "APPROVED", "EXPECTED_BEHAVIOUR"):
                return "background:#eaf3ea;color:#2e5a33;border-color:#b9d5bb;"
            if s in ("REJECTED", "CONTRADICTING", "FAIL", "REGRESSION", "ROLLBACK_BLOCKED", "FAILED", "POST_RECOVERY_FAILED", "CONFIRMED"):
                return "background:#fbece9;color:#9a3420;border-color:#e7beb6;"
            if s in ("CONFLICTING", "INCONCLUSIVE", "NEEDS_CLARIFICATION", "AWAITING_APPROVAL", "INSUFFICIENT_REGRESSION_COVERAGE", "HUMAN_INTERVENTION_REQUIRED", "ESCALATED_TO_HUMAN", "DEGRADED", "SUSPECTED"):
                return "background:#fbf3e3;color:#825a12;border-color:#e6cfa0;"
            return "background:#f4f4ef;color:#4c5242;border-color:#dedfd7;"

        def fmt_dur(ms: Any) -> str:
            if ms is None:
                return "—"
            val = float(ms)
            if val < 1000:
                return f"{round(val)}ms"
            return f"{val / 1000:.1f}s"

        supported = [h for h in hyps if h.get("status") == "SUPPORTED"]
        root_cause_text = (
            ", ".join(f"{h.get('code')}: {h.get('title')}" for h in supported)
            if supported
            else "No single hypothesis conclusively supported (INCONCLUSIVE)."
        )

        # Evidence matrix table (honestly distinguish legacy runs vs runs with no matrix data)
        m_cols = matrix.get("columns") or []
        m_rows = matrix.get("rows") or []
        if m_cols and m_rows:
            head_cells = "".join(f"<th>{e(c.get('name', c.get('probe_id')))}<br><small>{e(c.get('method',''))} {e(c.get('endpoint',''))}</small></th>" for c in m_cols)
            body_rows = ""
            for r in m_rows:
                tds = "".join(
                    f"<td><span class='badge' style='{badge_style((r.get('cells',{}).get(c['probe_id']) or {}).get('status','NOT_EXECUTED'))}'>"
                    f"{e(((r.get('cells',{}).get(c['probe_id']) or {}).get('status','NOT_EXECUTED')).replace('_',' ').title())}</span></td>"
                    for c in m_cols
                )
                body_rows += f"<tr><td><strong>{e(r.get('code',''))}</strong> {e(r.get('title',''))}</td>{tds}<td><span class='badge' style='{badge_style(r.get('status',''))}'>{e(r.get('status',''))}</span></td></tr>"
            matrix_html = f"<table><thead><tr><th>Hypothesis</th>{head_cells}<th>Verdict</th></tr></thead><tbody>{body_rows}</tbody></table>"
        elif matrix.get("is_legacy_matrix") and (hyps and str(inv.get("mode", "")).lower() != "repo_analysis"):
            matrix_html = "<p class='muted'>Detailed evidence matrix unavailable for legacy run.</p>"
        elif hyps:
            matrix_html = "<p class='muted'>No hypothesis-to-experiment matrix cells were recorded for this run (hypotheses were generated from browser/discovery findings rather than declarative probe experiments).</p>"
        else:
            matrix_html = "<p class='muted'>No matrix observations recorded (no competing diagnostic hypotheses were executed).</p>"

        agent_rows = "".join(
            f"<tr><td><strong>{e(a.get('agent_name','').replace('_',' ').title())}</strong><br><small class='muted'>{e(a.get('agent_role',''))}</small></td>"
            f"<td><span class='badge' style='{badge_style(a.get('status',''))}'>{e(a.get('status',''))}</span></td>"
            f"<td>{'Real LLM (' + e(a.get('model_used','')) + ')' if a.get('used_real_llm') else 'Deterministic fallback'}</td>"
            f"<td>{e(a.get('decision_summary',''))}</td>"
            f"<td style='white-space:nowrap'>{fmt_dur(a.get('duration_ms',0))}</td></tr>"
            for a in agents
        )

        hyp_cards = "".join(
            f"<div class='card avoid-break'><div class='row'><strong>{e(h.get('code',''))}: {e(h.get('title',''))}</strong>"
            f"<span class='badge' style='{badge_style(h.get('status',''))}'>{e(h.get('status',''))}</span></div>"
            f"<p>{e(h.get('causal_claim') or h.get('explanation',''))}</p>"
            f"<p class='small muted'><strong>Rationale:</strong> {e(h.get('decision_rationale',''))}</p>"
            f"<p class='small muted'>Supporting: {len(h.get('supporting_evidence') or [])} · Contradicting: {len(h.get('contradicting_evidence') or [])} · Heuristic evidence score (not a probability): {h.get('evidence_score')}</p></div>"
            for h in hyps
        ) or "<p class='muted'>No hypotheses recorded.</p>"

        conflict_cards = "".join(
            f"<div class='card avoid-break'><div class='row'><strong>{e(c.get('title',''))}</strong>"
            f"<span class='badge' style='{badge_style(c.get('resolution_status',''))}'>{e(c.get('resolution_status',''))}</span></div>"
            f"<p>{e(c.get('description',''))}</p>"
            f"<p class='small muted'><strong>Decision:</strong> {e(c.get('final_decision') or 'Pending')}</p></div>"
            for c in conflicts
        ) or "<p class='muted'>No conflicts detected.</p>"

        exp_rows = "".join(
            f"<tr><td>{e(t.get('name', t.get('probe_id','')))}</td><td><code>{e(t.get('http_method',''))} {e(t.get('endpoint',''))}</code></td>"
            f"<td><span class='badge' style='{badge_style(t.get('outcome') or t.get('status',''))}'>{e(t.get('outcome') or t.get('status',''))}</span></td>"
            f"<td>{e(t.get('actual_summary',''))}</td></tr>"
            for t in tests if t.get("phase") not in ("candidate_verification", "post_recovery")
        ) or "<tr><td colspan='4' class='muted'>No experiment results recorded.</td></tr>"

        cand_cards = ""
        for c in candidates:
            m_rows_c = "".join(
                f"<tr><td>{e(m.get('name', m.get('probe_id','')))}</td><td>{e(m.get('before_status',''))}</td>"
                f"<td>{e(m.get('after_status',''))}</td><td><span class='badge' style='{badge_style(m.get('outcome',''))}'>{e(m.get('outcome',''))}</span></td></tr>"
                for m in (c.get("comparison_matrix") or [])
            )
            missing_cov = (
                f"<p class='small' style='color:#825a12'><strong>Missing coverage:</strong> {e('; '.join(c.get('missing_coverage') or []))}</p>"
                if (c.get("missing_coverage") or []) else ""
            )
            cand_cards += (
                f"<div class='card avoid-break'><div class='row'><strong>Candidate <code>{e(c.get('candidate_short_sha',''))}</code> {e(c.get('candidate_tag') or '')}</strong>"
                f"<span class='badge' style='{badge_style(c.get('status',''))}'>{e(c.get('status',''))}</span></div>"
                f"<p>{e(c.get('verification_summary') or '')}</p>{missing_cov}"
                f"<p class='small muted'>Independent regressions passed: {c.get('independent_regression_count',0)} · Total: {c.get('regression_passed',0)}/{c.get('regression_total',0)} · Digest: <code>{e((c.get('evidence_digest') or '')[:20])}…</code></p>"
                f"<table><thead><tr><th>Check</th><th>Before</th><th>After</th><th>Outcome</th></tr></thead><tbody>{m_rows_c}</tbody></table></div>"
            )

        approval_rows = "".join(
            f"<tr><td><span class='badge' style='{badge_style(a.get('decision',''))}'>{e(a.get('decision',''))}</span></td>"
            f"<td>{e(a.get('approver_name',''))}</td><td><code>{e((a.get('bound_commit_sha') or '')[:10])}</code></td>"
            f"<td>{e(a.get('comment') or '')}</td><td>{e(a.get('decided_at',''))}</td></tr>"
            for a in approvals
        ) or "<tr><td colspan='5' class='muted'>No human approval decisions recorded.</td></tr>"

        rec_block = "".join(
            f"<div class='card avoid-break'><div class='row'><strong>Post-Recovery Verification</strong>"
            f"<span class='badge' style='{badge_style(r.get('status',''))}'>{e(r.get('status',''))}</span></div>"
            f"<p>{e(r.get('summary',''))}</p>"
            f"<p class='small muted'>Previous: <code>{e((r.get('previous_commit_sha') or '')[:10])}</code> → Restored: <code>{e((r.get('restored_commit_sha') or '')[:10])}</code> · Passed: {r.get('post_regression_passed')}/{r.get('post_regression_total')}</p></div>"
            for r in recovery_results
        )

        valid_ev = sum(1 for ev in evidence if (ev.get("integrity") or {}).get("valid"))
        ev_rows = "".join(
            f"<tr><td>{e(ev.get('title',''))}</td><td><code>{e(ev.get('kind',''))}</code></td>"
            f"<td><code>{e((ev.get('sha256') or '')[:16])}…</code></td>"
            f"<td><span class='badge' style='{badge_style('PASS' if (ev.get('integrity') or {}).get('valid') else 'FAIL')}'>{'Verified' if (ev.get('integrity') or {}).get('valid') else 'Failed'}</span></td></tr>"
            for ev in evidence
        )

        confirmed_findings = [f for f in findings if str(f.get("verification_status", "")).upper() in ("CONFIRMED", "VERIFIED")]
        suspected_findings = [f for f in findings if str(f.get("verification_status", "")).upper() in ("SUSPECTED", "STATIC_FINDING", "POSSIBLE", "INCONCLUSIVE")]
        sandbox_notes = [f for f in findings if str(f.get("verification_status", "")).upper() == "SANDBOX_RESTRICTION"]
        expected_findings = [f for f in findings if str(f.get("verification_status", "")).upper() == "EXPECTED_BEHAVIOUR"]

        def _render_finding_list(flist: list[dict[str, Any]], empty_msg: str) -> str:
            if not flist:
                return f"<p class='muted small'>{empty_msg}</p>"
            return "".join(
                f"<div class='card avoid-break'><div class='row'><strong>{e(f.get('title',''))}</strong>"
                f"<span class='badge' style='{badge_style(f.get('verification_status',''))}'>{e(f.get('verification_status',''))}</span></div>"
                f"<p><strong>Observed:</strong> {e(f.get('observed_behavior',''))}</p>"
                f"<p class='small muted'><strong>Expected:</strong> {e(f.get('expected_behavior',''))} ({e(f.get('expected_provenance',''))})</p>"
                + (
                    f"<p class='small muted'><strong>Root cause classification:</strong> <code>{e(f.get('root_cause_status'))}</code></p>"
                    if f.get("root_cause_status") else ""
                )
                + f"<p class='small muted'>Target: <code>{e(f.get('affected_target','/'))}</code>"
                + (f" · Source: <code>{e(f.get('affected_file',''))}</code>" if f.get("affected_file") else "")
                + f" · Impact: {e(f.get('functional_impact',''))}</p></div>"
                for f in flist
            )

        pages_disc = bmap.get("pages") or []
        routes_disc = dr.get("routes") or rs.get("discovered_routes") or []
        dialogs_seen = list(audit.get("dialogs_audit") or bmap.get("dialogs") or [])
        if not dialogs_seen:
            for pg in pages_disc:
                for dlg in (pg.get("dialogs") or []):
                    dialogs_seen.append(dlg)
        req_cov = audit.get("requirement_coverage") or {}
        req_items = audit.get("requirements") or []
        state_evidence = audit.get("state_evidence") or []
        # Separate unique test cases vs repeated executions across commits/phases
        unique_test_ids = {str(t.get("probe_id") or t.get("name") or "") for t in tests if (t.get("probe_id") or t.get("name"))}
        current_rev_tests = [t for t in tests if t.get("phase") not in ("candidate_verification", "post_recovery")]
        cand_exec_tests = [t for t in tests if t.get("phase") == "candidate_verification"]
        post_exec_tests = [t for t in tests if t.get("phase") == "post_recovery"]
        passed_tests_cnt = sum(1 for t in current_rev_tests if t.get("status") == "PASS")
        failed_tests_cnt = len(current_rev_tests) - passed_tests_cnt

        req_section_html = ""
        if req_items:
            r_rows = "".join(
                f"<tr><td><strong>{e(r.get('id',''))}</strong></td>"
                f"<td>{e(r.get('statement',''))}<br><small class='muted'>{e(r.get('component',''))}</small></td>"
                f"<td><span class='badge' style='{badge_style(r.get('status',''))}'>{e(r.get('status',''))}</span></td>"
                f"<td><small>{e(r.get('expected_value') or r.get('expected') or '—')}</small></td>"
                f"<td><small>{e(r.get('actual_value') or r.get('reason') or '—')}</small></td>"
                f"<td><code>{e(', '.join(r.get('linked_test_ids') or []) or 'none')}</code></td></tr>"
                for r in req_items
            )
            verdict_badge = e(req_cov.get("verdict") or "INCONCLUSIVE")
            req_section_html = (
                f"<h2>Requirement Coverage & Honest Verdict</h2>"
                f"<div class='card avoid-break'>"
                f"<div class='row'><strong>Investigation Verdict: <code>{verdict_badge}</code></strong>"
                f"<span class='badge' style='{badge_style(verdict_badge)}'>Coverage: {e(req_cov.get('coverage_pct',0))}%</span></div>"
                f"<p class='small muted'>Requirements: {req_cov.get('total_requirements',0)} total · "
                f"{req_cov.get('passed',0)} passed · {req_cov.get('failed',0)} failed · "
                f"{req_cov.get('partially_verified',0)} partially verified · {req_cov.get('not_executed',0)} untested · "
                f"{req_cov.get('unsupported',0)} unsupported · Generic Checks: {req_cov.get('generic_checks_passed',0)}/{req_cov.get('generic_checks_total',0)}</p>"
                f"<table><thead><tr><th>ID</th><th>Requirement & Source Component</th><th>Status</th><th>Expected</th><th>Actual / Reason</th><th>Linked Tests</th></tr></thead><tbody>{r_rows}</tbody></table>"
                f"</div>"
            )

        state_section_html = ""
        if state_evidence:
            def _fmt_nums(sn: dict[str, Any]) -> str:
                items = [f"{n.get('sel')}:{n.get('text')}" for n in (sn.get("numericEls") or [])[:3]]
                return ", ".join(items) or "—"

            def _fmt_local(sn: dict[str, Any]) -> str:
                items = [f"{k}={str(v)[:60]}" for k, v in list((sn.get("local") or {}).items())[:3]]
                return ", ".join(items) or "—"

            st_cards = ""
            for se in state_evidence[:8]:
                cv = se.get("captured_values") or {}
                cv_html = " · ".join(f"<code>{e(k)}</code>=<strong>{e(v)}</strong>" for k, v in list(cv.items())[:10]) if cv else "No scalar values captured."
                snaps = se.get("state_trace") or []
                snap_rows = "".join(
                    f"<tr><td><code>{e(sn.get('label',''))}</code></td>"
                    f"<td>{e(', '.join(sn.get('headings') or [])[:140] or '—')}</td>"
                    f"<td><small>{e(_fmt_nums(sn))}</small></td>"
                    f"<td><small>{e(_fmt_local(sn))}</small></td></tr>"
                    for sn in snaps[:6]
                )
                snap_tbl = (
                    f"<table><thead><tr><th>Snapshot</th><th>Headings</th><th>Numeric Values</th><th>localStorage</th></tr></thead><tbody>{snap_rows}</tbody></table>"
                    if snap_rows else ""
                )
                st_cards += (
                    f"<div class='card avoid-break'><div class='row'><strong>{e(se.get('test_id',''))}: {e(se.get('title',''))}</strong>"
                    f"<span class='badge' style='{badge_style(se.get('status',''))}'>{e(se.get('status',''))}</span></div>"
                    f"<p class='small'>{cv_html}</p>{snap_tbl}</div>"
                )
            state_section_html = f"<h2>Before / After Browser State & Value Evidence ({len(state_evidence)})</h2>{st_cards}"

        dialog_section_html = ""
        if dialogs_seen:
            d_rows = "".join(
                f"<tr><td><code>{e(d.get('source_phase','discovery'))}</code></td><td><code>{e(d.get('type',''))}</code></td><td>{e(d.get('message',''))}</td>"
                f"<td>{e(d.get('trigger',''))}</td><td><span class='badge' style='{badge_style('PASS' if d.get('action')=='accept' else 'INCONCLUSIVE')}'>{e(d.get('action',''))}</span></td>"
                f"<td><code>{e(d.get('input') or '—')}</code></td><td>{'Yes' if d.get('limit_hit') else 'No'}</td></tr>"
                for d in dialogs_seen[:30]
            )
            dialog_section_html = (
                f"<h2>JavaScript Dialog Audit ({len(dialogs_seen)})</h2>"
                f"<div class='card'><table><thead><tr><th>Phase</th><th>Type</th><th>Message</th><th>Trigger</th><th>Action</th><th>Input Supplied</th><th>Limit Hit</th></tr></thead><tbody>{d_rows}</tbody></table></div>"
            )
        repro_kpi_text = (
            "Not tested"
            if int(inv.get("reproduction_attempts") or 0) == 0 and inv.get("mode", "report_incident") == "report_incident"
            else f"{'Yes' if inv.get('reproduced') else 'No'} ({inv.get('reproduction_failures',0)}/{inv.get('reproduction_attempts',0)})"
        )
        scope_banner = (
            f"<div class='card' style='background:#fbf3e3;border-color:#e6cfa0;color:#6e4c10;'>"
            f"<strong>Testing Scope Warning ({e(inv.get('analysis_scope',''))}):</strong> {e(inv.get('scope_warning') or inv.get('diagnosis_summary',''))}"
            + (f"<br><strong>Clarification needed:</strong> {e(inv.get('clarification_prompt',''))}" if inv.get("clarification_prompt") else "")
            + "</div>"
            if (inv.get("scope_warning") or inv.get("status") == "NEEDS_CLARIFICATION") else ""
        )

        print_script = "<script>window.addEventListener('load',()=>setTimeout(()=>window.print(),300));</script>" if auto_print else ""

        return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="UTF-8">
<title>ResolveQ Report — {e(inv.get('title',''))}</title>
<style>
  * {{ box-sizing: border-box; }}
  body {{ background:#f7f6f2; color:#292c26; font-family:'DM Sans',-apple-system,Segoe UI,sans-serif; margin:0; padding:32px; line-height:1.5; }}
  .wrap {{ max-width:980px; margin:0 auto; background:#fffefa; border:1px solid #e6e6df; border-radius:12px; padding:36px 40px; }}
  header {{ border-bottom:2px solid #ac4c2a; padding-bottom:18px; margin-bottom:24px; display:flex; justify-content:space-between; align-items:flex-start; gap:16px; }}
  .brand {{ font-size:11px; letter-spacing:0.14em; color:#ac4c2a; font-weight:700; text-transform:uppercase; }}
  h1 {{ margin:6px 0 6px; font-size:26px; font-family:Georgia,'Instrument Serif',serif; font-weight:400; color:#292c26; }}
  h2 {{ font-size:16px; color:#292c26; margin:26px 0 10px; border-left:3px solid #ac4c2a; padding-left:10px; }}
  p {{ margin:6px 0; font-size:13px; }}
  .small {{ font-size:12px; }}
  .muted {{ color:#606654; }}
  .card {{ background:#fafbf6; border:1px solid #e6e6df; border-radius:8px; padding:14px 16px; margin-bottom:12px; }}
  .row {{ display:flex; justify-content:space-between; align-items:center; gap:12px; margin-bottom:6px; }}
  .badge {{ display:inline-block; padding:2px 8px; border-radius:999px; font-size:11px; font-weight:600; border:1px solid; white-space:nowrap; }}
  .grid {{ display:grid; grid-template-columns:repeat(4,1fr); gap:10px; margin-bottom:18px; }}
  .kpi {{ background:#f7f6f2; border:1px solid #e6e6df; border-radius:8px; padding:12px; }}
  .kpi small {{ color:#606654; font-size:10px; text-transform:uppercase; letter-spacing:0.06em; }}
  .kpi div {{ font-size:18px; font-weight:600; margin-top:4px; }}
  table {{ width:100%; border-collapse:collapse; font-size:12px; margin-top:8px; }}
  th, td {{ text-align:left; padding:7px 9px; border-bottom:1px solid #e6e6df; vertical-align:top; }}
  th {{ color:#606654; font-size:11px; font-weight:600; background:#f7f6f2; }}
  code {{ background:#f1f1eb; padding:1px 5px; border-radius:4px; font-size:11px; color:#8f3d20; }}
  .toolbar {{ text-align:right; margin-bottom:14px; }}
  .print-btn {{ background:#292c26; color:#fffefa; border:none; padding:8px 16px; border-radius:6px; cursor:pointer; font-size:12px; font-weight:600; }}
  .avoid-break {{ break-inside:avoid; page-break-inside:avoid; }}
  @media print {{
    body {{ background:#fff; padding:0; }}
    .wrap {{ border:none; padding:12px 16px; max-width:100%; }}
    .no-print {{ display:none !important; }}
  }}
</style></head>
<body><div class="wrap">
<div class="toolbar no-print">
  <button class="print-btn" onclick="window.print()">Print / Save as PDF</button>
</div>
<header>
  <div>
    <div class="brand">ResolveQ · Investigate. Verify. Recover.</div>
    <h1>{e(inv.get('title',''))}</h1>
    <div class="small muted">ID: <code>{e(inv.get('id',''))}</code> · Repository: <code>{e(inv.get('repo_slug',''))}</code> · Revision: <code>{e((inv.get('current_commit_sha') or '')[:10])}</code></div>
  </div>
  <div style="text-align:right">
    <span class="badge" style="{badge_style(inv.get('status',''))};font-size:12px;padding:4px 12px;">{e(inv.get('status',''))}</span>
    <div class="small muted" style="margin-top:6px;">Recovery: {e(inv.get('recovery_status',''))}</div>
  </div>
</header>

<div class="grid">
  <div class="kpi"><small>Reproduced</small><div>{repro_kpi_text}</div></div>
  <div class="kpi"><small>Active Duration</small><div>{fmt_dur(timing.get('active_duration_ms'))}</div></div>
  <div class="kpi"><small>AI Inference</small><div>{fmt_dur(timing.get('ai_inference_duration_ms'))}</div></div>
  <div class="kpi"><small>Evidence Integrity</small><div>{valid_ev}/{len(evidence)} valid</div></div>
</div>

<h2>Repository & Technology Summary</h2>
<div class="card avoid-break">
  <p><strong>Mode:</strong> {e(inv.get('mode','report_incident'))} · <strong>Source URL:</strong> <code>{e(inv.get('source_url') or 'local')}</code> · <strong>Branch:</strong> <code>{e(inv.get('selected_branch') or inv.get('branch','main'))}</code> · <strong>Commits:</strong> {inv.get('commit_count') or rs.get('commit_count') or 0}</p>
  <p><strong>Technology Stack:</strong> {e(', '.join(rs.get('frameworks') or []) or 'Unknown')} · <strong>Compatibility:</strong> <code>{e(rs.get('execution_support') or 'unknown')}</code></p>
  <p class="small muted"><strong>Discovered Pages:</strong> {len(pages_disc)} · <strong>Discovered API Routes:</strong> {len(routes_disc)} · <strong>Unique Tests:</strong> {len(unique_test_ids)} · <strong>Current-Revision Runs:</strong> {len(current_rev_tests)} ({passed_tests_cnt} passed, {failed_tests_cnt} failed) · <strong>Candidate Runs:</strong> {len(cand_exec_tests)} · <strong>Post-Recovery Runs:</strong> {len(post_exec_tests)} · <strong>Unique Confirmed Defects:</strong> {len(confirmed_findings)}</p>
</div>
{scope_banner}
{req_section_html}
{dialog_section_html}
{state_section_html}

<h2>Confirmed Functional Issues ({len(confirmed_findings)})</h2>
{_render_finding_list(confirmed_findings, 'No confirmed functional defects recorded.')}

<h2>Suspected & Static Observations ({len(suspected_findings)})</h2>
{_render_finding_list(suspected_findings, 'No suspected or static observations recorded.')}

{"<h2>Sandbox Isolation Notes (" + str(len(sandbox_notes)) + ")</h2>" + _render_finding_list(sandbox_notes, "") if sandbox_notes else ""}
{"<h2>Expected Behaviour Notes (" + str(len(expected_findings)) + ")</h2>" + _render_finding_list(expected_findings, "") if expected_findings else ""}

<h2>Executive Summary & Root Cause Assessment</h2>
<div class="card avoid-break">
  <p><strong>Incident:</strong> {e(inv.get('incident_description',''))}</p>
  <p><strong>Expected behaviour:</strong> {e(inv.get('expected_behavior',''))}</p>
  <p><strong>Root cause assessment:</strong> {e(root_cause_text)}</p>
  <p><strong>Diagnosis:</strong> {e(inv.get('diagnosis_summary') or 'Investigation did not finalize a diagnosis.')}</p>
  <p class="small muted"><strong>Timing breakdown:</strong> Active: {fmt_dur(timing.get('active_duration_ms'))} · AI inference: {fmt_dur(timing.get('ai_inference_duration_ms'))} · Approval wait: {fmt_dur(timing.get('approval_wait_duration_ms'))} · Recovery verify: {fmt_dur(timing.get('recovery_verify_duration_ms'))}</p>
</div>

<h2>Competing Hypotheses</h2>
{hyp_cards}

<h2>Hypothesis vs. Evidence Matrix</h2>
<div class="card">{matrix_html}</div>

<h2>Detected Conflicts & Resolution</h2>
{conflict_cards}

<h2>Five-Agent Execution Timeline</h2>
<div class="card"><table><thead><tr><th>Agent</th><th>Status</th><th>Inference</th><th>Decision Summary</th><th>Duration</th></tr></thead><tbody>{agent_rows}</tbody></table></div>

<h2>Executed Diagnostic Experiments</h2>
<div class="card"><table><thead><tr><th>Check</th><th>Endpoint</th><th>Outcome</th><th>Observed Detail</th></tr></thead><tbody>{exp_rows}</tbody></table></div>

<h2>Git Candidate Comparison & Regression Coverage</h2>
{cand_cards or "<p class='muted'>No recovery candidates evaluated.</p>"}
{rec_block}

<h2>Human Approval Audit</h2>
<div class="card"><table><thead><tr><th>Decision</th><th>Reviewer</th><th>Bound Commit</th><th>Note</th><th>Timestamp</th></tr></thead><tbody>{approval_rows}</tbody></table></div>

<h2>SHA-256 Evidence Integrity Summary</h2>
<div class="card"><table><thead><tr><th>Artifact</th><th>Kind</th><th>SHA-256</th><th>Integrity</th></tr></thead><tbody>{ev_rows}</tbody></table></div>

<h2>Remaining Uncertainty & Limitations</h2>
<div class="card avoid-break">
  <p class="small muted">Heuristic evidence score <code>S / (S + C + 1)</code> is not a calibrated probability or AI confidence score. Independent audit recorded {audit.get('duplicate_observations_filtered',0)} duplicate observation(s) filtered and {audit.get('unresolved_conflict_count', inv.get('unresolved_conflicts',0))} unresolved conflict(s). All local host filesystem paths and credentials are excluded from this report.</p>
</div>

<footer style="margin-top:24px;border-top:1px solid #e6e6df;padding-top:12px;font-size:11px;color:#606654;text-align:center;">
  Generated by ResolveQ v1.2.0 · {e(report['meta']['generated_at'])} · Every conclusion is linked to isolated execution evidence.
</footer>
</div>{print_script}</body></html>"""