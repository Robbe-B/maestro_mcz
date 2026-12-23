"""Join prepared semantic operations without knowing their acquisition or transport."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace

from .features.catalogue import (
    FeatureInstanceKey,
    ResolvedFeature,
    StoveFeatures,
    feature_instance_key,
    match_feature_entry,
    matches_feature_instance,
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
    FeatureValue,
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
        self,
        declaration: Callable[[], ResolvedFeature[Action]],
        selected: Callable[[], Action | None],
    ) -> None:
        self.definition = declaration().operation.definition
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


def _reading[T](
    definition: FeatureDefinition, selected: Callable[[], Reading[T] | None]
) -> CachedReading[T]:
    """Adapt only the selected prepared source; unknown never falls through to another."""

    def available() -> bool:
        source = selected()
        return source is not None and source.supported and source.available

    def value() -> T | None:
        source = selected()
        # The owner decides whether unavailable evidence still has a cached value.
        return source.value if source is not None and source.supported else None

    return CachedReading(definition, value, available)


def compose_reading[T](
    declaration: Callable[[], ResolvedFeature[Reading[T]]],
    selected: Callable[[], Reading[T] | None],
) -> CachedReading[T]:
    """Prepare a reading consumer without changing its source declaration."""
    return _reading(declaration().operation.definition, selected)


def compose_sensor_reading(
    declaration: Callable[[], ResolvedFeature[SensorReading]],
    selected: Callable[[], SensorReading | None],
) -> CachedReading[FeatureValue]:
    """Preserve the scalar/text reading contract without weakening family types."""
    reading = _reading(declaration().operation.definition, selected)

    def raw_text() -> str | None:
        source = selected()
        return source.raw_text if source is not None and source.supported else None

    return CachedReading(
        reading.definition,
        reading.read,
        reading.is_available,
        read_raw_text=raw_text,
    )


def _setting[T](
    definition: FeatureDefinition, selected: Callable[[], Setting[T] | None]
) -> CachedSetting[T]:
    """Capture one selected command implementation and never reroute an uncertain write."""
    reading = _reading(definition, selected)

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


def compose_setting[T](
    declaration: Callable[[], ResolvedFeature[Setting[T]]],
    selected: Callable[[], Setting[T] | None],
) -> CachedSetting[T]:
    """Prepare one selected command path over its independent declaration."""
    return _setting(declaration().operation.definition, selected)


def compose_choice(
    declaration: Callable[[], ResolvedFeature[ChoiceSetting]],
    selected: Callable[[], ChoiceSetting | None],
) -> CachedChoiceSetting:
    """Keep declared choices during unavailable or source-free recovery phases."""
    definition = declaration().operation.definition
    setting = _setting(definition, selected)

    def options() -> tuple[str, ...]:
        capabilities = declaration().choices
        return capabilities.options if capabilities is not None else ()

    return CachedChoiceSetting(
        definition,
        setting.read,
        setting.is_available,
        setting.can_write,
        setting.write,
        options,
    )


def compose_numeric(
    declaration: Callable[[], ResolvedFeature[NumericSetting]],
    selected: Callable[[], NumericSetting | None],
) -> CachedNumericSetting:
    """Read model limits independently of executable-source admission."""
    definition = declaration().operation.definition
    setting = _setting(definition, selected)

    def bounds() -> NumericRange | None:
        capabilities = declaration().numeric
        return capabilities.bounds if capabilities is not None else None

    return CachedNumericSetting(
        definition,
        setting.read,
        setting.is_available,
        setting.can_write,
        setting.write,
        bounds,
    )


def compose_clock(
    declaration: Callable[[], ResolvedFeature[Clock]],
    selected: Callable[[], Clock | None],
) -> CachedClock:
    """Keep calendar metadata and writes on the same selected source."""
    definition = declaration().operation.definition
    setting = _setting(definition, selected)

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
        self,
        declaration: Callable[[], ResolvedFeature[Fan]],
        selected: Callable[[], Fan | None],
    ) -> None:
        self.definition = declaration().operation.definition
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
        if source is None:
            raise FeatureUnavailable("The selected fan is unavailable")
        return source

    def require_write_support(self) -> None:
        self._command_source().require_write_support()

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
        declaration: Callable[[], ResolvedFeature[ClimateFeature]],
        selected: Callable[[], ClimateFeature | None],
    ) -> None:
        self.definition = declaration().operation.definition
        self._declaration = declaration
        self._selected = selected

    @property
    def capabilities(self) -> ClimateCapabilities:
        """A missing active source does not revoke the model's thermostat metadata."""
        return self._declaration().climate or ClimateCapabilities(False, None, None)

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
        self,
        declaration: Callable[[], ResolvedFeature[WaterHeater]],
        selected: Callable[[], WaterHeater | None],
    ) -> None:
        self.definition = declaration().operation.definition
        self._declaration = declaration
        self._selected = selected

    def capabilities(self) -> WaterCapabilities:
        """Use the current normalized tank declaration, not a copied source snapshot."""
        capabilities = self._declaration().water_heater
        return (
            capabilities()
            if capabilities is not None
            else WaterCapabilities(None, None)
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
            [
                Callable[[], ResolvedFeature[Operation]],
                Callable[[], Operation | None],
            ],
            Operation,
        ],
    ) -> None:
        self.key = feature_instance_key(
            entry.operation.definition, entry.presentation_key, entry.identity_suffix
        )
        self.sources: dict[str, Operation] = {}
        self.eligible = True
        self._active_source = active_source
        self.declaration = entry
        self.operation = compose(lambda: self.declaration, self._selected)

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
            self.declaration = entry


