"""Join prepared semantic operations without knowing their acquisition or transport."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from .features.catalogue import (
    FeatureInstanceKey,
    ResolvedFeature,
    StoveFeatures,
    feature_instance_key,
    match_feature_entry,
)
from .features.climate import ClimateCapabilities, ClimateFeature, ClimateState
from .features.errors import FeatureUnavailable
from .features.fan import Fan, FanState
from .features.types import (
    Action,
    CachedChoiceSetting,
    CachedClock,
    CachedNumericSetting,
    CachedReading,
    CachedSetting,
    ChoiceSetting,
    Clock,
    FeatureDefinition,
    NumericRange,
    NumericSetting,
    Reading,
    SensorReading,
    Setting,
)
from .features.updates import FirmwareInfo
from .features.water_heater import WaterCapabilities, WaterHeater, WaterHeaterState


class ComposedAction:
    """Select one prepared action without replaying or inferring its outcome."""

    def __init__(
        self, definition: FeatureDefinition, selected: Callable[[], Action | None]
    ) -> None:
        self.definition = definition
        self._selected = selected

    @property
    def supported(self) -> bool:
        source = self._selected()
        return source is not None and source.supported

    @property
    def available(self) -> bool:
        source = self._selected()
        return source is not None and source.supported and source.available

    async def invoke(self) -> None:
        source = self._selected()
        if source is None or not source.supported or not source.available:
            raise FeatureUnavailable("The selected action is unavailable")
        await source.invoke()


def compose_reading[T](
    definition: FeatureDefinition, selected: Callable[[], Reading[T] | None]
) -> CachedReading[T]:
    """Adapt only the selected prepared source; unknown never falls through to another."""

    def available() -> bool:
        source = selected()
        return source is not None and source.supported and source.available

    def value() -> T | None:
        source = selected()
        return (
            source.value
            if source is not None and source.supported and source.available
            else None
        )

    return CachedReading(definition, value, available)


def compose_setting[T](
    definition: FeatureDefinition, selected: Callable[[], Setting[T] | None]
) -> CachedSetting[T]:
    """Capture one selected command implementation and never reroute an uncertain write."""
    reading = compose_reading(definition, selected)

    def writable() -> bool:
        source = selected()
        return source is not None and source.supported and source.writable

    async def write(value: T) -> None:
        source = selected()
        if source is None or not source.supported or not source.writable:
            raise FeatureUnavailable("The selected setting is unavailable")
        await source.set_value(value)

    return CachedSetting(
        definition, reading.read, reading.is_available, writable, write
    )


def compose_choice(
    definition: FeatureDefinition, selected: Callable[[], ChoiceSetting | None]
) -> CachedChoiceSetting:
    """Preserve the selected source's choice metadata without adding transport policy."""
    setting = compose_setting(definition, selected)

    def options() -> tuple[str, ...]:
        source = selected()
        return source.options if source is not None else ()

    return CachedChoiceSetting(
        definition,
        setting.read,
        setting.is_available,
        setting.can_write,
        setting.write,
        options,
    )


def compose_numeric(
    definition: FeatureDefinition, selected: Callable[[], NumericSetting | None]
) -> CachedNumericSetting:
    """Preserve selected numeric metadata without duplicating selection or validation."""
    setting = compose_setting(definition, selected)

    def bounds() -> NumericRange | None:
        source = selected()
        return source.bounds if source is not None else None

    return CachedNumericSetting(
        definition,
        setting.read,
        setting.is_available,
        setting.can_write,
        setting.write,
        bounds,
    )


def compose_clock(
    definition: FeatureDefinition, selected: Callable[[], Clock | None]
) -> CachedClock:
    """Keep calendar metadata and writes on the same selected source."""
    setting = compose_setting(definition, selected)

    def weekday() -> int | None:
        source = selected()
        return source.weekday if source is not None and source.available else None

    def afternoon() -> bool | None:
        source = selected()
        return source.afternoon if source is not None and source.available else None

    return CachedClock(
        definition,
        setting.read,
        setting.is_available,
        setting.can_write,
        setting.write,
        weekday,
        afternoon,
    )


