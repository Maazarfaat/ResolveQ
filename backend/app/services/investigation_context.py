"""Unified InvestigationContext connecting Mode A & Mode B pipelines (Iteration 2).

Ensures both pipelines share one canonical view of repository metadata, immutable commit,
discovered pages/controls, OpenAPI schemas, existing tests, source snippets, browser
observations, runtime logs, Git diffs, and evidence references — avoiding duplicate cloning.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class InvestigationContext:
    investigation_id: str
    mode: str = "report_incident"
    repository_identifier: str = ""
    repository_owner: str = "local"
    repository_name: str = ""
    source_url: str | None = None
    source_type: str = "approved_local"
    branch: str = "main"
    commit_sha: str | None = None
    commit_count: int = 0
    framework: str = "unknown"
    language: str = "unknown"
    repo_summary: dict[str, Any] = field(default_factory=dict)
    discovered_pages: list[dict[str, Any]] = field(default_factory=list)
    discovered_controls: list[dict[str, Any]] = field(default_factory=list)
    api_routes: list[dict[str, Any]] = field(default_factory=list)
    existing_tests: list[dict[str, Any]] = field(default_factory=list)
    functional_test_results: list[dict[str, Any]] = field(default_factory=list)
    source_snippets: list[dict[str, Any]] = field(default_factory=list)
    browser_observations: list[dict[str, Any]] = field(default_factory=list)
    runtime_logs: list[dict[str, Any]] = field(default_factory=list)
    screenshots: list[str] = field(default_factory=list)
    git_diff: str = ""
    incident_description: str = ""
    expected_behavior: str = ""
    evidence_refs: list[str] = field(default_factory=list)

    def to_compact_dict(self) -> dict[str, Any]:
        """Bounded JSON summary suitable for agent prompts and persisted context evidence."""
        return {
            "investigation_id": self.investigation_id,
            "mode": self.mode,
            "repository": {
                "identifier": self.repository_identifier,
                "owner": self.repository_owner,
                "name": self.repository_name,
                "source_url": self.source_url,
                "source_type": self.source_type,
                "branch": self.branch,
                "commit_sha": self.commit_sha,
                "commit_count": self.commit_count,
            },
            "framework": self.framework,
            "language": self.language,
            "pages_count": len(self.discovered_pages),
            "controls_count": len(self.discovered_controls),
            "api_routes": self.api_routes[:25],
            "existing_tests_count": len(self.existing_tests),
            "functional_results_count": len(self.functional_test_results),
            "source_files_cited": [f"{s['file']}:{s['line_start']}-{s['line_end']}" for s in self.source_snippets[:8]],
            "browser_observations_count": len(self.browser_observations),
            "screenshots": self.screenshots[:10],
            "incident_description": self.incident_description[:1000],
            "expected_behavior": self.expected_behavior[:1000],
            "evidence_refs": self.evidence_refs[:20],
        }
