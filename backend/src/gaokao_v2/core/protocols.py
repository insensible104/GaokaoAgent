"""Domain-agnostic Protocol interfaces for pluggable adapters and connectors."""

from __future__ import annotations

from typing import Any, Literal, Protocol

from .schemas import (
    AdmissionUnit,
    ConcessionProfile,
    EvidenceCard,
    EvidenceGap,
    FactorContribution,
    HonestIntraUnitMetrics,
    MarketShockEvent,
    MarketSimulationResult,
    ModelResponse,
    PersonaCrossExamResult,
    PersonaInterviewResult,
    RankedChoice,
    WebSearchHit,
)


class ProvinceAdapter(Protocol):
    """Pluggable regional admission rules and candidate recall adapter."""

    province_name: str

    def normalize_profile(self, profile: ConcessionProfile) -> ConcessionProfile:
        ...

    def recall_units(
        self,
        profile: ConcessionProfile,
        *,
        as_of: str,
        allow_provisional: bool = True,
    ) -> list[AdmissionUnit]:
        ...

    def score_to_rank(self, subject_group: str, score: int) -> int | None:
        ...

    def rank_to_score(self, subject_group: str, rank: int) -> int | None:
        ...


class EvidenceConnector(Protocol):
    """Pluggable evidence lookup connector for isolated research subagents."""

    def lookup_unit_evidence(
        self,
        unit_id: str,
        institution_name: str,
        unit_code: str,
        gaps: list[EvidenceGap],
    ) -> list[EvidenceCard]:
        ...

    def lookup_charter_rules(self, institution_name: str, unit_code: str) -> dict[str, Any]:
        ...


class ModelClient(Protocol):
    """Pluggable LLM client with deterministic fallback and VCR support."""

    def complete_json(
        self,
        *,
        prompt: str,
        system: str,
        schema_name: str,
        temperature: float = 0.0,
        reasoning_effort: str | None = None,
    ) -> ModelResponse:
        ...

    def complete_vision_json(
        self,
        *,
        prompt: str,
        system: str,
        image_base64_list: list[str],
        schema_name: str,
        temperature: float = 0.0,
        reasoning_effort: str | None = None,
        mime_type: str = "image/jpeg",
    ) -> ModelResponse:
        ...


class SearchClient(Protocol):
    """Domain-agnostic live search and document extraction interface."""

    provider_name: str

    def is_configured(self) -> bool:
        ...

    def search(
        self,
        query: str,
        *,
        max_results: int = 4,
        search_depth: str = "basic",
        include_domains: list[str] | None = None,
        exclude_domains: list[str] | None = None,
    ) -> list[WebSearchHit]:
        ...

    def fetch_document(
        self,
        url: str,
        *,
        keywords: list[str] | None = None,
    ) -> str:
        ...


class OpportunityFactor(Protocol):
    """Pluggable domain opportunity / discount scoring factor evaluated inside QuantEngine."""

    name: str
    label: str

    def evaluate(
        self,
        profile: ConcessionProfile,
        unit: AdmissionUnit,
        intra: HonestIntraUnitMetrics,
    ) -> FactorContribution:
        ...


class MarketClearingEngine(Protocol):
    """Domain-agnostic counterfactual parallel-choice market clearing simulator."""

    def simulate(
        self,
        *,
        user_rank: int,
        slate_choices: list[RankedChoice],
        competing_units: list[AdmissionUnit],
        event: MarketShockEvent,
        n_applicants: int = 4000,
        n_rounds: int = 12,
        n_timesteps: int = 1,
        equilibrium_damping: float = 0.45,
        enable_deadline_panic: bool = True,
        only_critical_triggers: bool = False,
        use_llm_personas: bool = False,
        model_client: ModelClient | None = None,
        seed: int = 42,
        run_id: str | None = None,
        evidence_context: list[str] | None = None,
        reasoning_mode: Literal["fast", "deep"] = "fast",
    ) -> MarketSimulationResult:
        ...

    def interview_persona(
        self,
        *,
        sim_result: MarketSimulationResult,
        persona_id: str,
        question: str,
        model_client: ModelClient | None = None,
        use_llm: bool = False,
        reasoning_mode: Literal["fast", "deep"] = "fast",
    ) -> PersonaInterviewResult:
        ...

    def cross_examine_personas(
        self,
        *,
        sim_result: MarketSimulationResult,
        question: str,
        persona_ids: list[str] | None = None,
        model_client: ModelClient | None = None,
        use_llm: bool = False,
        reasoning_mode: Literal["fast", "deep"] = "fast",
    ) -> PersonaCrossExamResult:
        ...
