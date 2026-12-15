"""Offline failure and stopping conditions for the constrained planner."""

from unittest.mock import Mock

import pytest

from gaokao_v2.core.protocols import ModelClient
from gaokao_v2.core.schemas import ModelResponse
from gaokao_v2.core.supervisor import Observation, resolve_policy

PRIVATE = "private-planner-canary"


def _reply(slots, action="research", **extra):
    return ModelResponse(
        mode="llm",
        content=PRIVATE,
        parsed={"action": action, "slots": slots, **extra},
    )


@pytest.mark.parametrize(
    "result",
    [
        pytest.param(_reply([2, 0]), id="zero-slot"),
        pytest.param(_reply([2, 4]), id="out-of-range"),
        pytest.param(_reply([2, 2]), id="duplicate"),
        pytest.param(_reply([2, True]), id="boolean-is-not-slot-one"),
        pytest.param(_reply([2, 1, 3]), id="over-budget"),
        pytest.param(_reply([2, 1], unexpected=PRIVATE), id="unknown-field"),
        pytest.param(_reply([], action="report"), id="forbidden-action"),
        pytest.param(_reply([], action="audit"), id="premature-audit"),
        pytest.param(_reply([1, 2]), id="critical-gap-deferred"),
        pytest.param(_reply([1]), id="critical-gap-omitted"),
        pytest.param(ModelResponse(mode="llm", content=PRIVATE), id="unparsed"),
        pytest.param(TimeoutError(PRIVATE), id="timeout"),
        pytest.param(
            ModelResponse(
                mode="fallback",
                parsed={"action": "research", "slots": [2, 1]},
                fallback_reason=PRIVATE,
            ),
            id="client-fallback-with-valid-looking-plan",
        ),
        pytest.param(None, id="no-client"),
    ],
)
def test_invalid_plan_falls_back_to_one_critical_target(result):
    observation = Observation(
        allowed_actions=("research", "audit"),
        remaining_budget=2,
        candidates=("a", "b", "c"),
        critical_gaps=("b",),
    )
    client = Mock(spec=ModelClient) if result is not None else None
    if client is not None:
        client.complete_json.side_effect = [result]

    decision = resolve_policy("llm_planner", model_client=client).decide(observation)

    if client is not None:
        client.complete_json.assert_called_once()
    assert decision.action == "research"
    assert decision.unit_ids == ("b",)
    assert decision.plan and decision.plan.fallback_reason
    assert PRIVATE not in decision.plan.fallback_reason


@pytest.mark.parametrize(
    ("budget", "candidates"),
    [pytest.param(0, ("b",), id="no-budget"), pytest.param(2, (), id="no-target")],
)
def test_audit_only_skips_model_even_with_unresolved_gap(budget, candidates):
    client = Mock(spec=ModelClient)
    observation = Observation(
        allowed_actions=("audit",),
        remaining_budget=budget,
        candidates=candidates,
        critical_gaps=("b",),
    )

    decision = resolve_policy("llm_planner", model_client=client).decide(observation)

    assert decision.action == "audit"
    assert not decision.unit_ids
    client.complete_json.assert_not_called()
