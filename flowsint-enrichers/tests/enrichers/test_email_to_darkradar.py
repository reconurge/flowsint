import asyncio

from flowsint_enrichers import ENRICHER_REGISTRY
from flowsint_enrichers.email import to_darkradar
from flowsint_enrichers.email.to_darkradar import EmailToDarkRadar
from flowsint_types import Email


class _Resp:
    def __init__(self, status_code, body):
        self.status_code = status_code
        self._body = body

    def json(self):
        return self._body


FOUND = {
    "success": True,
    "data": {
        "found": True,
        "lastSeen": "2026-11",
        "services": "100-999",
        "stealerFamily": "LUMMAC",
        "source": {"name": "Dark Radar", "details": "https://darkradar.com/register"},
    },
}


def _silence_logger(monkeypatch):
    monkeypatch.setattr(to_darkradar.Logger, "error", lambda *a, **k: None)
    monkeypatch.setattr(to_darkradar.Logger, "info", lambda *a, **k: None)


def test_email_to_darkradar_is_registered():
    enricher = ENRICHER_REGISTRY.get_enricher("email_to_breach_darkradar", "123", "123")
    assert enricher.name() == "email_to_breach_darkradar"
    assert EmailToDarkRadar.category() == "Email"
    assert EmailToDarkRadar.input_schema()["type"] == "Email"


def test_scan_found_returns_breach(monkeypatch):
    _silence_logger(monkeypatch)
    calls = {}

    def fake_get(url, params=None, headers=None, timeout=None):
        calls["params"] = params
        return _Resp(200, FOUND)

    monkeypatch.setattr(to_darkradar.requests, "get", fake_get)
    results = asyncio.run(EmailToDarkRadar().scan([Email(email="john@example.com")]))
    assert calls["params"] == {"searchType": "email", "searchValue": "john@example.com"}
    assert len(results) == 1
    email, breach = results[0]
    assert email == "john@example.com"
    assert breach.name == "Dark Radar infostealer log (LUMMAC)"
    assert breach.breachdate == "2026-11"
    assert "100-999" in breach.description


def test_scan_not_found_returns_nothing(monkeypatch):
    _silence_logger(monkeypatch)
    monkeypatch.setattr(
        to_darkradar.requests,
        "get",
        lambda *a, **k: _Resp(200, {"success": True, "data": {"found": False}}),
    )
    assert (
        asyncio.run(EmailToDarkRadar().scan([Email(email="nobody@example.com")])) == []
    )


def test_scan_rate_limited_returns_nothing(monkeypatch):
    _silence_logger(monkeypatch)
    monkeypatch.setattr(
        to_darkradar.requests, "get", lambda *a, **k: _Resp(429, {"success": False})
    )
    assert asyncio.run(EmailToDarkRadar().scan([Email(email="john@example.com")])) == []
