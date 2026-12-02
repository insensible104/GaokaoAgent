import pytest


pytest.importorskip("langchain_openai")
pytest.importorskip("langchain_community")

from langgraph.graph import END

from graph.dual_loop_supervisor import (
    route_after_critic,
    route_after_game,
    route_after_profiling,
    route_after_report,
    route_from_router,
)


def test_legacy_report_route_normalizes_human_readable_end_token() -> None:
    assert route_from_router({"next_action": "END"}) == END
    assert route_after_profiling({"next_action": "END"}) == END
    assert route_after_game({"next_action": "END"}) == END
    assert route_after_report({"next_action": "END"}) == END
    assert route_after_critic({"next_action": "END"}) == END
