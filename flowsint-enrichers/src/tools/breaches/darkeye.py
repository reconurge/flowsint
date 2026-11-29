import json
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import quote, urlsplit

import requests

from ..base import Tool

HIBR = "HaveIBeenRansom"
BREACH_HOUSE = "Breach House"

HIBR_URL = "https://haveibeenransom.com/api/metadata"
BREACH_HOUSE_URL = "https://breach.house/api/v1/search"

# HaveIBeenRansom labels each source with a leak_type; anything else is a leak.
HIBR_CATEGORIES = {"ransomware_leak": "ransomware", "traditional_breach": "breach"}
# Breach House returns one section per source.
BREACH_HOUSE_CATEGORIES = {
    "ransomware": "ransomware",
    "breaches": "breach",
    "leads": "leads",
    "stealers": "stealer",
}

MAX_TEXT = 512
MATCH_TEXT = 4000


class DarkEyeError(Exception):
    """A product lookup failed. The message never contains the API key."""


@dataclass
class DarkEyeResult:
    """Records found for one email or domain, plus per-product errors."""

    records: List[Dict[str, str]] = field(default_factory=list)
    products: List[str] = field(default_factory=list)
    errors: List[Tuple[str, str]] = field(default_factory=list)
    truncated: bool = False


def clean_text(value: Any, limit: int = MAX_TEXT) -> str:
    """Single-line printable text, or "" for anything that isn't text or a number."""
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        return ""
    normalized = unicodedata.normalize("NFKC", str(value))
    printable = "".join(
        " " if ch.isspace() else ch
        for ch in normalized
        if ch.isspace() or unicodedata.category(ch)[0] != "C"
    )
    return " ".join(printable.split())[:limit]


def normalize_domain(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError("not a domain")
    domain = value.strip().lower().rstrip(".").encode("idna").decode("ascii")
    labels = domain.split(".")
    if len(domain) > 253 or len(labels) < 2 or labels[-1].isdigit():
        raise ValueError("not a domain")
    for label in labels:
        if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label):
            raise ValueError("not a domain")
    return domain


def mentions_email(texts: List[str], email: str) -> bool:
    # "bob@example.com" must not match "xbob@example.com" or "bob@example.com.au".
    pattern = r"(?<![\w.+%@-])" + re.escape(email) + r"(?![\w@+-]|\.\w)"
    return any(re.search(pattern, text, re.IGNORECASE) for text in texts)


def matches_domain(record: Dict[str, str], domain: str) -> bool:
    website = record["website"]
    if website:
        try:
            parsed = urlsplit(website if "://" in website else "//" + website)
            host = normalize_domain(parsed.hostname)
        except (ValueError, UnicodeError):
            return False
        return host == domain or host.endswith("." + domain)
    pattern = r"(?<![\w-])" + re.escape(domain) + r"(?![\w-]|\.\w)"
    return re.search(pattern, record["title"].lower()) is not None


def build_record(product: str, category: str, item: Dict[str, Any]) -> Dict[str, str]:
    """Listing metadata only; nothing else in the item is read."""
    return {
        "product": product,
        "category": category,
        "id": clean_text(
            item.get("id_source") or item.get("victim_id") or item.get("id")
        ),
        "title": clean_text(item.get("post_title") or item.get("name")),
        "website": clean_text(item.get("website")),
        "group": clean_text(item.get("group_name")),
        "country": clean_text(item.get("country")),
        "discovered": clean_text(item.get("discovered"))[:10],
    }


