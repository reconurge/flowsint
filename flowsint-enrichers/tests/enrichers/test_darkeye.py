from unittest.mock import Mock

import pytest

from flowsint_enrichers import ENRICHER_REGISTRY
from flowsint_enrichers.domain.to_darkeye import DomainToDarkEyeEnricher
from flowsint_enrichers.email.to_darkeye import EmailToDarkEyeEnricher
from flowsint_types import Breach, Domain, Email

HIBR_EMAIL_URL = "https://haveibeenransom.com/api/metadata/email/alice%40example.com"
HIBR_DOMAIN_URL = "https://haveibeenransom.com/api/metadata/domain/example.com"
BH_URL = "https://breach.house/api/v1/search"

KEYS = {
    "DARKEYE_HIBR_API_KEY": "hibr-test-key",
    "DARKEYE_BREACHHOUSE_API_KEY": "bh-test-key",
}

HIBR_EMAIL_PAGE = {
    "sources": [
        {
            "id_source": "101",
            "post_title": "Example Corp",
            "website": "https://www.example.com",
            "group_name": "akira",
            "country": "US",
            "discovered": "2026-01-15 10:00:00",
            "leak_type": "ransomware_leak",
            "password": "hunter2",
        },
        {
            "id_source": "102",
            "name": "Example forum",
            "discovered": "2025-06-01",
            "leak_type": "traditional_breach",
        },
        {"id_source": "103", "post_title": "Combo list", "leak_type": "combo"},
    ],
    "pagination": {"has_next": False},
}

BH_EMAIL_SEARCH = {
    "ransomware": {
        "total": 1,
        "results": [
            {
                "id": "r1",
                "post_title": "Files of alice@example.com published",
                "website": "example.com",
                "group_name": "lockbit",
                "discovered": "2026-02-01T08:00:00Z",
            }
        ],
    },
    "breaches": [
        {"id": "b1", "name": "Shop breach", "description": "alice@example.com"},
        {"id": "b2", "name": "Other breach", "description": "xalice@example.com"},
        {"id": "b3", "name": "Third breach", "description": "alice@example.com.au"},
    ],
    "leads": [],
    "stealers": [
        {
            "id": "s1",
            "name": "Stealer log",
            "meta_description": "alice@example.com",
            "password": "hunter2",
        }
    ],
}


class _Response:
    def __init__(self, status_code, payload):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class _FakeHttp:
    """Stands in for requests.Session; answers by URL and records every call."""

    def __init__(self, routes):
        self.routes = routes
        self.calls = []
        self.trust_env_values = []

    def session(self):
        http = self

        class _Session:
            trust_env = True

            def get(self, url, params=None, headers=None, timeout=None, **kwargs):
                http.trust_env_values.append(self.trust_env)
                http.calls.append(
                    {"url": url, "params": params, "headers": headers, **kwargs}
                )
                answer = http.routes.get(url, (404, {}))
                if callable(answer):
                    answer = answer(url, params)
                return _Response(*answer)

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        return _Session()

    def urls(self):
        return [call["url"] for call in self.calls]


@pytest.fixture
def http(monkeypatch):
    fake = _FakeHttp({})
    monkeypatch.setattr("tools.breaches.darkeye.requests.Session", fake.session)
    return fake


@pytest.fixture
def logs(monkeypatch):
    recorded = []

    class _Logger:
        @staticmethod
        def _add(level, message):
            recorded.append((level, message["message"]))

        info = staticmethod(lambda sketch_id, message: _Logger._add("info", message))
        warn = staticmethod(lambda sketch_id, message: _Logger._add("warn", message))
        error = staticmethod(lambda sketch_id, message: _Logger._add("error", message))

    monkeypatch.setattr("flowsint_enrichers.darkeye.Logger", _Logger)
    return recorded


@pytest.fixture(autouse=True)
def no_env_keys(monkeypatch):
    for name in KEYS:
        monkeypatch.delenv(name, raising=False)


def _email_enricher(**params):
    return EmailToDarkEyeEnricher(sketch_id="s", scan_id="t", params=params)


def _domain_enricher(**params):
    return DomainToDarkEyeEnricher(sketch_id="s", scan_id="t", params=params)


# ---------------------------------------------------------------------------
# Registry wiring
# ---------------------------------------------------------------------------
def test_darkeye_enrichers_are_registered():
    for name in ("email_to_darkeye", "domain_to_darkeye"):
        assert ENRICHER_REGISTRY.get_enricher(name, "123", "123").name() == name


