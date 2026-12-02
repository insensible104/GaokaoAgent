from pathlib import Path

import pytest

from pathfinder_harness.workspace import (
    WorkspaceBoundaryError,
    WorkspaceDecision,
    WorkspaceScope,
)


def _scope(tmp_path: Path) -> WorkspaceScope:
    agent = tmp_path / "agent-workspace"
    project = tmp_path / "project-workspace"
    reference = tmp_path / "reference-data"
    agent.mkdir()
    project.mkdir()
    reference.mkdir()
    return WorkspaceScope(
        agent_workspace=agent,
        project_workspace=project,
        read_only_roots=(reference,),
    )


def test_scope_normalizes_relative_paths_inside_agent_workspace(tmp_path: Path) -> None:
    scope = _scope(tmp_path)

    resolved = scope.normalize("notes/../session.jsonl", workspace="agent")

    assert resolved.scope == "agent"
    assert resolved.path == (tmp_path / "agent-workspace" / "session.jsonl").resolve()
    assert resolved.relative_path == "session.jsonl"
    assert resolved.read_only is False


def test_project_workspace_is_a_distinct_writable_scope(tmp_path: Path) -> None:
    scope = _scope(tmp_path)

    decision = scope.authorize("src/main.py", workspace="project", access="write")

    assert isinstance(decision, WorkspaceDecision)
    assert decision.allowed is True
    assert decision.scope == "project"
    assert decision.path == (tmp_path / "project-workspace" / "src" / "main.py").resolve()


def test_explicit_read_only_root_allows_read_and_denies_write(tmp_path: Path) -> None:
    scope = _scope(tmp_path)
    source = tmp_path / "reference-data" / "facts.json"

    read_decision = scope.authorize(source, access="read")
    write_decision = scope.authorize(source, access="write")

    assert read_decision.allowed is True
    assert read_decision.scope == "read_only"
    assert read_decision.read_only is True
    assert write_decision.allowed is False
    assert write_decision.reason == "path is explicitly read-only"


def test_path_escape_is_denied_even_after_normalization(tmp_path: Path) -> None:
    scope = _scope(tmp_path)

    decision = scope.authorize("../../outside.txt", workspace="agent", access="read")

    assert decision.allowed is False
    assert decision.reason == "path is outside the selected workspace"

    with pytest.raises(WorkspaceBoundaryError):
        scope.normalize("../../outside.txt", workspace="agent")


def test_absolute_path_outside_all_explicit_roots_is_denied(tmp_path: Path) -> None:
    scope = _scope(tmp_path)

    decision = scope.authorize(tmp_path / "untrusted" / "input.txt", access="read")

    assert decision.allowed is False
    assert decision.scope is None
    assert decision.reason == "path is outside all explicit workspace roots"


def test_existing_symlink_cannot_escape_a_workspace(tmp_path: Path) -> None:
    scope = _scope(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    link = tmp_path / "agent-workspace" / "linked"

    try:
        link.symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are unavailable in this environment")

    decision = scope.authorize(link / "secret.txt", workspace="agent", access="read")

    assert decision.allowed is False
    assert decision.reason == "path is outside the selected workspace"


def test_scope_can_be_serialized_without_losing_normalized_roots(tmp_path: Path) -> None:
    scope = _scope(tmp_path)

    restored = WorkspaceScope.model_validate(scope.model_dump())

    assert restored.agent_workspace == (tmp_path / "agent-workspace").resolve()
    assert restored.project_workspace == (tmp_path / "project-workspace").resolve()
    assert restored.read_only_roots == ((tmp_path / "reference-data").resolve(),)
