"""The SSRF guard must judge where a URL resolves, not how its host is spelled."""

import contextlib
import http.server
import socket
import threading
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import pytest
import requests

from flowsint_core.core.url_safety import SSRFError, safe_get, validate_url_safe


def resolves_to(*addresses):
    return patch(
        "flowsint_core.core.url_safety.socket.getaddrinfo",
        return_value=[
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", (a, 0)) for a in addresses
        ],
    )


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/",
        "http://127.1/",
        "http://2130706433/",
        "http://0x7f.1/",
        "http://[::ffff:127.0.0.1]/",
        "http://[::ffff:169.254.169.254]/",
        "http://[::1]/",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.1/",
        "http://100.100.100.200/",
        "http://224.0.0.1/",
        "file:///etc/passwd",
        "/just/a/path",
    ],
)
def test_blocks_internal_destinations(url):
    with pytest.raises(SSRFError):
        validate_url_safe(url)


@pytest.mark.parametrize(
    "host, address",
    [("127.0.0.1.nip.io", "127.0.0.1"), ("neo4j", "172.18.0.3"), ("redis", "10.0.0.5")],
)
def test_blocks_names_resolving_to_internal_addresses(host, address):
    with resolves_to(address), pytest.raises(SSRFError):
        validate_url_safe(f"http://{host}:7474/")


def test_blocks_when_any_resolved_address_is_internal():
    with resolves_to("93.184.216.34", "127.0.0.1"), pytest.raises(SSRFError):
        validate_url_safe("http://mixed.example/")


def test_blocks_unresolvable_host():
    with (
        patch(
            "flowsint_core.core.url_safety.socket.getaddrinfo",
            side_effect=socket.gaierror,
        ),
        pytest.raises(SSRFError),
    ):
        validate_url_safe("http://does-not-resolve.example/")


def test_allows_public_destination():
    with resolves_to("93.184.216.34"):
        assert validate_url_safe("https://example.com/") is None
    assert validate_url_safe("http://8.8.8.8/") is None


def dns(table):
    def getaddrinfo(host, *args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (table[host], 0))]

    return patch("flowsint_core.core.url_safety.socket.getaddrinfo", getaddrinfo)


def test_checks_the_name_http_clients_connect_to():
    # IDNA 2003 (socket) spells faß as fass; httpx, aiohttp and requests use IDNA 2008.
    table = {"fass.example": "93.184.216.34", "xn--fa-hia.example": "127.0.0.1"}
    assert httpx.URL("http://faß.example/").raw_host == b"xn--fa-hia.example"
    with dns(table), pytest.raises(SSRFError):
        validate_url_safe("http://faß.example/")


def test_allows_public_international_domain():
    with dns({"xn--fa-hia.example": "93.184.216.34"}):
        assert validate_url_safe("http://faß.example/") is None


@pytest.fixture
def servers(monkeypatch):
    """An allowlisted redirector and an internal server on loopback.

    The redirector stands in for a public site: it is reached as the
    allowlisted name localhost, while the internal server is only reachable
    as 127.0.0.1, which stays forbidden.
    """
    hits = []

    class Internal(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"secret")

        def log_message(self, *args):
            pass

    internal = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Internal)
    internal_port = internal.server_port
    routes = {}

    class Redirector(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            status, headers, body = routes[self.path.split("?")[0]](self)
            self.send_response(status)
            for name, value in headers:
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    redirector = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Redirector)
    base = f"http://localhost:{redirector.server_port}"
    for server in (internal, redirector):
        threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("SSRF_ALLOWED_PRIVATE_HOSTS", "localhost")

    def getaddrinfo(host, *args, **kwargs):
        if host == "decoy.invalid":
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))]
        return socket.getaddrinfo(host, *args, **kwargs)

    # Only the guard believes decoy.invalid is public; real connections to it fail.
    monkeypatch.setattr(
        "flowsint_core.core.url_safety.socket",
        SimpleNamespace(getaddrinfo=getaddrinfo, SOCK_STREAM=socket.SOCK_STREAM),
    )
    yield base, internal_port, routes, hits
    internal.shutdown()
    redirector.shutdown()


def redirect(location, *headers):
    return lambda _: (302, [("Location", location), *headers], b"")


@pytest.mark.parametrize(
    "location",
    [
        "http://127.0.0.1:{port}/secret",
        "http://127.0.0.1:{port}\\@decoy.invalid/../secret",
        "//127.0.0.1:{port}\\@decoy.invalid/../secret",
    ],
    ids=["plain", "backslash", "scheme-relative-backslash"],
)
def test_safe_get_refuses_redirect_to_internal_server(servers, location):
    base, internal_port, routes, hits = servers
    routes["/start"] = redirect(location.format(port=internal_port))

    with contextlib.suppress(requests.RequestException):
        safe_get(f"{base}/start", timeout=5)
    assert hits == []


def test_safe_get_follows_long_redirect_chains_with_cookies(servers):
    base, _, routes, _ = servers
    for hop in range(8):
        routes[f"/hop{hop}"] = redirect(f"/hop{hop + 1}")
    routes["/hop8"] = redirect("/home", ("Set-Cookie", "seen=1; Path=/"))
    routes["/home"] = lambda req: (
        (200, [], b"welcome")
        if "seen=1" in (req.headers.get("Cookie") or "")
        else (302, [("Location", "/hop8")], b"")
    )

    assert safe_get(f"{base}/hop0", timeout=5).text == "welcome"


def test_blocked_destination_is_a_requests_error():
    with pytest.raises(requests.RequestException):
        safe_get("http://127.0.0.1/", timeout=5)


def test_allowlisted_private_host_is_reachable(monkeypatch):
    monkeypatch.setenv("SSRF_ALLOWED_PRIVATE_HOSTS", "n8n, API.internal")
    with resolves_to("172.18.0.9"):
        validate_url_safe("http://n8n:5678/webhook/x")
        validate_url_safe("https://api.internal/v1")


def test_allowlist_does_not_open_other_private_hosts(monkeypatch):
    monkeypatch.setenv("SSRF_ALLOWED_PRIVATE_HOSTS", "n8n")
    with resolves_to("172.18.0.3"), pytest.raises(SSRFError):
        validate_url_safe("http://neo4j:7474/")
    with pytest.raises(SSRFError):
        validate_url_safe("http://127.0.0.1/")


def test_allowlist_entry_with_port_opens_only_that_port(monkeypatch):
    monkeypatch.setenv("SSRF_ALLOWED_PRIVATE_HOSTS", "n8n:5678")
    with resolves_to("172.18.0.9"):
        validate_url_safe("http://n8n:5678/webhook/x")
        with pytest.raises(SSRFError):
            validate_url_safe("http://n8n:8080/")


def test_refusal_does_not_reveal_internal_addresses():
    with resolves_to("172.18.0.3"), pytest.raises(SSRFError) as refused:
        validate_url_safe("http://neo4j:7474/")
    assert "172.18" not in str(refused.value)
    assert "SSRF_ALLOWED_PRIVATE_HOSTS" in str(refused.value)
