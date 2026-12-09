"""AUTH_PROXY_HEADER: the reverse proxy signs users in through a header."""

import pytest

from flowsint_core.core.auth import create_access_token
from flowsint_core.core.models import Profile

HEADER = "X-Forwarded-Email"


@pytest.fixture
def proxy(monkeypatch):
    monkeypatch.setenv("AUTH_PROXY_HEADER", HEADER)
    monkeypatch.setenv("AUTH_PROXY_LOGOUT_URL", "/logout")


def test_config_reports_password_mode_by_default(client):
    res = client.get("/api/auth/config")
    assert res.json() == {"mode": "password", "logout_url": None}


def test_config_reports_proxy_mode(client, proxy):
    res = client.get("/api/auth/config")
    assert res.json() == {"mode": "proxy", "logout_url": "/logout"}


def test_missing_header_is_401(client, proxy):
    assert client.get("/api/auth/me").status_code == 401


def test_bearer_token_is_ignored(client, proxy, db_session):
    db_session.add(Profile(email="user@example.com", hashed_password="x"))
    db_session.commit()
    token = create_access_token({"sub": "user@example.com"})
    res = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 401


def test_first_request_creates_the_profile_and_the_next_reuses_it(
    client, proxy, db_session
):
    first = client.get("/api/auth/me", headers={HEADER: "new@example.com"})
    second = client.get("/api/auth/me", headers={HEADER: "new@example.com"})
    assert first.status_code == 200
    assert second.json()["id"] == first.json()["id"]
    assert db_session.query(Profile).filter_by(email="new@example.com").count() == 1


def test_existing_profile_is_reused(client, proxy, db_session):
    profile = Profile(email="old@example.com", hashed_password="x")
    db_session.add(profile)
    db_session.commit()
    res = client.get("/api/auth/me", headers={HEADER: "old@example.com"})
    assert res.json()["id"] == str(profile.id)


@pytest.mark.parametrize("path", ["/api/auth/token", "/api/auth/register"])
def test_password_routes_are_closed(client, proxy, path):
    assert client.post(path).status_code == 404


def test_untrusted_peer_is_refused(client, proxy, monkeypatch):
    monkeypatch.setenv("AUTH_PROXY_TRUSTED_NETWORKS", "10.0.0.0/8")
    res = client.get("/api/auth/me", headers={HEADER: "user@example.com"})
    assert res.status_code == 403


def test_trusted_peer_is_accepted(proxy, monkeypatch, db_session):
    from fastapi.testclient import TestClient

    from app.main import app
    from flowsint_core.core.postgre_db import get_db

    monkeypatch.setenv("AUTH_PROXY_TRUSTED_NETWORKS", "10.0.0.0/8, 192.0.2.0/24")
    app.dependency_overrides[get_db] = lambda: db_session
    try:
        client = TestClient(app, client=("192.0.2.7", 50000))
        res = client.get("/api/auth/me", headers={HEADER: "user@example.com"})
    finally:
        app.dependency_overrides.clear()
    assert res.status_code == 200


@pytest.mark.parametrize(
    "headers, status",
    [
        ({"Sec-Fetch-Site": "same-origin"}, 200),
        ({"Sec-Fetch-Site": "cross-site"}, 403),
        ({"Sec-Fetch-Site": "same-site"}, 403),
        ({"Origin": "http://testserver"}, 200),
        ({"Origin": "http://testserver:5173"}, 200),
        ({"Origin": "https://evil.example"}, 403),
        ({}, 200),
    ],
)
def test_unsafe_methods_refuse_cross_site_requests(client, proxy, headers, status):
    res = client.put(
        "/api/auth/me",
        json={"first_name": "Ada"},
        headers={HEADER: "user@example.com", **headers},
    )
    assert res.status_code == status
