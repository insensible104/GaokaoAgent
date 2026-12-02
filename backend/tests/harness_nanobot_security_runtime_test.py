from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from pathfinder_harness.security_runtime import (
    ChannelAccessPolicy,
    ChannelAuthorization,
    PairingStatus,
    ProcessSandboxPolicy,
    SSRFGuard,
)


def resolver_for(records: dict[str, list[str]]):
    def resolve(hostname: str) -> list[str]:
        return records[hostname]

    return resolve


def test_ssrf_guard_rejects_private_dns_answers_and_metadata_literals() -> None:
    guard = SSRFGuard(
        resolver=resolver_for(
            {
                "internal.example": ["10.1.2.3"],
                "metadata.example": ["169.254.169.254"],
            }
        )
    )

    assert guard.check("https://internal.example/data").allowed is False
    assert guard.check("https://metadata.example/data").reason == "resolved address is blocked"
    assert guard.check("http://127.0.0.1").allowed is False
    assert guard.check("http://[::1]").allowed is False
    assert guard.check("http://[fd00:ec2::254]").allowed is False


def test_ssrf_guard_rejects_link_local_and_ipv4_mapped_private_ipv6() -> None:
    guard = SSRFGuard()

    assert guard.check("http://169.254.1.2").allowed is False
    assert guard.check("http://[::ffff:10.0.0.8]").allowed is False
    assert guard.check("http://[fe80::1]").allowed is False


def test_ssrf_guard_supports_explicit_safe_allowlist_without_bypassing_ip_safety() -> None:
    guard = SSRFGuard(
        resolver=resolver_for(
            {
                "api.example": ["93.184.216.34"],
                "private.example": ["10.0.0.4"],
            }
        ),
        safe_allowlist=("api.example", "private.example"),
        require_allowlist=True,
    )

    allowed = guard.check("https://api.example/v1")
    not_allowlisted = guard.check("https://other.example/v1")
    still_blocked = guard.check("https://private.example/v1")

    assert allowed.allowed is True
    assert allowed.hostname == "api.example"
    assert not_allowlisted.reason == "hostname is not in safe allowlist"
    assert still_blocked.reason == "resolved address is blocked"


def test_ssrf_guard_rejects_unsupported_or_malformed_urls_without_dns() -> None:
    guard = SSRFGuard(resolver=lambda _: (_ for _ in ()).throw(AssertionError("DNS not expected")))

    assert guard.check("file:///etc/passwd").reason == "URL scheme is not allowed"
    assert guard.check("https://user:password@example.com").reason == "URL contains credentials"
    assert guard.check("not-a-url").reason == "URL scheme is not allowed"


def test_process_sandbox_policy_reports_bwrap_requirement_and_never_executes() -> None:
    policy = ProcessSandboxPolicy(
        executable_probe=lambda _: None,
        require_bwrap=True,
        workspace_root=Path("/workspace"),
    )

    decision = policy.evaluate(("python", "-c", "print(1)"), workspace=Path("/workspace"))

    assert decision.allowed is False
    assert decision.reason == "bwrap is unavailable"
    assert decision.command == ("python", "-c", "print(1)")
    assert decision.audit.metadata.get("executed") is False


def test_process_sandbox_policy_allows_typed_plan_when_bwrap_is_available() -> None:
    policy = ProcessSandboxPolicy(
        executable_probe=lambda name: "/usr/bin/bwrap" if name == "bwrap" else None,
        workspace_root=Path("/workspace"),
        allow_network=False,
    )

    decision = policy.evaluate(("python", "worker.py"), workspace=Path("/workspace"))

    assert decision.allowed is True
    assert decision.bwrap_path == "/usr/bin/bwrap"
    assert decision.network_allowed is False
    assert decision.audit.metadata.get("executed") is False


def test_process_sandbox_policy_denies_network_and_workspace_escape() -> None:
    policy = ProcessSandboxPolicy(
        executable_probe=lambda _: "/usr/bin/bwrap",
        workspace_root=Path("/workspace"),
        allow_network=False,
    )

    assert policy.evaluate(("python", "worker.py"), workspace=Path("/other")).reason == "workspace is outside sandbox root"
    assert policy.evaluate(("python", "worker.py"), workspace=Path("/workspace"), network=True).reason == "network access is denied"
    assert policy.evaluate((), workspace=Path("/workspace")).reason == "command is empty"


def test_channel_access_policy_pairing_lifecycle_and_allow_from() -> None:
    now = datetime(2026, 8, 7, tzinfo=timezone.utc)
    policy = ChannelAccessPolicy(
        allow_from={"telegram": {"alice"}},
        now=lambda: now,
        pairing_ttl=timedelta(minutes=5),
    )

    direct = policy.authorize("telegram", "alice")
    pending = policy.authorize("telegram", "bob")
    challenge = policy.request_pairing("telegram", "bob")
    approved = policy.approve_pairing("telegram", "bob", challenge.code)
    after_approval = policy.authorize("telegram", "bob")
    policy.revoke("telegram", "bob")
    after_revoke = policy.authorize("telegram", "bob")

    assert direct.allowed is True
    assert direct.reason == "identity is in allowFrom"
    assert pending.allowed is False
    assert pending.status == PairingStatus.PENDING
    assert approved.status == PairingStatus.APPROVED
    assert after_approval.allowed is True
    assert after_revoke.allowed is False
    assert after_revoke.status == PairingStatus.REVOKED
    assert challenge.code
    assert challenge.audit.metadata.get("pairing_code") == "[REDACTED]"
    assert "bob" in after_revoke.audit.subject


def test_channel_access_policy_rejects_wrong_code_and_expired_pairing() -> None:
    current = [datetime(2026, 8, 7, tzinfo=timezone.utc)]
    policy = ChannelAccessPolicy(
        now=lambda: current[0],
        pairing_ttl=timedelta(minutes=1),
    )
    challenge = policy.request_pairing("web", "user-1")

    wrong = policy.approve_pairing("web", "user-1", "000000")
    current[0] += timedelta(minutes=2)
    expired = policy.approve_pairing("web", "user-1", challenge.code)

    assert wrong.status == PairingStatus.PENDING
    assert wrong.reason == "pairing code is invalid"
    assert expired.status == PairingStatus.EXPIRED
    assert expired.allowed is False


def test_security_runtime_audits_never_contain_secrets() -> None:
    policy = ChannelAccessPolicy(
        allow_from={"web": {"user-with-sk-token"}},
        audit_metadata={"authorization": "Bearer sk-super-secret-value"},
    )

    decision = policy.authorize("web", "user-with-sk-token")
    serialized = str(decision.audit.model_dump(mode="json"))

    assert "sk-super-secret-value" not in serialized
    assert "'[REDACTED]'" in serialized
    assert "user-with-sk-token" in decision.audit.subject


def test_channel_access_returns_typed_authorization() -> None:
    decision = ChannelAccessPolicy().authorize("web", "anonymous")

    assert isinstance(decision, ChannelAuthorization)
    assert decision.allowed is False
    assert decision.status == PairingStatus.PENDING
