from flowsint_enrichers.darkeye import DarkEyeEnricher
from flowsint_enrichers.registry import flowsint_enricher
from flowsint_types import Breach, Email


@flowsint_enricher
class EmailToDarkEyeEnricher(DarkEyeEnricher):
    """[DarkEye] Look up an email in HaveIBeenRansom and Breach House: ransomware leaks, data breaches, leaks, leads and stealer logs."""

    InputType = Email
    OutputType = Breach
    lookup_kind = "email"

    @classmethod
    def name(cls) -> str:
        return "email_to_darkeye"

    @classmethod
    def key(cls) -> str:
        return "email"


InputType = EmailToDarkEyeEnricher.InputType
OutputType = EmailToDarkEyeEnricher.OutputType