def test_darkeye_metadata():
    assert EmailToDarkEyeEnricher.category() == "Email"
    assert EmailToDarkEyeEnricher.key() == "email"
    assert EmailToDarkEyeEnricher.input_schema()["type"] == "Email"
    assert EmailToDarkEyeEnricher.output_schema()["type"] == "Breach"
    assert DomainToDarkEyeEnricher.category() == "Domain"
    assert DomainToDarkEyeEnricher.key() == "domain"
    assert DomainToDarkEyeEnricher.input_schema()["type"] == "Domain"
    assert DomainToDarkEyeEnricher.output_schema()["type"] == "Breach"
    params = {p["name"]: p for p in EmailToDarkEyeEnricher.get_params_schema()}
    assert params["DARKEYE_HIBR_API_KEY"]["type"] == "vaultSecret"
    assert params["DARKEYE_BREACHHOUSE_API_KEY"]["type"] == "vaultSecret"
    assert not any(p["required"] for p in params.values())
    assert not EmailToDarkEyeEnricher.required_params()


@pytest.mark.asyncio
async def test_keys_are_resolved_from_the_vault():
    vault = Mock()
    vault.get_secret = Mock(side_effect=lambda name: KEYS.get(name))
    enricher = EmailToDarkEyeEnricher(
        sketch_id="s", scan_id="t", vault=vault, params={}
    )

    await enricher.async_init()

    assert enricher.get_secret("DARKEYE_HIBR_API_KEY") == "hibr-test-key"
    assert enricher.get_secret("DARKEYE_BREACHHOUSE_API_KEY") == "bh-test-key"
    assert enricher.get_params()["MAX_PAGES"] == "5"


# ---------------------------------------------------------------------------
# scan()
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_email_scan_returns_one_breach_per_record_with_product_and_category(
    http, logs
):
    http.routes = {
        HIBR_EMAIL_URL: (200, HIBR_EMAIL_PAGE),
        BH_URL: (200, BH_EMAIL_SEARCH),
    }

    results = await _email_enricher(**KEYS).scan([Email(email="alice@example.com")])

    assert all(isinstance(breach, Breach) for breach in results)
    assert [(b.breach["product"], b.breach["category"]) for b in results] == [
        ("HaveIBeenRansom", "ransomware"),
        ("HaveIBeenRansom", "breach"),
        ("HaveIBeenRansom", "leak"),
        ("Breach House", "ransomware"),
        ("Breach House", "breach"),
        ("Breach House", "stealer"),
    ]
    first = results[0]
    assert first.name == "HaveIBeenRansom:ransomware:101"
    assert first.nodeLabel == "Example Corp"
    assert first.domain == "www.example.com"
    assert first.breachdate == "2026-01-15"
    assert first.breach["provider"] == "DarkEye"
    assert first.breach["group"] == "akira"
    assert [b.isstealerlog for b in results] == [False] * 5 + [True]
    # Breach House is free-text search: only records about this exact address stay.
    assert [b.breach["id"] for b in results[3:]] == ["r1", "b1", "s1"]
    # Listing metadata only: no password field is ever copied.
    assert "hunter2" not in str([b.model_dump() for b in results])
    assert not [entry for entry in logs if entry[0] == "error"]


@pytest.mark.asyncio
async def test_each_key_only_goes_to_its_own_host(http, logs):
    http.routes = {
        HIBR_EMAIL_URL: (200, HIBR_EMAIL_PAGE),
        BH_URL: (200, BH_EMAIL_SEARCH),
    }

    await _email_enricher(**KEYS).scan([Email(email="alice@example.com")])

    assert http.urls() == [HIBR_EMAIL_URL, BH_URL]
    hibr, bh = http.calls
    assert hibr["headers"]["Authorization"] == "Bearer hibr-test-key"
    assert bh["headers"]["Authorization"] == "Bearer bh-test-key"
    assert bh["params"] == {"q": "alice@example.com", "limit": 25}
    assert all(call["allow_redirects"] is False for call in http.calls)
    assert http.trust_env_values == [False, False]
    assert not any("stealer" in url for url in http.urls())


@pytest.mark.asyncio
async def test_one_product_failing_keeps_the_other_products_records(http, logs):
    http.routes = {HIBR_EMAIL_URL: (500, {}), BH_URL: (200, BH_EMAIL_SEARCH)}

    results = await _email_enricher(**KEYS).scan([Email(email="alice@example.com")])

    assert [b.breach["id"] for b in results] == ["r1", "b1", "s1"]
    errors = [message for level, message in logs if level == "error"]
    assert errors == [
        "(DarkEye) HaveIBeenRansom failed for 'alice@example.com': HTTP 500"
    ]


@pytest.mark.asyncio
async def test_unexpected_response_is_an_error_not_an_empty_result(http, logs):
    http.routes = {
        HIBR_EMAIL_URL: (200, {"success": False}),
        BH_URL: (200, ValueError("not json")),
    }

    results = await _email_enricher(**KEYS).scan([Email(email="alice@example.com")])

    assert results == []
    errors = [message for level, message in logs if level == "error"]
    assert errors == [
        "(DarkEye) HaveIBeenRansom failed for 'alice@example.com': unexpected response",
        "(DarkEye) Breach House failed for 'alice@example.com': invalid JSON response",
    ]
    assert not [entry for entry in logs if entry[0] == "info"]


