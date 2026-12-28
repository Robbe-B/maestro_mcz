"""Resolved semantic operations, preserving distinct alternatives and instances."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from typing import NamedTuple, Self

from .climate import ClimateCapabilities, ClimateFeature
from .fan import Fan, FanModes
from .installation import ModelRequirement
from .types import (
    Action,
    ChoiceSetting,
    Clock,
    ClockCapabilities,
    FeatureDefinition,
    NumericRange,
    NumericSetting,
    Reading,
    SensorReading,
    Setting,
)
from .updates import FirmwareInfo
from .water_heater import WaterCapabilities, WaterHeater


@dataclass(frozen=True)
class ChoiceCapabilities:
    """Normalized model choices, independent of any executable source."""

    read_options: Callable[[], tuple[str, ...]]

    @property
    def options(self) -> tuple[str, ...]:
        return self.read_options()


@dataclass(frozen=True)
class NumericCapabilities:
    """Declared limits and model permission, neither derived from a live value.

    ``enabled`` grants model permission only; bounds may remain useful while
    writes are denied. Installation eligibility belongs to ``ModelRequirement``.
    """

    read_bounds: Callable[[], NumericRange | None]
    enabled: Callable[[], bool] = lambda: True

    @property
    def bounds(self) -> NumericRange | None:
        return self.read_bounds()


@dataclass
class ResolvedFeature[T]:
    """One operation with an opaque presentation reference, not a wire address.

    The reference selects consumer-owned metadata. An optional instance suffix
    preserves historical identities where several controls share one meaning.
    Neither field grants support, carries HA types or is used to send commands.

    Capabilities describe what the model declares. ``requirement`` separately
    evaluates installation eligibility; enabled callbacks carry model permission.
    The operation owns observation availability and admitted execution. Retaining
    this declaration during connection loss must not erase its choices or limits.
    """

    operation: T
    presentation_key: str
    identity_suffix: str | None = None
    choices: ChoiceCapabilities | None = None
    numeric: NumericCapabilities | None = None
    fan_modes: Callable[[], FanModes] | None = None
    climate: ClimateCapabilities | None = None
    clock: ClockCapabilities | None = None
    water_heater: Callable[[], WaterCapabilities] | None = None
    requirement: ModelRequirement = field(default_factory=ModelRequirement)
    action_enabled: Callable[[], bool] | None = None
    setting_enabled: Callable[[], bool] | None = None


class FeatureInstanceKey(NamedTuple):
    """A retained source reference; presentation is not cross-transport identity."""

    semantic_key: str
    presentation_key: str
    identity_suffix: str | None


def feature_instance_key(
    definition: FeatureDefinition, presentation_key: str, identity_suffix: str | None
) -> FeatureInstanceKey:
    """Retain consumer presentation within a source, never reinterpret it as wire identity."""
    return FeatureInstanceKey(definition.key, presentation_key, identity_suffix)


def matches_feature_instance(
    candidate: FeatureInstanceKey, requested: FeatureInstanceKey
) -> bool:
    """Match semantic instances without treating presentation as transport identity."""
    return candidate.semantic_key == requested.semantic_key and (
        requested.identity_suffix is None
        or candidate.identity_suffix == requested.identity_suffix
    )


def take_retained[T](retained: list[T], matches: Callable[[T], bool]) -> T | None:
    """Consume one cache owner, leaving binding equality with the concrete caller."""
    for index, operation in enumerate(retained):
        if matches(operation):
            return retained.pop(index)
    return None


def match_feature_entry[
    Operation: Reading[object] | Action | Fan | ClimateFeature | WaterHeater
](
    entries: Sequence[ResolvedFeature[Operation]],
    key: FeatureInstanceKey,
    consumed: set[int],
) -> ResolvedFeature[Operation] | None:
    """Pair semantic instances in order, allowing an unspecified candidate suffix.

    Presentation references may differ across transports. They distinguish
    retained source alternatives but do not grant support or constrain pairing.
    Consume list positions so repeated identical instances remain distinct.
    """
    for index, entry in enumerate(entries):
        if index not in consumed and matches_feature_instance(
            feature_instance_key(
                entry.operation.definition,
                entry.presentation_key,
                entry.identity_suffix,
            ),
            key,
        ):
            consumed.add(index)
            return entry
    return None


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
    updates: list[ResolvedFeature[Reading[FirmwareInfo]]] = field(default_factory=list)
    deferred: dict[str, str] = field(default_factory=dict)

    def copy(self) -> Self:
        """Create a publication's containers while retaining declarations and sources.

        Assembly may replace entries and filter observed families. It must not
        edit the transport owner's normalized declarations or executable sources.
        """
        return replace(
            self,
            numbers=list(self.numbers),
            switches=list(self.switches),
            choices=list(self.choices),
            actions=list(self.actions),
            clocks=list(self.clocks),
            clock_sync=list(self.clock_sync),
            readings=list(self.readings),
            binary_readings=list(self.binary_readings),
            system_info=list(self.system_info),
            climates=list(self.climates),
            fans=list(self.fans),
            water_heaters=list(self.water_heaters),
            updates=list(self.updates),
            deferred=dict(self.deferred),
        )
