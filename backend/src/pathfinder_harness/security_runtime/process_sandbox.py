"""Decision-only process sandbox policy; this module never launches a process."""

from __future__ import annotations

import shutil
from collections.abc import Callable, Sequence
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from .audit import AuditDecision

ExecutableProbe = Callable[[str], str | None]


class ProcessSandboxDecision(BaseModel):
    """Typed execution plan that a separate runner may consume later."""

    model_config = ConfigDict(extra="forbid")

    allowed: bool
    reason: str = Field(min_length=1)
    command: tuple[str, ...]
    workspace: Path
    bwrap_path: str | None = None
    network_allowed: bool = False
    degraded: bool = False
    audit: AuditDecision


class ProcessSandboxPolicy:
    """Check bwrap and filesystem/network policy without executing shell commands."""

    policy_version = "process-sandbox-runtime-v1"

    def __init__(
        self,
        *,
        executable_probe: ExecutableProbe | None = None,
        require_bwrap: bool = True,
        workspace_root: str | Path,
        allow_network: bool = False,
    ) -> None:
        """Configure a decision-only process policy rooted at one workspace."""
        self._probe = executable_probe or shutil.which
        self.require_bwrap = require_bwrap
        self.workspace_root = Path(workspace_root).expanduser().resolve(strict=False)
        self.allow_network = allow_network

    def evaluate(
        self,
        command: Sequence[str],
        *,
        workspace: str | Path,
        network: bool = False,
    ) -> ProcessSandboxDecision:
        """Return a sandbox plan; no subprocess, shell, or bwrap invocation occurs."""
        command_tuple = tuple(str(item) for item in command)
        resolved_workspace = Path(workspace).expanduser().resolve(strict=False)
        bwrap_path = self._probe("bwrap")
        if not command_tuple:
            return self._decision(False, "command is empty", command_tuple, resolved_workspace, bwrap_path)
        if not self._within(resolved_workspace, self.workspace_root):
            return self._decision(False, "workspace is outside sandbox root", command_tuple, resolved_workspace, bwrap_path)
        if network and not self.allow_network:
            return self._decision(False, "network access is denied", command_tuple, resolved_workspace, bwrap_path)
        if self.require_bwrap and not bwrap_path:
            return self._decision(False, "bwrap is unavailable", command_tuple, resolved_workspace, bwrap_path)
        degraded = not bool(bwrap_path)
        reason = "sandbox policy accepted" if not degraded else "sandbox policy accepted without bwrap"
        return self._decision(
            True,
            reason,
            command_tuple,
            resolved_workspace,
            bwrap_path,
            network_allowed=network,
            degraded=degraded,
        )

    def _decision(
        self,
        allowed: bool,
        reason: str,
        command: tuple[str, ...],
        workspace: Path,
        bwrap_path: str | None,
        *,
        network_allowed: bool = False,
        degraded: bool = False,
    ) -> ProcessSandboxDecision:
        audit = AuditDecision.create(
            decision="allow" if allowed else "deny",
            reason=reason,
            subject="process-sandbox",
            policy_version=self.policy_version,
            metadata={
                "command": command,
                "workspace": str(workspace),
                "bwrap_available": bool(bwrap_path),
                "network_allowed": network_allowed,
                "executed": False,
            },
        )
        return ProcessSandboxDecision(
            allowed=allowed,
            reason=reason,
            command=command,
            workspace=workspace,
            bwrap_path=bwrap_path,
            network_allowed=network_allowed,
            degraded=degraded,
            audit=audit,
        )

    @staticmethod
    def _within(path: Path, root: Path) -> bool:
        return path == root or root in path.parents


__all__ = ["ProcessSandboxDecision", "ProcessSandboxPolicy"]
