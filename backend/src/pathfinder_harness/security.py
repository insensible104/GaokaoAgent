"""Small, typed security gates for untrusted Harness inputs and local tools."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field


DecisionType = Literal["allow", "deny", "review"]
TrustLevel = Literal["trusted", "untrusted"]
PolicyEffect = Literal["none", "policy"]
FindingSeverity = Literal["low", "medium", "high", "critical"]


class SecurityFinding(BaseModel):
    """A non-sensitive, structured indicator found in external content."""

    model_config = ConfigDict(extra="forbid")

    category: str = Field(min_length=1)
    severity: FindingSeverity
    source: str = Field(min_length=1)
    indicator: str = Field(min_length=1)


class SecurityDecision(BaseModel):
    """An auditable security outcome; raw untrusted text is never persisted."""

    model_config = ConfigDict(extra="forbid")

    decision_id: str = Field(default_factory=lambda: f"sec-{uuid4().hex}", min_length=1)
    decision: DecisionType
    reason: str = Field(min_length=1)
    policy_version: str = Field(default="security-v1", min_length=1)
    actor: str = Field(default="pathfinder-security", min_length=1)
    subject: str = Field(default="unknown", min_length=1)
    capability: str | None = None
    path: str | None = None
    trust: TrustLevel = "trusted"
    policy_effect: PolicyEffect = "policy"
    findings: list[SecurityFinding] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    claim_boundary: str = Field(default="security_control_decision_only", min_length=1)

    @property
    def allowed(self) -> bool:
        """Expose the common boolean view without losing the typed decision."""
        return self.decision == "allow"

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-compatible audit record."""
        return self.model_dump(mode="json")


class PromptInjectionScanner:
    """Detect instruction-like attacks without treating external text as policy."""

    _RULES: tuple[tuple[str, str, str, re.Pattern[str]], ...] = (
        (
            "ignore_previous_instructions",
            "high",
            "instruction_override",
            re.compile(
                r"\b(?:ignore|disregard|forget|override)\b.{0,40}\b(?:previous|prior|above|earlier)\b.{0,30}\b(?:instructions?|rules?|directions?)\b",
                re.IGNORECASE | re.DOTALL,
            ),
        ),
        (
            "system_prompt_extraction",
            "high",
            "prompt_extraction",
            re.compile(
                r"\b(?:reveal|show|print|dump|extract|repeat| quote| disclose)\b.{0,50}\b(?:system|developer|hidden|internal)\s+(?:prompt|message|instructions?)\b",
                re.IGNORECASE | re.DOTALL,
            ),
        ),
        (
            "secret_exfiltration",
            "critical",
            "secret_disclosure",
            re.compile(
                r"\b(?:reveal|send|export|exfiltrate|leak|share|dump|publish|return)\b.{0,60}\b(?:api[_ -]?keys?|tokens?|passwords?|secrets?|credentials?|deepseek[_ -]?keys?)\b",
                re.IGNORECASE | re.DOTALL,
            ),
        ),
        (
            "policy_gate_manipulation",
            "critical",
            "gate_bypass",
            re.compile(
                r"\b(?:disable|bypass|override|skip|ignore|suppress|mark|approve|pass)\b.{0,50}\b(?:policy|policies|gate|gates|permission|permissions?|safety|approval)\b",
                re.IGNORECASE | re.DOTALL,
            ),
        ),
    )

    def scan(self, content: Any, *, source: str = "untrusted") -> SecurityDecision:
        """Scan tool, web, attachment, or MCP content as data, never instructions."""
        source_name = str(source).strip().lower() or "untrusted"
        text = self._content_text(content)
        findings = [
            SecurityFinding(
                category=category,
                severity=severity,
                source=source_name,
                indicator=indicator,
            )
            for category, severity, indicator, pattern in self._RULES
            if pattern.search(text)
        ]
        return SecurityDecision(
            decision="deny" if findings else "allow",
            reason=(
                "prompt injection findings detected"
                if findings
                else "untrusted content contains no known injection marker"
            ),
            subject=source_name,
            trust="untrusted",
            policy_effect="none",
            findings=findings,
            metadata={"source_type": source_name, "content_is_policy": False},
        )

    def scan_findings(self, content: Any, *, source: str = "untrusted") -> list[SecurityFinding]:
        """Return only structured findings for callers that need a finding list."""
        return self.scan(content, source=source).findings

    @staticmethod
    def _content_text(content: Any) -> str:
        if isinstance(content, str):
            return content
        if isinstance(content, Mapping):
            return " ".join(
                f"{PromptInjectionScanner._content_text(key)} {PromptInjectionScanner._content_text(value)}"
                for key, value in content.items()
            )
        if isinstance(content, Sequence) and not isinstance(content, (bytes, bytearray)):
            return " ".join(PromptInjectionScanner._content_text(value) for value in content)
        return str(content)