class ComposedFan:
    """Keep the existing composite contract over exactly one selected source."""

    def __init__(
        self, definition: FeatureDefinition, selected: Callable[[], Fan | None]
    ) -> None:
        self.definition = definition
        self._selected = selected

    @property
    def reading_available(self) -> bool:
        source = self._selected()
        return source is not None and source.reading_available

    @property
    def write_available(self) -> bool:
        source = self._selected()
        return source is not None and source.write_available

    def read_state(self) -> FanState:
        source = self._selected()
        return (
            source.read_state()
            if source is not None
            else FanState(False, 0, None, None, None, None, None)
        )

    def _command_source(self) -> Fan:
        source = self._selected()
        if source is None or not source.write_available:
            raise FeatureUnavailable("The selected fan is unavailable")
        source.require_write_support()
        return source

    def require_write_support(self) -> None:
        self._command_source()

    async def set_speed(self, speed: int) -> bool:
        return await self._command_source().set_speed(speed)

    async def set_preset(self, preset: str) -> bool:
        return await self._command_source().set_preset(preset)

    async def turn_off(self) -> bool:
        return await self._command_source().turn_off()


class ComposedClimate:
    """Keep declaration metadata even when no source currently owns the stove."""

    def __init__(
        self,
        definition: FeatureDefinition,
        selected: Callable[[], ClimateFeature | None],
    ) -> None:
        self.definition = definition
        self._selected = selected
        self.capabilities = ClimateCapabilities(False, None, None)

    @property
    def available(self) -> bool:
        source = self._selected()
        return source is not None and source.available

    @property
    def state(self) -> ClimateState:
        source = self._selected()
        return (
            source.state
            if source is not None and source.available
            else ClimateState(None, None, None, None, None)
        )

    def _command_source(self) -> ClimateFeature:
        source = self._selected()
        if source is None:
            raise FeatureUnavailable("The selected climate is unavailable")
        return source

    async def set_heating_enabled(self, enabled: bool) -> bool:
        return await self._command_source().set_heating_enabled(enabled)

    async def set_target_temperature(self, temperature: float) -> bool:
        return await self._command_source().set_target_temperature(temperature)

    async def set_preset(self, preset: str) -> bool:
        return await self._command_source().set_preset(preset)


class ComposedWaterHeater:
    """Keep independent water readings and one selected target-command source."""

    def __init__(
        self, definition: FeatureDefinition, selected: Callable[[], WaterHeater | None]
    ) -> None:
        self.definition = definition
        self._selected = selected
        self.capabilities: Callable[[], WaterCapabilities] = lambda: WaterCapabilities(
            None, None
        )

    @property
    def reading_precision(self) -> float | None:
        return self.capabilities().precision

    @property
    def reading_available(self) -> bool:
        source = self._selected()
        return source is not None and source.reading_available

    @property
    def write_available(self) -> bool:
        source = self._selected()
        return source is not None and source.write_available

    @property
    def power_on(self) -> bool | None:
        source = self._selected()
        return source.power_on if source is not None else None

    def bounds(self) -> tuple[float, float] | None:
        source = self._selected()
        if source is not None:
            return source.bounds()
        bounds = self.capabilities().bounds
        return (bounds.minimum, bounds.maximum) if bounds is not None else None

    def read_state(self) -> WaterHeaterState:
        source = self._selected()
        return (
            source.read_state()
            if source is not None
            else WaterHeaterState(
                None,
                None,
                self.bounds(),
                False,
                (bounds := self.capabilities().bounds) is not None and bounds.integer,
            )
        )

    async def set_target(self, temperature: object) -> None:
        source = self._selected()
        if source is None:
            raise FeatureUnavailable("The selected water heater is unavailable")
        await source.set_target(temperature)


