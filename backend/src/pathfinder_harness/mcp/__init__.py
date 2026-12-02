"""External MCP capability boundary."""

from .adapter import (
    MCPAdapter,
    MCPAdapterError,
    MCPPermissionBoundaryError,
    MCPToolDescription,
    MCPToolDuplicateError,
)

__all__ = [
    "MCPAdapter",
    "MCPAdapterError",
    "MCPPermissionBoundaryError",
    "MCPToolDescription",
    "MCPToolDuplicateError",
]
