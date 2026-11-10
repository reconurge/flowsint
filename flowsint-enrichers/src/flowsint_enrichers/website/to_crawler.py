from typing import List, Optional
from urllib.parse import urlparse

from pydantic import BaseModel
from tools.network.reconcrawl import ReconCrawlTool

from flowsint_core.core.enricher_base import Enricher
from flowsint_core.core.logger import Logger
from flowsint_core.core.url_safety import validate_url_safe
from flowsint_enrichers.registry import flowsint_enricher
from flowsint_types.email import Email
from flowsint_types.phone import Phone
from flowsint_types.website import Website


class ReturnType(BaseModel):
    website: Website
    emails: Optional[Email]
    phones: Optional[Phone]


@flowsint_enricher
class WebsiteToCrawler(Enricher):
    """From website to crawler."""

    # Define types as class attributes - base class handles schema generation automatically
    InputType = Website
    OutputType = ReturnType  # Simplified output type

    @classmethod
    def name(cls) -> str:
        return "website_to_crawler"

    @classmethod
    def category(cls) -> str:
        return "Website"

    @classmethod
    def key(cls) -> str:
        return "url"

    def is_same_domain(self, url: str, base_domain: str) -> bool:
        """Check if URL belongs to the same domain."""
        try:
            parsed_url = urlparse(url)
            parsed_base = urlparse(base_domain)
            return parsed_url.netloc == parsed_base.netloc
        except Exception:
            return False

    async def scan(self, data: List[InputType]) -> List[OutputType]:
        """Crawl websites to extract emails and phone numbers."""
        results = []

        for website in data:
            try:
                # ponytail: checks the first URL only. Links it follows need an egress proxy.
                validate_url_safe(str(website.url))
                Logger.info(
                    self.sketch_id,
                    {"message": f"Starting comprehensive crawl of {str(website.url)}"},
                )
                crawler = ReconCrawlTool()
                crawl_result = crawler.launch(
                    website.url,
                    {
                        "recursive": True,
                        "verify_ssl": True,
                        "max_pages": 500,
                        "timeout": 10,
                        "delay": 1.0,
                        "verbose": False,
                    },
                )
                website_result = {
                    "website": str(
                        website.url
                    ),  # Store as string instead of Website object
                    "emails": [],
                    "phones": [],
                }
                for item in crawl_result:
                    Logger.info(
                        self.sketch_id, {"message": f"{item.type}: {item.value}"}
                    )
                    if item.source_url:
                        Logger.info(
                            self.sketch_id,
                            {"message": f"  Found on: {item.source_url}"},
                        )
                    if item.type == "email":
                        try:
                            website_result["emails"].append(Email(email=item.value))
                        except Exception as e:
                            Logger.warn(
                                self.sketch_id,
                                {
                                    "message": f"Skipping invalid email '{item.value}': {e}"
                                },
                            )
                    if item.type == "phone":
                        try:
                            website_result["phones"].append(Phone(number=item.value))
                        except Exception as e:
                            Logger.warn(
                                self.sketch_id,
                                {
                                    "message": f"Skipping invalid phone '{item.value}': {e}"
                                },
                            )

                # Log results
                Logger.info(
                    self.sketch_id,
                    {
                        "message": f"Crawl completed for {str(website.url)}: {len(website_result['emails'])} emails, {len(website_result['phones'])} phones found."
                    },
                )

                if not website_result["emails"] and not website_result["phones"]:
                    Logger.info(
                        self.sketch_id,
                        {
                            "message": f"No emails or phones found for website {str(website.url)}."
                        },
                    )
                elif not website_result["emails"]:
                    Logger.info(
                        self.sketch_id,
                        {"message": f"No emails found for website {str(website.url)}"},
                    )
                elif not website_result["phones"]:
                    Logger.info(
                        self.sketch_id,
                        {"message": f"No phones found for website {str(website.url)}"},
                    )

                results.append(website_result)

            except Exception as e:
                # Log error but continue with other websites
                Logger.error(
                    self.sketch_id,
                    {"message": f"Error crawling {str(website.url)}: {str(e)}"},
                )
                # Add empty result for failed website
                results.append(
                    {
                        "website": str(
                            website.url
                        ),  # Store as string instead of Website object
                        "emails": [],
                        "phones": [],
                    }
                )
                continue

        return results

    def postprocess(
        self, results: List[OutputType], original_input: List[InputType]
    ) -> List[OutputType]:
        # Create Neo4j relationships between websites and their corresponding emails and phones
        for input_website, result in zip(original_input, results):
            website_url = str(input_website.url)

            # Create website node
            if self._graph_service:
                self.create_node(input_website)

                # Create email nodes and relationships
                for email in result["emails"]:
                    self.create_node(email)
                    website_obj = Website(url=website_url)
                    self.create_relationship(website_obj, email, "HAS_EMAIL")
                    self.log_graph_message(
                        f"Found email {email.email} for website {website_url}"
                    )

                # Create phone nodes and relationships
                for phone in result["phones"]:
                    self.create_node(phone)
                    website_obj2 = Website(url=website_url)
                    self.create_relationship(website_obj2, phone, "HAS_PHONE")
                    self.log_graph_message(
                        f"Found phone {phone.number} for website {website_url}"
                    )

        return results


InputType = WebsiteToCrawler.InputType
OutputType = WebsiteToCrawler.OutputType
