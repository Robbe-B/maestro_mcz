"""Shared water-heater temperature readings and target controls."""

from dataclasses import dataclass, field
from enum import Enum
from math import isfinite
from typing import Protocol

from .installation import ModelRequirement
from .types import FeatureDefinition, NumericRange


@dataclass(frozen=True)
class WaterCapabilities:
    """Static water-target metadata, not current permissions or a live cap."""

    bounds: NumericRange | None
    precision: float | None
    enabled: bool = True
    installation: ModelRequirement = field(default_factory=ModelRequirement)
    probe: ModelRequirement = field(default_factory=ModelRequirement)


class WaterHeaterTargetErrorKind(Enum):
    """Distinguish unavailable, out-of-range and fractional target requests."""

    UNAVAILABLE = "unavailable"
    INVALID_TEMPERATURE = "invalid_temperature"
    WHOLE_TEMPERATURE = "whole_temperature"


class WaterHeaterTargetError(ValueError):
    """Describe a rejected target without choosing a UI's error presentation."""

    def __init__(
        self,
        kind: WaterHeaterTargetErrorKind,
        bounds: tuple[float, float] | None = None,
    ) -> None:
        """Keep the reason and effective bounds for the caller."""
        super().__init__(kind.value)
        self.kind = kind
        self.bounds = bounds


def water_temperature(value: object) -> float | None:
    """Keep numeric temperatures, excluding flags and disconnected probes."""
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    temperature = float(value)
    return temperature if isfinite(temperature) and temperature != 255 else None


def validate_water_heater_target(value: object, bounds: NumericRange | None) -> float:
    """Share water-target validation without choosing a transport or UI."""
    if bounds is None:
        raise WaterHeaterTargetError(WaterHeaterTargetErrorKind.UNAVAILABLE)
    temperature = water_temperature(value)
    if temperature is None or not bounds.minimum <= temperature <= bounds.maximum:
        raise WaterHeaterTargetError(
            WaterHeaterTargetErrorKind.INVALID_TEMPERATURE,
            (bounds.minimum, bounds.maximum),
        )
    if bounds.integer and not temperature.is_integer():
        raise WaterHeaterTargetError(WaterHeaterTargetErrorKind.WHOLE_TEMPERATURE)
    return temperature


@dataclass(frozen=True)
class WaterHeaterState:
    """Read each water temperature independently of shared stove power."""

    current_temperature: float | None
    target_temperature: float | None
    bounds: tuple[float, float] | None
    can_set_target: bool
    whole_degree_target: bool


class WaterHeater(Protocol):
    """Expose water-heater readings and controls without raw transport codes."""

    @property
    def reading_precision(self) -> float | None:
        """Return the advertised display precision without requiring mutable metadata."""
        ...

    @property
    def definition(self) -> FeatureDefinition:
        """Identify the water-heater feature independently of its entity."""
        ...

    @property
    def reading_available(self) -> bool:
        """Whether this installed water heater can supply readings."""
        ...

    @property
    def write_available(self) -> bool:
        """Whether this installed water heater has a usable target control."""
        ...

    @property
    def power_on(self) -> bool | None:
        """Report shared stove power, not heat delivery to this water heater."""
        ...

    def bounds(self) -> tuple[float, float] | None:
        """Return the effective target range."""
        ...

    def read_state(self) -> WaterHeaterState:
        """Read measured and target temperatures and control capabilities."""
        ...

    async def set_target(self, temperature: object) -> None:
        """Validate and send a target or raise a water-heater error."""
        ...
