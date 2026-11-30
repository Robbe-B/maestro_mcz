"""Semantic fan readings and operations, independent of transport and UI."""

from dataclasses import dataclass
from typing import Protocol

from .types import FeatureDefinition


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


class Fan(Protocol):
    """Expose one physical fan without response fields or command addresses."""

    @property
    def definition(self) -> FeatureDefinition:
        """Identify the physical fan independently of its entity presentation."""
        ...

    @property
    def reading_available(self) -> bool:
        """Whether the fan's current reading can be used."""
        ...

    @property
    def write_available(self) -> bool:
        """Whether the active fan control is available."""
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
