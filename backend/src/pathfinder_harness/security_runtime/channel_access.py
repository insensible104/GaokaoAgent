"""Channel allowFrom and pairing lifecycle for a Nanobot-style gateway boundary."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from collections.abc import Callable, Iterable, Mapping
from datetime import UTC, datetime, timedelta
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from .audit import AuditDecision


class PairingStatus(StrEnum):
    """Lifecycle state of a channel identity pairing record."""

    NONE = "none"
    PENDING = "pending"
    APPROVED = "approved"
    REVOKED = "revoked"
    EXPIRED = "expired"


class PairingChallenge(BaseModel):
    """Transient pairing code response; only its hash enters policy state."""

    model_config = ConfigDict(extra="forbid")

    channel: str = Field(min_length=1)
    identity: str = Field(min_length=1)
    code: str = Field(min_length=1)
    expires_at: datetime
    status: PairingStatus = PairingStatus.PENDING
    audit: AuditDecision


class ChannelAuthorization(BaseModel):
    """Typed channel admission decision."""

    model_config = ConfigDict(extra="forbid")

    allowed: bool
    channel: str = Field(min_length=1)
    identity: str = Field(min_length=1)
    status: PairingStatus
    reason: str = Field(min_length=1)
    audit: AuditDecision


class _PairingRecord:
    def __init__(self, *, code: str, expires_at: datetime) -> None:
        self.code_digest = _digest(code)
        self.expires_at = expires_at
        self.status = PairingStatus.PENDING


class ChannelAccessPolicy:
    """Authorize channel identities through allowFrom or expiring pairing."""

    policy_version = "channel-access-runtime-v1"

    def __init__(
        self,
        *,
        allow_from: Mapping[str, Iterable[str]] | None = None,
        now: Callable[[], datetime] | None = None,
        pairing_ttl: timedelta = timedelta(minutes=10),
        audit_metadata: Mapping[str, object] | None = None,
    ) -> None:
        """Configure allowFrom entries and expiring pairing state."""
        self._allow_from = {
            self._normalize(channel): {self._normalize(identity) for identity in identities}
            for channel, identities in (allow_from or {}).items()
        }
        self._now = now or (lambda: datetime.now(UTC))
        self._pairing_ttl = pairing_ttl
        self._records: dict[tuple[str, str], _PairingRecord] = {}
        self._audit_metadata = dict(audit_metadata or {})

    def authorize(self, channel: str, identity: str) -> ChannelAuthorization:
        """Check allowFrom first, then the current pairing state."""
        normalized_channel = self._normalize(channel)
        normalized_identity = self._normalize(identity)
        if self._is_allowlisted(normalized_channel, normalized_identity):
            return self._authorization(
                True,
                normalized_channel,
                normalized_identity,
                PairingStatus.NONE,
                "identity is in allowFrom",
            )
        key = (normalized_channel, normalized_identity)
        record = self._records.get(key)
        if record is None:
            return self._authorization(False, normalized_channel, normalized_identity, PairingStatus.PENDING, "pairing is required")
        self._expire_if_needed(record)
        if record.status == PairingStatus.APPROVED:
            return self._authorization(True, normalized_channel, normalized_identity, record.status, "pairing is approved")
        return self._authorization(False, normalized_channel, normalized_identity, record.status, "channel identity is not approved")

    def request_pairing(self, channel: str, identity: str) -> PairingChallenge:
        """Create a short-lived code and retain only its digest."""
        normalized_channel = self._normalize(channel)
        normalized_identity = self._normalize(identity)
        code = f"{secrets.randbelow(1_000_000):06d}"
        expires_at = self._now() + self._pairing_ttl
        self._records[(normalized_channel, normalized_identity)] = _PairingRecord(code=code, expires_at=expires_at)
        audit = self._audit(
            "review",
            "pairing challenge issued",
            f"{normalized_channel}:{normalized_identity}",
            {"pairing_code": code, "expires_at": expires_at.isoformat(), **self._audit_metadata},
        )
        return PairingChallenge(
            channel=normalized_channel,
            identity=normalized_identity,
            code=code,
            expires_at=expires_at,
            audit=audit,
        )

    def approve_pairing(self, channel: str, identity: str, code: str) -> ChannelAuthorization:
        """Approve only the current unexpired code using constant-time comparison."""
        normalized_channel = self._normalize(channel)
        normalized_identity = self._normalize(identity)
        record = self._records.get((normalized_channel, normalized_identity))
        if record is None:
            return self._authorization(False, normalized_channel, normalized_identity, PairingStatus.PENDING, "pairing code is invalid")
        self._expire_if_needed(record)
        if record.status == PairingStatus.EXPIRED:
            return self._authorization(False, normalized_channel, normalized_identity, PairingStatus.EXPIRED, "pairing code is expired")
        if record.status == PairingStatus.REVOKED:
            return self._authorization(False, normalized_channel, normalized_identity, PairingStatus.REVOKED, "pairing is revoked")
        if not hmac.compare_digest(record.code_digest, _digest(str(code))):
            return self._authorization(False, normalized_channel, normalized_identity, PairingStatus.PENDING, "pairing code is invalid")
        record.status = PairingStatus.APPROVED
        return self._authorization(True, normalized_channel, normalized_identity, PairingStatus.APPROVED, "pairing approved")

    def revoke(self, channel: str, identity: str) -> ChannelAuthorization:
        """Revoke an approval and make future requests fail closed."""
        normalized_channel = self._normalize(channel)
        normalized_identity = self._normalize(identity)
        record = self._records.get((normalized_channel, normalized_identity))
        if record is None:
            record = _PairingRecord(code=secrets.token_urlsafe(18), expires_at=self._now())
            self._records[(normalized_channel, normalized_identity)] = record
        record.status = PairingStatus.REVOKED
        return self._authorization(False, normalized_channel, normalized_identity, PairingStatus.REVOKED, "pairing revoked")

    def _authorization(
        self,
        allowed: bool,
        channel: str,
        identity: str,
        status: PairingStatus,
        reason: str,
    ) -> ChannelAuthorization:
        return ChannelAuthorization(
            allowed=allowed,
            channel=channel,
            identity=identity,
            status=status,
            reason=reason,
            audit=self._audit("allow" if allowed else "deny", reason, f"{channel}:{identity}", self._audit_metadata),
        )

    def _audit(self, decision: str, reason: str, subject: str, metadata: Mapping[str, object]) -> AuditDecision:
        return AuditDecision.create(
            decision=decision,  # type: ignore[arg-type]
            reason=reason,
            subject=subject,
            policy_version=self.policy_version,
            metadata=metadata,
        )

    def _expire_if_needed(self, record: _PairingRecord) -> None:
        if record.status == PairingStatus.PENDING and self._now() >= record.expires_at:
            record.status = PairingStatus.EXPIRED

    def _is_allowlisted(self, channel: str, identity: str) -> bool:
        allowed = self._allow_from.get(channel, set()) | self._allow_from.get("*", set())
        return identity in allowed or "*" in allowed

    @staticmethod
    def _normalize(value: str) -> str:
        return str(value).strip().lower()


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


__all__ = ["ChannelAccessPolicy", "ChannelAuthorization", "PairingChallenge", "PairingStatus"]