class ConfiguredFeature[
    Operation: Reading[object] | Action | Fan | ClimateFeature | WaterHeater
]:
    """Retain one consumer operation over caller-named, already-prepared sources.

    The caller owns selection and catalogue eligibility. Source names have no
    meaning here; construction, freshness and protocol details stay with sources.
    """

    def __init__(
        self,
        entry: ResolvedFeature[Operation],
        active_source: Callable[[], str | None],
        compose: Callable[
            [FeatureDefinition, Callable[[], Operation | None]], Operation
        ],
    ) -> None:
        self.key = feature_instance_key(
            entry.operation.definition, entry.presentation_key, entry.identity_suffix
        )
        self.sources: dict[str, Operation] = {}
        self.eligible = True
        self._active_source = active_source
        self.operation = compose(entry.operation.definition, self._selected)

    def _selected(self) -> Operation | None:
        name = self._active_source()
        return self.sources.get(name) if self.eligible and name is not None else None

    def bind_entry(
        self,
        entry: ResolvedFeature[Operation] | None,
        existing_source: str | None,
        require_existing: bool,
    ) -> None:
        """Refresh catalogue eligibility without replacing a source with our wrapper."""
        self.eligible = not require_existing or entry is not None
        if existing_source is not None:
            if entry is None:
                self.sources.pop(existing_source, None)
            elif entry.operation is not self.operation:
                self.sources[existing_source] = entry.operation
        if entry is not None:
            if (
                isinstance(self.operation, ComposedClimate)
                and entry.climate is not None
            ):
                self.operation.capabilities = entry.climate
            if (
                isinstance(self.operation, ComposedWaterHeater)
                and entry.water_heater is not None
            ):
                self.operation.capabilities = entry.water_heater
            entry.operation = self.operation


def join_features[
    Operation: Reading[object] | Action | Fan | ClimateFeature | WaterHeater
](
    entries: list[ResolvedFeature[Operation]],
    prepared: Sequence[ResolvedFeature[Operation]],
    resources: list[ConfiguredFeature[Operation]],
    *,
    source: str,
    active_source: Callable[[], str | None],
    compose: Callable[[FeatureDefinition, Callable[[], Operation | None]], Operation],
    existing_source: str | None = None,
    require_existing: bool = False,
) -> None:
    """Join semantic instances, preserving opaque presentation and registry identities.

    ``existing_source`` names the owner of unwrapped catalogue operations, when
    integrating into an already-populated catalogue. Passing our own wrapper back
    must not replace that source. Controls require an eligible catalogue entry;
    independently observed readings may supply their own discovery entries.
    Repeated instances are paired in order, never collapsed by semantic key.
    """
    used_resources: set[int] = set()
    used_entries: set[int] = set()

    def find_entry(
        key: FeatureInstanceKey,
    ) -> ResolvedFeature[Operation] | None:
        return match_feature_entry(entries, key, used_entries)

    for candidate in prepared:
        key = feature_instance_key(
            candidate.operation.definition,
            candidate.presentation_key,
            candidate.identity_suffix,
        )
        configured = next(
            (
                item
                for item in resources
                if item.key == key and id(item) not in used_resources
            ),
            None,
        )
        entry = find_entry(key)
        if configured is None:
            if require_existing and entry is None:
                continue
            configured = ConfiguredFeature(candidate, active_source, compose)
            resources.append(configured)
        used_resources.add(id(configured))
        configured.sources[source] = candidate.operation
        configured.bind_entry(entry, existing_source, require_existing)
        if entry is None:
            if require_existing:
                continue
            entry = ResolvedFeature(
                configured.operation,
                candidate.presentation_key,
                candidate.identity_suffix,
            )
            entries.append(entry)
            used_entries.add(len(entries) - 1)
    for configured in resources:
        if id(configured) not in used_resources:
            configured.sources.pop(source, None)
            entry = find_entry(configured.key)
            configured.bind_entry(entry, existing_source, require_existing)


