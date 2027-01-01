"""ResolveQ Database Setup — SQLite with SQLAlchemy async engine.

Adapted from TestQ backend/app/database.py for ResolveQ's independent resolveq.db.
"""
from pathlib import Path
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.config import settings

engine = create_async_engine(
    settings.database_url,
    echo=False,
    future=True,
)

async_session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


class Base(DeclarativeBase):
    """Base class for all ResolveQ ORM models."""
    pass


async def init_db() -> None:
    """Create all ResolveQ tables and apply idempotent additive SQLite migrations."""
    import app.models.investigation  # noqa: F401
    from sqlalchemy import inspect, text

    url = make_url(settings.database_url)
    if url.drivername.startswith("sqlite") and url.database not in (None, ":memory:"):
        Path(url.database).parent.mkdir(parents=True, exist_ok=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

        # Additive Phase 5 & Phase 6 migrations (preserves all existing investigation records)
        inv_cols = await conn.run_sync(lambda c: {col["name"] for col in inspect(c).get_columns("investigations")})
        for col_name, col_ddl in (
            ("profile_id", "VARCHAR(80)"),
            ("discovered_routes", "JSON"),
            ("custom_probe_spec", "JSON"),
            ("max_recovery_candidates", "INTEGER NOT NULL DEFAULT 5"),
            ("active_duration_ms", "FLOAT"),
            ("ai_inference_duration_ms", "FLOAT"),
            ("approval_wait_started_at", "DATETIME"),
            ("approval_wait_duration_ms", "FLOAT"),
            ("recovery_verify_duration_ms", "FLOAT"),
            ("verification_audit", "JSON"),
            ("mode", "VARCHAR(30) NOT NULL DEFAULT 'report_incident'"),
            ("source_url", "VARCHAR(500)"),
            ("repository_identifier", "VARCHAR(200)"),
            ("repository_name", "VARCHAR(120)"),
            ("repository_owner", "VARCHAR(120)"),
            ("selected_branch", "VARCHAR(120)"),
            ("commit_count", "INTEGER NOT NULL DEFAULT 0"),
            ("repo_summary", "JSON"),
            ("browser_map", "JSON"),
            ("static_findings", "JSON"),
            ("analysis_scope", "VARCHAR(40) NOT NULL DEFAULT 'full'"),
            ("scope_warning", "TEXT"),
            ("clarification_prompt", "TEXT"),
            ("owner_id", "VARCHAR(36)"),
        ):
            if col_name not in inv_cols:
                await conn.execute(text(f"ALTER TABLE investigations ADD COLUMN {col_name} {col_ddl}"))

        hyp_cols = await conn.run_sync(lambda c: {col["name"] for col in inspect(c).get_columns("hypotheses")})
        for col_name, col_ddl in (
            ("causal_claim", "TEXT"),
            ("predicted_behavior", "TEXT"),
            ("expected_supporting", "JSON"),
            ("expected_contradicting", "JSON"),
            ("evidence_matrix_row", "JSON"),
        ):
            if col_name not in hyp_cols:
                await conn.execute(text(f"ALTER TABLE hypotheses ADD COLUMN {col_name} {col_ddl}"))

        cand_cols = await conn.run_sync(lambda c: {col["name"] for col in inspect(c).get_columns("recovery_candidates")})
        for col_name, col_ddl in (
            ("independent_regression_count", "INTEGER NOT NULL DEFAULT 0"),
            ("missing_coverage", "JSON"),
        ):
            if col_name not in cand_cols:
                await conn.execute(text(f"ALTER TABLE recovery_candidates ADD COLUMN {col_name} {col_ddl}"))

        tr_cols = await conn.run_sync(lambda c: {col["name"] for col in inspect(c).get_columns("test_results")})
        if "outcome" not in tr_cols:
            await conn.execute(text("ALTER TABLE test_results ADD COLUMN outcome VARCHAR(40)"))

        # Rollback & conflict scoping additive migrations (preserves all historical rows untouched)
        cf_cols = await conn.run_sync(lambda c: {col["name"] for col in inspect(c).get_columns("conflicts")})
        for col_name, col_ddl in (
            ("scope", "VARCHAR(30) NOT NULL DEFAULT 'INVESTIGATION'"),
            ("candidate_id", "VARCHAR(36)"),
            ("candidate_commit_sha", "VARCHAR(40)"),
        ):
            if col_name not in cf_cols:
                await conn.execute(text(f"ALTER TABLE conflicts ADD COLUMN {col_name} {col_ddl}"))

        ap_cols = await conn.run_sync(lambda c: {col["name"] for col in inspect(c).get_columns("recovery_approvals")})
        if "bound_current_commit_sha" not in ap_cols:
            await conn.execute(text("ALTER TABLE recovery_approvals ADD COLUMN bound_current_commit_sha VARCHAR(40)"))

        rr_cols = await conn.run_sync(lambda c: {col["name"] for col in inspect(c).get_columns("recovery_results")})
        for col_name, col_ddl in (
            ("deployment_before_sha", "VARCHAR(40)"),
            ("deployment_after_sha", "VARCHAR(40)"),
            ("restored_on_failure", "BOOLEAN NOT NULL DEFAULT 0"),
        ):
            if col_name not in rr_cols:
                await conn.execute(text(f"ALTER TABLE recovery_results ADD COLUMN {col_name} {col_ddl}"))

        fd_cols = await conn.run_sync(lambda c: {col["name"] for col in inspect(c).get_columns("findings")})
        if "root_cause_status" not in fd_cols:
            await conn.execute(text("ALTER TABLE findings ADD COLUMN root_cause_status VARCHAR(40)"))


async def get_db():
    """FastAPI dependency yielding an async database session."""
    async with async_session() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
