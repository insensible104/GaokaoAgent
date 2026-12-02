from __future__ import annotations

from dataclasses import dataclass

import pytest

from pathfinder_harness.adapters.official_evidence import (
    EvidenceProviderError,
    OfficialEvidenceRequest,
    ProviderErrorKind,
    ScutOfficialEvidenceAdapter,
    capture_official_evidence,
)

SCUT_URL = "https://admission.scut.edu.cn/2026/charter.htm"


def _request() -> OfficialEvidenceRequest:
    return OfficialEvidenceRequest(
        case_id="case-official",
        province="Guangdong",
        school_name="South China University of Technology",
        major_name="Intelligent Manufacturing",
        target_year=2026,
        claim_refs=["claim-admission-rule", "claim-score-history"],
    )


def _candidate(**updates: object) -> dict[str, object]:
    value: dict[str, object] = {
        "task_id": "official-plan-charter",
        "claim": "official_admission",
        "source_url": SCUT_URL,
        "source_title": "SCUT 2026 undergraduate admissions charter",
        "source_type": "official",
        "source_version": "2026-05-28",
        "captured_at": "2026-08-06T09:00:00Z",
        "excerpt": "The charter describes the official admission rule.",
        "provenance": "official_source_provider",
        "claim_refs": ["claim-admission-rule"],
    }
    value.update(updates)
    return value


class FakeProvider:
    def __init__(self, result: object = None, error: Exception | None = None) -> None:
        self.result = result
        self.error = error
        self.requests: list[OfficialEvidenceRequest] = []

    def capture(self, request: OfficialEvidenceRequest) -> object:
        self.requests.append(request)
        if self.error is not None:
            raise self.error
        return self.result


def test_fake_provider_is_normalized_with_a_complete_auditable_record() -> None:
    provider = FakeProvider([_candidate()])

    candidates = capture_official_evidence(_request(), provider)

    assert len(candidates) == 1
    candidate = candidates[0]
    assert candidate.source_url == SCUT_URL
    assert candidate.source_title == "SCUT 2026 undergraduate admissions charter"
    assert candidate.source_type == "official"
    assert candidate.source_version == "2026-05-28"
    assert candidate.captured_at == "2026-08-06T09:00:00Z"
    assert candidate.excerpt
    assert candidate.provenance == "official_source_provider"
    assert candidate.claim_refs == ["claim-admission-rule"]
    assert candidate.status == "candidate"
    assert provider.requests == [_request()]


def test_generated_content_can_never_be_admitted_through_provider_boundary() -> None:
    provider = FakeProvider(
        [
            _candidate(
                status="admitted",
                provenance="generated",
                source_url="https://example.invalid/generated",
            )
        ]
    )

    with pytest.raises(EvidenceProviderError) as caught:
        capture_official_evidence(_request(), provider)

    assert caught.value.kind is ProviderErrorKind.INVALID_SOURCE
    assert "generated" in str(caught.value)


@pytest.mark.parametrize(
    ("provider", "kind"),
    [
        (None, ProviderErrorKind.PROVIDER_UNAVAILABLE),
        (FakeProvider([], None), ProviderErrorKind.EMPTY_RESULT),
        (FakeProvider(error=ConnectionError("provider offline")), ProviderErrorKind.PROVIDER_UNAVAILABLE),
        (FakeProvider(error=TimeoutError("provider timed out")), ProviderErrorKind.TIMEOUT),
    ],
)
def test_provider_failures_are_classified(
    provider: FakeProvider | None,
    kind: ProviderErrorKind,
) -> None:
    with pytest.raises(EvidenceProviderError) as caught:
        capture_official_evidence(_request(), provider)

    assert caught.value.kind is kind
    assert caught.value.code == kind.value


@pytest.mark.parametrize(
    "updates",
    [
        {"source_url": "http://admission.scut.edu.cn/charter.htm"},
        {"source_url": "https://user:password@admission.scut.edu.cn/charter.htm"},
        {"source_title": ""},
        {"source_version": ""},
        {"captured_at": "not-a-timestamp"},
        {"claim_refs": []},
    ],
)
def test_invalid_source_is_rejected_as_a_classified_error(updates: dict[str, object]) -> None:
    provider = FakeProvider([_candidate(**updates)])

    with pytest.raises(EvidenceProviderError) as caught:
        capture_official_evidence(_request(), provider)

    assert caught.value.kind is ProviderErrorKind.INVALID_SOURCE


@dataclass
class FakeLegacyScutProvider:
    cards: list[dict[str, str]]
    requests: list[object]

    def capture(self, request: object) -> list[dict[str, str]]:
        self.requests.append(request)
        return self.cards


def test_scut_adapter_wraps_existing_provider_shape_without_network() -> None:
    legacy_provider = FakeLegacyScutProvider(
        cards=[
            {
                "taskId": "official-plan-charter",
                "claim": "official_admission",
                "status": "captured_candidate",
                "sourceTitle": "SCUT charter",
                "sourceUrl": SCUT_URL,
                "sourceType": "official",
                "excerpt": "Official charter excerpt.",
                "capturedAt": "2026-08-06",
                "confidence": "high",
                "reviewAction": "Review before use.",
            }
        ],
        requests=[],
    )
    adapter = ScutOfficialEvidenceAdapter(providers=[legacy_provider])

    candidates = adapter.capture(_request())

    assert len(candidates) == 1
    assert candidates[0].task_id == "official-plan-charter"
    assert candidates[0].source_version == "2026-08-06"
    assert candidates[0].claim_refs == ["claim-admission-rule", "claim-score-history"]
    assert candidates[0].provenance == "official_source_provider"
    assert candidates[0].status == "candidate"
    assert len(legacy_provider.requests) == 1
    assert legacy_provider.requests[0].schoolName == _request().school_name
