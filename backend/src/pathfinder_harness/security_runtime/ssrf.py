"""Typed SSRF checks with injectable DNS resolution and no network side effects."""

from __future__ import annotations

import ipaddress
import socket
from collections.abc import Callable, Iterable, Sequence
from urllib.parse import SplitResult, urlsplit

from pydantic import BaseModel, ConfigDict, Field

from .audit import AuditDecision

Resolver = Callable[[str], Iterable[str]]
_METADATA_HOSTNAMES = frozenset(
    {
        "metadata.google.internal",
        "metadata.google",
        "instance-data.ec2.internal",
    }
)
_METADATA_NETWORKS = (
    ipaddress.ip_network("169.254.169.254/32"),
    ipaddress.ip_network("169.254.170.2/32"),
    ipaddress.ip_network("fd00:ec2::254/128"),
)


class SSRFDecision(BaseModel):
    """Result of checking one outbound HTTP(S) URL."""

    model_config = ConfigDict(extra="forbid")

    allowed: bool
    reason: str = Field(min_length=1)
    hostname: str | None = None
    resolved_addresses: tuple[str, ...] = ()
    port: int | None = None
    audit: AuditDecision


class SSRFGuard:
    """Resolve and classify destination addresses before an HTTP client runs."""

    policy_version = "ssrf-runtime-v1"

    def __init__(
        self,
        *,
        resolver: Resolver | None = None,
        safe_allowlist: Sequence[str] = (),
        require_allowlist: bool = False,
    ) -> None:
        """Configure DNS resolution and optional destination allowlisting."""
        self._resolver = resolver or self._resolve_dns
        self._allowlist = tuple(self._normalize_allowlist_item(item) for item in safe_allowlist)
        self._require_allowlist = require_allowlist

    def check(self, url: str) -> SSRFDecision:
        """Return a deny decision for unsafe destinations without making a request."""
        parsed = urlsplit(url)
        if parsed.scheme.lower() not in {"http", "https"}:
            return self._decision(False, "URL scheme is not allowed")
        if parsed.username is not None or parsed.password is not None:
            return self._decision(False, "URL contains credentials")
        hostname = self._hostname(parsed)
        if hostname is None:
            return self._decision(False, "URL hostname is missing")
        if hostname in _METADATA_HOSTNAMES:
            return self._decision(False, "hostname is a metadata endpoint", hostname=hostname)
        if self._require_allowlist and not self._allowlisted(hostname, None):
            return self._decision(False, "hostname is not in safe allowlist", hostname=hostname)
        try:
            port = parsed.port
        except ValueError:
            return self._decision(False, "URL port is invalid", hostname=hostname)
        if port is None:
            port = 443 if parsed.scheme.lower() == "https" else 80
        addresses = self._addresses(hostname)
        if not addresses:
            return self._decision(False, "DNS resolution failed", hostname=hostname, port=port)
        for address in addresses:
            ip = self._parse_ip(address)
            if ip is None:
                return self._decision(
                    False,
                    "DNS returned an invalid address",
                    hostname=hostname,
                    addresses=addresses,
                    port=port,
                )
            if self._blocked_ip(ip):
                return self._decision(
                    False,
                    "resolved address is blocked",
                    hostname=hostname,
                    addresses=addresses,
                    port=port,
                )
            if self._require_allowlist and not self._allowlisted(hostname, ip):
                return self._decision(
                    False,
                    "resolved address is not in safe allowlist",
                    hostname=hostname,
                    addresses=addresses,
                    port=port,
                )
        return self._decision(True, "destination passed SSRF policy", hostname=hostname, addresses=addresses, port=port)

    def _decision(
        self,
        allowed: bool,
        reason: str,
        *,
        hostname: str | None = None,
        addresses: tuple[str, ...] = (),
        port: int | None = None,
    ) -> SSRFDecision:
        audit = AuditDecision.create(
            decision="allow" if allowed else "deny",
            reason=reason,
            subject=hostname or "url",
            policy_version=self.policy_version,
            metadata={"hostname": hostname, "resolved_addresses": addresses, "port": port},
        )
        return SSRFDecision(
            allowed=allowed,
            reason=reason,
            hostname=hostname,
            resolved_addresses=addresses,
            port=port,
            audit=audit,
        )

    @staticmethod
    def _resolve_dns(hostname: str) -> Iterable[str]:
        return {
            str(item[4][0])
            for item in socket.getaddrinfo(hostname, None, type=socket.SOCK_STREAM)
        }

    @staticmethod
    def _hostname(parsed: SplitResult) -> str | None:
        try:
            value = parsed.hostname
        except ValueError:
            return None
        if not value:
            return None
        return value.rstrip(".").lower()

    def _addresses(self, hostname: str) -> tuple[str, ...]:
        literal = self._parse_ip(hostname)
        if literal is not None:
            return (str(literal),)
        try:
            values = {str(self._parse_ip(item)) for item in self._resolver(hostname) if self._parse_ip(item) is not None}
        except (OSError, socket.gaierror, ValueError):
            return ()
        return tuple(sorted(values))

    @staticmethod
    def _parse_ip(value: str | ipaddress.IPv4Address | ipaddress.IPv6Address) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
        try:
            return ipaddress.ip_address(value)
        except ValueError:
            return None

    @staticmethod
    def _blocked_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
        mapped = ip.ipv4_mapped if isinstance(ip, ipaddress.IPv6Address) else None
        candidate = mapped or ip
        return bool(
            candidate.is_loopback
            or candidate.is_private
            or candidate.is_link_local
            or candidate.is_unspecified
            or candidate.is_reserved
            or any(candidate in network for network in _METADATA_NETWORKS)
        )

    def _allowlisted(self, hostname: str, ip: ipaddress.IPv4Address | ipaddress.IPv6Address | None) -> bool:
        for item in self._allowlist:
            if isinstance(item, (ipaddress.IPv4Network, ipaddress.IPv6Network)):
                if ip is not None and ip in item:
                    return True
            elif item.startswith("*.") and hostname.endswith(item[1:]):
                return True
            elif hostname == item:
                return True
        return False

    @staticmethod
    def _normalize_allowlist_item(value: str) -> str | ipaddress.IPv4Network | ipaddress.IPv6Network:
        item = str(value).strip().lower()
        try:
            return ipaddress.ip_network(item, strict=False)
        except ValueError:
            return item.rstrip(".")


__all__ = ["Resolver", "SSRFDecision", "SSRFGuard"]
