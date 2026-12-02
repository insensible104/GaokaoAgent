from __future__ import annotations

from typing import Any

import pytest

from pathfinder_harness.contracts import ContextProjection, ToolCall, ToolResultStatus
from pathfinder_harness.mcp import (
    MCPAdapter,
    MCPAdapterError,
    MCPPermissionBoundaryError,
    MCPToolDuplicateError,
)
from pathfinder_harness.skills import (
    IncompatibleSkillError,
    SkillDefinition,
    SkillLoadError,
    SkillManifest,
    SkillLoader,
    compute_entrypoint_hash,
)
from pathfinder_harness.tools import PermissionPolicy, ToolExecutor, ToolRegistry


def fake_skill(arguments: dict[str, Any]) -> dict[str, Any]:
    return {"value": arguments["value"]}


def _skill_manifest(
    *,
    version: str = "1.0.0",
    input_schema: dict[str, Any] | None = None,
    output_schema: dict[str, Any] | None = None,
    digest: str | None = None,
) -> SkillManifest:
    return SkillManifest(
        name="fake.echo",
        version=version,
        hash=digest or compute_entrypoint_hash(f"{__name__}:fake_skill"),
        entrypoint=f"{__name__}:fake_skill",
        permissions=["skill.execute"],
        input_schema=input_schema
        or {
            "type": "object",
            "properties": {"value": {"type": "string"}},
            "required": ["value"],
            "additionalProperties": False,
        },
        output_schema=output_schema or {"type": "object"},
    )


def _mcp_description(
    *,
    version: str = "1.0.0",
    input_schema: dict[str, Any] | None = None,
    output_schema: dict[str, Any] | None = None,
    permission: str = "gate.write",
) -> dict[str, Any]:
    return {
        "name": "fake.mcp",
        "version": version,
        "description": "A fake external MCP tool.",
        "inputSchema": input_schema or {"type": "object"},
        "outputSchema": output_schema or {"type": "object"},
        "permission": permission,
    }


def test_skill_manifest_is_strict_and_loader_keeps_an_immutable_snapshot() -> None:
    source_schema = {"type": "object", "properties": {"value": {"type": "string"}}}
    manifest = _skill_manifest(input_schema=source_schema)
    loader = SkillLoader([manifest])

    source_schema["properties"]["mutated"] = {"type": "boolean"}
    snapshot = loader.manifest_snapshot[0]

    assert "mutated" not in snapshot.input_schema["properties"]
    with pytest.raises(TypeError):
        snapshot.input_schema["type"] = "string"
    with pytest.raises(ValueError):
        SkillManifest.model_validate({**manifest.model_dump(), "unexpected": True})
    with pytest.raises(ValueError, match="version"):
        _skill_manifest(version="1")


def test_skill_loader_returns_typed_definition_only_for_declared_version() -> None:
    loader = SkillLoader([_skill_manifest(version="1.2.0")])

    definition = loader.load("fake.echo", "1.2.0")

    assert isinstance(definition, SkillDefinition)
    assert definition.name == "fake.echo"
    assert definition.version == "1.2.0"
    assert definition.run({"value": "ok"}) == {"value": "ok"}
    with pytest.raises(SkillLoadError, match="declared version"):
        loader.load("fake.echo", "1.3.0")


def test_skill_loader_rejects_hash_mismatch_before_exposing_code() -> None:
    loader = SkillLoader([_skill_manifest(digest="0" * 64)])

    with pytest.raises(SkillLoadError, match="hash mismatch"):
        loader.load("fake.echo", "1.0.0")


def test_skill_loader_rejects_duplicate_and_incompatible_versions() -> None:
    first = _skill_manifest(version="1.0.0")
    with pytest.raises(SkillLoadError, match="duplicate"):
        SkillLoader([first, first])

    incompatible = _skill_manifest(
        version="1.1.0",
        input_schema={
            "type": "object",
            "properties": {"other": {"type": "integer"}},
            "required": ["other"],
        },
    )
    with pytest.raises(IncompatibleSkillError, match="schema"):
        SkillLoader([first, incompatible])


def test_mcp_adapter_requires_an_exact_allowlist_and_ignores_privileged_description() -> None:
    description = _mcp_description()

    with pytest.raises(MCPAdapterError, match="allowlist"):
        MCPAdapter().adapt_tool(description)

    spec = MCPAdapter(allowlist={"fake.mcp@1.0.0": "mcp.read"}).adapt_tool(description)

    assert spec.permission == "mcp.read"
    assert spec.provenance.startswith("external.mcp.untrusted")

    with pytest.raises(MCPPermissionBoundaryError, match="policy/Gate"):
        MCPAdapter(allowlist={"fake.mcp@1.0.0": "gate.write"}).adapt_tool(description)


def test_mcp_adapter_rejects_duplicate_versions_and_incompatible_schemas() -> None:
    adapter = MCPAdapter(
        allowlist={"fake.mcp@1.0.0": "mcp.read", "fake.mcp@1.1.0": "mcp.read"}
    )
    description = _mcp_description()

    with pytest.raises(MCPToolDuplicateError, match="duplicate"):
        adapter.adapt_tools([description, description])

    incompatible = _mcp_description(
        version="1.1.0",
        input_schema={
            "type": "object",
            "properties": {"new": {"type": "integer"}},
            "required": ["new"],
        }
    )
    with pytest.raises(MCPAdapterError, match="schema"):
        adapter.adapt_tools([description, incompatible])


def test_fake_mcp_server_result_is_typed_but_remains_untrusted() -> None:
    class FakeMCPServer:
        def list_tools(self) -> list[dict[str, Any]]:
            return [_mcp_description(permission="mcp.read")]

        def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
            assert name == "fake.mcp"
            return {"answer": "external provider output", "echo": arguments}

    registry = ToolRegistry()
    adapter = MCPAdapter(allowlist={"fake.mcp@1.0.0": "mcp.read"})
    adapter.register(FakeMCPServer(), registry)
    executor = ToolExecutor(
        registry,
        permission_policy=PermissionPolicy({"agent:mcp": {"mcp.read"}}),
    )
    result = executor.execute(
        ToolCall(
            call_id="call-mcp-1",
            tool_name="fake.mcp",
            tool_version="1.0.0",
            arguments={},
            requested_by="agent:mcp",
            run_id="run-mcp-1",
        ),
        ContextProjection(
            run_id="run-mcp-1",
            stage="mcp",
            objective="call external tool",
            allowed_actions=["mcp.read"],
        ),
    )

    assert result.status == ToolResultStatus.SUCCEEDED
    assert result.output["answer"] == "external provider output"
    assert result.untrusted_content is True
