"""Enrichers must not reach an internal server named by an entity or a parameter."""

import http.server
import threading
from unittest.mock import MagicMock

import pytest

from flowsint_core.core.url_safety import SSRFError
from flowsint_enrichers.crypto.to_nfts import CryptoWalletAddressToNFTs
from flowsint_enrichers.crypto.to_transactions import CryptoWalletAddressToTransactions
from flowsint_enrichers.domain.to_website import DomainToWebsiteEnricher
from flowsint_enrichers.email.to_leaks import EmailToBreachesEnricher
from flowsint_enrichers.n8n.connector import N8nConnector
from flowsint_enrichers.website.to_text import WebsiteToText
from flowsint_types.domain import Domain
from flowsint_types.email import Email
from flowsint_types.website import Website


@pytest.fixture(autouse=True)
def silent_logger(monkeypatch):
    """The connector binds Logger at import, which the global fixture cannot replace."""
    monkeypatch.setattr("flowsint_enrichers.n8n.connector.Logger", MagicMock())


@pytest.fixture
def internal_server():
    hits = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def _reply(self):
            hits.append(self.path)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"secret": "internal"}')

        do_GET = do_POST = _reply

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server.server_port, hits
    server.shutdown()


URL_PARAMS = [
    (N8nConnector, "webhook_url"),
    (EmailToBreachesEnricher, "HIBP_API_URL"),
    (CryptoWalletAddressToTransactions, "ETHERSCAN_API_URL"),
    (CryptoWalletAddressToNFTs, "ETHERSCAN_API_URL"),
]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "enricher, param", URL_PARAMS, ids=lambda x: getattr(x, "__name__", x)
)
async def test_url_parameters_cannot_target_internal_hosts(
    internal_server, enricher, param
):
    port, hits = internal_server
    instance = enricher(
        sketch_id="s", scan_id="s", params={param: f"http://127.0.0.1:{port}/api"}
    )

    with pytest.raises(SSRFError):
        await instance.async_init()
    assert hits == []


@pytest.mark.asyncio
async def test_url_parameter_redirect_to_internal_host_is_refused(
    internal_server, monkeypatch
):
    port, hits = internal_server

    class Redirector(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{port}/stolen")
            self.end_headers()

        def log_message(self, *args):
            pass

    redirector = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Redirector)
    threading.Thread(target=redirector.serve_forever, daemon=True).start()
    monkeypatch.setenv("SSRF_ALLOWED_PRIVATE_HOSTS", "localhost")
    hibp = EmailToBreachesEnricher(
        sketch_id="s",
        scan_id="s",
        params={"HIBP_API_URL": f"http://localhost:{redirector.server_port}/api/"},
    )
    monkeypatch.setattr("flowsint_enrichers.email.to_leaks.Logger", MagicMock())

    await hibp.async_init()
    await hibp.scan([Email(email="someone@example.com")])
    redirector.shutdown()

    assert hits == []


@pytest.mark.asyncio
async def test_n8n_reaches_explicitly_allowed_private_host(
    internal_server, monkeypatch
):
    port, hits = internal_server
    monkeypatch.setenv("SSRF_ALLOWED_PRIVATE_HOSTS", "127.0.0.1")
    connector = N8nConnector(
        sketch_id="s",
        scan_id="s",
        params={"webhook_url": f"http://127.0.0.1:{port}/hook"},
    )
    await connector.async_init()
    assert await connector.scan(["value"]) == {"secret": "internal"}
    assert hits == ["/hook"]


@pytest.mark.asyncio
async def test_website_to_text_does_not_read_internal_page(internal_server):
    port, hits = internal_server
    enricher = WebsiteToText(sketch_id="s", scan_id="s")
    results = await enricher.scan([Website(url=f"http://127.0.0.1:{port}/admin")])
    assert results == []
    assert hits == []


@pytest.mark.asyncio
async def test_to_website_falls_back_to_http_when_https_is_refused(monkeypatch):
    def fake_get(url, **kwargs):
        if url.startswith("https://"):
            raise SSRFError("Blocked destination")
        return MagicMock(status_code=200, headers={}, text="<title>t</title>")

    monkeypatch.setattr("flowsint_enrichers.domain.to_website.safe_get", fake_get)
    monkeypatch.setattr("flowsint_enrichers.domain.to_website.Logger", MagicMock())

    [website] = await DomainToWebsiteEnricher(sketch_id="s", scan_id="s").scan(
        [Domain(domain="example.com")]
    )

    assert str(website.url) == "http://example.com/"
    assert website.active is True