@pytest.mark.asyncio
async def test_product_without_a_key_is_not_queried(http, logs):
    http.routes = {BH_URL: (200, BH_EMAIL_SEARCH)}

    results = await _email_enricher(DARKEYE_BREACHHOUSE_API_KEY="bh-test-key").scan(
        [Email(email="alice@example.com")]
    )

    assert http.urls() == [BH_URL]
    assert {b.breach["product"] for b in results} == {"Breach House"}


@pytest.mark.asyncio
async def test_no_key_sends_nothing(http, logs):
    results = await _email_enricher().scan([Email(email="alice@example.com")])

    assert results == []
    assert http.calls == []
    assert logs == [
        (
            "error",
            "(DarkEye) No API key set. Add DARKEYE_HIBR_API_KEY, DARKEYE_BREACHHOUSE_API_KEY or both to the vault.",
        )
    ]


@pytest.mark.asyncio
async def test_invalid_limit_sends_nothing(http, logs):
    results = await _email_enricher(MAX_PAGES="50", **KEYS).scan(
        [Email(email="alice@example.com")]
    )

    assert results == []
    assert http.calls == []
    assert logs[0][0] == "error" and "MAX_PAGES" in logs[0][1]


@pytest.mark.asyncio
async def test_domain_scan_pages_hibr_and_filters_breach_house(http, logs):
    def hibr_page(url, params):
        page = 1 if url == HIBR_DOMAIN_URL else int(url.rsplit("/", 1)[1])
        return 200, {
            "results": [{"victim_id": f"v{page}", "post_title": f"Example {page}"}],
            "has_next": page < 2,
        }

    http.routes = {
        HIBR_DOMAIN_URL: hibr_page,
        HIBR_DOMAIN_URL + "/2": hibr_page,
        BH_URL: (
            200,
            {
                "ransomware": [
                    {
                        "id": "r1",
                        "post_title": "Example",
                        "website": "mail.example.com",
                    },
                    {"id": "r2", "post_title": "Other", "website": "example.com.au"},
                ],
                "breaches": [{"id": "b1", "name": "example.com customer list"}],
                "leads": [{"id": "l1", "name": "Access to example.com VPN"}],
                "stealers": [{"id": "s1", "name": "notexample.com"}],
            },
        ),
    }

    results = await _domain_enricher(**KEYS).scan([Domain(domain="example.com")])

    assert http.urls() == [HIBR_DOMAIN_URL, HIBR_DOMAIN_URL + "/2", BH_URL]
    assert http.calls[2]["params"] == {"q": "example.com", "limit": 25}
    assert [(b.breach["product"], b.breach["id"]) for b in results] == [
        ("HaveIBeenRansom", "v1"),
        ("HaveIBeenRansom", "v2"),
        ("Breach House", "r1"),
        ("Breach House", "b1"),
        ("Breach House", "l1"),
    ]
    assert results[-1].breach["category"] == "leads"
    assert not [entry for entry in logs if entry[0] in ("error", "warn")]


@pytest.mark.asyncio
async def test_hibr_pages_are_capped_and_truncation_is_reported(http, logs):
    always_more = (
        200,
        {"sources": [{"id_source": "1", "name": "x"}], "has_next": True},
    )
    http.routes = {HIBR_DOMAIN_URL: always_more}
    for page in range(2, 30):
        http.routes[f"{HIBR_DOMAIN_URL}/{page}"] = always_more

    results = await _domain_enricher(
        MAX_PAGES="3", DARKEYE_HIBR_API_KEY="hibr-test-key"
    ).scan([Domain(domain="example.com")])

    assert len(http.calls) == 3
    assert len(results) == 1  # same id on every page
    assert [level for level, _ in logs] == ["warn"]


@pytest.mark.asyncio
async def test_no_records_is_logged_as_info(http, logs):
    http.routes = {
        HIBR_DOMAIN_URL: (200, {"sources": [], "pagination": {"has_next": False}}),
    }

    results = await _domain_enricher(DARKEYE_HIBR_API_KEY="hibr-test-key").scan(
        [Domain(domain="example.com")]
    )

    assert results == []
    assert logs == [
        ("info", "(DarkEye) No records for 'example.com' in HaveIBeenRansom.")
    ]


# ---------------------------------------------------------------------------
# postprocess()
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_postprocess_links_each_input_to_its_breaches(http, logs):
    http.routes = {BH_URL: (200, BH_EMAIL_SEARCH)}
    graph = Mock()
    enricher = EmailToDarkEyeEnricher(
        sketch_id="s",
        scan_id="t",
        params={"DARKEYE_BREACHHOUSE_API_KEY": "bh-test-key"},
        graph_service=graph,
    )
    email = Email(email="alice@example.com")

    results = await enricher.scan([email])
    enricher.postprocess(results, [email])

    links = [call.kwargs for call in graph.create_relationship.call_args_list]
    assert [link["rel_label"] for link in links] == ["FOUND_IN_BREACH"] * 3
    assert all(link["from_obj"] == email for link in links)
    assert [link["to_obj"] for link in links] == results
