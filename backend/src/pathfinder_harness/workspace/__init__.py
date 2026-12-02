"""Typed workspace boundaries for agent-owned and project-owned files."""

from .scope import (
    AccessMode,
    WorkspaceBoundaryError,
    WorkspaceDecision,
    WorkspaceName,
    WorkspacePath,
    WorkspaceScope,
)

__all__ = [
    "AccessMode",
    "WorkspaceBoundaryError",
    "WorkspaceDecision",
    "WorkspaceName",
    "WorkspacePath",
    "WorkspaceScope",
]
