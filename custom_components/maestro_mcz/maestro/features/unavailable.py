"""Model-advertised features without a reading or command implementation.

These operations retain static descriptions, never saved observations. Attaching
a model to a physical stove does not implement either transport's live features.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import ClassVar

from .catalogue import ChoiceCapabilities, NumericCapabilities
from .climate import ClimateCapabilities, ClimateState
from .definitions import ROOM_CLIMATE
from .errors import FeatureUnavailable
from .fan import FanCapabilities, FanState
from .types import FeatureDefinition, NumericRange
from .water_heater import WaterCapabilities, WaterHeaterState


@dataclass(frozen=True)
class UnavailableReading[T]:
    """Keep a declaration separate from an implemented, observed reading."""

    definition: FeatureDefinition
    supported: ClassVar[bool] = False
    available: ClassVar[bool] = False
    raw_text: ClassVar[str | None] = None

    @property
    def value(self) -> T | None:
        """No transport has supplied an observation."""
        return None


@dataclass(frozen=True)
class UnavailableSetting[T](UnavailableReading[T]):
    """Keep a model's feature identity while explicitly rejecting all commands."""

    writable: ClassVar[bool] = False

    async def set_value(self, value: T) -> None:
        """Model metadata is not an implemented command."""
        raise FeatureUnavailable("No transport implements this saved-model setting")


@dataclass(frozen=True)
class UnavailableNumericSetting(UnavailableSetting[float]):
    """Adapt the declaration's limits without owning a second metadata snapshot."""

    capabilities: NumericCapabilities

    @property
    def bounds(self) -> NumericRange | None:
        return self.capabilities.bounds


@dataclass(frozen=True)
class UnavailableChoiceSetting(UnavailableSetting[str]):
    """Adapt declared choices without treating metadata as an executable source."""

    capabilities: ChoiceCapabilities

    @property
    def options(self) -> tuple[str, ...]:
        return self.capabilities.options


class UnavailableClock(UnavailableSetting[datetime]):
    """A model-declared calendar without an observed date or clock commands."""

    weekday: ClassVar[int | None] = None
    afternoon: ClassVar[bool | None] = None


@dataclass(frozen=True)
class UnavailableAction:
    """A model-declared action without a transport implementation."""

    definition: FeatureDefinition
    supported: ClassVar[bool] = False
    available: ClassVar[bool] = False

    async def invoke(self) -> None:
        """Reject the action rather than pretending it was sent."""
        raise FeatureUnavailable("No transport implements this saved-model action")


@dataclass(frozen=True)
class UnavailableClimate:
    """Retain the room thermostat's static controls, not a fictional live state."""

    capabilities: ClimateCapabilities
    definition: ClassVar[FeatureDefinition] = ROOM_CLIMATE
    available: ClassVar[bool] = False
    state: ClassVar[ClimateState] = ClimateState(None, None, None, None, None)

    async def set_heating_enabled(self, enabled: bool) -> bool:
        """Reject power commands without a live implementation."""
        raise FeatureUnavailable("No transport implements saved-model heating power")

    async def set_target_temperature(self, temperature: float) -> bool:
        """Reject target changes without a live implementation."""
        raise FeatureUnavailable("No transport implements the saved-model thermostat")

    async def set_preset(self, preset: str) -> bool:
        """Reject mode changes without a live implementation."""
        raise FeatureUnavailable("No transport implements saved-model heating modes")


@dataclass(frozen=True)
class UnavailableFan:
    """Retain fan identity; do not select an unconfirmed operating-mode control."""

    definition: FeatureDefinition
    capabilities: Callable[[], FanCapabilities] = lambda: FanCapabilities(
        False, 0, None
    )
    reading_available: ClassVar[bool] = False
    write_available: ClassVar[bool] = False

    def read_state(self) -> FanState:
        """Keep speeds and presets unresolved until the operating mode is known."""
        capabilities = self.capabilities()
        return FanState(
            capabilities.supports_speed,
            capabilities.speed_count,
            capabilities.presets,
            None,
            None,
            None,
            None,
        )

    def require_write_support(self) -> None:
        """No advertised fan commands are implemented by saved metadata."""
        raise FeatureUnavailable("No transport implements this saved-model fan")

    async def set_speed(self, speed: int) -> bool:
        """Reject speed changes without an implementation."""
        raise FeatureUnavailable("No transport implements this saved-model fan")

    async def set_preset(self, preset: str) -> bool:
        """Reject fan presets without an implementation."""
        raise FeatureUnavailable("No transport implements this saved-model fan")

    async def turn_off(self) -> bool:
        """Reject fan power changes without an implementation."""
        raise FeatureUnavailable("No transport implements this saved-model fan")


@dataclass(frozen=True)
class UnavailableWaterHeater:
    """Keep a confirmed water-heater description without implying readings or writes."""

    definition: FeatureDefinition
    capabilities: Callable[[], WaterCapabilities]
    reading_available: ClassVar[bool] = False
    write_available: ClassVar[bool] = False
    power_on: ClassVar[bool | None] = None

    @property
    def reading_precision(self) -> float | None:
        return self.capabilities().precision

    def bounds(self) -> tuple[float, float] | None:
        """Adapt the normalized declaration, not a second saved range."""
        bounds = self.capabilities().bounds
        if bounds is None:
            return None
        return bounds.minimum, bounds.maximum

    def read_state(self) -> WaterHeaterState:
        """No temperature observation or current command permission is available."""
        return WaterHeaterState(
            None,
            None,
            self.bounds(),
            False,
            (bounds := self.capabilities().bounds) is not None and bounds.integer,
        )

    async def set_target(self, temperature: object) -> None:
        """Reject targets without an implemented transport operation."""
        raise FeatureUnavailable(
            "No transport implements this saved-model water heater"
        )
