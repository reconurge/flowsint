from typing import List

import requests

from flowsint_core.core.enricher_base import Enricher
from flowsint_core.core.logger import Logger
from flowsint_enrichers.registry import flowsint_enricher
from flowsint_types import Email
from flowsint_types.breach import Breach

# Dark Radar free infostealer API: no key, masked summary.
# Docs: https://darkradar.com/docs/free-api
DARKRADAR_API_URL = "https://api.darkradar.com/api/data"


@flowsint_enricher
class EmailToDarkRadar(Enricher):
    """[Dark Radar] Checks whether an email appears in infostealer logs using Dark Radar's free API."""

    InputType = Email
    OutputType = tuple  # (email, breach) tuple

    @classmethod
    def name(cls) -> str:
        return "email_to_breach_darkradar"

    @classmethod
    def category(cls) -> str:
        return "Email"

    @classmethod
    def key(cls) -> str:
        return "email"

    @staticmethod
    def to_breach(data: dict) -> Breach:
        family = data.get("stealerFamily") or "unknown family"
        last_seen = data.get("lastSeen")
        details = (data.get("source") or {}).get("details")
        description = f"Found in infostealer logs ({family})"
        if data.get("services"):
            description += f"; {data['services']} saved logins on the infected device"
        if details:
            description += f". Details: {details}"
        return Breach(
            name=f"Dark Radar infostealer log ({family})",
            title="Infostealer log",
            breachdate=last_seen,
            description=description,
        )

    async def scan(self, data: List[InputType]) -> List[OutputType]:
        results: List[OutputType] = []

        for email_obj in data:
            email_value = email_obj.email
            try:
                response = requests.get(
                    DARKRADAR_API_URL,
                    params={"searchType": "email", "searchValue": email_value},
                    headers={
                        "User-Agent": "FlowsInt-Enricher",
                        "Accept-Language": "en",
                    },
                    timeout=30,
                )

                if response.status_code != 200:
                    Logger.error(
                        self.sketch_id,
                        {
                            "message": f"(EmailToDarkRadar) failed for the email: '{email_value}': HTTP {response.status_code}"
                        },
                    )
                    continue

                found = (response.json() or {}).get("data") or {}
                if not found.get("found"):
                    Logger.info(
                        self.sketch_id,
                        {
                            "message": f"(EmailToDarkRadar) nothing found for the email: '{email_value}'."
                        },
                    )
                    continue

                results.append((email_value, self.to_breach(found)))

            except Exception as e:
                Logger.error(
                    self.sketch_id,
                    {
                        "message": f"(EmailToDarkRadar) Exception while querying {email_value}: {e}"
                    },
                )

        return results

    def postprocess(
        self, results: List[OutputType], original_input: List[InputType]
    ) -> List[OutputType]:
        if not self._graph_service:
            return results

        for email_obj in original_input:
            self.create_node(email_obj)

        for email_address, breach_obj in results:
            try:
                self.create_node(breach_obj)
                self.create_relationship(
                    Email(email=email_address), breach_obj, "FOUND_IN_BREACH"
                )
                self.log_graph_message(
                    f"(EmailToDarkRadar) {email_address} -> {breach_obj.name}"
                )
            except Exception as e:
                Logger.error(
                    self.sketch_id,
                    {
                        "message": f"Failed to create graph nodes (EmailToDarkRadar): {e}"
                    },
                )

        return results


# Make types available at module level for easy access
InputType = EmailToDarkRadar.InputType
OutputType = EmailToDarkRadar.OutputType
