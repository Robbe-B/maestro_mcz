"""Check installation support without knowing transport response fields."""

from dataclasses import dataclass


@dataclass(frozen=True)
class InstallationSupport:
    """Keep control eligibility distinct from the presence of a measured probe."""

    model_keyword: str
    supported_installations: frozenset[int] | None = None
    measured_temperature_installations: frozenset[int] | None = None

    def supports_model(self, model_name: str | None) -> bool:
        """Check model applicability separately from unconfirmed installation facts."""
        return (
            isinstance(model_name, str)
            and self.model_keyword.casefold() in model_name.casefold()
        )

    def supports(
        self,
        model_name: str | None,
        installation: int | None,
        *,
        measured_temperature: bool = False,
    ) -> bool:
        """Check model and installation details; missing facts do not grant support."""
        if not self.supports_model(model_name):
            return False
        allowed = (
            self.measured_temperature_installations
            if measured_temperature
            else self.supported_installations
        )
        return allowed is None or (
            type(installation) is int and installation in allowed
        )
