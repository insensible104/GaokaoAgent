"""Harness boundary for official-source evidence providers.

The legacy ``official_source_provider`` module returns application-facing
cards.  This module keeps that provider replaceable while giving the Harness
one strict, provenance-bearing candidate contract.  Candidates are never
admitted evidence; admission remains a separate reviewed operation.
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
from collections.abc import Iterable, Mapping, Sequence
from datetime import date, datetime
from enum import StrEnum
from types import SimpleNamespace
from typing import Any, Protocol, runtime_checkable
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class ProviderErrorKind(StrEnum):
    """Stable failure classes emitted by the provider boundary."""

    PROVIDER_UNAVAILABLE = "provider_unavailable"
    EMPTY_RESULT = "empty_result"
    TIMEOUT = "timeout"
    INVALID_SOURCE = "invalid_source"


class EvidenceProviderError(RuntimeError):
    """Classified provider failure safe to persist in a Harness event."""

    def __init__(
        self,
        message: str,
        *,
        kind: ProviderErrorKind,
        provider_name: str = "official_source_provider",
        cause: BaseException | None = None,
    ) -> None:
        """Create an error with a stable category and provider identity."""
        super().__init__(message)
        self.kind = kind
        self.code = kind.value
        self.provider_name = provider_name
        self.cause = cause


class OfficialEvidenceRequest(BaseModel):
    """Stable input passed to an official evidence provider."""

    model_config = ConfigDict(extra="forbid")

    case_id: str = Field(min_length=1)
    province: str = Field(min_length=1)
    school_name: str = Field(min_length=1)
    major_name: str = Field(min_length=1)
    target_year: int = Field(ge=2020, le=2100)
    claim_refs: list[str] = Field(min_length=1)

    @field_validator("claim_refs")
    @classmethod
    def validate_claim_refs(cls, value: list[str]) -> list[str]:
        """Reject blank or duplicated claim bindings."""
        if any(not ref.strip() for ref in value):
            raise ValueError("claim_refs must contain non-empty strings")
        if len(set(value)) != len(value):
            raise ValueError("claim_refs must be unique")
        return value


class EvidenceCandidate(BaseModel):
    """A provider candidate with the complete source audit record.

    ``status`` is deliberately fixed to ``candidate``.  A provider cannot
    create an admitted Harness ``Evidence`` object, even if a legacy card
    claims to be admitted.
    """

    model_config = ConfigDict(extra="forbid")

    candidate_id: str = Field(min_length=1)
    task_id: str = Field(min_length=1)
    claim: str = Field(min_length=1)
    source_url: str = Field(min_length=1)
    source_title: str = Field(min_length=1)
    source_type: str = Field(min_length=1)
    source_version: str = Field(min_length=1)
    captured_at: str = Field(min_length=1)
    excerpt: str = Field(min_length=1)
    provenance: str = Field(min_length=1)
    claim_refs: list[str] = Field(min_length=1)
    status: str = "candidate"
    confidence: str | None = None
    review_action: str | None = None

    @field_validator("claim_refs")
    @classmethod
    def validate_candidate_claim_refs(cls, value: list[str]) -> list[str]:
        """Reject blank or duplicated claim bindings on candidates."""
        if any(not ref.strip() for ref in value):
            raise ValueError("claim_refs must contain non-empty strings")
        if len(set(value)) != len(value):
            raise ValueError("claim_refs must be unique")
        return value

    @model_validator(mode="after")
    def prevent_direct_admission(self) -> EvidenceCandidate:
        """Keep provider output at candidate status."""
        if self.status == "admitted":
            raise ValueError("provider candidates cannot be admitted")
        if self.provenance == "generated":
            raise ValueError("generated content cannot be official evidence")
        return self


@runtime_checkable
class ProviderEvidenceAdapter(Protocol):
    """Injectable provider port used by the Harness evidence boundary."""

    def capture(self, request: OfficialEvidenceRequest) -> Sequence[Any]:
        """Return raw or normalized candidates for one request."""
        ...


SCUT_OFFICIAL_HOSTS = frozenset(
    {
        "admission.scut.edu.cn",
        "xxgk.scut.edu.cn",
        "www2.scut.edu.cn",
    }
)
_KNOWN_SOURCE_TYPES = frozenset(
    {"official", "school", "paper", "job", "wechat", "discussion", "other"}
)


class OfficialEvidenceAdapter:
    """Normalize and validate one injected provider at the Harness boundary."""

    def __init__(
        self,
        provider: ProviderEvidenceAdapter | None,
        *,
        provider_name: str | None = None,
        allowed_hosts: Iterable[str] | None = None,
    ) -> None:
        """Configure one injectable provider and its source allowlist."""
        self.provider = provider
        self.provider_name = provider_name or (
            provider.__class__.__name__ if provider is not None else "official_source_provider"
        )
        self.allowed_hosts = frozenset(host.lower() for host in (allowed_hosts or ()))

    def capture(self, request: OfficialEvidenceRequest) -> list[EvidenceCandidate]:
        """Capture candidates, failing closed with a classified error."""
        if self.provider is None or not callable(getattr(self.provider, "capture", None)):
            raise EvidenceProviderError(
                "official evidence provider is unavailable",
                kind=ProviderErrorKind.PROVIDER_UNAVAILABLE,
                provider_name=self.provider_name,
            )

        try:
            raw_result = self.provider.capture(request)
        except EvidenceProviderError:
            raise
        except BaseException as exc:  # provider boundaries must classify third-party failures
            raise _classified_provider_error(self.provider_name, exc) from exc

        if raw_result is None:
            raise EvidenceProviderError(
                "official evidence provider returned no result",
                kind=ProviderErrorKind.EMPTY_RESULT,
                provider_name=self.provider_name,
            )

        try:
            raw_candidates = _as_sequence(raw_result)
            candidates = [
                self._normalize_candidate(raw, request, index)
                for index, raw in enumerate(raw_candidates)
            ]
        except EvidenceProviderError:
            raise
        except (TypeError, ValueError) as exc:
            raise EvidenceProviderError(
                f"invalid official evidence source: {exc}",
                kind=ProviderErrorKind.INVALID_SOURCE,
                provider_name=self.provider_name,
                cause=exc,
            ) from exc

        if not candidates:
            raise EvidenceProviderError(
                "official evidence provider returned an empty result",
                kind=ProviderErrorKind.EMPTY_RESULT,
                provider_name=self.provider_name,
            )
        return candidates

    def _normalize_candidate(
        self,
        raw: Any,
        request: OfficialEvidenceRequest,
        index: int,
    ) -> EvidenceCandidate:
        if isinstance(raw, EvidenceCandidate):
            values = raw.model_dump()
        elif isinstance(raw, Mapping) or hasattr(raw, "model_dump"):
            values = raw.model_dump() if hasattr(raw, "model_dump") else dict(raw)
        else:
            values = {
                "task_id": _read(raw, "task_id", "taskId"),
                "claim": _read(raw, "claim"),
                "status": _read(raw, "status"),
                "source_url": _read(raw, "source_url", "sourceUrl"),
                "source_title": _read(raw, "source_title", "sourceTitle"),
                "source_type": _read(raw, "source_type", "sourceType"),
                "source_version": _read(raw, "source_version", "sourceVersion"),
                "captured_at": _read(raw, "captured_at", "capturedAt"),
                "excerpt": _read(raw, "excerpt"),
                "provenance": _read(raw, "provenance"),
                "claim_refs": _read(raw, "claim_refs", "claimRefs"),
                "confidence": _read(raw, "confidence"),
                "review_action": _read(raw, "review_action", "reviewAction"),
                "candidate_id": _read(raw, "candidate_id", "candidateId"),
            }

        values = _snake_case_values(values)
        raw_provenance = str(values.get("provenance") or "official_source_provider")
        raw_status = str(values.get("status") or "candidate")
        if raw_provenance == "generated" or raw_status == "admitted":
            raise EvidenceProviderError(
                "generated or admitted content cannot cross the official evidence boundary",
                kind=ProviderErrorKind.INVALID_SOURCE,
                provider_name=self.provider_name,
            )
        if raw_provenance != "official_source_provider":
            raise EvidenceProviderError(
                f"unexpected evidence provenance: {raw_provenance}",
                kind=ProviderErrorKind.INVALID_SOURCE,
                provider_name=self.provider_name,
            )

        captured_at = str(values.get("captured_at") or "").strip()
        raw_source_version = values.get("source_version")
        source_version = str(
            captured_at if raw_source_version is None else raw_source_version
        ).strip()
        raw_claim_refs = values.get("claim_refs")
        claim_refs = request.claim_refs if raw_claim_refs is None else raw_claim_refs
        if isinstance(claim_refs, str):
            claim_refs = [claim_refs]

        candidate_id = str(values.get("candidate_id") or "").strip()
        if not candidate_id:
            candidate_id = _stable_candidate_id(request, values, index)

        normalized = {
            "candidate_id": candidate_id,
            "task_id": str(values.get("task_id") or "").strip(),
            "claim": str(values.get("claim") or "").strip(),
            "source_url": str(values.get("source_url") or "").strip(),
            "source_title": str(values.get("source_title") or "").strip(),
            "source_type": str(values.get("source_type") or "").strip(),
            "source_version": source_version,
            "captured_at": captured_at,
            "excerpt": str(values.get("excerpt") or "").strip(),
            "provenance": "official_source_provider",
            "claim_refs": list(claim_refs) if isinstance(claim_refs, Sequence) else claim_refs,
            "status": "candidate",
            "confidence": _optional_text(values.get("confidence")),
            "review_action": _optional_text(values.get("review_action")),
        }
        _validate_source_fields(normalized, self.allowed_hosts)
        try:
            return EvidenceCandidate.model_validate(normalized)
        except (TypeError, ValueError) as exc:
            raise EvidenceProviderError(
                f"invalid official evidence source: {exc}",
                kind=ProviderErrorKind.INVALID_SOURCE,
                provider_name=self.provider_name,
                cause=exc,
            ) from exc


class ScutOfficialEvidenceAdapter(OfficialEvidenceAdapter):
    """Harness wrapper around the existing SCUT official-source providers."""

    def __init__(
        self,
        *,
        providers: Sequence[Any] | None = None,
        allowed_hosts: Iterable[str] | None = None,
    ) -> None:
        """Configure the SCUT provider set or an injected fake set."""
        if providers is None:
            from official_source_provider import (
                ScutOfficialAdmissionPlanProvider,
                ScutOfficialAdmissionScoreProvider,
                ScutOfficialMajorProfileProvider,
            )

            providers = [
                ScutOfficialAdmissionPlanProvider(),
                ScutOfficialAdmissionScoreProvider(),
                ScutOfficialMajorProfileProvider(),
            ]
        super().__init__(
            _ScutProviderGroup(list(providers)),
            provider_name="scut_official_source_provider",
            allowed_hosts=SCUT_OFFICIAL_HOSTS if allowed_hosts is None else allowed_hosts,
        )


def capture_official_evidence(
    request: OfficialEvidenceRequest,
    provider: ProviderEvidenceAdapter | None,
    *,
    allowed_hosts: Iterable[str] | None = None,
) -> list[EvidenceCandidate]:
    """Capture through an injected provider without requiring network access."""
    return OfficialEvidenceAdapter(provider, allowed_hosts=allowed_hosts).capture(request)


class _ScutProviderGroup:
    """Adapt legacy camel-case request/card providers to the new provider port."""

    def __init__(self, providers: list[Any]) -> None:
        self.providers = providers

    def capture(self, request: OfficialEvidenceRequest) -> list[Any]:
        # The legacy providers only read these fields.  A duck-typed request
        # keeps this boundary independent from the old LangGraph/Tavily import
        # tree, while remaining compatible with EvidenceAutopilotResearchRequest.
        legacy_request = SimpleNamespace(
            province=request.province,
            schoolName=request.school_name,
            majorName=request.major_name,
            targetYear=request.target_year,
            caseId=request.case_id,
            enableOfficialSourceProvider=True,
            enableReviewedEvidenceLedger=False,
        )
        cards: list[Any] = []
        for provider in self.providers:
            capture = getattr(provider, "capture", None)
            if not callable(capture):
                raise EvidenceProviderError(
                    f"{provider.__class__.__name__} has no capture method",
                    kind=ProviderErrorKind.PROVIDER_UNAVAILABLE,
                    provider_name=provider.__class__.__name__,
                )
            try:
                result = capture(legacy_request)
            except BaseException as exc:
                raise _classified_provider_error(provider.__class__.__name__, exc) from exc
            if result is not None:
                cards.extend(_as_sequence(result))
        return cards


def _classified_provider_error(provider_name: str, exc: BaseException) -> EvidenceProviderError:
    kind = (
        ProviderErrorKind.TIMEOUT
        if _looks_like_timeout(exc)
        else ProviderErrorKind.PROVIDER_UNAVAILABLE
    )
    return EvidenceProviderError(
        f"{provider_name} failed: {exc}",
        kind=kind,
        provider_name=provider_name,
        cause=exc,
    )


def _looks_like_timeout(exc: BaseException) -> bool:
    return isinstance(exc, TimeoutError) or "timeout" in exc.__class__.__name__.lower()


def _as_sequence(value: Any) -> list[Any]:
    if isinstance(value, (str, bytes, Mapping)) or isinstance(value, EvidenceCandidate):
        return [value]
    if isinstance(value, Iterable):
        return list(value)
    raise TypeError("provider result must be an iterable of candidates")


def _read(value: Any, *names: str) -> Any:
    for name in names:
        if isinstance(value, Mapping) and name in value:
            return value[name]
        if hasattr(value, name):
            return getattr(value, name)
    return None


def _snake_case_values(values: Mapping[str, Any]) -> dict[str, Any]:
    aliases = {
        "taskId": "task_id",
        "sourceUrl": "source_url",
        "sourceTitle": "source_title",
        "sourceType": "source_type",
        "sourceVersion": "source_version",
        "capturedAt": "captured_at",
        "claimRefs": "claim_refs",
        "candidateId": "candidate_id",
        "reviewAction": "review_action",
    }
    return {aliases.get(key, key): value for key, value in values.items()}


def _optional_text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _stable_candidate_id(request: OfficialEvidenceRequest, values: Mapping[str, Any], index: int) -> str:
    identity = {
        "case_id": request.case_id,
        "task_id": values.get("task_id"),
        "source_url": values.get("source_url"),
        "source_version": values.get("source_version") or values.get("captured_at"),
        "index": index,
    }
    digest = hashlib.sha256(json.dumps(identity, sort_keys=True).encode("utf-8")).hexdigest()[:16]
    return f"candidate_official_{digest}"


def _validate_source_fields(values: Mapping[str, Any], allowed_hosts: frozenset[str]) -> None:
    source_url = str(values.get("source_url") or "")
    parsed = urlsplit(source_url)
    hostname = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or not hostname or parsed.username or parsed.password:
        raise ValueError("source_url must be an HTTPS URL without credentials")
    if hostname in {"localhost", "127.0.0.1", "::1"} or hostname.endswith(".local"):
        raise ValueError("source_url must identify a public source")
    try:
        if ipaddress.ip_address(hostname).is_private:
            raise ValueError("source_url must not point to a private IP")
    except ValueError as exc:
        if str(exc) == "source_url must not point to a private IP":
            raise
    if allowed_hosts and hostname not in allowed_hosts:
        raise ValueError(f"source_url host is not allowlisted: {hostname}")

    source_type = str(values.get("source_type") or "")
    if source_type not in _KNOWN_SOURCE_TYPES:
        raise ValueError(f"unsupported source_type: {source_type}")
    captured_at = str(values.get("captured_at") or "")
    _parse_timestamp(captured_at)
    for field_name in ("task_id", "claim", "source_title", "source_version", "excerpt"):
        if not str(values.get(field_name) or "").strip():
            raise ValueError(f"{field_name} is required")


def _parse_timestamp(value: str) -> None:
    normalized = value.strip().replace("Z", "+00:00")
    try:
        datetime.fromisoformat(normalized)
    except ValueError:
        try:
            date.fromisoformat(value.strip())
        except ValueError as exc:
            raise ValueError("captured_at must be an ISO date or timestamp") from exc
