"""Nanobot-style workspace scope without granting execution capabilities.

The scope is deliberately a path policy only. Callers still need a separate
tool permission and sandbox decision before performing filesystem operations.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

WorkspaceName = Literal["agent", "project", "read_only"]
AccessMode = Literal["read", "write"]
_WritableWorkspace = Literal["agent", "project"]


class WorkspacePath(BaseModel):
    """A normalized path together with the scope that authorized it."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    scope: WorkspaceName
    path: Path
    relative_path: str = Field(min_length=1)
    read_only: bool = False


class WorkspaceDecision(BaseModel):
    """A typed allow/deny result for a workspace path request."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    allowed: bool
    reason: str = Field(min_length=1)
    access: AccessMode
    scope: WorkspaceName | None = None
    path: Path | None = None
    read_only: bool = False


class WorkspaceBoundaryError(ValueError):
    """Raised when normalization is requested for a denied path."""

    def __init__(self, decision: WorkspaceDecision) -> None:
        """Keep the structured denial available to the caller."""
        self.decision = decision
        super().__init__(decision.reason)


class WorkspaceScope(BaseModel):
    """Define the agent, project, and explicit read-only filesystem roots.

    Relative paths are resolved beneath the selected ``agent`` or ``project``
    root. An unscoped request must be absolute, which avoids accidentally
    authorizing the process working directory. Existing symlinks are resolved
    before the boundary check so a link cannot escape its declared root.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    agent_workspace: Path
    project_workspace: Path
    read_only_roots: tuple[Path, ...] = ()

    @model_validator(mode="after")
    def _normalize_roots(self) -> WorkspaceScope:
        object.__setattr__(self, "agent_workspace", self._normalize_root(self.agent_workspace))
        object.__setattr__(self, "project_workspace", self._normalize_root(self.project_workspace))
        object.__setattr__(
            self,
            "read_only_roots",
            self._deduplicate_roots(self.read_only_roots),
        )
        return self

    def authorize(
        self,
        path: str | Path,
        *,
        access: AccessMode = "read",
        workspace: WorkspaceName | None = None,
    ) -> WorkspaceDecision:
        """Authorize a path without performing any filesystem operation."""
        if access not in {"read", "write"}:
            return self._deny(
                reason="unknown workspace access mode",
                access="read",
                path=self._resolve_for_report(path),
                scope=workspace,
            )

        selected_root = self._selected_root(workspace)
        candidate = Path(path).expanduser()
        if not candidate.is_absolute():
            if selected_root is None:
                return self._deny(
                    reason="unscoped relative paths are not allowed",
                    access=access,
                    path=self._resolve_for_report(candidate),
                    scope=workspace,
                )
            if workspace == "read_only":
                return self._deny(
                    reason="read-only scope requires an absolute path",
                    access=access,
                    path=self._resolve_for_report(candidate),
                    scope=workspace,
                )
            candidate = selected_root / candidate

        normalized = candidate.resolve(strict=False)
        read_only_root = self._best_root(normalized, self.read_only_roots)

        if workspace == "read_only":
            if read_only_root is None:
                return self._deny(
                    reason="path is outside explicit read-only roots",
                    access=access,
                    path=normalized,
                    scope=workspace,
                )
            return self._result(
                allowed=access == "read",
                reason=(
                    "path is explicitly read-only"
                    if access == "write"
                    else "path is inside an explicit read-only root"
                ),
                access=access,
                scope="read_only",
                path=normalized,
                read_only=True,
            )

        if workspace in {"agent", "project"}:
            if selected_root is None or not self._within(normalized, selected_root):
                return self._deny(
                    reason="path is outside the selected workspace",
                    access=access,
                    path=normalized,
                    scope=workspace,
                )
            resolved_scope: WorkspaceName = "read_only" if read_only_root else workspace
        else:
            if read_only_root is not None:
                resolved_scope = "read_only"
            elif self._within(normalized, self.agent_workspace):
                resolved_scope = "agent"
            elif self._within(normalized, self.project_workspace):
                resolved_scope = "project"
            else:
                return self._deny(
                    reason="path is outside all explicit workspace roots",
                    access=access,
                    path=normalized,
                    scope=None,
                )

        if access == "write" and resolved_scope == "read_only":
            return self._result(
                allowed=False,
                reason="path is explicitly read-only",
                access=access,
                scope=resolved_scope,
                path=normalized,
                read_only=True,
            )

        return self._result(
            allowed=True,
            reason="path is inside an explicit workspace root",
            access=access,
            scope=resolved_scope,
            path=normalized,
            read_only=resolved_scope == "read_only",
        )

    def normalize(
        self,
        path: str | Path,
        *,
        workspace: _WritableWorkspace | Literal["read_only"] = "agent",
    ) -> WorkspacePath:
        """Return a normalized path or raise a typed boundary error."""
        decision = self.authorize(path, workspace=workspace, access="read")
        if not decision.allowed or decision.scope is None or decision.path is None:
            raise WorkspaceBoundaryError(decision)

        root = self._root_for_result(decision.scope, decision.path)
        relative = decision.path.relative_to(root).as_posix() or "."
        return WorkspacePath(
            scope=decision.scope,
            path=decision.path,
            relative_path=relative,
            read_only=decision.read_only,
        )

    def _selected_root(self, workspace: WorkspaceName | None) -> Path | None:
        if workspace == "agent":
            return self.agent_workspace
        if workspace == "project":
            return self.project_workspace
        return None

    def _root_for_result(self, scope: WorkspaceName, path: Path) -> Path:
        if scope == "agent":
            return self.agent_workspace
        if scope == "project":
            return self.project_workspace
        root = self._best_root(path, self.read_only_roots)
        if root is None:  # pragma: no cover - guarded by authorize
            raise WorkspaceBoundaryError(
                self._deny(
                    reason="path is outside explicit read-only roots",
                    access="read",
                    path=path,
                    scope="read_only",
                )
            )
        return root

    @staticmethod
    def _normalize_root(value: str | Path) -> Path:
        return Path(value).expanduser().resolve(strict=False)

    @classmethod
    def _deduplicate_roots(cls, values: Iterable[str | Path]) -> tuple[Path, ...]:
        result: list[Path] = []
        for value in values:
            root = cls._normalize_root(value)
            if root not in result:
                result.append(root)
        return tuple(result)

    @classmethod
    def _best_root(cls, path: Path, roots: Iterable[Path]) -> Path | None:
        matches = [root for root in roots if cls._within(path, root)]
        return max(matches, key=lambda root: len(root.parts), default=None)

    @staticmethod
    def _within(path: Path, root: Path) -> bool:
        return path == root or root in path.parents

    @staticmethod
    def _resolve_for_report(path: str | Path) -> Path:
        return Path(path).expanduser().resolve(strict=False)

    @staticmethod
    def _result(
        *,
        allowed: bool,
        reason: str,
        access: AccessMode,
        scope: WorkspaceName,
        path: Path,
        read_only: bool,
    ) -> WorkspaceDecision:
        return WorkspaceDecision(
            allowed=allowed,
            reason=reason,
            access=access,
            scope=scope,
            path=path,
            read_only=read_only,
        )

    @staticmethod
    def _deny(
        *,
        reason: str,
        access: AccessMode,
        path: Path,
        scope: WorkspaceName | None,
    ) -> WorkspaceDecision:
        return WorkspaceDecision(
            allowed=False,
            reason=reason,
            access=access,
            scope=scope,
            path=path,
        )


__all__ = [
    "AccessMode",
    "WorkspaceBoundaryError",
    "WorkspaceDecision",
    "WorkspaceName",
    "WorkspacePath",
    "WorkspaceScope",
]
