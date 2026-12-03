"""Check installation support without knowing transport response fields."""

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class InstallationFacts:
    """Confirmed installation inputs; missing observations stay unknown."""

    heating_water: int | None = None
    domestic_water: int | None = None
    buffer: int | None = None


type InstallationInput = Literal["heating_water", "domestic_water", "buffer"]


@dataclass(frozen=True)
class ModelRequirement:
    """Model eligibility and an optional normalized installation restriction."""

    model_support: bool | None = True
    installation_input: InstallationInput | None = None
    installations: frozenset[int] | None = None

    def evaluate(self, facts: InstallationFacts) -> bool | None:
        """Distinguish a missing fact from an installation that is unsupported."""
        if self.model_support is not True:
            return self.model_support
        if self.installations is None:
            return True
        if not self.installations:
            return False
        match self.installation_input:
            case "heating_water":
                value = facts.heating_water
            case "domestic_water":
                value = facts.domestic_water
            case "buffer":
                value = facts.buffer
            case _:
                raise ValueError("An installation restriction needs a declared input")
        return value in self.installations if value is not None else None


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
