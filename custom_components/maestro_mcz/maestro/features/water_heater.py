"""Shared water-heater temperature readings and target controls."""

from dataclasses import dataclass
from enum import Enum
from typing import Protocol

from .types import FeatureDefinition, NumericRange


@dataclass(frozen=True)
class WaterCapabilities:
    """Static water-target metadata, not current permissions or a live cap."""

    bounds: NumericRange | None
    precision: float | None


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