class DarkEyeTool(Tool):
    """Client for the two DarkEye products with a public API.

    HaveIBeenRansom (ransomware leaks, data breaches and leaks) is read through
    its metadata endpoints, Breach House (ransomware victims, breaches, leads
    and stealer logs) through its search endpoint. Each product has its own
    optional key and a product without a key is not queried. The
    HaveIBeenRansom stealer endpoint is never called because it returns saved
    credentials.
    """

    def __init__(
        self,
        hibr_api_key: Optional[str] = None,
        breach_house_api_key: Optional[str] = None,
        max_pages: int = 5,
        limit: int = 25,
        max_records: int = 100,
        timeout: int = 30,
    ):
        self.keys = {
            HIBR: self._usable_key(hibr_api_key),
            BREACH_HOUSE: self._usable_key(breach_house_api_key),
        }
        self.max_pages = max_pages
        self.limit = limit
        self.max_records = max_records
        self.timeout = timeout

    @classmethod
    def name(cls) -> str:
        return "darkeye"

    @classmethod
    def version(cls) -> str:
        return "1.0.0"

    @classmethod
    def description(cls) -> str:
        return "DarkEye exposure lookup in HaveIBeenRansom and Breach House: ransomware leaks, data breaches, leaks, leads and stealer logs."

    @classmethod
    def category(cls) -> str:
        return "Threat intelligence"

    @staticmethod
    def _usable_key(raw: Any) -> Optional[str]:
        """The key, or None when it is unset or holds anything but visible ASCII."""
        if not isinstance(raw, str):
            return None
        key = raw.strip()
        if not key or any(ord(ch) < 33 or ord(ch) > 126 for ch in key):
            return None
        return key

    @property
    def configured_products(self) -> List[str]:
        return [product for product, key in self.keys.items() if key]

    def launch(self, value: str, kind: str = "email") -> DarkEyeResult:
        """Look up one email (kind="email") or domain (kind="domain")."""
        if kind == "domain":
            term = normalize_domain(value)
        elif kind == "email":
            term = value.strip().lower()
            if "@" not in term or any(ch.isspace() for ch in term):
                raise ValueError("not an email address")
        else:
            raise ValueError(f"unsupported kind: {kind}")

        fetchers: Dict[str, Callable[..., Tuple[List[Dict[str, str]], bool]]] = {
            HIBR: self._hibr,
            BREACH_HOUSE: self._breach_house,
        }
        result = DarkEyeResult()
        for product in self.configured_products:
            key = self.keys[product]
            assert key is not None
            try:
                # One session per product: a key only goes to its own host, and
                # trust_env=False keeps a .netrc from replacing it.
                with requests.Session() as session:
                    session.trust_env = False
                    records, truncated = fetchers[product](session, term, kind, key)
            except DarkEyeError as error:
                result.errors.append((product, str(error)))
            else:
                result.products.append(product)
                result.records.extend(records)
                result.truncated |= truncated
        return result

    def _get(
        self,
        session: requests.Session,
        url: str,
        key: str,
        params: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        try:
            with session.get(
                url,
                params=params,
                headers={
                    "Authorization": f"Bearer {key}",
                    "Accept": "application/json",
                    "User-Agent": "Flowsint-Enricher/DarkEye",
                },
                timeout=self.timeout,
                allow_redirects=False,
            ) as response:
                code = response.status_code
                if code in (401, 403):
                    raise DarkEyeError(f"HTTP {code} (check the API key and plan)")
                if code == 429:
                    raise DarkEyeError("HTTP 429 (rate or daily limit reached)")
                if code != 200:
                    raise DarkEyeError(f"HTTP {code}")
                data = response.json()
        except requests.RequestException as error:
            raise DarkEyeError(f"request failed ({type(error).__name__})") from None
        except ValueError:
            raise DarkEyeError("invalid JSON response") from None
        if (
            not isinstance(data, dict)
            or data.get("success") is False
            or "error" in data
        ):
            raise DarkEyeError("unexpected response")
        return data

    def _hibr(
        self, session: requests.Session, term: str, kind: str, key: str
    ) -> Tuple[List[Dict[str, str]], bool]:
        base = f"{HIBR_URL}/{kind}/{quote(term, safe='')}"
        records: List[Dict[str, str]] = []
        seen = set()
        for page in range(1, self.max_pages + 1):
            data = self._get(session, base if page == 1 else f"{base}/{page}", key)
            items = data.get("sources") if "sources" in data else data.get("results")
            pagination = data.get("pagination")
            has_next = data.get("has_next")
            if has_next is None and isinstance(pagination, dict):
                has_next = pagination.get("has_next")
            if (
                not isinstance(items, list)
                or not isinstance(has_next, bool)
                or any(not isinstance(item, dict) for item in items)
            ):
                raise DarkEyeError("unexpected response")
            for item in items:
                category = HIBR_CATEGORIES.get(
                    clean_text(item.get("leak_type")), "leak"
                )
                record = build_record(HIBR, category, item)
                if not any(record[name] for name in ("id", "title", "website")):
                    raise DarkEyeError("unexpected response")
                identity = record["id"] or json.dumps(record, sort_keys=True)
                if identity in seen:
                    continue
                seen.add(identity)
                if len(records) >= self.max_records:
                    return records, True
                records.append(record)
            if not has_next:
                return records, False
        return records, True

    def _breach_house(
        self, session: requests.Session, term: str, kind: str, key: str
    ) -> Tuple[List[Dict[str, str]], bool]:
        # The search is free text, so a record is kept only when it is about
        # this exact email or domain.
        data = self._get(
            session, BREACH_HOUSE_URL, key, {"q": term, "limit": self.limit}
        )
        records: List[Dict[str, str]] = []
        seen = set()
        truncated = False
        for source, category in BREACH_HOUSE_CATEGORIES.items():
            section = data.get(source)
            total = None
            if isinstance(section, dict):
                total, section = section.get("total"), section.get("results")
            if not isinstance(section, list) or any(
                not isinstance(item, dict) for item in section
            ):
                raise DarkEyeError("unexpected response")
            if isinstance(total, int) and not isinstance(total, bool):
                truncated |= total > len(section)
            else:
                truncated |= len(section) >= self.limit
            for item in section:
                record = build_record(BREACH_HOUSE, category, item)
                if kind == "email":
                    texts = [
                        clean_text(item.get(name), MATCH_TEXT)
                        for name in (
                            "post_title",
                            "name",
                            "website",
                            "description",
                            "meta_description",
                        )
                    ]
                    if not mentions_email(texts, term):
                        continue
                elif not matches_domain(record, term):
                    continue
                identity = (
                    category,
                    record["id"] or json.dumps(record, sort_keys=True),
                )
                if identity in seen:
                    continue
                seen.add(identity)
                if len(records) >= self.max_records:
                    return records, True
                records.append(record)
        return records, truncated
