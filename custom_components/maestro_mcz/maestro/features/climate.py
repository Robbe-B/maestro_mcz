"""Semantic room-heating controls, independent of transport and Home Assistant."""

from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from .types import FeatureDefinition


class HeatingActivity(StrEnum):
    """Describe actual heating independently of the requested power state."""

    OFF = "off"
    IDLE = "idle"
    PREHEATING = "preheating"
    HEATING = "heating"


@dataclass(frozen=True)
class ClimateCapabilities:
    """Describe the controls advertised by one composite room thermostat."""

    power_control: bool
    target_temperature_range: tuple[float, float] | None
    presets: tuple[str, ...] | None
    target_definition: FeatureDefinition | None = None


@dataclass(frozen=True)
class ClimateState:
    """Keep measured room temperature separate from the heating target."""

    heating_enabled: bool | None
    activity: HeatingActivity | None
    current_temperature: float | None
    target_temperature: float | None
    preset: str | None


class ClimateFeature(Protocol):
    """Expose one composite climate feature without raw command bindings."""

    @property
    def definition(self) -> FeatureDefinition:
        """Identify the composite, not one of its individual observations."""
        ...

    @property
    def capabilities(self) -> ClimateCapabilities:
        """Return the advertised controls."""
        ...

    @property
    def available(self) -> bool:
        """Whether all bound parts of the composite remain usable."""
        ...

    @property
    def state(self) -> ClimateState:
        """Read the latest locally available observations."""
        ...

    async def set_heating_enabled(self, enabled: bool) -> bool:
        """Change heating power and return whether a command was sent."""
        ...

    async def set_target_temperature(self, temperature: float) -> bool:
        """Change the target in Celsius and report whether a command was sent."""
        ...

    async def set_preset(self, preset: str) -> bool:
        """Choose an advertised preset and report whether a command was sent."""
        ...
