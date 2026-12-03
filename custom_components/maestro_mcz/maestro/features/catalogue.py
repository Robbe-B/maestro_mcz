"""Resolved semantic operations, preserving distinct alternatives and instances."""

from dataclasses import dataclass, field

from .climate import ClimateFeature
from .fan import Fan
from .types import (
    Action,
    ChoiceSetting,
    Clock,
    NumericSetting,
    Reading,
    SensorReading,
    Setting,
)
from .water_heater import WaterHeater


@dataclass
class ResolvedFeature[T]:
    """One operation with an opaque presentation reference, not a wire address.

    The reference selects consumer-owned metadata. An optional instance suffix
    preserves historical identities where several controls share one meaning.
    Neither field grants support, carries HA types or is used to send commands.
    """

    operation: T
    presentation_key: str
    identity_suffix: str | None = None


@dataclass
class StoveFeatures:
    """Ordered resolved instances; semantic keys alone cannot identify alternatives."""

    numbers: list[ResolvedFeature[NumericSetting]] = field(default_factory=list)
    switches: list[ResolvedFeature[Setting[bool]]] = field(default_factory=list)
    choices: list[ResolvedFeature[ChoiceSetting]] = field(default_factory=list)
    actions: list[ResolvedFeature[Action]] = field(default_factory=list)
    clocks: list[ResolvedFeature[Clock]] = field(default_factory=list)
    clock_sync: list[ResolvedFeature[Clock]] = field(default_factory=list)
    readings: list[ResolvedFeature[SensorReading]] = field(default_factory=list)
    binary_readings: list[ResolvedFeature[Reading[bool]]] = field(default_factory=list)
    system_info: list[ResolvedFeature[SensorReading]] = field(default_factory=list)
    climates: list[ResolvedFeature[ClimateFeature]] = field(default_factory=list)
    fans: list[ResolvedFeature[Fan]] = field(default_factory=list)
    water_heaters: list[ResolvedFeature[WaterHeater]] = field(default_factory=list)
    deferred: dict[str, str] = field(default_factory=dict)