def join_features[
    Operation: Reading[object] | Action | Fan | ClimateFeature | WaterHeater
](
    entries: list[ResolvedFeature[Operation]],
    prepared: Sequence[ResolvedFeature[Operation]],
    resources: list[ConfiguredFeature[Operation]],
    *,
    source: str,
    active_source: Callable[[], str | None],
    compose: Callable[
        [Callable[[], ResolvedFeature[Operation]], Callable[[], Operation | None]],
        Operation,
    ],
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

    def bind(
        configured: ConfiguredFeature[Operation],
        entry: ResolvedFeature[Operation] | None,
    ) -> None:
        configured.bind_entry(entry, existing_source, require_existing)
        if entry is not None:
            index = next(
                index for index, candidate in enumerate(entries) if candidate is entry
            )
            # The consumer gets a wrapper. The declaration keeps its actual source.
            entries[index] = replace(entry, operation=configured.operation)

    for candidate in prepared:
        key = feature_instance_key(
            candidate.operation.definition,
            candidate.presentation_key,
            candidate.identity_suffix,
        )
        entry = find_entry(key)
        configured = next(
            (
                item
                for item in resources
                if item.key == key and id(item) not in used_resources
            ),
            None,
        )
        if configured is None:
            configured = next(
                (
                    item
                    for item in resources
                    if id(item) not in used_resources
                    and matches_feature_instance(item.key, key)
                ),
                None,
            )
        if configured is None:
            if require_existing and entry is None:
                continue
            configured = ConfiguredFeature(candidate, active_source, compose)
            resources.append(configured)
        used_resources.add(id(configured))
        if candidate.operation is not configured.operation:
            configured.sources[source] = candidate.operation
        bind(configured, entry)
        if entry is None:
            if require_existing:
                continue
            entry = replace(candidate, operation=configured.operation)
            entries.append(entry)
            used_entries.add(len(entries) - 1)
    for configured in resources:
        if id(configured) not in used_resources:
            configured.sources.pop(source, None)
            entry = find_entry(configured.key)
            bind(configured, entry)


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
            [
                Callable[[], ResolvedFeature[Operation]],
                Callable[[], Operation | None],
            ],
            Operation,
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
        compose_sensor_reading,
        declared=require_existing_readings,
    )
    join(catalogue.updates, prepared.updates, resources.updates, compose_reading)
    join(
        catalogue.system_info,
        prepared.system_info,
        resources.system_info,
        compose_sensor_reading,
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
