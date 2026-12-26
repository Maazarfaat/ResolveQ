"""Iteration 1 automated tests: GitHub URL normalization, repo inspection,
project detection (incl. Node/Express/Vite/Next/static/unsupported), static analysis,
deduplication, functional test generation honesty, and clean API hiding of demo repos.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.deduplicator import deduplicate_findings
from app.services.functional_test_generator import generate_functional_tests
from app.services.git_service import InvalidRepositoryError, normalize_github_url
from app.services.project_detector import UnsupportedProjectError, detect_project
from app.services.repo_inspector import inspect_repository
from app.services.static_analyzer import analyze_repository_static
from resolveq_browser.schemas import ApplicationMap, Element, Link, PageRecord, SelectorCandidate


def test_github_url_normalization_and_rejection():
    ok = normalize_github_url("https://github.com/fastapi/fastapi/")
    assert ok["source_url"] == "https://github.com/fastapi/fastapi"
    assert ok["clone_url"] == "https://github.com/fastapi/fastapi.git"
    assert ok["repository_owner"] == "fastapi"
    assert ok["repository_name"] == "fastapi"
    assert ok["repository_identifier"] == "fastapi/fastapi"

    # Duplicate .git suffixes stripped cleanly
    dup = normalize_github_url("https://github.com/owner/repo.git.git/")
    assert dup["source_url"] == "https://github.com/owner/repo"
    assert dup["clone_url"] == "https://github.com/owner/repo.git"

    for bad in (
        "",
        "https://gitlab.com/owner/repo",
        "https://user:pass@github.com/owner/repo",
        "https://github.com/owner/repo?foo=bar",
        "https://github.com/only-owner",
        "https://github.com/owner/../etc",
        "ftp://github.com/owner/repo",
    ):
        with pytest.raises(InvalidRepositoryError):
            normalize_github_url(bad)


def test_project_detector_supports_fastapi_express_vite_next_static_and_rejects_unsupported(tmp_path: Path):
    # FastAPI
    p_fa = tmp_path / "fa"
    p_fa.mkdir()
    (p_fa / "requirements.txt").write_text("fastapi\nuvicorn\n", encoding="utf-8")
    (p_fa / "main.py").write_text("from fastapi import FastAPI\napp = FastAPI()\n", encoding="utf-8")
    cfg = detect_project(p_fa)
    assert cfg.framework == "fastapi"
    assert "127.0.0.1" in cfg.start_command

    # Express / Node.js
    p_ex = tmp_path / "ex"
    p_ex.mkdir()
    (p_ex / "package.json").write_text(json.dumps({
        "dependencies": {"express": "^4.19.0"},
        "scripts": {"start": "node server.js"},
    }), encoding="utf-8")
    (p_ex / "server.js").write_text("const app = require('express')(); app.listen(3456);\n", encoding="utf-8")
    cfg = detect_project(p_ex)
    assert cfg.framework == "express"
    assert cfg.expected_port == 3456

    # Vite + React
    p_vr = tmp_path / "vr"
    p_vr.mkdir()
    (p_vr / "package.json").write_text(json.dumps({
        "dependencies": {"react": "^19.0.0", "react-dom": "^19.0.0"},
        "devDependencies": {"vite": "^6.0.0"},
        "scripts": {"build": "vite build", "preview": "vite preview"},
    }), encoding="utf-8")
    cfg = detect_project(p_vr)
    assert cfg.framework == "vite-react"
    assert "--host 127.0.0.1" in cfg.start_command

    # Next.js
    p_nx = tmp_path / "nx"
    p_nx.mkdir()
    (p_nx / "package.json").write_text(json.dumps({
        "dependencies": {"next": "^15.0.0", "react": "^19.0.0"},
        "scripts": {"build": "next build", "start": "next start"},
    }), encoding="utf-8")
    cfg = detect_project(p_nx)
    assert cfg.framework == "nextjs"

    # Static HTML/CSS/JS
    p_st = tmp_path / "st"
    p_st.mkdir()
    (p_st / "index.html").write_text("<html><body>Hello</body></html>", encoding="utf-8")
    cfg = detect_project(p_st)
    assert cfg.framework == "static-web"

    # Unsupported (Rust)
    p_rs = tmp_path / "rs"
    p_rs.mkdir()
    (p_rs / "Cargo.toml").write_text("[package]\nname='demo'\n", encoding="utf-8")
    with pytest.raises(UnsupportedProjectError, match="Rust"):
        detect_project(p_rs)


def test_repo_inspector_extracts_summary_routes_and_db_indicators(tmp_path: Path):
    (tmp_path / "README.md").write_text("# Sample Service\nA tiny API.\n", encoding="utf-8")
    (tmp_path / "requirements.txt").write_text("fastapi\nsqlalchemy\nuvicorn\n", encoding="utf-8")
    (tmp_path / "main.py").write_text(
        "from fastapi import FastAPI\napp = FastAPI()\n@app.get('/items')\ndef items(): return []\n",
        encoding="utf-8",
    )
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_api.py").write_text("def test_ok(): pass\n", encoding="utf-8")

    summary = inspect_repository(tmp_path, repo_meta={"repository_owner": "acme", "repository_name": "svc", "commit_count": 5})
    assert summary["execution_support"] == "executably_supported"
    assert "FastAPI" in summary["frameworks"]
    assert "SQLAlchemy" in summary["database_indicators"]
    assert summary["has_existing_tests"] is True
    assert any(r["path"] == "/items" for r in summary["discovered_routes"])


def test_static_analyzer_and_deduplicator(tmp_path: Path):
    (tmp_path / "app.js").write_text("const secret_key = 'supersecret123';\neval('1+1');\n", encoding="utf-8")
    res = analyze_repository_static(tmp_path)
    assert res["total"] >= 2
    assert all(f["verification_status"] == "static_finding" for f in res["findings"])

    duped = deduplicate_findings([
        {"source": "browser_discovery", "affected_target": "/a", "title": "Err", "observed_behavior": "boom at 127.0.0.1:8001"},
        {"source": "browser_discovery", "affected_target": "/a", "title": "Err", "observed_behavior": "boom at 127.0.0.1:9002"},
    ])
    assert len(duped) == 1
    assert duped[0]["test_count"] == 2


def test_functional_test_generator_never_marks_blind_button_click_as_verified():
    amap = ApplicationMap(
        run_id="r1",
        session_id="s1",
        base_url="http://127.0.0.1:8080",
        status="completed",
        pages=[
            PageRecord(
                url="http://127.0.0.1:8080/",
                final_url="http://127.0.0.1:8080/",
                depth=0,
                navigation="ok",
                status=200,
                links=[Link(href="http://127.0.0.1:8080/about", text="About", source_page="http://127.0.0.1:8080/", internal=True)],
                buttons=[Element(tag="button", text="Click me", selectors=[SelectorCandidate(strategy="css", value="button")])],
                inputs=[Element(tag="input", input_type="text", name="q", selectors=[SelectorCandidate(strategy="name", value="q")])],
            ),
            PageRecord(url="http://127.0.0.1:8080/about", final_url="http://127.0.0.1:8080/about", depth=1, navigation="ok", status=200),
        ],
    )
    tests = generate_functional_tests(amap)
    ids = {t["test_id"] for t in tests}
    assert "HOME-001" in ids
    assert "NAV-001" in ids
    assert "UI-CTRL-001" in ids
    # No blind button click test without observable assertion
    ctrl = next(t for t in tests if t["test_id"] == "UI-CTRL-001")
    assert all(s["action"] != "click" for s in ctrl["definition"]["steps"])
    assert any(a["assertion"] == "input_value" for a in ctrl["definition"]["expected"])


def test_api_hides_internal_demo_repos_by_default():
    client = TestClient(app)
    r = client.get("/api/repositories")
    assert r.status_code == 200
    repos = r.json()["repositories"]
    assert all(repo["source_type"] != "demo_local" for repo in repos)
