"""Semantic fan readings and operations, independent of transport and UI."""

from dataclasses import dataclass, field
from typing import Protocol

from .types import FeatureDefinition, NumericRange, validate_numeric_value


@dataclass(frozen=True)
class FanCapabilities:
    """Independent numbered-speed, preset and Off declarations for one mode.

    An enabled fan may retain Off and named presets without usable numeric limits.
    No transport or consumer may fill those missing limits from a current value.
    """

    supports_speed: bool
    speed_count: int
    presets: tuple[str, ...] | None
    bounds: NumericRange | None = None
    supports_off: bool = field(default=False, kw_only=True)

    @property
    def supports_commands(self) -> bool:
        """Whether this mode permits any command, not whether one can execute now.

        Observation requirements and lifecycle admission belong to the source;
        the concrete request still needs its speed or preset validator.
        """
        return self.supports_speed or self.supports_off or bool(self.presets)


type FanModes = tuple[tuple[str | None, FanCapabilities], ...]


def select_fan_capabilities(
    modes: FanModes,
    mode: str | None,
) -> FanCapabilities:
    """Prefer a mode-independent declaration, otherwise require the observed mode."""
    capabilities = dict(modes)
    return (
        capabilities.get(None)
        or capabilities.get(mode)
        or FanCapabilities(False, 0, None)
    )


@dataclass(frozen=True)
class FanState:
    """Describe the active fan range and its last interpretable reading."""

    supports_speed: bool
    speed_count: int
    presets: tuple[str, ...] | None
    is_on: bool | None
    speed: int | None
    speed_range: tuple[int, int] | None
    preset: str | None
    supports_off: bool = field(default=False, kw_only=True)


def fan_state(
    value: str | int | None, capabilities: FanCapabilities, preset: str | None
) -> FanState:
    """Apply the same on/off and numbered-speed meaning after wire decoding."""
    bounds = capabilities.bounds
    speed = (
        value
        if type(value) is int
        and value != 0
        and capabilities.speed_count >= 1
        and bounds is not None
        and bounds.minimum <= value <= bounds.maximum
        else None
    )
    return FanState(
        capabilities.supports_speed,
        capabilities.speed_count,
        capabilities.presets,
        value is not None and (isinstance(value, str) or value != 0),
        speed,
        (1, capabilities.speed_count) if speed is not None else None,
        preset,
        supports_off=capabilities.supports_off,
    )


def validate_fan_speed(speed: int, capabilities: FanCapabilities) -> None:
    """Keep the declared numbered levels and the existing zero-stop request."""
    declared = capabilities.bounds
    bounds = None
    if speed == 0 and (capabilities.supports_off or capabilities.supports_speed):
        bounds = NumericRange(0, 0, True)
    elif (
        capabilities.supports_speed
        and capabilities.speed_count >= 1
        and declared is not None
    ):
        bounds = NumericRange(
            max(1, declared.minimum),
            min(declared.maximum, capabilities.speed_count),
            True,
        )
    validate_numeric_value(speed, bounds)


class Fan(Protocol):
    """Expose one physical fan without response fields or command addresses."""

    @property
    def definition(self) -> FeatureDefinition:
        """Identify the physical fan independently of its entity presentation."""
        ...

    @property
    def reading_available(self) -> bool:
        """Whether the source permits displaying the current fan state."""
        ...

    @property
    def write_available(self) -> bool:
        """Describe command readiness, not validity of every possible request."""
        ...

    def read_state(self) -> FanState:
        """Read the selected mode's fan capabilities and state."""
        ...

    def require_write_support(self) -> None:
        """Reject writes after installation support is lost."""
        ...

    async def set_speed(self, speed: int) -> bool:
        """Set a numbered speed, returning whether a command was sent."""
        ...

    async def set_preset(self, preset: str) -> bool:
        """Set a preset, returning whether a command was sent."""
        ...

    async def turn_off(self) -> bool:
        """Stop the fan, returning whether a command was sent."""
        ...
