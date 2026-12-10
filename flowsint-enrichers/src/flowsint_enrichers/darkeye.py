"""Shared code for the DarkEye enrichers (email/to_darkeye.py, domain/to_darkeye.py).

Nothing here is registered: the two enrichers subclass DarkEyeEnricher and set
their own InputType, name and lookup kind.
"""

import os
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlsplit

from tools.breaches.darkeye import DarkEyeTool, normalize_domain

from flowsint_core.core.enricher_base import Enricher
from flowsint_core.core.graph import GraphService
from flowsint_core.core.logger import Logger
from flowsint_core.core.vault import VaultProtocol
from flowsint_types.breach import Breach

HIBR_KEY = "DARKEYE_HIBR_API_KEY"
BREACH_HOUSE_KEY = "DARKEYE_BREACHHOUSE_API_KEY"

# (param name, default, maximum)
LIMITS = [
    ("MAX_PAGES", 5, 20),
    ("LIMIT", 25, 200),
    ("MAX_RECORDS", 100, 500),
]


def parse_limit(value: Any, default: int, maximum: int) -> int:
    if value is None or value == "":
        return default
    text = str(value).strip()
    if isinstance(value, bool) or not text.isdigit() or not 1 <= int(text) <= maximum:
        raise ValueError(f"must be a whole number between 1 and {maximum}")
    return int(text)


def record_to_breach(record: Dict[str, str]) -> Breach:
    """One DarkEye record as a Breach node; product and category stay on it."""
    product, category = record["product"], record["category"]
    identity = record["id"] or record["title"] or record["website"]
    domain = None
    if record["website"]:
        website = record["website"]
        try:
            domain = normalize_domain(
                urlsplit(website if "://" in website else "//" + website).hostname
            )
        except (ValueError, UnicodeError):
            domain = None
    return Breach(
        name=f"{product}:{category}:{identity}",
        title=record["title"] or None,
        domain=domain,
        breachdate=record["discovered"] or None,
        description=f"DarkEye {product} ({category})",
        isstealerlog=category == "stealer",
        breach={"provider": "DarkEye", **record},
    )


class DarkEyeEnricher(Enricher):
    """Base class: looks the input up in HaveIBeenRansom and Breach House."""

    # "email" or "domain", set by each subclass
    lookup_kind = ""

    def __init__(
        self,
        sketch_id: Optional[str] = None,
        scan_id: Optional[str] = None,
        vault: Optional[VaultProtocol] = None,
        params: Optional[Dict[str, Any]] = None,
        graph_service: Optional[GraphService] = None,
    ):
        super().__init__(
            sketch_id=sketch_id,
            scan_id=scan_id,
            params_schema=self.get_params_schema(),
            vault=vault,
            params=params,
            graph_service=graph_service,
        )
        self.darkeye_mapping: List[Tuple[Any, Breach]] = []

    @classmethod
    def category(cls) -> str:
        # Same casing as the other enrichers in the input type's directory.
        return str(cls.InputType.__name__)

    @classmethod
    def get_params_schema(cls) -> List[Dict[str, Any]]:
        return [
            {
                "name": HIBR_KEY,
                "type": "vaultSecret",
                "description": "HaveIBeenRansom API key. Leave empty to skip HaveIBeenRansom. Set at least one of the two keys.",
                "required": False,
            },
            {
                "name": BREACH_HOUSE_KEY,
                "type": "vaultSecret",
                "description": "Breach House API token. Leave empty to skip Breach House. Set at least one of the two keys.",
                "required": False,
            },
            {
                "name": "MAX_PAGES",
                "type": "number",
                "description": "HaveIBeenRansom result pages to read per input (20 sources per page, one request each). Default 5, maximum 20.",
                "required": False,
                "default": "5",
            },
            {
                "name": "LIMIT",
                "type": "number",
                "description": "Breach House results requested per source (ransomware, breaches, leads, stealers). Default 25, maximum 200.",
                "required": False,
                "default": "25",
            },
            {
                "name": "MAX_RECORDS",
                "type": "number",
                "description": "Records kept per product per input. Default 100, maximum 500.",
                "required": False,
                "default": "100",
            },
        ]

    def build_tool(self) -> Optional[DarkEyeTool]:
        params = self.get_params()
        limits = {}
        for name, default, maximum in LIMITS:
            try:
                limits[name] = parse_limit(params.get(name), default, maximum)
            except ValueError as error:
                Logger.error(
                    self.sketch_id,
                    {"message": f"(DarkEye) Invalid {name}: {error}."},
                )
                return None
        tool = DarkEyeTool(
            hibr_api_key=self.get_secret(HIBR_KEY, os.getenv(HIBR_KEY)),
            breach_house_api_key=self.get_secret(
                BREACH_HOUSE_KEY, os.getenv(BREACH_HOUSE_KEY)
            ),
            max_pages=limits["MAX_PAGES"],
            limit=limits["LIMIT"],
            max_records=limits["MAX_RECORDS"],
        )
        if not tool.configured_products:
            Logger.error(
                self.sketch_id,
                {
                    "message": f"(DarkEye) No API key set. Add {HIBR_KEY}, {BREACH_HOUSE_KEY} or both to the vault."
                },
            )
            return None
        return tool

    async def scan(self, data: List[Any]) -> List[Breach]:
        results: List[Breach] = []
        self.darkeye_mapping = []
        tool = self.build_tool()
        if tool is None:
            return results

        for item in data:
            value = getattr(item, self.key())
            try:
                found = tool.launch(value, self.lookup_kind)
            except Exception as error:
                Logger.error(
                    self.sketch_id,
                    {"message": f"(DarkEye) Lookup failed for '{value}': {error}"},
                )
                continue

            # A failing product is reported; the other product's records are kept.
            for product, message in found.errors:
                Logger.error(
                    self.sketch_id,
                    {"message": f"(DarkEye) {product} failed for '{value}': {message}"},
                )
            if found.truncated:
                Logger.warn(
                    self.sketch_id,
                    {
                        "message": f"(DarkEye) More results exist for '{value}' than were read; raise MAX_PAGES, LIMIT or MAX_RECORDS to read more."
                    },
                )
            if found.products and not found.records:
                Logger.info(
                    self.sketch_id,
                    {
                        "message": f"(DarkEye) No records for '{value}' in {', '.join(found.products)}."
                    },
                )

            for record in found.records:
                breach = record_to_breach(record)
                results.append(breach)
                self.darkeye_mapping.append((item, breach))

        return results

    def postprocess(
        self, results: List[Breach], original_input: List[Any]
    ) -> List[Breach]:
        if not self._graph_service:
            return results

        for item, breach in self.darkeye_mapping:
            try:
                self.create_node(item)
                self.create_node(breach)
                self.create_relationship(item, breach, "FOUND_IN_BREACH")
                self.log_graph_message(
                    f"(DarkEye) {getattr(item, self.key())} -> {breach.nodeLabel} ({breach.description})"
                )
            except Exception as error:
                Logger.error(
                    self.sketch_id,
                    {"message": f"(DarkEye) Failed to create graph nodes: {error}"},
                )

        return results
