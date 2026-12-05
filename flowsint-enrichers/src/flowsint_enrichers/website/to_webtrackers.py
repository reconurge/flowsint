from typing import Any, Dict, List, Optional

from recontrack import TrackingCodeExtractor

from flowsint_core.core.enricher_base import Enricher
from flowsint_core.core.logger import Logger
from flowsint_core.core.url_safety import validate_url_safe
from flowsint_core.core.vault import VaultProtocol
from flowsint_enrichers.registry import flowsint_enricher
from flowsint_types.web_tracker import WebTracker
from flowsint_types.website import Website


@flowsint_enricher
class WebsiteToWebtrackersEnricher(Enricher):
    """From website to webtrackers."""

    # Define types as class attributes - base class handles schema generation automatically
    InputType = Website
    OutputType = WebTracker

    def __init__(
        self,
        sketch_id: str,
        scan_id: str,
        params_schema: Optional[List[Dict[str, Any]]] = None,
        vault: Optional[VaultProtocol] = None,
        params: Optional[Dict[str, Any]] = None,
    ):
        super().__init__(sketch_id, scan_id, params_schema, vault, params)
        self.tracker_website_mapping: List[tuple[WebTracker, Website]] = []

    @classmethod
    def name(cls) -> str:
        return "website_to_webtrackers"

    @classmethod
    def category(cls) -> str:
        return "Website"

    @classmethod
    def key(cls) -> str:
        return "website"

    async def scan(self, data: List[InputType]) -> List[OutputType]:
        results: List[OutputType] = []

        for website in data:
            try:
                validate_url_safe(str(website.url))
                # Extract tracking codes from the website
                extractor = TrackingCodeExtractor(str(website.url))
                extractor.fetch()
                extractor.extract_codes()
                tracking_codes = extractor.get_results()

                for tracker_info in tracking_codes:
                    tracker = WebTracker(
                        name=tracker_info.source,
                        tracker_id=tracker_info.code,
                        website_url=str(website.url),
                    )
                    results.append(tracker)
                    self.tracker_website_mapping.append((tracker, website))

            except Exception as e:
                Logger.error(
                    self.sketch_id,
                    {
                        "message": f"Error extracting web trackers from {website.url}: {e}"
                    },
                )
                continue

        return results

    def postprocess(
        self, results: List[OutputType], original_input: List[InputType]
    ) -> List[OutputType]:
        # Create Neo4j relationships between websites and their corresponding trackers
        if self._graph_service:
            # Group trackers by website using the mapping we created during scan
            website_trackers: Dict[str, List[WebTracker]] = {}
            for tracker, website in self.tracker_website_mapping:
                website_url = str(website.url)
                if website_url not in website_trackers:
                    website_trackers[website_url] = []
                website_trackers[website_url].append(tracker)

            # Create nodes and relationships for each website and its trackers
            for website_url, trackers in website_trackers.items():
                # Create website node (we don't have the website object here, so keep minimal)
                self.create_node(Website(url=website_url))

                # Create tracker nodes and relationships
                for tracker in trackers:
                    self.create_node(tracker)
                    website_obj = Website(url=website_url)
                    self.create_relationship(website_obj, tracker, "HAS_TRACKER")
                    self.log_graph_message(
                        f"Found tracker {tracker.name} ({tracker.tracker_id}) for website {website_url}"
                    )

        return results


# Make types available at module level for easy access
InputType = WebsiteToWebtrackersEnricher.InputType
OutputType = WebsiteToWebtrackersEnricher.OutputType
