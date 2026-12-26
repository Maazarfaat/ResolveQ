"""Application-independent Pydantic schemas for ResolveQ's five specialized agents (Phase 5D)."""
from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field


class ReproductionPlanOutput(BaseModel):
    extracted_expected: str = Field(..., min_length=5, max_length=600)
    extracted_actual_symptom: str = Field(..., min_length=5, max_length=600)
    selected_probe_ids: list[str] = Field(default_factory=list, max_length=6)
    rationale: str = Field(..., min_length=5, max_length=800)


class HypothesisProposal(BaseModel):
    title: str = Field(..., min_length=5, max_length=160)
    explanation: str = Field(..., min_length=10, max_length=800)
    causal_claim: str = Field(default="", max_length=600)
    predicted_behavior: str = Field(default="", max_length=600)
    category: str = Field(default="logic", min_length=2, max_length=60)
    supporting_signals: list[str] = Field(default_factory=list, max_length=6)
    refuting_signals: list[str] = Field(default_factory=list, max_length=6)
    recommended_probe_ids: list[str] = Field(default_factory=list, max_length=6)


class HypothesisAgentOutput(BaseModel):
    hypotheses: list[HypothesisProposal] = Field(..., min_length=1, max_length=5)
    summary: str = Field(..., min_length=5, max_length=600)


class ExperimentSelectionOutput(BaseModel):
    selected_probe_ids: list[str] = Field(default_factory=list, max_length=15)
    selection_reasons: dict[str, str] = Field(default_factory=dict)
    rationale: str = Field(..., min_length=5, max_length=800)


class VerificationDecisionItem(BaseModel):
    hypothesis_code: str = Field(..., min_length=2, max_length=20)
    verdict: Literal["SUPPORTED", "REJECTED", "INCONCLUSIVE", "CONFLICTING"]
    rationale: str = Field(..., min_length=5, max_length=600)


class VerificationAgentOutput(BaseModel):
    decisions: list[VerificationDecisionItem] = Field(..., min_length=1, max_length=8)
    diagnosis_summary: str = Field(..., min_length=10, max_length=1000)
    unsupported_claims_flagged: list[str] = Field(default_factory=list, max_length=6)
    missing_evidence: list[str] = Field(default_factory=list, max_length=6)
    additional_probe_ids: list[str] = Field(default_factory=list, max_length=4)


class RecoveryRecommendationOutput(BaseModel):
    recommended_action: Literal["RECOMMEND_ROLLBACK", "BLOCK_ROLLBACK", "HUMAN_REVIEW", "NO_RECOVERY_NEEDED"]
    rationale: str = Field(..., min_length=10, max_length=900)
    risk_notes: list[str] = Field(default_factory=list, max_length=6)
