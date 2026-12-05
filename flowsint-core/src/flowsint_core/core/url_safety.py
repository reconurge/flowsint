"""Outbound URL validation (SSRF protection)."""

import ipaddress
import os
import socket
from typing import Any
from urllib.parse import urlparse

import idna
import requests
from requests.adapters import HTTPAdapter


class SSRFError(requests.RequestException):
    """Raised when a URL targets a destination that is not publicly routable."""


def is_ip_blocked(ip_str: str) -> bool:
    """Check whether an IP address is anything other than publicly routable."""
    try:
        ip = ipaddress.ip_address(ip_str.split("%")[0])
    except ValueError:
        return False
    ip = getattr(ip, "ipv4_mapped", None) or ip
    return not ip.is_global or ip.is_multicast


def validate_url_safe(url: str) -> None:
    """Resolve the URL's host and refuse it unless every address is public.

    Entries of SSRF_ALLOWED_PRIVATE_HOSTS (comma-separated "host" or
    "host:port", exact match) skip the check, for operators who call their
    own internal services.

    Raises:
        SSRFError: If the URL is malformed, unresolvable or not public
    """
    # HTTP clients disagree on where a backslash ends the host.
    if "\\" in url:
        raise SSRFError("Blocked URL: backslash in URL")
    try:
        parsed = urlparse(url)
        hostname = parsed.hostname
        port = parsed.port or {"http": 80, "https": 443}.get(parsed.scheme)
    except ValueError as e:
        raise SSRFError("Blocked URL: invalid URL") from e

    if not hostname:
        raise SSRFError("Blocked URL: no hostname")
    if parsed.scheme not in ("http", "https"):
        raise SSRFError(f"Blocked URL scheme: {parsed.scheme}")
    if not hostname.isascii():
        # Check the name HTTP clients connect to: they encode with IDNA 2008,
        # the socket module with IDNA 2003, and the two can differ.
        try:
            hostname = idna.encode(hostname, uts46=True).decode("ascii")
        except idna.IDNAError as e:
            raise SSRFError("Blocked URL: invalid hostname") from e

    allowed = {
        e.strip().lower()
        for e in os.getenv("SSRF_ALLOWED_PRIVATE_HOSTS", "").split(",")
    }
    if hostname in allowed or f"{hostname}:{port}" in allowed:
        return

    refused = SSRFError(
        f"Blocked destination: {hostname} is not publicly reachable. "
        "Internal hosts must be listed in SSRF_ALLOWED_PRIVATE_HOSTS."
    )
    try:
        addresses = socket.getaddrinfo(hostname, None, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError) as e:
        raise refused from e
    if any(is_ip_blocked(str(sockaddr[0])) for *_, sockaddr in addresses):
        raise refused


class _GuardedAdapter(HTTPAdapter):
    """Validates every request it sends, redirect hops included."""

    def send(
        self, request: requests.PreparedRequest, *args: Any, **kwargs: Any
    ) -> requests.Response:
        validate_url_safe(request.url or "")
        return super().send(request, *args, **kwargs)


def safe_session() -> requests.Session:
    """A requests session that refuses non-public destinations, redirects included."""
    session = requests.Session()
    adapter = _GuardedAdapter()
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    return session


def safe_get(url: str, **kwargs: Any) -> requests.Response:
    """requests.get through a safe_session()."""
    with safe_session() as session:
        return session.get(url, **kwargs)
