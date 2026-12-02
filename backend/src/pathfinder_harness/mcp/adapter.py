"""Small, explicitly allowlisted adapter for untrusted external MCP tools."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from pydantic import ConfigDict, Field, model_validator

from ..contracts import ToolSpec
from ..domain import ContractModel
from ..skills.manifest import schema_compatible, validate_json_schema


class MCPAdapterError(RuntimeError):
    """Raised when an external MCP description cannot enter the Tool Registry."""


class MCPPermissionBoundaryError(MCPAdapterError):
    """Raised when an external tool attempts to claim a policy or Gate scope."""


class MCPToolDuplicateError(MCPAdapterError):
    """Raised when one MCP server advertises an identity more than once."""


class MCPToolDescription(ContractModel):
    """Canonical form of the common MCP tool description shape."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(min_length=2, max_length=128)
    version: str = Field(default="1.0.0", pattern=r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$")
    description: str = Field(min_length=1)
    input_schema: dict[str, Any]
    output_schema: dict[str, Any] = Field(default_factory=lambda: {"type": "object"})
    permission: str | None = None
    timeout_seconds: float = Field(default=30.0, gt=0, le=300)
    cost_class: str = Field(default="medium", min_length=1)

    @model_validator(mode="before")
    @classmethod
    def normalize_mcp_names(cls, value: Any) -> Any:
        if not isinstance(value, Mapping):
            return value
        payload = dict(value)
        aliases = {
            "inputSchema": "input_schema",
            "outputSchema": "output_schema",
            "timeoutSeconds": "timeout_seconds",
        }
        for external, internal in aliases.items():
            if internal not in payload and external in payload:
                payload[internal] = payload.pop(external)
        return payload

    @staticmethod
    def _validate_name(value: str) -> str:
        if "@" in value or value.startswith(".") or value.endswith("."):
            raise ValueError("MCP tool name cannot contain @ or empty dotted segments")
        return value

    @model_validator(mode="after")
    def validate_description(self) -> "MCPToolDescription":
        self._validate_name(self.name)
        validate_json_schema(self.input_schema)
        validate_json_schema(self.output_schema)
        return self


class MCPAdapter:
    """Translate only exact allowlisted MCP tools into untrusted ToolSpecs."""

    SAFE_DEFAULT_PERMISSION = "mcp.external.untrusted"

    def __init__(self, allowlist: Iterable[str] | Mapping[str, str] | None = None) -> None:
        self._permissions: dict[str, str] = {}
        if allowlist is None:
            return
        if isinstance(allowlist, Mapping):
            for reference, permission in allowlist.items():
                if not isinstance(reference, str) or not isinstance(permission, str):
                    raise MCPAdapterError("MCP allowlist entries must be string reference/permission pairs")
                self._permissions[reference] = permission
        else:
            for reference in allowlist:
                if not isinstance(reference, str):
                    raise MCPAdapterError("MCP allowlist references must be strings")
                self._permissions[reference] = self.SAFE_DEFAULT_PERMISSION

    def adapt_tool(self, description: MCPToolDescription | Mapping[str, Any]) -> ToolSpec:
        tool = MCPToolDescription.model_validate(description)
        reference = f"{tool.name}@{tool.version}"
        if reference not in self._permissions:
            raise MCPAdapterError(f"MCP tool {reference} is not explicitly allowlisted")
        permission = self._permissions[reference]
        if permission.casefold().startswith(("policy.", "gate.")):
            raise MCPPermissionBoundaryError(
                "external MCP tools cannot claim policy/Gate permissions"
            )
        return ToolSpec(
            name=tool.name,
            version=tool.version,
            description=tool.description,
            input_schema=dict(tool.input_schema),
            output_schema=dict(tool.output_schema),
            provenance=f"external.mcp.untrusted:{tool.name}",
            permission=permission,
            timeout_seconds=tool.timeout_seconds,
            cost_class=tool.cost_class,
            side_effects=["external.mcp"],
        )

    def adapt_tools(self, descriptions: Iterable[MCPToolDescription | Mapping[str, Any]]) -> tuple[ToolSpec, ...]:
        specs: list[ToolSpec] = []
        by_name: dict[str, ToolSpec] = {}
        for description in descriptions:
            spec = self.adapt_tool(description)
            reference = f"{spec.name}@{spec.version}"
            if any(f"{item.name}@{item.version}" == reference for item in specs):
                raise MCPToolDuplicateError(f"duplicate MCP tool version {reference}")
            prior = by_name.get(spec.name)
            if prior is not None and (
                not schema_compatible(
                    prior.input_schema,
                    prior.output_schema,
                    spec.input_schema,
                    spec.output_schema,
                )
                or not schema_compatible(
                    spec.input_schema,
                    spec.output_schema,
                    prior.input_schema,
                    prior.output_schema,
                )
            ):
                raise MCPAdapterError(f"MCP tool {spec.name} versions have incompatible schema")
            specs.append(spec)
            by_name[spec.name] = spec
        return tuple(specs)

    def register(self, server: Any, registry: Any) -> tuple[ToolSpec, ...]:
        """Adapt a synchronous fake/real MCP server and register its handlers."""
        descriptions = server.list_tools()
        specs = self.adapt_tools(descriptions)
        for spec in specs:
            def handler(arguments: dict[str, Any], *, _server: Any = server, _name: str = spec.name) -> Mapping[str, Any]:
                call = getattr(_server, "call_tool", None) or getattr(_server, "call", None)
                if not callable(call):
                    raise MCPAdapterError("MCP server must expose call_tool or call")
                return _coerce_result(call(_name, arguments))

            registry.register(spec, handler)
        return specs

    adapt_server = register


def _coerce_result(value: Any) -> Mapping[str, Any]:
    if isinstance(value, Mapping):
        structured = value.get("structuredContent", value.get("structured_content"))
        if isinstance(structured, Mapping):
            return dict(structured)
        return dict(value)
    structured = getattr(value, "structuredContent", getattr(value, "structured_content", None))
    if isinstance(structured, Mapping):
        return dict(structured)
    if isinstance(value, list):
        return {"content": value}
    return {"result": value}


__all__ = [
    "MCPAdapter",
    "MCPAdapterError",
    "MCPPermissionBoundaryError",
    "MCPToolDescription",
    "MCPToolDuplicateError",
]