@dataclass
class ConfiguredFeatures:
    """Retained composition resources for the supported prepared operation families."""

    readings: list[ConfiguredFeature[SensorReading]] = field(default_factory=list)
    binary_readings: list[ConfiguredFeature[Reading[bool]]] = field(
        default_factory=list
    )
    system_info: list[ConfiguredFeature[SensorReading]] = field(default_factory=list)
    settings: list[ConfiguredFeature[Setting[bool]]] = field(default_factory=list)
    actions: list[ConfiguredFeature[Action]] = field(default_factory=list)
    choices: list[ConfiguredFeature[ChoiceSetting]] = field(default_factory=list)
    numbers: list[ConfiguredFeature[NumericSetting]] = field(default_factory=list)
    fans: list[ConfiguredFeature[Fan]] = field(default_factory=list)
    climates: list[ConfiguredFeature[ClimateFeature]] = field(default_factory=list)
    water_heaters: list[ConfiguredFeature[WaterHeater]] = field(default_factory=list)
    clocks: list[ConfiguredFeature[Clock]] = field(default_factory=list)
    clock_sync: list[ConfiguredFeature[Clock]] = field(default_factory=list)
    updates: list[ConfiguredFeature[Reading[FirmwareInfo]]] = field(
        default_factory=list
    )

    def prepared_source(self, source: str) -> StoveFeatures:
        """Expose retained source operations to their owner without sharing composition state."""

        def entries[
            Operation: Reading[object] | Action | Fan | ClimateFeature | WaterHeater
        ](
            resources: list[ConfiguredFeature[Operation]],
        ) -> list[ResolvedFeature[Operation]]:
            return [
                ResolvedFeature(
                    item.sources[source],
                    item.key.presentation_key,
                    item.key.identity_suffix,
                )
                for item in resources
                if source in item.sources
            ]

        return StoveFeatures(
            readings=entries(self.readings),
            binary_readings=entries(self.binary_readings),
            system_info=entries(self.system_info),
            switches=entries(self.settings),
            actions=entries(self.actions),
            choices=entries(self.choices),
            numbers=entries(self.numbers),
            fans=entries(self.fans),
            climates=entries(self.climates),
            water_heaters=entries(self.water_heaters),
            clocks=entries(self.clocks),
            clock_sync=entries(self.clock_sync),
            updates=entries(self.updates),
        )


def join_prepared_features(
    catalogue: StoveFeatures,
    prepared: StoveFeatures,
    resources: ConfiguredFeatures,
    *,
    source: str,
    active_source: Callable[[], str | None],
    existing_source: str | None = None,
    require_existing_readings: bool = False,
) -> None:
    """Compose supported families once for any owner of prepared operations.

    Controls require declared catalogue entries; observed readings may discover
    themselves. Adding bindings or another source does not change this dispatch.
    """

    def join[Operation: Reading[object] | Action | Fan | ClimateFeature | WaterHeater](
        entries: list[ResolvedFeature[Operation]],
        candidates: list[ResolvedFeature[Operation]],
        retained: list[ConfiguredFeature[Operation]],
        compose: Callable[
            [FeatureDefinition, Callable[[], Operation | None]], Operation
        ],
        *,
        declared: bool = False,
    ) -> None:
        join_features(
            entries,
            candidates,
            retained,
            source=source,
            existing_source=existing_source,
            active_source=active_source,
            compose=compose,
            require_existing=declared,
        )

    join(
        catalogue.readings,
        prepared.readings,
        resources.readings,
        compose_reading,
        declared=require_existing_readings,
    )
    join(catalogue.updates, prepared.updates, resources.updates, compose_reading)
    join(
        catalogue.system_info,
        prepared.system_info,
        resources.system_info,
        compose_reading,
        declared=require_existing_readings,
    )
    join(
        catalogue.binary_readings,
        prepared.binary_readings,
        resources.binary_readings,
        compose_reading,
        declared=require_existing_readings,
    )
    join(
        catalogue.switches,
        prepared.switches,
        resources.settings,
        compose_setting,
        declared=True,
    )
    join(
        catalogue.actions,
        prepared.actions,
        resources.actions,
        ComposedAction,
        declared=True,
    )
    join(
        catalogue.choices,
        prepared.choices,
        resources.choices,
        compose_choice,
        declared=True,
    )
    join(
        catalogue.numbers,
        prepared.numbers,
        resources.numbers,
        compose_numeric,
        declared=True,
    )
    join(catalogue.fans, prepared.fans, resources.fans, ComposedFan, declared=True)
    join(
        catalogue.water_heaters,
        prepared.water_heaters,
        resources.water_heaters,
        ComposedWaterHeater,
        declared=True,
    )
    join(
        catalogue.climates,
        prepared.climates,
        resources.climates,
        ComposedClimate,
        declared=True,
    )
    join(
        catalogue.clocks,
        prepared.clocks,
        resources.clocks,
        compose_clock,
        declared=True,
    )
    join(
        catalogue.clock_sync,
        prepared.clock_sync,
        resources.clock_sync,
        compose_clock,
        declared=True,
    )
