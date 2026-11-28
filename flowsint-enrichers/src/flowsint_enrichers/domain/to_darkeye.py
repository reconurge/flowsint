from flowsint_enrichers.darkeye import DarkEyeEnricher
from flowsint_enrichers.registry import flowsint_enricher
from flowsint_types import Breach, Domain


@flowsint_enricher
class DomainToDarkEyeEnricher(DarkEyeEnricher):
    """[DarkEye] Look up a domain in HaveIBeenRansom and Breach House: ransomware leaks, data breaches, leaks, leads and stealer logs."""

    InputType = Domain
    OutputType = Breach
    lookup_kind = "domain"

    @classmethod
    def name(cls) -> str:
        return "domain_to_darkeye"

    @classmethod
    def key(cls) -> str:
        return "domain"


InputType = DomainToDarkEyeEnricher.InputType
OutputType = DomainToDarkEyeEnricher.OutputType