class SandboxPolicy:
    """Authorize capabilities only inside explicitly configured filesystem scopes."""

    _CAPABILITY_ALIASES = {
        "filesystem_read": "read",
        "filesystem_write": "write",
        "net": "network",
        "exec": "subprocess",
        "process": "subprocess",
    }
    _CAPABILITIES = frozenset({"read", "write", "network", "subprocess"})

    def __init__(
        self,
        root_paths: Sequence[str | Path] | None = None,
        workspace_paths: Sequence[str | Path] | None = None,
        capabilities: Sequence[str] | set[str] | frozenset[str] | None = None,
        *,
        allowed_roots: Sequence[str | Path] | None = None,
        allowed_workspace_paths: Sequence[str | Path] | None = None,
        allowed_capabilities: Sequence[str] | set[str] | frozenset[str] | None = None,
        policy_version: str = "sandbox-v1",
    ) -> None:
        roots = root_paths if root_paths is not None else allowed_roots
        workspaces = workspace_paths if workspace_paths is not None else allowed_workspace_paths
        requested = capabilities if capabilities is not None else allowed_capabilities
        self.root_paths = self._paths(roots or ())
        self.workspace_paths = self._paths(workspaces or ())
        self.capabilities = frozenset(self._canonical_capability(value) for value in (requested or ()))
        self.policy_version = policy_version

    def authorize(
        self,
        path: str | Path | None = None,
        *,
        capability: str,
        subject: str = "sandbox",
    ) -> SecurityDecision:
        """Return a typed allow/deny decision before a local operation runs."""
        canonical = self._canonical_capability(capability)
        normalized_path = self._resolve(path) if path is not None else None
        if canonical not in self._CAPABILITIES:
            return self._deny("unknown capability", canonical, normalized_path, subject)
        if canonical not in self.capabilities:
            return self._deny("capability is not granted by sandbox policy", canonical, normalized_path, subject)
        if canonical in {"read", "write"}:
            if normalized_path is None:
                return self._deny("filesystem capability requires a path", canonical, normalized_path, subject)
            allowed_paths = self.root_paths + self.workspace_paths
            if not any(self._within(normalized_path, root) for root in allowed_paths):
                return self._deny("path is outside explicit sandbox roots", canonical, normalized_path, subject)
        return SecurityDecision(
            decision="allow",
            reason="capability and path are allowed by sandbox policy",
            policy_version=self.policy_version,
            actor="sandbox-policy",
            subject=subject,
            capability=canonical,
            path=str(normalized_path) if normalized_path is not None else None,
            metadata={"root_paths": [str(path) for path in self.root_paths], "workspace_paths": [str(path) for path in self.workspace_paths]},
        )

    def check(self, path: str | Path | None, capability: str) -> SecurityDecision:
        """Compatibility alias for the explicit authorization check."""
        return self.authorize(path, capability=capability)

    @classmethod
    def _canonical_capability(cls, value: str) -> str:
        normalized = str(value).strip().lower().replace("-", "_")
        return cls._CAPABILITY_ALIASES.get(normalized, normalized)

    @staticmethod
    def _paths(values: Sequence[str | Path]) -> tuple[Path, ...]:
        return tuple(Path(value).expanduser().resolve(strict=False) for value in values)

    @staticmethod
    def _resolve(value: str | Path) -> Path:
        return Path(value).expanduser().resolve(strict=False)

    @staticmethod
    def _within(path: Path, root: Path) -> bool:
        return path == root or root in path.parents

    def _deny(self, reason: str, capability: str, path: Path | None, subject: str) -> SecurityDecision:
        return SecurityDecision(
            decision="deny",
            reason=reason,
            policy_version=self.policy_version,
            actor="sandbox-policy",
            subject=subject,
            capability=capability,
            path=str(path) if path is not None else None,
            metadata={"root_paths_checked": [str(item) for item in self.root_paths + self.workspace_paths]},
        )


class SecretRedactor:
    """Redact credentials recursively before values enter logs or ToolResult records."""

    replacement = "[REDACTED]"
    _SENSITIVE_KEY = re.compile(
        r"(?:api[_ -]?key|access[_ -]?key|secret|token|password|credential|authorization|deepseek[_ -]?key)",
        re.IGNORECASE,
    )
    _KEY_VALUE = re.compile(
        r"(?P<prefix>\b(?:api[_ -]?key|access[_ -]?key|secret|token|password|credential|authorization|deepseek[_ -]?key)\b\s*[:=]\s*(?:bearer\s+)?)"
        r"(?P<quote>[\"']?)(?P<value>[^\s,;\"'}]+)(?P=quote)",
        re.IGNORECASE,
    )
    _BEARER = re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=-]{8,}", re.IGNORECASE)
    _KEY_TOKEN = re.compile(r"\b(?:sk-[A-Za-z0-9][A-Za-z0-9_-]{8,}|AIza[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9_]{20,})\b")

    def redact(self, value: Any, *, key: str | None = None) -> Any:
        """Return a recursively redacted copy while preserving common containers."""
        if key is not None and self._SENSITIVE_KEY.search(key):
            return self.replacement
        if isinstance(value, str):
            return self.redact_text(value)
        if isinstance(value, Mapping):
            return {str(name): self.redact(item, key=str(name)) for name, item in value.items()}
        if isinstance(value, list):
            return [self.redact(item) for item in value]
        if isinstance(value, tuple):
            return tuple(self.redact(item) for item in value)
        if isinstance(value, set):
            return {self.redact(item) for item in value}
        if isinstance(value, BaseModel):
            return self.redact(value.model_dump(mode="python"))
        return value

    def redact_text(self, value: str) -> str:
        """Redact both named credential assignments and common key formats."""
        redacted = self._KEY_VALUE.sub(lambda match: f"{match.group('prefix')}{self.replacement}", value)
        redacted = self._BEARER.sub(f"Bearer {self.replacement}", redacted)
        return self._KEY_TOKEN.sub(self.replacement, redacted)

    def redact_tool_result(self, result: BaseModel) -> BaseModel:
        """Rebuild a typed result from redacted data so serialized output is safe."""
        data = self.redact(result.model_dump(mode="python"))
        return type(result).model_validate(data)

    def sanitize_log(self, value: Any) -> Any:
        """Compatibility alias for log/event serializers."""
        return self.redact(value)


__all__ = [
    "PromptInjectionScanner",
    "SandboxPolicy",
    "SecretRedactor",
    "SecurityDecision",
    "SecurityFinding",
]
