"""Scenarios for one physical stove's model features across execution backends."""

import ast
import asyncio
import logging
from copy import deepcopy
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from importlib.util import resolve_name
from pathlib import Path
from unittest.mock import AsyncMock, Mock, PropertyMock, call, patch

import pytest

from custom_components.maestro_mcz.entity_setup import number_features
from custom_components.maestro_mcz.maestro.ble import feature_bindings as ble_bindings
from custom_components.maestro_mcz.maestro.ble.controller.controller_interface import (
    BleRegisterValues,
)
from custom_components.maestro_mcz.maestro.ble.data import BleData
from custom_components.maestro_mcz.maestro.ble.features import BleOperations
from custom_components.maestro_mcz.maestro.ble.operations.climate import (
    BleClimateFeature,
)
from custom_components.maestro_mcz.maestro.ble.operations.clock import BleClock
from custom_components.maestro_mcz.maestro.ble.operations.fan import BleFan
from custom_components.maestro_mcz.maestro.ble.operations.readings import BleReading
from custom_components.maestro_mcz.maestro.ble.operations.settings import (
    BleChoiceSetting,
    BleNumericSetting,
    BleSetting,
)
from custom_components.maestro_mcz.maestro.cloud import feature_bindings
from custom_components.maestro_mcz.maestro.cloud.binding_types import (
    CloudInstallationRule,
    StoveGeneration,
)
from custom_components.maestro_mcz.maestro.cloud.features import (
    prepare_features as prepare_cloud_features,
)
from custom_components.maestro_mcz.maestro.cloud.model_features import (
    decode_model_features,
)
from custom_components.maestro_mcz.maestro.cloud.model_metadata import SavedModelRequest
from custom_components.maestro_mcz.maestro.cloud.model_value_reader import (
    installation_facts,
)
from custom_components.maestro_mcz.maestro.feature_mappings import (
    ConfiguredFeatures,
    compose_choice,
    compose_reading,
    compose_setting,
    join_features,
    join_prepared_features,
)
from custom_components.maestro_mcz.maestro.features.catalogue import (
    ChoiceCapabilities,
    NumericCapabilities,
    ResolvedFeature,
    StoveFeatures,
)
from custom_components.maestro_mcz.maestro.features.climate import (
    ClimateCapabilities,
    ClimateState,
    HeatingActivity,
)
from custom_components.maestro_mcz.maestro.features.definitions import FEATURES
from custom_components.maestro_mcz.maestro.features.errors import FeatureUnavailable
from custom_components.maestro_mcz.maestro.features.fan import (
    FanCapabilities,
    FanState,
    validate_fan_speed,
)
from custom_components.maestro_mcz.maestro.features.identity import StoveIdentity
from custom_components.maestro_mcz.maestro.features.installation import (
    InstallationSupport,
)
from custom_components.maestro_mcz.maestro.features.types import (
    CachedChoiceSetting,
    CachedNumericSetting,
    CachedReading,
    CachedSetting,
    ClockCapabilities,
    FeatureDefinition,
    NumericRange,
    validate_numeric_value,
)
from custom_components.maestro_mcz.maestro.features.unavailable import (
    UnavailableAction,
    UnavailableChoiceSetting,
    UnavailableClimate,
    UnavailableFan,
    UnavailableNumericSetting,
    UnavailableReading,
    UnavailableSetting,
)
from custom_components.maestro_mcz.maestro.stove import MaestroStove
from custom_components.maestro_mcz.model_cache import ModelCache


def ble_command_writer():
    """Execute prepared payloads at a fake admission boundary and record only dispatched words."""
    dispatched = AsyncMock()

    async def submit(*args, validate=None):
        if validate is not None:
            validate()
        prepared = tuple(value() if callable(value) else value for value in args)
        await dispatched(*prepared)

    return dispatched, submit


@pytest.mark.parametrize(
    "words,age,origin,expected_value,expected_weekday,expected_format",
    [
        (
            (0x021D, 2028, 0x1700, 0x013B, 0),
            0,
            "live",
            datetime(2028, 2, 29, 0, 23, 59, tzinfo=UTC),
            1,
            False,
        ),
        ((0x021E, 2028, 0, 0, 1), 0, "live", None, 0, True),
        (
            (0x011F, 2028, 0, 0xFF00, 2),
            0,
            "live",
            datetime(2028, 1, 31, tzinfo=UTC),
            None,
            None,
        ),
        ((0x011F, 2028, 0, 0, 1), 31, "live", None, None, None),
        ((0x011F, 2028, 0, 0, 1), -1, "live", None, None, None),
        ((0x011F, 2028, 0, 0, 1), 0, "mocked_diagnostics", None, None, None),
    ],
)
async def test_ble_clock_uses_only_valid_current_calendar_evidence(
    words, age, origin, expected_value, expected_weekday, expected_format
):
    """Malformed dates and stale recordings must not turn into the host's current clock."""
    # 1. One complete capture independently supplies calendar, weekday and format evidence.
    write, submit = ble_command_writer()
    clock = BleClock(
        ble_bindings.CLOCK,
        lambda: True,
        submit,
        lambda: UTC,
        ClockCapabilities(
            ("year", "month", "day", "hour", "minute", "second", "weekday", "afternoon")
        ),
    )
    clock.data = BleData(
        (
            BleRegisterValues(
                900, words, datetime.now(UTC) - timedelta(seconds=age), origin
            ),
        )
    )
    # 2. Read the actual prepared clock without fetching or fabricating components.
    assert clock.value == expected_value
    assert clock.weekday == expected_weekday
    assert clock.afternoon is expected_format
    # 3. Missing calendar or format evidence cannot authorize a command.
    if expected_value is None or expected_format is None:
        with pytest.raises(FeatureUnavailable):
            await clock.set_value(datetime(2028, 1, 31, tzinfo=UTC))
    write.assert_not_awaited()


@pytest.mark.parametrize("year", [1999, 2100])
async def test_ble_clock_rejects_century_aliases_before_a_command(year):
    """A full-year protocol field must not bypass the RTC's two-digit year encoding."""
    # 1. The clock has genuine readback, including the format flag to preserve.
    write, submit = ble_command_writer()
    clock = BleClock(
        ble_bindings.CLOCK,
        lambda: True,
        submit,
        lambda: UTC,
        ClockCapabilities(
            ("year", "month", "day", "hour", "minute", "second", "weekday", "afternoon")
        ),
    )
    clock.data = BleData(
        (BleRegisterValues(900, (0x011F, 2028, 0, 0, 1), datetime.now(UTC), "live"),)
    )
    # 2. Request a year that the physical conversion would alias into another century.
    with pytest.raises(FeatureUnavailable, match="2000 through 2099"):
        await clock.set_value(datetime(year, 1, 1, tzinfo=UTC))
    # 3. Validation happens before either an acknowledged or an uncertain write.
    write.assert_not_awaited()


def test_ble_clock_requires_one_complete_capture():
    """Adjacent partial captures must not fabricate a coherent calendar observation."""
    # 1. All five words exist, but no capture owns the complete declared span.
    clock = BleClock(
        ble_bindings.CLOCK,
        lambda: True,
        AsyncMock(),
        lambda: UTC,
        ClockCapabilities(
            ("year", "month", "day", "hour", "minute", "second", "weekday", "afternoon")
        ),
    )
    captured = datetime.now(UTC)
    clock.data = BleData(
        (
            BleRegisterValues(900, (0x011F, 2028, 0), captured, "live"),
            BleRegisterValues(903, (0, 1), captured, "live"),
        )
    )
    # 2. No combination or missing-word fill is allowed.
    assert clock.value is None
    assert not clock.available
    assert not clock.writable


@pytest.mark.parametrize("owner", ["cloud", "ble", "features"])
def test_transport_and_shared_modules_keep_dependency_direction(owner):
    """Each transport must work without importing the other, and shared features must know neither."""
    # 1. Inspect real imports recursively, including each owner's operations package.
    maestro_root = Path(feature_bindings.__file__).parent.parent
    source_paths = sorted((maestro_root / owner).rglob("*.py"))
    if owner == "features":
        source_paths.extend(
            [
                maestro_root / "stove.py",
                maestro_root / "connection.py",
                maestro_root / "feature_mappings.py",
            ]
        )
    opposite = {"cloud": "ble", "ble": "cloud"}.get(owner)
    forbidden_parts = (
        {opposite, "feature_mappings"}
        if opposite is not None
        else {"cloud", "ble", "feature_mappings", "homeassistant"}
    )

    # 2. Resolve relative imports as Python does, rather than matching source text.
    forbidden_imports = []
    for source_path in source_paths:
        relative_parts = source_path.relative_to(maestro_root).parts[:-1]
        package = ".".join(
            ("custom_components", "maestro_mcz", "maestro", *relative_parts)
        )
        parsed = ast.parse(source_path.read_text(encoding="utf-8"))
        for node in ast.walk(parsed):
            if isinstance(node, ast.ImportFrom):
                module = resolve_name("." * node.level + (node.module or ""), package)
                imports = [module, *(f"{module}.{name.name}" for name in node.names)]
            elif isinstance(node, ast.Import):
                imports = [name.name for name in node.names]
            else:
                continue
            for imported in imports:
                if forbidden_parts.intersection(imported.split(".")):
                    forbidden_imports.append(
                        (source_path.relative_to(maestro_root), imported)
                    )

    # 3. Transport helpers and shared contracts cannot form a reverse dependency.
    assert forbidden_imports == []


@pytest.mark.parametrize(
    "key,values",
    [
        ("room_temperature", (0.0, 12.5, 23.0)),
        ("alarm", (False, True, False)),
    ],
)
@pytest.mark.parametrize("suffixes", [("left", "right"), (None, None)])
def test_prepared_readings_select_three_sources_without_replacing_instances(
    key, values, suffixes
):
    """Scalar and binary observations must accept a third source without assuming any transport or collapsing repeated instances."""
    # 1. Two instances share one semantic key, but keep distinct consumer identities.
    definition = FEATURES[key]
    entries = []
    resources = []
    active = "first"
    sources = {}
    for name, value in zip(("first", "second", "third"), values, strict=True):
        sources[name] = [
            ResolvedFeature(
                CachedReading(definition, lambda value=value: value, lambda: True),
                "opaque-presentation",
                suffix,
            )
            for suffix in suffixes
        ]
        join_features(
            entries,
            sources[name],
            resources,
            source=name,
            active_source=lambda: active,
            compose=compose_reading,
        )
    retained = [entry.operation for entry in entries]

    # 2. Each source supplies its own cached observation, including valid zero/false.
    for name, expected in zip(("first", "second", "third"), values, strict=True):
        active = name
        assert [entry.operation.value for entry in entries] == [expected, expected]
        assert all(entry.operation.available for entry in entries)
    join_features(
        entries,
        sources["third"],
        resources,
        source="third",
        active_source=lambda: active,
        compose=compose_reading,
    )

    # 3. Enumeration and removal preserve instances; a missing selected source never falls back.
    assert [entry.identity_suffix for entry in entries] == list(suffixes)
    assert all(
        entry.operation is old for entry, old in zip(entries, retained, strict=True)
    )
    join_features(
        entries,
        [],
        resources,
        source="third",
        active_source=lambda: active,
        compose=compose_reading,
    )
    assert all(entry.operation.value is None for entry in entries)
    assert all(not entry.operation.available for entry in entries)
    active = None
    assert all(not entry.operation.available for entry in entries)


@dataclass(frozen=True)
class PreparedNumber(CachedSetting[float]):
    """An in-memory numeric source has real bounds, without protocol or HA dependencies."""

    bounds: NumericRange


async def test_prepared_numeric_settings_use_three_sources_and_capture_one_write():
    """The shared setting composition must accept numeric commands and never replay after selection changes mid-write."""
    # 1. A declared numeric setting has three independent prepared implementations.
    definition = FEATURES["room_setpoint_1"]
    active = "third"
    entries = []
    resources = []
    writers = [AsyncMock() for _ in range(3)]
    for name, value, write in zip(
        ("first", "second", "third"), (18.0, 20.0, 22.5), writers, strict=True
    ):
        prepared = PreparedNumber(
            definition,
            lambda value=value: value,
            lambda: True,
            lambda: True,
            write,
            NumericRange(5, 35),
        )
        candidate = ResolvedFeature(prepared, "temperature-control", "room-one")
        if not entries:
            entries.append(candidate)
        join_features(
            entries,
            [candidate],
            resources,
            source=name,
            active_source=lambda: active,
            compose=compose_setting,
            require_existing=True,
        )
    operation = entries[0].operation
    assert operation.value == 22.5
    assert operation.writable
    await operation.set_value(21.5)
    writers[2].assert_awaited_once_with(21.5)
    writers[0].assert_not_called()
    writers[1].assert_not_called()

    # 2. An uncertain third-source command changes selection before reporting its failure.
    async def uncertain(value):
        nonlocal active
        active = "first"
        raise TimeoutError("Uncertain write")

    writers[2].side_effect = uncertain
    with pytest.raises(TimeoutError, match="Uncertain"):
        await operation.set_value(19.5)

    # 3. Failure is exposed without retry; subsequent reads follow the new selector normally.
    writers[0].assert_not_called()
    writers[1].assert_not_called()
    assert writers[2].await_count == 2
    assert operation.value == 18.0
    active = None
    with pytest.raises(FeatureUnavailable):
        await operation.set_value(20.0)

    # 4. Losing both a prepared source and the catalogue declaration cannot keep another source eligible.
    entries.clear()
    active = "first"
    join_features(
        entries,
        [],
        resources,
        source="third",
        active_source=lambda: active,
        compose=compose_setting,
        require_existing=True,
    )
    assert not operation.available
    with pytest.raises(FeatureUnavailable):
        await operation.set_value(20.0)


async def test_prepared_setting_eligibility_does_not_depend_on_another_source():
    """A model-only declaration grants catalogue eligibility, not another transport's implementation or permission after removal."""
    # 1. The catalogue declares a boolean setting without any initial transport implementation.
    definition = FEATURES["start_stop"]
    declaration = UnavailableSetting[bool](definition)
    entries = [ResolvedFeature(declaration, "opaque-control", "instance")]
    writer = AsyncMock()
    available = True
    prepared = [
        ResolvedFeature(
            CachedSetting(
                definition, lambda: False, lambda: available, lambda: available, writer
            ),
            "opaque-control",
            "instance",
        )
    ]
    resources = []

    def assemble():
        join_features(
            entries,
            prepared,
            resources,
            source="third",
            existing_source="metadata",
            active_source=lambda: "third",
            compose=compose_setting,
            require_existing=True,
        )

    assemble()
    retained = entries[0].operation
    assert not declaration.supported
    assert retained.available
    await retained.set_value(True)
    writer.assert_awaited_once_with(True)

    # 2. A missing selected observation and a genuine catalogue removal each block writes.
    available = False
    assert not retained.available
    with pytest.raises(FeatureUnavailable):
        await retained.set_value(True)
    available = True
    entries.clear()
    assemble()
    assert not entries
    assert not retained.available
    with pytest.raises(FeatureUnavailable):
        await retained.set_value(True)

    # 3. Restoring the model declaration reuses the same retained consumer, never the unavailable placeholder.
    entries.append(ResolvedFeature(declaration, "opaque-control", "instance"))
    assemble()
    assert entries[0].operation is retained
    assert retained.available
    assert writer.await_count == 1


async def test_prepared_choices_keep_declarations_without_an_active_source():
    """Keep model choices during source transitions without enabling an unavailable command."""
    # 1. Three implementations share one logical feature's declared options.
    definition = FEATURES["manual_power"]
    entries, resources = [], []
    active = "third"
    options = ("2", "3", "4")
    writers = [AsyncMock() for _ in range(3)]
    for name, writer in zip(("first", "second", "third"), writers, strict=True):
        source = CachedChoiceSetting(
            definition,
            lambda: "3",
            lambda: True,
            lambda: True,
            writer,
            lambda: options,
        )
        entry = ResolvedFeature(
            source,
            "opaque-choice",
            "same-id",
            choices=ChoiceCapabilities(lambda: options),
        )
        join_features(
            entries,
            [entry],
            resources,
            source=name,
            active_source=lambda: active,
            compose=compose_choice,
        )
    operation = entries[0].operation
    assert operation.options == ("2", "3", "4")
    await operation.set_value("4")
    writers[2].assert_awaited_once_with("4")
    writers[0].assert_not_called()
    writers[1].assert_not_called()

    # 2. Model changes update metadata independently of command-source selection.
    options = ("3", "4")
    assert operation.options == ("3", "4")
    active = "first"
    assert operation.options == ("3", "4")
    active = None
    assert operation.options == ("3", "4")
    with pytest.raises(FeatureUnavailable):
        await operation.set_value("3")


async def test_ble_declared_choice_must_fit_one_word_without_truncation():
    """Even an advertised option outside the protocol word range must fail without physical traffic."""
    # 1. A prepared power source has a current valid observation and two synthetic advertised options.
    writer, submit = ble_command_writer()
    setting = BleChoiceSetting(
        ble_bindings.CHOICE_SETTINGS[0],
        lambda: True,
        submit,
        lambda: ("3", "65536"),
    )
    setting.data = BleData((BleRegisterValues(1003, (3,), datetime.now(UTC), "live"),))
    assert setting.available

    # 2. The larger advertised option cannot be encoded as a single unsigned word.
    with pytest.raises(FeatureUnavailable, match="does not fit"):
        await setting.set_value("65536")

    # 3. No truncation or optimistic state update hides the rejected request.
    writer.assert_not_called()
    assert setting.value == "3"


async def test_prepared_families_use_declared_choices_without_cloud_implementation():
    """A third transport must use the production family composition API with declarations, not a Cloud command sentinel."""
    # 1. A model declaration exists, but no Cloud implementation or source is attached.
    definition = FEATURES["manual_power"]
    options = ("2", "3", "4")
    capabilities = ChoiceCapabilities(lambda: options)
    declaration = ResolvedFeature(
        UnavailableChoiceSetting(definition, capabilities),
        "manual_power",
        choices=capabilities,
    )
    catalogue = StoveFeatures(choices=[declaration])
    resources = ConfiguredFeatures()
    active = "third"
    writer = AsyncMock()
    source = CachedChoiceSetting(
        definition,
        lambda: "3",
        lambda: True,
        lambda: True,
        writer,
        lambda: declaration.choices.options,
    )
    prepared = StoveFeatures(choices=[ResolvedFeature(source, "manual_power")])

    def assemble():
        join_prepared_features(
            catalogue,
            prepared,
            resources,
            source="third",
            active_source=lambda: active,
        )

    assemble()
    operation = catalogue.choices[0].operation
    assert resources.choices[0].sources == {"third": source}
    assert operation.available
    assert operation.options == options
    await operation.set_value("4")
    writer.assert_awaited_once_with("4")
    assert resources.choices[0].sources["third"] is source
    assert isinstance(declaration.operation, UnavailableChoiceSetting)

    # 2. Changed declarations and genuine removal update the retained operation.
    options = ("3", "4")
    assert operation.options == options
    catalogue.choices.clear()
    assemble()
    assert not operation.available
    with pytest.raises(FeatureUnavailable):
        await operation.set_value("3")
    catalogue.choices.append(declaration)
    assemble()
    assert catalogue.choices[0].operation is operation
    assert operation.available

    # 3. An uncertain selected write cannot be replayed after selection changes.
    async def uncertain(value):
        nonlocal active
        active = "other"
        raise TimeoutError("Uncertain acknowledged command")

    writer.side_effect = uncertain
    with pytest.raises(TimeoutError):
        await operation.set_value("3")
    assert writer.await_count == 2
    assert not operation.available


async def test_ble_choice_adapter_accepts_nonnumeric_binding_codec():
    """A second text-choice codec must share the same BLE option and single-write path without power assumptions."""
    # 1. A synthetic binding maps semantic text choices to independent wire words.
    words = {"quiet": 7, "boost": 11}

    def encode(value):
        if value not in words:
            raise FeatureUnavailable("Unknown test option")
        return words[value]

    binding = replace(
        ble_bindings.CHOICE_SETTINGS[0],
        feature=FEATURES["current_mode"],
        decode=lambda captured: {7: "quiet", 11: "boost"}.get(captured[0]),
        encode=encode,
    )
    writer, submit = ble_command_writer()
    operation = BleChoiceSetting(binding, lambda: True, submit, lambda: tuple(words))
    operation.data = BleData(
        (BleRegisterValues(1003, (7,), datetime.now(UTC), "live"),)
    )
    assert operation.value == "quiet"

    # 2. The same adapter validates membership and delegates text encoding to its binding.
    await operation.set_value("boost")
    writer.assert_awaited_once_with(1003, 11)
    with pytest.raises(FeatureUnavailable, match="declare this option"):
        await operation.set_value("11")
    assert writer.await_count == 1
    assert operation.value == "quiet"


@pytest.mark.parametrize("invalid", [0, 1, None, "true"])
async def test_ble_boolean_binding_rejects_nonboolean_command_without_traffic(invalid):
    """Whole-word enable encoding must reject non-booleans instead of coercing arbitrary values."""
    # 1. A live disabled observation permits the existing switch's command path.
    writer, submit = ble_command_writer()
    operation = BleSetting(ble_bindings.BOOLEAN_SETTINGS[0], lambda: True, submit)
    operation.data = BleData(
        (BleRegisterValues(1022, (0,), datetime.now(UTC), "live"),)
    )
    assert operation.available

    # 2. Invalid values cannot become protocol words or optimistic state.
    with pytest.raises(FeatureUnavailable, match="boolean"):
        await operation.set_value(invalid)
    writer.assert_not_called()
    assert operation.value is False


@pytest.mark.parametrize("encoded", [True, -1, 65536])
async def test_ble_setting_rejects_invalid_encoder_word_before_dispatch(encoded):
    """A faulty binding encoder must not send a boolean or out-of-range word through the shared command path."""
    # 1. A synthetic choice encoder violates the common unsigned-word protocol contract.
    writer, submit = ble_command_writer()
    binding = replace(ble_bindings.CHOICE_SETTINGS[0], encode=lambda value: encoded)
    operation = BleChoiceSetting(binding, lambda: True, submit, lambda: ("3",))
    operation.data = BleData(
        (BleRegisterValues(1003, (3,), datetime.now(UTC), "live"),)
    )

    # 2. The common setting guard rejects the encoder output without physical traffic.
    with pytest.raises(FeatureUnavailable, match="unsigned BLE word"):
        await operation.set_value("3")
    writer.assert_not_called()
    assert operation.value == "3"


def test_power_level_keeps_one_instance_across_cloud_and_ble(stove, controller):
    """The same app reading must retain its identity through source changes without borrowing the inactive value."""
    # 1. Both owners prepare the same semantic reading with different observations.
    stove.State.potenza_att = 4
    requests = list(controller.mock_calls)
    catalogue = StoveFeatures()
    resources = ConfiguredFeatures()
    active = "cloud"
    cloud = prepare_cloud_features(stove, lambda: UTC)
    join_prepared_features(
        catalogue,
        cloud,
        resources,
        source="cloud",
        active_source=lambda: active,
    )
    operations = BleOperations()
    captured = datetime.now(UTC)
    data = BleData((BleRegisterValues(803, (0x0301,), captured, "live"),))
    ble = operations.prepare(
        catalogue, connected=lambda: True, write=AsyncMock(), data=data
    )
    join_prepared_features(
        catalogue, ble, resources, source="ble", active_source=lambda: active
    )
    entries = [
        entry
        for entry in catalogue.readings
        if entry.operation.definition.key == "power_level"
    ]
    assert len(entries) == 1
    entry = entries[0]
    operation = entry.operation
    assert entry.presentation_key == "power_level"
    assert operation.definition is FEATURES["power_level"]
    assert operation.value == 4

    # 2. Explicit source selection changes the value, never the instance or identity.
    active = "ble"
    assert operation.available
    assert operation.value == 3
    operations.invalidate_measurements()
    assert not operation.available
    assert operation.value is None
    operations.publish_measurements(
        BleData((BleRegisterValues(803, (1,), captured, "live"),))
    )
    assert operation.available
    assert operation.value == 0
    join_prepared_features(
        catalogue, ble, resources, source="ble", active_source=lambda: active
    )
    assert entry.operation is operation
    power_instances = sum(
        item.operation.definition.key == "power_level" for item in catalogue.readings
    )
    assert power_instances == 1

    # 3. Missing Cloud data also remains unknown instead of silently using BLE.
    active = "cloud"
    assert operation.value == 4
    stove.State.potenza_att = None
    assert operation.value is None
    assert controller.mock_calls == requests


def test_ble_removed_reading_loses_its_capture_before_support_returns():
    """Support loss must revoke an old source, not leave its last capture readable."""
    # 1. Confirm a model-dependent reading from its own fresh BLE observation.
    binding = ble_bindings.WATER_TEMPERATURE
    declaration = ResolvedFeature(
        UnavailableReading(binding.feature), binding.presentation_key
    )
    catalogue = StoveFeatures(readings=[declaration])
    operations = BleOperations()
    captured = datetime.now(UTC)
    data = BleData((BleRegisterValues(703, (215,), captured, "live"),))
    prepared = operations.prepare(
        catalogue, connected=lambda: True, write=AsyncMock(), data=data
    )
    source = next(
        entry.operation
        for entry in prepared.readings
        if entry.operation.definition == binding.feature
    )
    assert source.available
    assert source.value == 21.5

    # 2. Removing its declaration revokes the retained cache immediately.
    operations.prepare(StoveFeatures(), connected=lambda: True, write=AsyncMock())
    assert not source.available
    assert source.value is None

    # 3. Restoring metadata alone cannot reuse that withdrawn observation.
    prepared = operations.prepare(catalogue, connected=lambda: True, write=AsyncMock())
    assert all(
        entry.operation.definition != binding.feature for entry in prepared.readings
    )
    recovered = operations.prepare(
        catalogue, connected=lambda: True, write=AsyncMock(), data=data
    )
    replacement = next(
        entry.operation
        for entry in recovered.readings
        if entry.operation.definition == binding.feature
    )
    assert replacement is not source
    assert replacement.value == 21.5


async def test_ble_preparation_uses_catalogue_choices_after_cloud_source_removal():
    """BLE option preparation must remain independent of an absent executable Cloud source."""
    # 1. The only capability evidence is the normalized model declaration.
    definition = FEATURES["manual_power"]
    options = ("2", "3", "4")
    capabilities = ChoiceCapabilities(lambda: options)
    declaration = ResolvedFeature(
        UnavailableChoiceSetting(definition, capabilities),
        "manual_power",
        choices=capabilities,
    )
    catalogue = StoveFeatures(choices=[declaration])
    resources = ConfiguredFeatures()
    ble_operations = BleOperations()
    writer, submit = ble_command_writer()

    def assemble():
        prepared = ble_operations.prepare(
            catalogue,
            connected=lambda: True,
            write=submit,
        )
        join_prepared_features(
            catalogue,
            prepared,
            resources,
            source="local",
            active_source=lambda: "local",
        )

    assemble()
    source = resources.choices[0].sources["local"]
    source.data = BleData((BleRegisterValues(1003, (3,), datetime.now(UTC), "live"),))
    operation = catalogue.choices[0].operation
    assert "cloud" not in resources.choices[0].sources
    assert operation.available
    await operation.set_value("4")
    writer.assert_awaited_once_with(1003, 4)

    # 2. Enumeration and model metadata updates retain the same BLE cache and consumer.
    options = ("3", "4")
    assemble()
    assert resources.choices[0].sources["local"] is source
    assert catalogue.choices[0].operation is operation
    assert operation.options == options
    catalogue.choices.clear()
    assemble()
    assert not operation.available
    catalogue.choices.append(declaration)
    assemble()
    assert catalogue.choices[0].operation is operation
    assert operation.available


@pytest.mark.parametrize(
    "declared_suffixes,binding_suffixes",
    [
        (("left", "right"), (None, None)),
        (("left", "right"), ("right", "left")),
        ((None, None), (None, None)),
    ],
)
async def test_repeated_choice_instances_pair_declarations_and_retain_distinct_caches(
    monkeypatch, declared_suffixes, binding_suffixes
):
    """Repeated semantic choices must use their own declarations despite different presentation references or unspecified suffixes."""
    # 1. Two declared instances share a feature key but have different model choices.
    definition = FEATURES["manual_power"]
    options = [("1", "2"), ("3", "4")]
    capabilities = [
        ChoiceCapabilities(lambda index=index: options[index])
        for index in range(len(options))
    ]
    declarations = [
        ResolvedFeature(
            UnavailableChoiceSetting(definition, capabilities[index]),
            f"model-instance-{index}",
            suffix,
            choices=capabilities[index],
        )
        for index, suffix in enumerate(declared_suffixes)
    ]
    bindings = tuple(
        replace(
            ble_bindings.CHOICE_SETTINGS[0],
            presentation_key="transport-choice",
            identity_suffix=suffix,
        )
        for suffix in binding_suffixes
    )
    monkeypatch.setattr(ble_bindings, "CHOICE_SETTINGS", bindings)
    catalogue = StoveFeatures(choices=declarations)
    resources = ConfiguredFeatures()
    ble_operations = BleOperations()
    writer, submit = ble_command_writer()

    def assemble():
        prepared = ble_operations.prepare(
            catalogue,
            connected=lambda: True,
            write=submit,
        )
        join_prepared_features(
            catalogue,
            prepared,
            resources,
            source="local",
            active_source=lambda: "local",
        )
        return prepared

    first = assemble()
    expected = list(reversed(options)) if binding_suffixes[0] == "right" else options
    for item, declared in zip(first.choices, expected, strict=True):
        assert item.operation.options == declared
        item.operation.data = BleData(
            (BleRegisterValues(1003, (int(declared[0]),), datetime.now(UTC), "live"),)
        )
    retained = [item.operation for item in catalogue.choices]
    assert [item.options for item in retained] == options
    assert retained[0] is not retained[1]
    assert [item.identity_suffix for item in catalogue.choices] == list(
        declared_suffixes
    )

    # 2. Equal bindings still retain two independent cache owners on enumeration.
    repeated = assemble()
    assert [item.operation for item in repeated.choices] == [
        item.operation for item in first.choices
    ]
    assert [item.operation for item in catalogue.choices] == retained
    for operation, declared in zip(retained, options, strict=True):
        await operation.set_value(declared[-1])
    assert writer.await_args_list == [call(1003, 2), call(1003, 4)]

    # 3. Declaration changes update only their own metadata, without replacing identities.
    options[0] = ("1",)
    assert retained[0].options == ("1",)
    assert retained[1].options == ("3", "4")


@pytest.mark.parametrize(
    "binding",
    [
        item
        for item in ble_bindings.NUMERIC_SETTINGS
        if item.encode is ble_bindings.encode_signed_tenths
    ],
)
@pytest.mark.parametrize(
    "value,word",
    [(-3276.8, 0x8000), (-0.7, 0xFFF9), (0, 0), (2.3, 23), (3276.7, 0x7FFF)],
)
def test_ble_numeric_settings_preserve_signed_tenths(binding, value, word):
    """Each temperature setting uses its own signed word, preserving zero and decimal values."""
    # 1. Encode an exactly representable configuration value.
    encoded = binding.encode(value)
    # 2. Decode that word using the same concrete field binding.
    decoded = binding.decode((word,))
    # 3. Neither sign, scale nor value may change in either direction.
    assert encoded == word
    assert decoded == value


@pytest.mark.parametrize("value", [0.15, -0.15, 3276.8, -3276.9, 1e308])
def test_ble_hysteresis_rejects_physical_precision_loss(value):
    """A representational limit must reject a request rather than silently truncate or overflow."""
    # 1. The model may allow a value that the signed-tenths wire format cannot carry.
    binding = ble_bindings.NUMERIC_SETTINGS[0]
    # 2. Physical encoding must fail before any command can be submitted.
    with pytest.raises(FeatureUnavailable):
        binding.encode(value)


@pytest.mark.parametrize(
    "binding",
    [
        item
        for item in ble_bindings.NUMERIC_SETTINGS
        if item.encode is ble_bindings.encode_unsigned_word
    ],
)
@pytest.mark.parametrize("value", [0, 7, 61, 300, 65535])
def test_ble_standby_delays_preserve_whole_seconds(binding, value):
    """Delay words must preserve seconds and direction, not impose minute or five-minute steps."""
    # 1. Each existing delay has one independent unsigned field.
    address = 1789 if binding.feature.key == "ignition_delay" else 1790
    assert binding.address == address
    assert binding.write_address == address
    assert binding.feature.unit == "seconds"
    # 2. Encode and decode the exact same whole-second value.
    assert binding.encode(value) == value
    assert binding.decode((value,)) == value


@pytest.mark.parametrize(
    "binding",
    [
        item
        for item in ble_bindings.NUMERIC_SETTINGS
        if item.encode is ble_bindings.encode_unsigned_word
    ],
)
@pytest.mark.parametrize("value", [True, float("nan"), float("inf"), -1, 0.5, 65536])
async def test_ble_standby_delays_reject_invalid_words_before_traffic(binding, value):
    """Even permissive model bounds cannot authorize fractional seconds or word overflow."""
    # 1. A current observation exists and model limits intentionally exceed the wire range.
    writer, submit = ble_command_writer()
    setting = BleNumericSetting(
        binding, lambda: True, submit, lambda: NumericRange(-1, 65536)
    )
    setting.data = BleData(
        (BleRegisterValues(1789, (7, 61), datetime.now(UTC), "live"),)
    )
    # 2. Invalid requests fail explicitly before an encoded command is submitted.
    with pytest.raises(FeatureUnavailable):
        await setting.set_value(value)
    with pytest.raises(FeatureUnavailable):
        binding.encode(value)
    writer.assert_not_awaited()


@pytest.mark.parametrize("word,choice", [(0, "silent"), (1, "normal"), (2, "high")])
def test_ble_tones_keep_canonical_choice_meaning(word, choice):
    """Buzzer choices must retain their Cloud meaning without selecting the global Silent mode."""
    # 1. Select the real tones binding, not another numeric-looking dropdown.
    binding = next(
        item for item in ble_bindings.CHOICE_SETTINGS if item.feature.key == "tones"
    )
    # 2. Both directions use the same unscaled word.
    assert binding.decode((word,)) == choice
    assert binding.encode(choice) == word
    # 3. Unknown observations and undeclared wire choices are not converted to a default.
    assert binding.decode((0xFFFF,)) is None
    with pytest.raises(FeatureUnavailable):
        binding.encode("loud")


@pytest.mark.parametrize("value", [True, float("nan"), float("inf"), -3, 5, 0.15])
async def test_ble_numeric_setting_rejects_invalid_requests_before_traffic(value):
    """Shared model validation and physical precision must both precede the owned command."""
    # 1. A fresh observation and model bounds otherwise permit a decimal setting.
    writer, submit = ble_command_writer()
    binding = ble_bindings.NUMERIC_SETTINGS[0]
    setting = BleNumericSetting(
        binding, lambda: True, submit, lambda: NumericRange(-2, 4)
    )
    setting.data = BleData((BleRegisterValues(1011, (10,), datetime.now(UTC), "live"),))
    # 2. Neither invalid semantics nor unrepresentable wire precision may reach the writer.
    with pytest.raises(FeatureUnavailable):
        await setting.set_value(value)
    writer.assert_not_awaited()


@pytest.mark.parametrize(
    "key",
    [
        "ambient_negative_hysteresis",
        "heating_water_negative_hysteresis",
        "buffer_negative_hysteresis",
        "circulation_pump_minimum_temperature",
    ],
)
async def test_ble_numeric_settings_follow_declarations_without_cloud_execution(
    monkeypatch,
    key,
):
    """Repeated numeric instances must retain independent caches and live model limits without a Cloud implementation."""
    # 1. Equal semantic bindings pair once each with ordered declarations and different bounds.
    definition = FEATURES[key]
    bounds = [NumericRange(-2, 4), NumericRange(0, 8, True)]
    capabilities = [
        NumericCapabilities(lambda index=index: bounds[index])
        for index in range(len(bounds))
    ]
    declarations = [
        ResolvedFeature(
            UnavailableNumericSetting(definition, capabilities[index]),
            f"model-number-{index}",
            suffix,
            numeric=capabilities[index],
        )
        for index, suffix in enumerate(("left", "right"))
    ]
    binding = next(
        item for item in ble_bindings.NUMERIC_SETTINGS if item.feature.key == key
    )
    monkeypatch.setattr(ble_bindings, "NUMERIC_SETTINGS", (binding, binding))
    catalogue = StoveFeatures(numbers=list(declarations))
    resources = ConfiguredFeatures()
    ble_operations = BleOperations()
    writer, submit = ble_command_writer()

    def assemble():
        prepared = ble_operations.prepare(
            catalogue,
            connected=lambda: True,
            write=submit,
        )
        join_prepared_features(
            catalogue,
            prepared,
            resources,
            source="local",
            active_source=lambda: "local",
        )
        return prepared

    prepared = assemble()
    sources = [entry.operation for entry in prepared.numbers]
    for source in sources:
        source.data = BleData(
            (BleRegisterValues(binding.address, (10,), datetime.now(UTC), "live"),)
        )
    operations = [entry.operation for entry in catalogue.numbers]
    assert operations[0] is not operations[1]
    assert [operation.bounds for operation in operations] == bounds
    await operations[0].set_value(-0.7)
    await operations[1].set_value(0)
    with pytest.raises(FeatureUnavailable):
        await operations[1].set_value(1.2)
    assert writer.await_args_list == [
        call(binding.address, 0xFFF9),
        call(binding.address, 0),
    ]

    # 2. Repreparation preserves both caches and consumer identities while limits change.
    bounds[0] = NumericRange(0, 2)
    repeated = assemble()
    assert [entry.operation for entry in repeated.numbers] == sources
    assert [entry.operation for entry in catalogue.numbers] == operations
    assert operations[0].bounds == NumericRange(0, 2)
    assert all("cloud" not in item.sources for item in resources.numbers)
    with pytest.raises(FeatureUnavailable):
        await operations[0].set_value(-0.7)
    catalogue.numbers.clear()
    assemble()
    assert not operations[0].available
    catalogue.numbers.extend(declarations)
    assemble()
    assert catalogue.numbers[0].operation is operations[0]
    assert operations[0].available

    # 3. Missing limits or stale captures independently revoke command permission.
    declarations[0].numeric = None
    catalogue.numbers[:] = declarations
    assemble()
    assert not operations[0].writable
    with pytest.raises(FeatureUnavailable):
        await operations[0].set_value(1)
    sources[1].data = BleData(
        (
            BleRegisterValues(
                binding.address,
                (10,),
                datetime.now(UTC) - timedelta(seconds=31),
                "live",
            ),
        )
    )
    with pytest.raises(FeatureUnavailable):
        await operations[1].set_value(1)
    assert writer.await_count == 2


async def test_numeric_declaration_survives_absent_cloud_source_and_metadata_changes(
    stove, controller
):
    """Numeric model capabilities must remain available to prepared sources independently of Cloud execution."""
    # 1. The actual Cloud decoder attaches one normalized numeric declaration.
    catalogue = prepare_cloud_features(stove, lambda: UTC)
    declaration = catalogue.numbers[0]
    cloud = declaration.operation
    assert isinstance(declaration.numeric, NumericCapabilities)
    assert declaration.numeric.bounds == cloud.bounds == NumericRange(0, 120, True)
    saved = decode_model_features(
        deepcopy(stove.Model), stove.SensorSetTypeId
    ).features.numbers[0]
    assert isinstance(saved.operation, UnavailableNumericSetting)
    assert saved.numeric.bounds == declaration.numeric.bounds
    writer = AsyncMock()

    async def write(value):
        validate_numeric_value(value, declaration.numeric.bounds)
        await writer(value)

    source = CachedNumericSetting(
        cloud.definition,
        lambda: 0.0,
        lambda: declaration.numeric.bounds is not None,
        lambda: declaration.numeric.bounds is not None,
        write,
        lambda: declaration.numeric.bounds,
    )
    resources = ConfiguredFeatures()
    prepared = StoveFeatures(numbers=[ResolvedFeature(source, "third-presentation")])

    def assemble():
        join_prepared_features(
            catalogue,
            prepared,
            resources,
            source="third",
            active_source=lambda: "third",
        )

    assemble()
    retained = catalogue.numbers[0].operation
    assert resources.numbers[0].sources == {"third": source}
    assert retained.bounds == declaration.numeric.bounds
    assert retained.available
    await retained.set_value(120.0)
    writer.assert_awaited_once_with(120.0)
    assert resources.numbers[0].sources["third"] is source
    controller.activate_program_with_commands_for_stove.assert_not_awaited()

    # 2. Both the held Cloud implementation and selected third source use changing model bounds.
    command = stove.match_supported(feature_bindings.supported_numeric_settings)[0][1]
    command.configuration.max = "60"
    assert cloud.bounds == retained.bounds == NumericRange(0, 60, True)
    with pytest.raises(FeatureUnavailable):
        await retained.set_value(120)
    command.configuration.max = None
    assert cloud.bounds is None
    assert retained.bounds is None
    assert not retained.available
    command.configuration.max = "120"
    assert retained.bounds == NumericRange(0, 120, True)

    # 3. Genuine declaration removal and restoration preserve the retained operation's identity.
    catalogue.numbers.clear()
    assemble()
    assert not retained.available
    with pytest.raises(FeatureUnavailable):
        await retained.set_value(10)
    catalogue.numbers.insert(0, declaration)
    assemble()
    assert catalogue.numbers[0].operation is retained
    assert retained.available
    assert writer.await_count == 1


@pytest.mark.parametrize("backend", ["cloud", "ble"])
def test_actual_reading_contract_preserves_zero_and_unknown_without_fetching(
    stove, controller, backend
):
    """Equivalent cached readings preserve zero and unknown while keeping legitimate transport availability differences."""
    # 1. Both implementations have a supported, current zero-temperature observation.
    stove.State.temp_fumi = 0
    if backend == "cloud":
        reading = next(
            item.operation
            for item in prepare_cloud_features(stove, lambda: UTC).readings
            if item.operation.definition.key == "exhaust_temperature"
        )
    else:
        reading = BleReading(ble_bindings.EXHAUST_TEMPERATURE, lambda: True)
        reading.data = BleData(
            (BleRegisterValues(709, (0,), datetime.now(UTC), "live"),)
        )
    requests = list(controller.mock_calls)
    assert reading.supported
    assert reading.available
    assert reading.value == 0

    # 2. Missing observations stay unknown; they do not remove semantic support.
    if backend == "cloud":
        stove.State.temp_fumi = None
    else:
        reading.invalidate()
    assert reading.value is None
    assert reading.supported
    assert reading.available is (backend == "cloud")

    # 3. Cloud reports the cached service link; BLE requires a current complete capture.
    assert controller.mock_calls == requests


@pytest.mark.parametrize("generation", [StoveGeneration.M1, StoveGeneration.M2_PLUS])
@pytest.mark.parametrize(
    "cloud_binding,ble_binding,source,value",
    [
        (
            feature_bindings.BOARD_TEMPERATURE,
            ble_bindings.BOARD_TEMPERATURE,
            "temp_scheda",
            38,
        ),
        (
            feature_bindings.EXHAUST_FAN_SPEED,
            ble_bindings.EXHAUST_FAN_SPEED,
            "vel_real_ventola_fumi",
            1800,
        ),
        (
            feature_bindings.TRANSPORT_SCREW_SPEED,
            ble_bindings.TRANSPORT_SCREW_SPEED,
            "vel_real_coclea",
            2,
        ),
    ],
)
def test_diagnostic_mappings_preserve_cloud_source_and_order(
    stove, generation, cloud_binding, ble_binding, source, value
):
    """Adding BLE diagnostics must not alter either generation's Cloud source or sensor ordering."""
    # 1. Cloud State has the measured value, while Status deliberately disagrees.
    stove.State.temp_fumi = 145
    stove.State.temp_scheda = 38
    stove.State.vel_real_ventola_fumi = 1800
    stove.State.vel_real_coclea = 2
    setattr(stove.Status, source, 99)
    with patch.object(
        type(stove), "model_generation", PropertyMock(return_value=generation)
    ):
        features = prepare_cloud_features(stove, lambda: UTC)
        entries = {item.operation.definition.key: item for item in features.readings}
        original = entries[ble_binding.feature.key]

        # 2. Resolve the same model again without replacing its operation.
        repeated = prepare_cloud_features(stove, lambda: UTC)
        retained = next(
            item.operation
            for item in repeated.readings
            if item.operation.definition.key == ble_binding.feature.key
        )

        # 3. The same source, shared meaning, presentation and neighbouring order are retained.
        assert original.operation.value == value
        assert original.operation._binding is cloud_binding
        assert original.operation.definition is ble_binding.feature
        assert original.presentation_key == ble_binding.presentation_key
        assert retained is original.operation
        assert [
            key
            for key in entries
            if key
            in {
                "exhaust_temperature",
                "board_temperature",
                "exhaust_fan_speed",
                "transport_screw_speed",
            }
        ] == [
            "exhaust_temperature",
            "board_temperature",
            "exhaust_fan_speed",
            "transport_screw_speed",
        ]


@pytest.mark.parametrize("generation", [StoveGeneration.M1, StoveGeneration.M2_PLUS])
def test_exhaust_mapping_preserves_cloud_source_unit_order_and_operation(
    stove, generation
):
    """The added BLE observation must not change Cloud's temperature source or existing identity."""
    # 1. Cloud sources disagree so an accidental source change is visible.
    stove.State.temp_fumi = 183
    stove.State.temp_scheda = 27
    stove.Status.temp_fumi = 27
    with patch.object(
        type(stove), "model_generation", PropertyMock(return_value=generation)
    ):
        features = prepare_cloud_features(stove, lambda: UTC)
        entry = next(
            item
            for item in features.readings
            if item.operation.definition.key == "exhaust_temperature"
        )
        cloud = entry.operation
        keys = [item.operation.definition.key for item in features.readings]

        # 2. Resolve Cloud again and decode the corresponding independent BLE sample.
        repeated = prepare_cloud_features(stove, lambda: UTC)
        data = BleData((BleRegisterValues(709, (1830,), datetime.now(UTC), "live"),))

        # 3. Source, Celsius meaning, entity reference and operation identity remain unchanged.
        assert cloud.value == 183
        assert cloud._binding is feature_bindings.EXHAUST_TEMPERATURE
        assert cloud.definition is ble_bindings.EXHAUST_TEMPERATURE.feature
        assert cloud.definition.unit == "celsius"
        assert entry.presentation_key == "exhaust_temperature"
        assert data.read(ble_bindings.EXHAUST_TEMPERATURE) == 183
        assert keys.index("current_mode") < keys.index("exhaust_temperature")
        assert keys.index("exhaust_temperature") < keys.index("board_temperature")
        retained = next(
            item.operation
            for item in repeated.readings
            if item.operation.definition.key == "exhaust_temperature"
        )
        assert retained is cloud


@pytest.mark.parametrize("generation", [StoveGeneration.M1, StoveGeneration.M2_PLUS])
@pytest.mark.parametrize(
    ("reported", "expected"),
    [
        ("stufa spenta", "off"),
        ("spegnimento", "turning-off"),
        ("raffreddamento", "cooling-down"),
        ("potenza 3", "power-3"),
        ("working", "working"),
        ("A01 - Ignition alarm", "alarm-a01"),
        ("unfamiliar phase", "unfamiliar phase"),
    ],
)
def test_current_state_mapping_preserves_cloud_detail_source_and_identity(
    stove, generation, reported, expected
):
    """BLE's restored phase detail must not reduce Cloud's states or change their source."""
    # 1. Cloud replies disagree so a source change cannot pass unnoticed.
    stove.State.state = reported
    stove.Status.state = "different source"
    with patch.object(
        type(stove), "model_generation", PropertyMock(return_value=generation)
    ):
        features = prepare_cloud_features(stove, lambda: UTC)
        cloud = next(
            entry.operation
            for entry in features.readings
            if entry.operation.definition.key == "current_state"
        )
        keys = [entry.operation.definition.key for entry in features.readings]

        # 2. Resolve again and independently decode BLE startup without its finer Cloud phases.
        repeated = prepare_cloud_features(stove, lambda: UTC)
        ble = BleReading(ble_bindings.CURRENT_STATE, lambda: True)
        ble.data = BleData(
            (BleRegisterValues(800, (0x0301, 0xFFFF, 3, 0), datetime.now(UTC), "live"),)
        )

        # 3. Cloud retains its richer vocabulary, original position and stable reader.
        assert cloud.value == expected
        assert cloud._binding is feature_bindings.CURRENT_STATE
        assert cloud.definition is ble.definition
        assert ble.value == "start-1"
        assert keys.index("last_alarm") < keys.index("current_state")
        assert keys.index("current_state") < keys.index("room_temperature")
        retained = next(
            entry.operation
            for entry in repeated.readings
            if entry.operation.definition.key == "current_state"
        )
        assert retained is cloud


@pytest.mark.parametrize("in_error", [False, True])
def test_shared_alarm_mapping_preserves_cloud_binary_operation(stove, in_error):
    """Cloud retains the same error flag and operation when BLE adds an independent observation."""
    # 1. The existing Cloud reply reports an explicit error flag.
    stove.Status.is_in_error = in_error
    stove.State.is_in_error = not in_error
    features = prepare_cloud_features(stove, lambda: UTC)
    cloud = next(
        entry.operation
        for entry in features.binary_readings
        if entry.operation.definition.key == "alarm"
    )

    # 2. Resolve the model again without changing the Cloud source.
    repeated = prepare_cloud_features(stove, lambda: UTC)
    retained = next(
        entry.operation
        for entry in repeated.binary_readings
        if entry.operation.definition.key == "alarm"
    )

    # 3. The flag, identity and retained operation remain the existing Cloud behavior.
    assert cloud.value is in_error
    assert cloud.definition is FEATURES["alarm"]
    assert cloud._binding is feature_bindings.ALARM
    assert retained is cloud


@pytest.mark.parametrize("generation", [StoveGeneration.M1, StoveGeneration.M2_PLUS])
@pytest.mark.parametrize(
    ("reported_mode", "expected_mode"),
    [
        ("dynamic", "auto"),
        ("power", "turbo"),
        ("manual", "manual"),
        ("future", "future"),
    ],
)
def test_common_current_mode_preserves_cloud_aliases_and_catalogue_position(
    stove, generation, reported_mode, expected_mode
):
    """Sharing the mode declaration must preserve Cloud aliases, order and operation identity."""
    # 1. The Cloud stove reports a mode using its existing cached field.
    stove.State.mode = reported_mode
    stove.Status.sondaWifi = 19.5
    stove.State.temp_fumi = 80
    with patch.object(
        type(stove), "model_generation", PropertyMock(return_value=generation)
    ):
        features = prepare_cloud_features(stove, lambda: UTC)
        keys = [entry.operation.definition.key for entry in features.readings]
        cloud = next(
            entry.operation
            for entry in features.readings
            if entry.operation.definition.key == "current_mode"
        )

        # 2. Enumerate again and also decode the shared meaning from BLE's actual offset.
        repeated = prepare_cloud_features(stove, lambda: UTC)
        ble = BleReading(ble_bindings.CURRENT_MODE, lambda: True)
        ble.data = BleData(
            (BleRegisterValues(800, (0,) * 14 + (4,), datetime.now(UTC), "live"),)
        )

        # 3. Cloud ordering and canonical values remain unchanged, without replaced readers.
        assert cloud.value == expected_mode
        assert cloud.definition is FEATURES["current_mode"]
        assert cloud._binding is feature_bindings.CURRENT_MODE
        assert keys.index("wifi_probe_temperature") < keys.index("current_mode")
        assert keys.index("current_mode") < keys.index("exhaust_temperature")
        retained_cloud = next(
            entry.operation
            for entry in repeated.readings
            if entry.operation.definition.key == "current_mode"
        )
        assert retained_cloud is cloud
        assert ble.definition is cloud.definition
        assert ble.value == "turbo"


@pytest.mark.parametrize("generation", [StoveGeneration.M1, StoveGeneration.M2_PLUS])
def test_common_temperature_declaration_preserves_cloud_sources_and_ble_decode(
    stove, generation
):
    """One declaration keeps each Cloud generation's field selection and BLE's signed temperature."""
    # 1. Cloud replies differ, so choosing the wrong response cannot pass by accident.
    stove.State.temp_amb_install = 23.5
    stove.Status.temp_amb_install = 17.5
    with patch.object(
        type(stove), "model_generation", PropertyMock(return_value=generation)
    ):
        features = prepare_cloud_features(stove, lambda: UTC)
        cloud = next(
            entry.operation
            for entry in features.readings
            if entry.operation.definition.key == "room_temperature"
        )

        # 2. Resolve Cloud normally and decode the same semantic reading from cached BLE.
        ble = BleReading(ble_bindings.ROOM_TEMPERATURE, lambda: True)
        ble.data = BleData(
            (BleRegisterValues(800, (0,) * 6 + (0xFFE0,), datetime.now(UTC), "live"),)
        )
        expected_cloud = 17.5 if generation is StoveGeneration.M1 else 23.5

        # 3. Transport details differ, but meaning and existing source priority do not.
        assert cloud.value == expected_cloud
        assert ble.value == -3.2
        assert cloud.definition is FEATURES["room_temperature"]
        assert ble.definition is cloud.definition
        assert cloud._binding is feature_bindings.ROOM_TEMPERATURE


@dataclass
class MemoryNumber:
    """A real in-memory operation with no account, controller or transport DTO."""

    definition: FeatureDefinition
    bounds: NumericRange
    value: float | None = None
    supported: bool = True
    available: bool = True
    writable: bool = True

    async def set_value(self, value: float) -> None:
        """Store a supported write and explicitly reject read-only use."""
        if not self.writable:
            raise FeatureUnavailable("This in-memory setting is read-only")
        self.value = value


async def test_common_source_uses_neutral_operations_before_platform_setup():
    """Keep distinct instances and presentation identical without emulating Cloud."""
    # 1. Two controls share a meaning but have distinct occurrences and identities.
    meaning = FEATURES["ignition_delay"]
    bounds = NumericRange(0, 120, True)
    first = MemoryNumber(meaning, bounds, 10)
    second = MemoryNumber(meaning, bounds, 20, writable=False)
    configured = StoveFeatures(
        numbers=[
            ResolvedFeature(first, "ignition_delay", "first"),
            ResolvedFeature(second, "ignition_delay", "second"),
        ]
    )
    stove = MaestroStove(
        lambda: StoveIdentity("neutral-stove", "Stove", None),
        lambda: True,
        features=configured,
    )

    # 2. Access the stove, then use ordinary HA composition without a Cloud account.
    initial = stove.features
    presented = list(number_features(None, stove))
    await initial.numbers[0].operation.set_value(30)
    with pytest.raises(FeatureUnavailable):
        await initial.numbers[1].operation.set_value(40)

    # 3. Consumers receive the same instances; write support does not follow readings.
    assert initial.numbers[0].operation is first
    assert stove.features.numbers[0].operation is first
    assert stove.features.numbers[1].operation is second
    assert presented[0][0] is first
    assert presented[1][0] is second
    assert [description.identity_suffix for _, description in presented] == [
        "first",
        "second",
    ]
    assert first.value == 30
    assert second.value == 20
    assert second.available
    assert not second.writable
    assert stove.features is configured


def test_fresh_and_saved_model_interpretation_has_backend_independent_metadata(stove):
    """Equal model and confirmed facts must not create different entity definitions."""
    # 1. A persisted copy has exactly the same model data, not saved live responses.
    saved = decode_model_features(
        deepcopy(stove.Model),
        stove.SensorSetTypeId,
        facts=installation_facts(stove.State, stove.model_generation),
        operating_mode=lambda: "manual",
    )

    # 2. Resolve with real Cloud operations and with no reading/write implementation.
    cloud_features = prepare_cloud_features(stove, lambda: UTC)
    saved_features = saved.features

    # 3. Every model family keeps its identity and static metadata; values stay unknown.
    for family in (
        "numbers",
        "switches",
        "choices",
        "actions",
        "clocks",
        "clock_sync",
        "climates",
        "fans",
        "water_heaters",
    ):
        live = getattr(cloud_features, family)
        unavailable = getattr(saved_features, family)
        assert [(item.presentation_key, item.identity_suffix) for item in live] == [
            (item.presentation_key, item.identity_suffix) for item in unavailable
        ]
    assert saved_features.numbers
    for live, unavailable in zip(
        cloud_features.numbers, saved_features.numbers, strict=True
    ):
        assert live.operation.bounds == unavailable.operation.bounds
        assert unavailable.operation.value is None
        assert not unavailable.operation.writable
    for live, unavailable in zip(
        cloud_features.choices, saved_features.choices, strict=True
    ):
        assert live.operation.options == unavailable.operation.options
    assert (
        cloud_features.climates[0].operation.capabilities
        == saved_features.climates[0].operation.capabilities
    )
    assert saved_features.fans[0].operation.read_state().speed_count == 5
    assert not saved_features.fans[0].operation.write_available
    assert not saved_features.readings
    assert not saved_features.system_info


@pytest.mark.parametrize(
    "minimum,maximum,present",
    [
        ("", "120", False),
        ("0", "", False),
        (" ", "120", False),
        ("0", "\t", False),
        (None, "120", False),
        ("0", None, False),
        (None, None, False),
        ("bad", "120", False),
        ("nan", "120", False),
        ("0", "inf", False),
        ("0", "1e9999", False),
        ("120", "0", False),
        (120, 0, False),
        (" 0 ", " 0 ", True),
        ("0", "0", True),
    ],
)
async def test_missing_numeric_limits_never_gain_cloud_only_defaults(
    hass,
    stove,
    minimum,
    maximum,
    present,
):
    """Persist incomplete limits losslessly and defer only that control on both model paths."""
    # 1. One model number has missing, invalid or explicitly zero bounds.
    command = stove.find_control("Start&Stop", "rit_usc_standby")
    command.configuration.min = minimum
    command.configuration.max = maximum
    cache = ModelCache(hass)
    await cache.async_save_model(
        stove.UniqueCode, stove.ModelId, stove.SensorSetTypeId, stove.Model
    )
    saved_definition = await cache.async_load_model(
        SavedModelRequest(stove.identity, stove.ModelId, stove.SensorSetTypeId)
    )
    model = decode_model_features(saved_definition.model, stove.SensorSetTypeId)

    # 2. Both model origins pass through the same shared source.
    live = prepare_cloud_features(stove, lambda: UTC)
    saved = model.features
    live_numbers = live.numbers
    saved_numbers = saved.numbers

    # 3. Neither path fabricates limits; a declared zero remains a valid limit.
    assert (
        any(item.presentation_key == "ignition_delay" for item in live_numbers)
        is present
    )
    assert (
        any(item.presentation_key == "ignition_delay" for item in saved_numbers)
        is present
    )
    assert ("ignition_delay" in live.deferred) is not present
    assert ("ignition_delay" in saved.deferred) is not present
    assert saved_definition.model == stove.Model
    assert live.switches
    assert saved.switches
    assert live.climates[0].operation.capabilities.target_temperature_range == (5, 35)
    assert saved.climates[0].operation.capabilities.target_temperature_range == (5, 35)
    if present:
        number = next(
            item.operation
            for item in live_numbers
            if item.presentation_key == "ignition_delay"
        )
        assert number.bounds == NumericRange(0, 0, True)


@pytest.mark.parametrize("flag", ["enabled", "visible"])
@pytest.mark.parametrize("backend", ["cloud", "ble"])
@pytest.mark.parametrize(
    "family,presentation,group,sensor,value",
    [
        ("switches", "start_stop", "Start&Stop", "att_eco", True),
        ("choices", "manual_power", "Set_pot", "set_pot_man", "3"),
        ("numbers", "ignition_delay", "Start&Stop", "rit_usc_standby", 10),
    ],
)
async def test_setting_readability_does_not_grant_model_permission(
    stove, controller, backend, flag, family, presentation, group, sensor, value
):
    """A valid observation stays readable when model permission alone revokes writes."""
    # 1. Both sources use the same declaration; BLE needs no initial Cloud reading.
    control = stove.find_control(group, sensor).configuration
    writer, submit = ble_command_writer()
    if backend == "cloud":
        features = prepare_cloud_features(stove, lambda: UTC)
    else:
        declarations = decode_model_features(stove.Model, stove.SensorSetTypeId)
        features = BleOperations().prepare(
            declarations.features, connected=lambda: True, write=submit
        )
    setting = next(
        entry.operation
        for entry in getattr(features, family)
        if entry.presentation_key == presentation
    )
    if backend == "ble":
        words = [0] * 48
        words[3], words[22] = 3, 1
        captured_at = datetime.now(UTC)
        setting.data = BleData(
            (
                BleRegisterValues(1000, tuple(words), captured_at, "live"),
                BleRegisterValues(1789, (10, 10), captured_at, "live"),
            )
        )
    observed = setting.value
    assert observed is not None
    assert setting.available
    assert setting.writable

    # 2. A permission change does not erase the reading or authorize a request.
    setattr(control, flag, False)
    assert setting.supported
    assert setting.available
    assert setting.value == observed
    assert not setting.writable
    with pytest.raises(FeatureUnavailable):
        await setting.set_value(value)
    writer.assert_not_called()
    controller.activate_program_with_commands_for_stove.assert_not_awaited()

    # 3. Restoring permission uses the retained observation, without optimistic state.
    setattr(control, flag, True)
    assert setting.writable
    await setting.set_value(value)
    assert setting.value == observed
    if backend == "cloud":
        controller.activate_program_with_commands_for_stove.assert_awaited_once()
    else:
        writer.assert_awaited_once()


@pytest.mark.parametrize("flag", ["enabled", "visible"])
@pytest.mark.parametrize(
    "family,presentation,group,sensor,value",
    [
        ("switches", "start_stop", "Start&Stop", "att_eco", True),
        ("choices", "manual_power", "Set_pot", "set_pot_man", "3"),
        ("numbers", "ignition_delay", "Start&Stop", "rit_usc_standby", 10),
    ],
)
async def test_cloud_setting_rechecks_revoked_model_permission_at_dispatch(
    stove, controller, flag, family, presentation, group, sensor, value
):
    """Held scalar controls reject revoked permissions, including requests queued on Cloud admission."""
    # 1. A concrete setting has valid metadata and a pending command.
    features = prepare_cloud_features(stove, lambda: UTC)
    setting = next(
        item.operation
        for item in getattr(features, family)
        if item.presentation_key == presentation
    )
    control = stove.find_control(group, sensor).configuration
    assert setting.writable

    # 2. Permission changes while the request waits for the existing per-stove lock.
    async with stove.cloud_operation():
        request = asyncio.create_task(setting.set_value(value))
        await asyncio.sleep(0)
        setattr(control, flag, False)
    with pytest.raises(FeatureUnavailable):
        await request
    assert not setting.writable
    controller.activate_program_with_commands_for_stove.assert_not_awaited()

    # 3. Restoring the same declaration permits a new explicit request.
    setattr(control, flag, True)
    await setting.set_value(value)
    controller.activate_program_with_commands_for_stove.assert_awaited_once()


@pytest.mark.parametrize(
    "minimum,maximum,expected_count",
    [
        ("0", "5.0", 5),
        ("-1.0", "5", 5),
        ("", "5", 0),
        ("0", "", 0),
        (None, "5", 0),
        ("0", "bad", 0),
        ("0", "nan", 0),
        ("0", "inf", 0),
        ("0", "5.5", 0),
        ("0.5", "5", 0),
        ("6", "5", 0),
    ],
)
@pytest.mark.parametrize("saved", [False, True])
async def test_fan_numeric_capabilities_use_usable_whole_bounds(
    hass, stove, minimum, maximum, expected_count, saved
):
    """Live and saved declarations normalize once, retaining independent presets and Off."""
    # 1. A real model declaration may preserve incomplete or decimal-text bounds.
    control = stove.find_control("Manuale", "set_vent_v1").configuration
    control.min = minimum
    control.max = maximum
    control.variants = ["auto"]
    control.mappings = {"auto": 6}
    model = stove.Model
    if saved:
        cache = ModelCache(hass)
        await cache.async_save_model(
            stove.UniqueCode, stove.ModelId, stove.SensorSetTypeId, model
        )
        definition = await cache.async_load_model(
            SavedModelRequest(stove.identity, stove.ModelId, stove.SensorSetTypeId)
        )
        model = definition.model

    # 2. Both origins use the same normalized model declaration.
    declarations = decode_model_features(model, stove.SensorSetTypeId).features
    declaration = next(
        item
        for item in declarations.fans
        if item.operation.definition.key == "room_fan_1"
    )
    capabilities = dict(declaration.fan_modes())["manual"]

    # 3. Missing limits never invent numbered speeds or remove independent controls.
    assert capabilities.speed_count == expected_count
    assert capabilities.supports_speed is bool(expected_count)
    assert capabilities.presets == ("auto",)
    validate_fan_speed(0, capabilities)
    if expected_count:
        validate_fan_speed(1, capabilities)
    else:
        with pytest.raises(FeatureUnavailable):
            validate_fan_speed(1, capabilities)


@pytest.mark.parametrize(
    "family,presentation,group,sensor,value",
    [
        ("numbers", "ignition_delay", "Start&Stop", "rit_usc_standby", 10),
        ("choices", "manual_power", "Set_pot", "set_pot_man", "3"),
    ],
)
async def test_cloud_setting_uses_limits_changed_while_queued(
    stove, controller, family, presentation, group, sensor, value
):
    """Preparing after admission rejects a request whose once-valid limits were revoked."""
    # 1. Both requests are valid before they queue behind another Cloud operation.
    features = prepare_cloud_features(stove, lambda: UTC)
    setting = next(
        item.operation
        for item in getattr(features, family)
        if item.presentation_key == presentation
    )
    control = stove.find_control(group, sensor).configuration
    async with stove.cloud_operation():
        request = asyncio.create_task(setting.set_value(value))
        await asyncio.sleep(0)
        # 2. The declaration changes before dispatch, not after encoding.
        control.max = "2"
    with pytest.raises(FeatureUnavailable):
        await request
    controller.activate_program_with_commands_for_stove.assert_not_awaited()


@pytest.mark.parametrize("flag", ["enabled", "visible"])
@pytest.mark.parametrize("command", ["speed", "preset", "off"])
async def test_cloud_fan_rechecks_declaration_permission_at_dispatch(
    stove, controller, flag, command
):
    """Speed, preset and Off share one admitted permission boundary, without independent raw checks."""
    # 1. The model explicitly permits both numbered levels and a named preset.
    control = stove.find_control("Manuale", "set_vent_v1").configuration
    control.variants = ["auto"]
    control.mappings = {"auto": 6}
    fan = prepare_cloud_features(stove, lambda: UTC).fans[0].operation
    async with stove.cloud_operation():
        operation = {
            "speed": lambda: fan.set_speed(3),
            "preset": lambda: fan.set_preset("auto"),
            "off": fan.turn_off,
        }[command]
        request = asyncio.create_task(operation())
        await asyncio.sleep(0)
        # 2. Permission disappears before the queued operation is admitted.
        setattr(control, flag, False)
    with pytest.raises(FeatureUnavailable):
        await request
    controller.activate_program_with_commands_for_stove.assert_not_awaited()

    # 3. Restoring the same declaration allows a new explicit command.
    setattr(control, flag, True)
    assert await operation()
    controller.activate_program_with_commands_for_stove.assert_awaited_once()


async def test_cloud_fan_does_not_dispatch_an_obsolete_mode_group(stove, controller):
    """A mode change while queued must reject the old address, not re-route the user's request."""
    # 1. The pending speed request belongs to the currently selected Manual group.
    fan = prepare_cloud_features(stove, lambda: UTC).fans[0].operation
    async with stove.cloud_operation():
        request = asyncio.create_task(fan.set_speed(3))
        await asyncio.sleep(0)
        # 2. Selecting Auto before admission makes the original command group obsolete.
        stove.State.mode = "dynamic"
        stove.Status.mod_lav_att = "dynamic"
    with pytest.raises(FeatureUnavailable, match="mode changed"):
        await request
    controller.activate_program_with_commands_for_stove.assert_not_awaited()


async def test_held_numeric_operation_refuses_writes_after_limits_become_incomplete(
    stove, controller
):
    """An existing entity must not reuse old limits to send a command after metadata becomes unusable."""
    # 1. An entity already holds a supported operation with valid model bounds.
    features = prepare_cloud_features(stove, lambda: UTC)
    held_number = next(
        entry.operation
        for entry in features.numbers
        if entry.presentation_key == "ignition_delay"
    )
    assert held_number.writable
    command = stove.find_control("Start&Stop", "rit_usc_standby")

    # 2. Its source no longer declares a usable lower limit.
    command.configuration.min = ""
    with pytest.raises(FeatureUnavailable, match="valid numeric limits"):
        await held_number.set_value(10)

    # 3. Availability of other controls never authorizes an unsafe stale-range write.
    assert held_number.bounds is None
    assert not held_number.writable
    controller.activate_program_with_commands_for_stove.assert_not_awaited()


async def test_held_choice_operation_refuses_writes_after_options_become_incomplete(
    stove, controller
):
    """An existing selector must not send one of its old options after the model loses usable limits."""
    # 1. An entity already holds a supported selector and one of its valid choices.
    features = prepare_cloud_features(stove, lambda: UTC)
    held_choice = next(
        entry.operation
        for entry in features.choices
        if entry.presentation_key == "tones"
    )
    previous_choice = held_choice.options[0]
    assert held_choice.writable

    # 2. Updated metadata can no longer establish its selectable options.
    command = stove.find_control("Toni", "toni_buzz")
    command.configuration.min = ""
    with pytest.raises(FeatureUnavailable, match="usable options"):
        await held_choice.set_value(previous_choice)

    # 3. The held reference becomes unwritable, rather than replaying an old option.
    assert held_choice.options == ()
    assert not held_choice.writable
    controller.activate_program_with_commands_for_stove.assert_not_awaited()


def test_oversized_live_numeric_limit_defers_only_its_control(stove, caplog):
    """An unrepresentably large source number must not crash discovery of the stove's healthy controls."""
    # 1. A source number cannot be represented as a finite adjustment limit.
    command = stove.find_control("Start&Stop", "rit_usc_standby")
    command.configuration.min = 10**400

    # 2. Interpret the live definition through the same safe feature decoder.
    features = prepare_cloud_features(stove, lambda: UTC)

    # 3. Only this unusable control is deferred; unrelated controls remain discoverable.
    assert "ignition_delay" in features.deferred
    assert not any(
        entry.presentation_key == "ignition_delay" for entry in features.numbers
    )
    assert features.switches
    assert any(
        record.levelno == logging.WARNING
        and "Model control ignition_delay is deferred" in record.message
        for record in caplog.records
    )


@pytest.mark.parametrize(
    "model_name,pending",
    [("Synthetic AIR Stove", False), ("Synthetic HYDRO Stove", True), (None, True)],
)
def test_routine_installation_deferral_is_debug_evidence_not_a_warning(
    stove, monkeypatch, caplog, model_name, pending
):
    """Expected missing installation facts stay inspectable without warning about healthy setup."""
    # 1. An advertised control is HYDRO-specific; no installation has been observed.
    binding = replace(
        feature_bindings.supported_numeric_settings[0],
        installation_rule=CloudInstallationRule(
            InstallationSupport("HYDRO", frozenset({1})),
            StoveGeneration.M2_PLUS,
            "conf_imp",
        ),
    )
    monkeypatch.setattr(feature_bindings, "supported_numeric_settings", [binding])
    stove.Model.model_name = model_name
    stove.State.conf_imp = None
    caplog.set_level(
        logging.DEBUG, logger="custom_components.maestro_mcz.maestro.cloud.features"
    )
    caplog.clear()
    # 2. Initial preparation and ordinary repeated reconciliation retain identical evidence.
    first = prepare_cloud_features(stove, lambda: UTC)
    repeated = prepare_cloud_features(stove, lambda: UTC)
    assert first.deferred == repeated.deferred
    assert not repeated.numbers
    assert ("ignition_delay" in repeated.deferred) is pending
    # 3. Known AIR is inapplicable; genuinely unknown facts have one debug explanation only.
    messages = [
        record
        for record in caplog.records
        if "Model control ignition_delay is deferred" in record.message
    ]
    assert len(messages) == int(pending)
    assert all(record.levelno == logging.DEBUG for record in messages)
    assert not any(
        record.levelno >= logging.WARNING
        and "HYDRO installation configuration" in record.message
        for record in caplog.records
    )


def test_missing_installation_facts_defer_without_replacing_recovered_operation(
    stove, monkeypatch
):
    """Unknown installation data is not unsupported equipment or a fresh reading."""
    # 1. The model requires a confirmed installation; no such observation exists yet.
    binding = replace(
        feature_bindings.supported_numeric_settings[0],
        installation_rule=CloudInstallationRule(
            InstallationSupport("Synthetic", frozenset({1, 2})),
            StoveGeneration.M2_PLUS,
            "conf_imp",
        ),
    )
    monkeypatch.setattr(feature_bindings, "supported_numeric_settings", [binding])
    stove.State.conf_imp = None
    initial_features = prepare_cloud_features(stove, lambda: UTC)
    assert not initial_features.numbers
    assert "ignition_delay" in initial_features.deferred

    # 2. Confirm support, lose the observation, then confirm the same installation again.
    with patch(
        "custom_components.maestro_mcz.maestro.cloud.features.decode_model_features",
        side_effect=AssertionError("Installation projection decoded the model again"),
    ):
        stove.State.conf_imp = 1
        initial = prepare_cloud_features(stove, lambda: UTC).numbers[0].operation
        stove.State.conf_imp = None
        assert not prepare_cloud_features(stove, lambda: UTC).numbers
        stove.State.conf_imp = 1
        restored = prepare_cloud_features(stove, lambda: UTC).numbers[0].operation

    # 3. The declaration recovers, but absent execution never becomes a live value.
    assert restored is initial
    assert restored.value == 15
    assert restored.available
    stove.State.conf_imp = 255
    unsupported = prepare_cloud_features(stove, lambda: UTC)
    assert not unsupported.numbers
    assert "ignition_delay" not in unsupported.deferred


def test_known_fan_mode_changes_capabilities_not_availability(stove):
    """Confirmed mode facts may select advertised speeds without inventing fan activity."""
    # 1. The model has different capabilities for manual and automatic operation.
    mode = None
    manual = stove.find_control("Manuale", "set_vent_v1").configuration
    manual.variants = ["auto"]
    manual.mappings = {"auto": 6}
    configured = decode_model_features(
        stove.Model, stove.SensorSetTypeId, operating_mode=lambda: mode
    )
    operation = configured.features.fans[0].operation
    assert operation.read_state().speed_count == 0

    # 2. Supply a real operating-mode fact without attaching a transport.
    mode = "manual"
    state = operation.read_state()

    # 3. Static controls can be described, but observations and writes remain unavailable.
    assert configured.features.fans[0].operation is operation
    assert state.speed_count == 5
    assert state.presets == ("auto",)
    assert state.speed is None
    assert state.is_on is None
    assert not operation.reading_available
    assert not operation.write_available
    mode = "auto"
    assert operation.read_state().speed_count == 0


@pytest.mark.parametrize("backend", ["cloud", "ble"])
@pytest.mark.parametrize(
    "value,preset,speed", [(0, None, None), (3, None, 3), ("auto", "auto", None)]
)
async def test_actual_fans_share_declared_speed_and_preset_semantics(
    stove, controller, backend, value, preset, speed
):
    """Cloud and BLE must keep the same existing fan meaning after their own wire decoding."""
    # 1. Both real implementations consume the same normalized model declaration.
    command = stove.find_control("Manuale", "set_vent_v1").configuration
    command.min = "0"
    command.variants = ["auto", "silent"]
    command.mappings = {"auto": 6, "silent": -1}
    catalogue = prepare_cloud_features(stove, lambda: UTC)
    writer, submit = ble_command_writer()
    if backend == "cloud":
        operation = catalogue.fans[0].operation
        stove.State.set_vent_v1 = value
        stove.Status.set_vent_v1 = value
        writer = controller.activate_program_with_commands_for_stove
    else:
        entry = catalogue.fans[0]
        operation = BleFan(ble_bindings.FANS[0], lambda: True, submit, entry.fan_modes)
        operation.data = fan_data(value=6 if value == "auto" else value)

    # 2. Observations and valid commands use the same semantic speed and presets.
    state = operation.read_state()
    assert state.speed_count == 5
    assert state.presets == ("auto", "silent")
    assert state.is_on is (value != 0)
    assert state.speed == speed
    assert state.preset == preset
    assert await operation.set_speed(2)
    assert writer.await_count == 1

    # 3. Invalid numbered requests never reach either concrete transport.
    writer.reset_mock()
    for invalid in (-1, 6, 1.5, True, float("nan"), float("inf"), "auto"):
        with pytest.raises(FeatureUnavailable):
            await operation.set_speed(invalid)
    with pytest.raises(FeatureUnavailable):
        await operation.set_preset(3)
    writer.assert_not_called()


@pytest.mark.parametrize("backend", ["cloud", "ble"])
@pytest.mark.parametrize(
    "minimum,below_range,first_speed",
    [(-1, (-1,), 1), (0, (-1,), 1), (3, (-1, 1, 2), 3)],
)
async def test_actual_fans_honor_nonzero_model_minimum_and_independent_stop(
    stove, controller, backend, minimum, below_range, first_speed
):
    """A model's minimum numbered level must apply to both transports without removing the explicit Off request."""
    # 1. The model declares its minimum and maximum, with a current level of 3.
    control = stove.find_control("Manuale", "set_vent_v1").configuration
    control.min, control.max = str(minimum), "5"
    catalogue = prepare_cloud_features(stove, lambda: UTC)
    writer, submit = ble_command_writer()
    if backend == "cloud":
        operation = catalogue.fans[0].operation
        writer = controller.activate_program_with_commands_for_stove
    else:
        entry = catalogue.fans[0]
        operation = BleFan(ble_bindings.FANS[0], lambda: True, submit, entry.fan_modes)
        operation.data = fan_data(value=3)
    operation.read_state()

    # 2. Below-minimum, fractional and above-maximum requests cannot reach either writer.
    for value in (*below_range, 2.5, 6):
        with pytest.raises(FeatureUnavailable):
            await operation.set_speed(value)
    writer.assert_not_called()

    # 3. Both bounds and the independent zero-stop request remain usable.
    for value in (first_speed, 5, 0):
        assert await operation.set_speed(value)
    assert writer.await_count == 3


def climate_data(*, state=3, phase=2, mode=0, current=205, targets=(220, 230, 240)):
    """Keep installation temperature and all three targets in their actual complete batches."""
    status, settings = [0] * 67, [0] * 48
    status[0] = phase
    status[2] = state
    status[6] = current
    status[14] = mode
    settings[15:18] = targets
    now = datetime.now(UTC)
    return BleData(
        (
            BleRegisterValues(800, tuple(status), now, "live"),
            BleRegisterValues(1000, tuple(settings), now, "live"),
        )
    )


@pytest.mark.parametrize("backend", ["cloud", "ble"])
@pytest.mark.parametrize(
    "state,phase,enabled,activity",
    [
        (1, 0, False, HeatingActivity.OFF),
        (1, 3, False, HeatingActivity.IDLE),
        (2, 0, True, HeatingActivity.IDLE),
        (3, 1, True, HeatingActivity.PREHEATING),
        (3, 2, True, HeatingActivity.HEATING),
    ],
)
def test_actual_climates_share_existing_m2_heating_semantics(
    stove, backend, state, phase, enabled, activity
):
    """Existing M2 heating semantics must remain equal after each transport decodes its own observations."""
    # 1. Both real owners receive the ordinary normalized model declaration.
    catalogue = prepare_cloud_features(stove, lambda: UTC)
    if backend == "cloud":
        operation = catalogue.climates[0].operation
        stove.Status.stato_stufa = state
        stove.Status.fase_op = {1: "turning-on", 3: "turning-off"}.get(phase, "working")
    else:
        operation = BleClimateFeature(
            ble_bindings.CLIMATES[0],
            lambda: True,
            AsyncMock(),
            catalogue.climates[0].climate,
        )
        operation.data = climate_data(state=state, phase=phase)

    # 2. Read the actual shared composite rather than deriving state from a display label.
    observed = operation.state

    # 3. Current room temperature, its target and actual heating retain their distinct meanings.
    assert operation.available
    assert observed == ClimateState(enabled, activity, 20.5, 22.0, "manual")


@pytest.mark.parametrize("backend", ["cloud", "ble"])
@pytest.mark.parametrize("target_number", [1, 2, 3])
async def test_actual_climate_targets_and_presets_use_the_selected_model_alternative(
    stove, backend, target_number
):
    """Every selected room target and canonical preset must command its own confirmed address without changing Cloud aliases."""
    # 1. The model selects exactly one existing thermostat alternative and all normal M2 presets.
    control = stove.find_control("Set_amb_temp", "set_amb1").configuration
    control.sensor_name = f"set_amb{target_number}"
    mode = stove.find_control("set_mod", "mod_funz").configuration
    mode.variants = ["manual", "dynamic", "overnight", "comfort", "turbo"]
    mode.mappings = dict(zip(mode.variants, (0, 1, 2, 3, 4), strict=True))
    setattr(stove.Status, f"set_amb{target_number}", 21 + target_number)
    catalogue = prepare_cloud_features(stove, lambda: UTC)
    writer, submit = ble_command_writer()
    if backend == "cloud":
        operation = catalogue.climates[0].operation
        wire = patch.object(stove, "activateProgram", writer)
    else:
        operation = (
            BleOperations()
            .prepare(catalogue, connected=lambda: True, write=submit)
            .climates[0]
            .operation
        )
        operation.data = climate_data()
        wire = patch.object(stove, "activateProgram", new_callable=AsyncMock)

    # 2. Valid decimals, no-op power requests and every advertised preset use the concrete owner.
    assert operation.state.target_temperature == 21 + target_number
    with wire:
        assert await operation.set_target_temperature(21.75)
        assert not await operation.set_heating_enabled(True)
        assert await operation.set_heating_enabled(False)
        for preset in ("manual", "auto", "overnight", "comfort", "turbo"):
            assert await operation.set_preset(preset)

    # 3. BLE sends native signed tenths and one power toggle; Cloud keeps its original numeric payload.
    if backend == "ble":
        assert [item.args for item in writer.await_args_list] == [
            (1014 + target_number, 217),
            (906, 1),
            *((1001, value) for value in range(5)),
        ]
    else:
        assert [item.args[2] for item in writer.await_args_list] == [
            21.75,
            True,
            0,
            1,
            2,
            3,
            4,
        ]
    assert operation.state.target_temperature == 21 + target_number


@pytest.mark.parametrize("backend", ["cloud", "ble"])
async def test_actual_climates_reject_invalid_temperature_without_traffic(
    stove, backend
):
    """Neither concrete owner may truncate or send invalid semantic room-temperature requests."""
    # 1. Both owners use the same usable model limits.
    catalogue = prepare_cloud_features(stove, lambda: UTC)
    writer, submit = ble_command_writer()
    if backend == "cloud":
        operation = catalogue.climates[0].operation
        wire = patch.object(stove, "activateProgram", writer)
    else:
        operation = (
            BleOperations()
            .prepare(catalogue, connected=lambda: True, write=submit)
            .climates[0]
            .operation
        )
        operation.data = climate_data()
        wire = patch.object(stove, "activateProgram", new_callable=AsyncMock)

    # 2. Invalid direct API calls receive the same semantic rejection as service calls.
    with wire:
        for value in (4.9, 35.1, True, float("nan"), float("inf"), "21"):
            with pytest.raises(FeatureUnavailable, match="numeric limits"):
                await operation.set_target_temperature(value)

    # 3. No invalid request reaches either command transport.
    writer.assert_not_called()


async def test_ble_climate_unknown_observations_do_not_permit_a_power_toggle(stove):
    """An unknown power category or missing complete capture must not become an unsafe guessed toggle."""
    # 1. Prepare the real BLE owner using model-only declarations, without a Cloud implementation.
    catalogue = decode_model_features(stove.Model, stove.SensorSetTypeId).features
    writer = AsyncMock()
    source = (
        BleOperations()
        .prepare(catalogue, connected=lambda: True, write=writer)
        .climates[0]
        .operation
    )

    # 2. Unknown power/mode words and missing batches independently make the composite unavailable.
    for data in (climate_data(state=99), climate_data(mode=99), BleData()):
        source.data = data
        assert not source.available
        assert source.state.heating_enabled is None
        with pytest.raises(FeatureUnavailable):
            await source.set_heating_enabled(True)
    source.data = climate_data(state=1, phase=0)
    assert await source.set_heating_enabled(True)

    # 3. Only a fresh, known off observation permits the single acknowledged toggle.
    writer.assert_awaited_once()
    assert writer.await_args.args == (906, 1)


@pytest.mark.parametrize(
    "state,phase,enabled,activity",
    [
        (0, 1, True, HeatingActivity.PREHEATING),
        (0, 2, True, HeatingActivity.HEATING),
        (0, 3, False, HeatingActivity.IDLE),
        (3, 3, False, HeatingActivity.IDLE),
        (3, 4, False, HeatingActivity.IDLE),
        (0, 0, None, None),
        (4, 2, None, None),
        (5, 0, None, None),
        (6, 0, None, None),
    ],
)
async def test_ble_climate_power_requires_normal_heating_evidence(
    stove, state, phase, enabled, activity
):
    """Startup must not be mistaken for Off, and shutdown or service states must not authorize another start."""
    # 1. The ordinary model declares power, but live phase/category evidence is independent.
    catalogue = decode_model_features(stove.Model, stove.SensorSetTypeId).features
    writer = AsyncMock()
    prepared = BleOperations().prepare(catalogue, connected=lambda: True, write=writer)
    source = prepared.climates[0].operation
    source.data = climate_data(state=state, phase=phase)

    # 2. Read actual heating evidence, then request Heat without manufacturing an absolute on command.
    observed = source.state
    assert observed.heating_enabled is enabled
    assert observed.activity is activity
    if enabled is True:
        assert not await source.set_heating_enabled(True)
    else:
        with pytest.raises(FeatureUnavailable):
            await source.set_heating_enabled(True)

    # 3. Neither an already-starting stove nor an ambiguous/non-startable state sends a toggle.
    writer.assert_not_called()


@pytest.mark.parametrize("temperature,word", [(0, 0), (-2.25, 0xFFEA)])
async def test_ble_climate_preserves_zero_and_signed_decimal_temperature(
    stove, temperature, word
):
    """Declared zero and negative fractional targets must keep signed-tenths encoding without an invented positive-only limit."""
    # 1. This model permits negative temperatures and the actual observation is zero.
    control = stove.find_control("Set_amb_temp", "set_amb1").configuration
    control.min = "-10"
    catalogue = decode_model_features(stove.Model, stove.SensorSetTypeId).features
    writer, submit = ble_command_writer()
    operation = (
        BleOperations()
        .prepare(catalogue, connected=lambda: True, write=submit)
        .climates[0]
        .operation
    )
    operation.data = climate_data(current=0, targets=(0xFFE7, 0, 0))

    # 2. A decimal request uses the actual concrete codec after shared validation.
    await operation.set_target_temperature(temperature)

    # 3. Zero is observed, signed readback is decoded and the native codec truncates only on the wire.
    assert operation.state.current_temperature == 0
    assert operation.state.target_temperature == -2.5
    writer.assert_awaited_once_with(1015, word)


async def test_prepared_climates_reuse_the_shared_join_and_declaration_metadata():
    """A third prepared source must retain repeated climate identities and capabilities without a Cloud source or another join engine."""
    # 1. Ordered instances use the existing composite identity, with source-independent limits.
    capabilities = ClimateCapabilities(
        True, (0, 30), ("manual", "auto"), FEATURES["room_setpoint_2"]
    )
    declaration = ResolvedFeature(
        UnavailableClimate(capabilities), "main_climate", "first", climate=capabilities
    )
    catalogue = StoveFeatures(
        climates=[declaration, replace(declaration, identity_suffix="second")]
    )
    active = "third"
    resources = ConfiguredFeatures()

    @dataclass
    class PreparedClimate:
        definition = FEATURES["room_climate"]
        available = True
        capabilities = ClimateCapabilities(True, (0, 30), ("manual", "auto"))
        state = ClimateState(True, HeatingActivity.HEATING, 0, 21, "manual")
        writes: int = 0

        async def set_heating_enabled(self, enabled):
            return True

        async def set_target_temperature(self, temperature):
            nonlocal active
            self.writes += 1
            active = "other"
            raise FeatureUnavailable("uncertain selected climate command")

        async def set_preset(self, preset):
            return True

    first, second, other = PreparedClimate(), PreparedClimate(), PreparedClimate()
    for name, sources in (("third", (first, second)), ("other", (other, other))):
        join_prepared_features(
            catalogue,
            StoveFeatures(
                climates=[
                    ResolvedFeature(sources[0], "other-presentation", "first"),
                    ResolvedFeature(sources[1], "other-presentation", "second"),
                ]
            ),
            resources,
            source=name,
            active_source=lambda: active,
        )

    # 2. Selection changes while the captured source reports uncertainty.
    operation = catalogue.climates[0].operation
    assert operation.state.current_temperature == 0
    with pytest.raises(FeatureUnavailable, match="uncertain"):
        await operation.set_target_temperature(22)
    active = None

    # 3. Metadata is the declaration's, not the active executable source's; no write is replayed.
    assert operation.capabilities == capabilities
    assert not operation.available
    assert operation.state == ClimateState(None, None, None, None, None)
    assert first.writes == 1
    assert second.writes == 0
    assert other.writes == 0
    assert len(resources.climates) == 2
    with pytest.raises(FeatureUnavailable, match="selected climate"):
        await operation.set_preset("auto")


async def test_ble_climate_declarations_do_not_authorize_unimplemented_wire_values(
    stove,
):
    """Model metadata cannot grant a new mode encoding or wrap a temperature beyond a signed word."""
    # 1. Prepare one normal implemented owner with complete observations.
    catalogue = decode_model_features(stove.Model, stove.SensorSetTypeId).features
    writer, submit = ble_command_writer()
    operation = (
        BleOperations()
        .prepare(catalogue, connected=lambda: True, write=submit)
        .climates[0]
        .operation
    )
    operation.data = climate_data()

    # 2. A wider declaration or unfamiliar preset still needs an actual protocol implementation.
    operation.capabilities = replace(
        operation.capabilities,
        target_temperature_range=(-5000, 5000),
        presets=("manual", "not-implemented"),
    )
    with pytest.raises(FeatureUnavailable, match="signed BLE word"):
        await operation.set_target_temperature(4000)
    with pytest.raises(FeatureUnavailable, match="no implemented BLE command"):
        await operation.set_preset("not-implemented")

    # 3. Neither request is narrowed, remapped or sent speculatively.
    writer.assert_not_called()
    assert operation.state.target_temperature == 22


def fan_data(*, value=3, mode=0, flags=0):
    """Use complete ordinary batches, keeping requested and observed Silent distinct."""
    state, settings = [0] * 67, [0] * 48
    state[14] = mode
    state[18] = flags
    settings[4] = 1  # A request alone must not claim Silent is already active.
    settings[18:21] = [value] * 3
    now = datetime.now(UTC)
    return BleData(
        (
            BleRegisterValues(800, tuple(state), now, "live"),
            BleRegisterValues(1000, tuple(settings), now, "live"),
        )
    )


@pytest.mark.parametrize("value", [5, 6])
async def test_fan_can_correct_known_previous_mode_value(value):
    """A fresh level or preset from another declared mode must not prevent a supported correction."""
    # 1. Manual supports the observed level or Auto, while Comfort permits only levels 2..3 and Silent.
    modes = (
        ("manual", FanCapabilities(True, 5, ("auto", "silent"), NumericRange(0, 5))),
        ("comfort", FanCapabilities(True, 3, ("silent",), NumericRange(2, 3))),
    )
    writer, submit = ble_command_writer()
    operation = BleFan(ble_bindings.FANS[0], lambda: True, submit, lambda: modes)
    operation.data = fan_data(value=value)
    operation.read_state()

    # 2. The same fresh raw value is trustworthy, but not a speed or preset in the new mode.
    operation.data = fan_data(value=value, mode=3)
    assert operation.reading_available
    assert operation.write_available
    snapshot = operation.read_state()
    assert snapshot.speed is None
    assert snapshot.preset is None
    for speed in (1, 4):
        with pytest.raises(FeatureUnavailable):
            await operation.set_speed(speed)
    with pytest.raises(FeatureUnavailable):
        await operation.set_preset("auto")
    writer.assert_not_called()

    # 3. Supported corrective speed, Off and Silent commands keep their ordinary wire meaning.
    assert await operation.set_speed(2)
    assert await operation.turn_off()
    assert await operation.set_preset("silent")
    assert writer.await_args_list == [
        call(((1004, 0), (1018, 2))),
        call(((1004, 0), (1018, 0))),
        call(((1004, 1),)),
    ]
    assert operation.read_state().speed is None


async def test_cloud_fan_already_allows_correction_outside_current_range(
    stove, controller
):
    """Cloud command permission must remain independent of an old observed level after bounds change."""
    # 1. This fan reports level 1, but its current declaration permits levels 3..5.
    control = stove.find_control("Manuale", "set_vent_v1").configuration
    control.min, control.max = "3", "5"
    stove.State.set_vent_v1 = 1
    stove.Status.set_vent_v1 = 1
    operation = prepare_cloud_features(stove, lambda: UTC).fans[0].operation
    assert operation.read_state().speed is None
    assert operation.reading_available
    assert operation.write_available

    # 2. Existing Cloud behavior accepts a supported correction, not the below-minimum target.
    writer = controller.activate_program_with_commands_for_stove
    with pytest.raises(FeatureUnavailable):
        await operation.set_speed(2)
    assert await operation.set_speed(3)
    writer.assert_awaited_once()
    assert writer.await_args.args[4][0].Value == 3


async def test_saved_fans_follow_model_changes_and_observed_silent(stove):
    """Saved declarations must prepare all fan semantics without Cloud execution or guessed mode capabilities."""
    # 1. Model-only declarations carry their own mode limits and presets.
    control = stove.find_control("Manuale", "set_vent_v1").configuration
    control.min = "0"
    control.variants = ["auto", "silent"]
    control.mappings = {"auto": 6, "silent": -1}
    saved = decode_model_features(deepcopy(stove.Model), stove.SensorSetTypeId)
    catalogue = saved.features
    resources = ConfiguredFeatures()
    ble_operations = BleOperations()
    writer, submit = ble_command_writer()

    def assemble():
        prepared = ble_operations.prepare(
            catalogue,
            connected=lambda: True,
            write=AsyncMock(),
            write_sequence=submit,
        )
        join_prepared_features(
            catalogue,
            prepared,
            resources,
            source="local",
            active_source=lambda: "local",
        )

    assemble()
    operation = catalogue.fans[0].operation
    source = resources.fans[0].sources["local"]
    source.data = fan_data()
    assert operation.read_state().speed == 3
    assert operation.reading_available

    # 2. Actual global Silent disables every fan reading, but still permits a normal command.
    source.data = fan_data(flags=32)
    assert operation.read_state().speed == 3
    assert not operation.reading_available
    assert operation.write_available
    assert await operation.set_preset("silent")
    writer.assert_awaited_once_with(((1004, 1),))
    writer.reset_mock()
    assert await operation.set_preset("auto")
    writer.assert_awaited_once_with(((1004, 0), (1018, 6)))

    # 3. Fresh model limits replace metadata on the retained composite and BLE operation.
    saved.fans[0][2]["manual"].configuration.max = "2"
    saved.fans[0][2]["manual"].configuration.variants = ["auto"]
    assemble()
    assert catalogue.fans[0].operation is operation
    assert resources.fans[0].sources["local"] is source
    source.data = fan_data(value=2)
    snapshot = operation.read_state()
    assert snapshot.speed_count == 2
    assert snapshot.presets == ("auto",)
    writer.reset_mock()
    with pytest.raises(FeatureUnavailable):
        await operation.set_speed(3)
    with pytest.raises(FeatureUnavailable):
        await operation.set_preset("silent")
    writer.assert_not_called()

    # 4. Unknown modes, unrecognized levels and missing complete captures cannot authorize a command.
    for data in (fan_data(mode=99), fan_data(value=65535), BleData()):
        source.data = data
        assert not operation.reading_available
        assert not operation.write_available
        with pytest.raises(FeatureUnavailable):
            await operation.turn_off()
    catalogue.fans.clear()
    assemble()
    assert not operation.write_available
    with pytest.raises(FeatureUnavailable):
        await operation.turn_off()


async def test_prepared_fans_capture_one_source_and_keep_repeated_instances():
    """The production fan family boundary must accept independent sources without collapsing alternatives or replaying writes."""
    # 1. Two instances share a semantic key but have different consumer identities.
    definition = FEATURES["room_fan_1"]
    capabilities = FanCapabilities(True, 3, ("auto",), NumericRange(0, 3, True))

    def modes():
        return ((None, capabilities),)

    declarations = [
        ResolvedFeature(
            UnavailableFan(definition), "first-view", "first", fan_modes=modes
        ),
        ResolvedFeature(
            UnavailableFan(definition), "second-view", "second", fan_modes=modes
        ),
    ]
    catalogue = StoveFeatures(fans=declarations)
    resources = ConfiguredFeatures()
    active = "third"

    @dataclass
    class PreparedFan:
        definition = FEATURES["room_fan_1"]
        reading_available = True
        write_available = True
        writes: int = 0

        def read_state(self):
            return FanState(True, 3, ("auto",), True, 2, (1, 3), None)

        def require_write_support(self):
            pass

        async def set_speed(self, speed):
            nonlocal active
            self.writes += 1
            active = "other"
            raise FeatureUnavailable("uncertain selected command")

        async def set_preset(self, preset):
            return True

        async def turn_off(self):
            return True

    first, second, other = PreparedFan(), PreparedFan(), PreparedFan()
    for name, sources in (("third", (first, second)), ("other", (other, other))):
        join_prepared_features(
            catalogue,
            StoveFeatures(
                fans=[
                    ResolvedFeature(sources[0], "different-view", "first"),
                    ResolvedFeature(sources[1], "different-view", "second"),
                ]
            ),
            resources,
            source=name,
            active_source=lambda: active,
        )

    # 2. A selected command changes the selector before surfacing an uncertain result.
    operation = catalogue.fans[0].operation
    assert operation.read_state().speed == 2
    with pytest.raises(FeatureUnavailable, match="uncertain"):
        await operation.set_speed(2)

    # 3. Only the captured instance was called, never the second instance or replacement source.
    assert first.writes == 1
    assert second.writes == 0
    assert other.writes == 0
    assert len(resources.fans) == 2
    active = None
    assert not operation.reading_available
    assert operation.read_state().is_on is None


@pytest.mark.parametrize(
    "code,timestamp,expected",
    [
        (1, 10, "A01"),
        (2, 10, "A02"),
        (24, 10, "A24"),
        (99, 10, "A99"),
        (0, 10, None),
        (6, 10, None),
        (100, 10, "A100"),
        (101, 10, None),
        (0x0101, 10, None),
        (0xFFFF, 10, None),
        (1, 0, None),
    ],
)
def test_stored_alarm_uses_complete_record_and_full_width_code(
    code, timestamp, expected
):
    """Stored history is independent of the current alarm and must never truncate unknown codes."""
    # 1. The newest insertion is slot 99; the current alarm deliberately reports a different code.
    captured = datetime.now(UTC)
    data = BleData(
        (
            BleRegisterValues(800, (0, 0, 4, 3), captured, "live"),
            BleRegisterValues(2026, (100,), captured, "live"),
            BleRegisterValues(2028, (20, 0, 3, 0), captured, "live"),
            BleRegisterValues(2424, (timestamp, 0, code, 0), captured, "live"),
        )
    )
    # 2. Decode with the same indirect binding used by the retained sensor.
    reading = BleReading(ble_bindings.LAST_ALARM, lambda: True, max_age=None)
    reading.data = data
    # 3. No live fault, guessed A00, high-byte truncation or arbitrary code meaning is substituted.
    assert data.read(ble_bindings.LAST_ALARM) == expected
    assert reading.value == expected
    assert reading.available is (expected is not None)


@pytest.mark.parametrize(
    "missing", ["header", "record", "partial", "recorded_header", "recorded_record"]
)
def test_stored_alarm_requires_both_actual_live_captures(missing):
    """A record without its selector or a complete live span must remain unavailable."""
    # 1. Only one required piece of the independently captured observation is invalid.
    captured = datetime.now(UTC)
    header = BleRegisterValues(
        2026,
        (0x0101,),
        captured,
        "mocked_diagnostics" if missing == "recorded_header" else "live",
    )
    record = BleRegisterValues(
        2028,
        (10, 0, 2) if missing == "partial" else (10, 0, 2, 0),
        captured,
        "mocked_diagnostics" if missing == "recorded_record" else "live",
    )
    captures = (header, record)
    if missing == "header":
        captures = (record,)
    elif missing == "record":
        captures = (header,)
    # 2. Read without acquisition or manufactured words.
    reading = BleReading(ble_bindings.LAST_ALARM, lambda: True, max_age=None)
    reading.data = BleData(captures)
    # 3. Recorded, missing or partial observations do not acquire live availability.
    assert not reading.available
    assert reading.value is None


@pytest.mark.parametrize(
    "flags,expected",
    [(0, True), (1 << 7, False), (0xFF7F, True), (0xFFFF, False)],
)
def test_ble_pellet_warning_inverts_only_the_hopper_input(flags, expected):
    """The reserve warning must invert the dedicated input, not other digital inputs or estimated fuel."""
    # 1. Synthetic captures contain the independent enabled setting and hopper input.
    captured = datetime.now(UTC)
    reading = BleReading(ble_bindings.PELLET_LEVEL_LOW, lambda: True)
    reading.data = BleData(
        (
            BleRegisterValues(717, (flags,), captured, "live"),
            BleRegisterValues(1023, (1,), captured, "live"),
        )
    )

    # 2. Read the cached ordinary Boolean feature without any acquisition.
    result = reading.value

    # 3. Other bits, including an all-set input bitmap, do not change this input's meaning.
    assert reading.available
    assert result is expected


@pytest.mark.parametrize("enabled", [0, 2, 255, 0xFFFF])
def test_ble_pellet_warning_requires_confirmed_enabled_probe(enabled):
    """Disabled or unknown equipment configuration must not turn a raw input into an OK or low warning."""
    # 1. The input alone would indicate the reserve has been reached.
    captured = datetime.now(UTC)
    reading = BleReading(ble_bindings.PELLET_LEVEL_LOW, lambda: True)
    reading.data = BleData(
        (
            BleRegisterValues(717, (0,), captured, "live"),
            BleRegisterValues(1023, (enabled,), captured, "live"),
        )
    )

    # 2. Inspect availability and value through the same cached operation.
    available, value = reading.available, reading.value

    # 3. Neither arbitrary nonzero values nor the all-ones configuration authorize the probe.
    assert not available
    assert value is None


@pytest.mark.parametrize(
    "missing,stale,origin",
    [
        (717, None, "live"),
        (1023, None, "live"),
        (None, 717, "live"),
        (None, 1023, "live"),
        (None, None, "mocked_diagnostics"),
    ],
)
def test_ble_pellet_warning_needs_both_current_live_captures(missing, stale, origin):
    """Fresh input cannot lend freshness to missing, old or recorded probe configuration, or vice versa."""
    # 1. Independently dated captures describe the input and its required enabled setting.
    captured = datetime.now(UTC)
    reading = BleReading(ble_bindings.PELLET_LEVEL_LOW, lambda: True)
    reading.data = BleData(
        tuple(
            BleRegisterValues(
                address,
                (value,),
                captured - timedelta(seconds=31) if address == stale else captured,
                origin,
            )
            for address, value in ((717, 0), (1023, 1))
            if address != missing
        )
    )

    # 2. Evaluate the same retained reading, without deriving equipment from model metadata.
    result = reading.value

    # 3. Incomplete evidence never means an affirmative low or enough-pellets result.
    assert not reading.available
    assert result is None


def test_saved_hydro_model_and_plausible_words_do_not_establish_equipment(stove):
    """Saved metadata and valid-looking registers cannot prove installed HYDRO probes."""
    # 1. A HYDRO model is available without any confirmed installation or observations.
    model = deepcopy(stove.Model)
    model.model_name = "Synthetic Hydro Stove"
    catalogue = decode_model_features(model, stove.SensorSetTypeId).features
    prepared = BleOperations().prepare(
        catalogue,
        connected=lambda: True,
        write=AsyncMock(),
    )

    # 2. A complete live block contains plausible water values and an enabled pump.
    data = BleData(
        (
            BleRegisterValues(
                address=700,
                values=tuple([600] * 28 + [1, 0]),
                captured_at=datetime.now(UTC),
                origin="live",
            ),
        )
    )
    for entry in (*prepared.readings, *prepared.binary_readings):
        assert isinstance(entry.operation, BleReading)
        entry.operation.data = data

    # 3. No HYDRO source exists until ordinary discovery confirms its equipment.
    prepared_keys = {
        entry.operation.definition.key
        for entry in (*prepared.readings, *prepared.binary_readings)
    }
    assert not prepared_keys & {
        "water_temperature",
        "domestic_hot_water_temperature",
        "puffer_temperature",
        "pump_running",
    }


def test_incomplete_water_target_does_not_create_an_unimplemented_control(
    stove, monkeypatch
):
    """A model without target limits does not justify an unavailable water control."""
    # 1. Water-target identity exists, but its required numeric limits are absent.
    binding = replace(
        feature_bindings.supported_water_heaters[0],
        sensor_set_name="rit_usc_standby",
        sensor_set_config_name="Start&Stop",
        installation_rule=None,
        stove_model_generation=None,
    )
    monkeypatch.setattr(feature_bindings, "supported_water_heaters", [binding])
    stove.find_control("Start&Stop", "rit_usc_standby").configuration.min = None

    # 2. Resolve without any independently implemented water readings.
    features = decode_model_features(stove.Model, stove.SensorSetTypeId).features

    # 3. Keep the missing-information explanation, not a fictional water entity.
    assert not features.water_heaters
    assert "heating_water_setpoint" in features.deferred


def test_fixed_fan_priority_respects_support_and_keeps_mode_alias_instances(
    stove, monkeypatch
):
    """An unsupported fixed alternative must not hide valid mode-dependent controls."""
    # 1. Two mode aliases and one conditional fixed alternative describe one fan slot.
    binding = feature_bindings.supported_fans[0]
    first = replace(binding, binding_id="first")
    second = replace(binding, binding_id="second")
    fixed_binding = replace(
        binding,
        binding_id="fixed",
        sensor_set_config_name="Manuale",
        mode_to_configuration_name_mapping_m1=None,
        mode_to_configuration_name_mapping_m2=None,
        installation_rule=CloudInstallationRule(
            InstallationSupport("Synthetic", frozenset({1})),
            StoveGeneration.M2_PLUS,
            "conf_imp",
        ),
    )
    monkeypatch.setattr(
        feature_bindings, "supported_fans", [first, second, fixed_binding]
    )
    stove.State.conf_imp = 255
    initial = prepare_cloud_features(stove, lambda: UTC).fans
    assert [item.presentation_key for item in initial] == ["first", "second"]

    # 2. Confirm the fixed alternative, then return to the mode-only installation.
    stove.State.conf_imp = 1
    fixed = prepare_cloud_features(stove, lambda: UTC).fans
    assert [item.presentation_key for item in fixed] == ["fixed"]
    assert fixed[0].operation.read_state().speed_count == 5
    stove.State.conf_imp = 255
    restored = prepare_cloud_features(stove, lambda: UTC).fans

    # 3. Fixed priority is conditional; neither alias is lost or replaced on recovery.
    assert len(restored) == 2
    assert restored[0].operation is initial[0].operation
    assert restored[1].operation is initial[1].operation


@pytest.mark.parametrize("mapping", [None, {}, {"reset": "invalid"}, {"reset": True}])
def test_incomplete_action_mapping_is_deferred_on_both_paths(stove, mapping):
    """A missing or invalid reset value must not crash discovery or invent a command."""
    # 1. A numeric reset is advertised without a usable command value.
    binding, command = stove.match_supported(feature_bindings.supported_actions)[0]
    command.configuration.type = "int"
    command.configuration.variants = ["reset"]
    command.configuration.mappings = mapping
    saved = decode_model_features(deepcopy(stove.Model), stove.SensorSetTypeId).features

    # 2. Resolve with and without a Cloud implementation.
    cloud_features = prepare_cloud_features(stove, lambda: UTC)
    live_actions = cloud_features.actions
    saved_actions = saved.actions

    # 3. Neither origin exposes a reset that has no safe model-declared value.
    assert all(item.presentation_key != binding.binding_id for item in live_actions)
    assert all(item.presentation_key != binding.binding_id for item in saved_actions)
    assert binding.feature.key in cloud_features.deferred
    assert binding.feature.key in saved.deferred


@pytest.mark.parametrize("kind", ["boolean", "int"])
async def test_ble_action_uses_saved_model_permission_not_cloud_command_value(
    stove, kind
):
    """A saved reset declaration must enable a Boolean BLE request without copying a Cloud numeric encoding."""
    # 1. Only saved model metadata advertises the action; no source has an observation.
    _, command = stove.match_supported(feature_bindings.supported_actions)[0]
    control = command.configuration
    control.type = kind
    control.variants = ["reset"]
    control.mappings = {"reset": 7}
    catalogue = decode_model_features(stove.Model, stove.SensorSetTypeId).features
    writer = AsyncMock()
    prepared = BleOperations().prepare(catalogue, connected=lambda: True, write=writer)
    operation = prepared.actions[0].operation

    # 2. A user request uses the BLE action, not the model's Cloud encoding.
    assert operation.available
    await operation.invoke()
    writer.assert_awaited_once()
    assert writer.await_args.args == (907, 1)
    writer.await_args.kwargs["validate"]()

    # 3. Changed model permission is checked again by the admission validator.
    control.enabled = False
    assert not operation.available
    with pytest.raises(FeatureUnavailable):
        writer.await_args.kwargs["validate"]()


@pytest.mark.parametrize("reason", ["missing", "unusable", "disabled", "hidden"])
async def test_ble_reset_cannot_gain_support_from_an_unusable_model(stove, reason):
    """A command address alone must not grant an absent, unusable or disabled reset capability."""
    # 1. The model either omits the action or cannot currently authorize it.
    _, command = stove.match_supported(feature_bindings.supported_actions)[0]
    if reason == "missing":
        stove.Model.model_configurations = [
            group
            for group in stove.Model.model_configurations
            if group.configuration_name != "Reset Allarme"
        ]
    elif reason == "unusable":
        command.configuration.type = "int"
        command.configuration.mappings = {}
    elif reason == "disabled":
        command.configuration.enabled = False
    else:
        command.configuration.visible = False
    catalogue = decode_model_features(stove.Model, stove.SensorSetTypeId).features
    writer = AsyncMock()

    # 2. Ordinary source preparation and composition must preserve that restriction.
    prepared = BleOperations().prepare(catalogue, connected=lambda: True, write=writer)
    join_prepared_features(
        catalogue,
        prepared,
        ConfiguredFeatures(),
        source="ble",
        active_source=lambda: "ble",
    )

    # 3. No command is fabricated, including when a declaration remains unavailable.
    if reason in ("missing", "unusable"):
        assert not catalogue.actions
    assert not prepared.actions[0].operation.available
    with pytest.raises(FeatureUnavailable):
        await prepared.actions[0].operation.invoke()
    writer.assert_not_awaited()


async def test_prepared_actions_retain_identity_and_never_reroute_failure():
    """The typed action boundary must preserve one consumer and never replay an uncertain selected request."""
    # 1. Two caller-named sources implement the same declared action.
    definition = FEATURES["alarm_reset"]
    declaration = ResolvedFeature(
        UnavailableAction(definition), "alarm_reset", "existing-reset-id"
    )
    catalogue = StoveFeatures(actions=[declaration])
    resources = ConfiguredFeatures()
    active = "first"
    sources = {}
    for name in ("first", "second"):
        source = Mock(definition=definition, supported=True, available=True)
        source.invoke = AsyncMock()
        sources[name] = source
        join_prepared_features(
            catalogue,
            StoveFeatures(actions=[ResolvedFeature(source, "reset-source")]),
            resources,
            source=name,
            active_source=lambda: active,
        )
    operation = catalogue.actions[0].operation
    assert catalogue.actions[0].identity_suffix == "existing-reset-id"
    assert resources.actions[0].sources["first"] is sources["first"]
    assert resources.actions[0].sources["second"] is sources["second"]
    await operation.invoke()
    sources["first"].invoke.assert_awaited_once()

    # 2. The selected source becomes uncertain while selection changes.
    async def uncertain():
        nonlocal active
        active = "second"
        raise TimeoutError("Uncertain action acknowledgment")

    sources["first"].invoke.side_effect = uncertain
    with pytest.raises(TimeoutError):
        await operation.invoke()
    sources["second"].invoke.assert_not_awaited()
    assert catalogue.actions[0].operation is operation

    # 3. Losing the declaration revokes the retained consumer instead of inventing support.
    catalogue.actions.clear()
    join_prepared_features(
        catalogue,
        StoveFeatures(actions=[ResolvedFeature(sources["second"], "reset-source")]),
        resources,
        source="second",
        active_source=lambda: active,
    )
    assert not operation.available
    with pytest.raises(FeatureUnavailable):
        await operation.invoke()


async def test_bound_settings_reject_lost_metadata_without_a_wire_command(
    stove, controller
):
    """Already-created settings must not write after their required metadata becomes invalid."""
    # 1. Hold the same numeric and choice operations already handed to entities.
    features = prepare_cloud_features(stove, lambda: UTC)
    number = features.numbers[0].operation
    choice = features.choices[0].operation
    number_control = stove.match_supported(feature_bindings.supported_numeric_settings)[
        0
    ][1].configuration
    choice_control = stove.match_supported(feature_bindings.supported_power_levels)[0][
        1
    ].configuration

    # 2. Required limits disappear while these operation instances are still in use.
    number_control.min = None
    choice_control.max = None
    assert not number.writable
    assert not choice.writable
    with pytest.raises(FeatureUnavailable):
        await number.set_value(20)
    with pytest.raises(FeatureUnavailable):
        await choice.set_value("1")

    # 3. Missing metadata rejects the command explicitly, not through an invented default.
    controller.activate_program_with_commands_for_stove.assert_not_awaited()


@pytest.mark.parametrize("backend", ["cloud", "ble"])
async def test_choice_requests_share_declared_validation_before_transport_encoding(
    stove, controller, backend
):
    """Both actual choice implementations must reject invalid or changed options before sending a command."""
    # 1. The same normalized power declaration supplies both implementations.
    catalogue = prepare_cloud_features(stove, lambda: UTC)
    declaration = next(
        item
        for item in catalogue.choices
        if item.operation.definition.key == "manual_power"
    )
    control = stove.match_supported(feature_bindings.supported_power_levels)[0][
        1
    ].configuration
    writer, submit = ble_command_writer()
    if backend == "cloud":
        operation = declaration.operation
    else:
        prepared = BleOperations().prepare(
            catalogue,
            connected=lambda: True,
            write=submit,
        )
        operation = prepared.choices[0].operation
        operation.data = BleData(
            (BleRegisterValues(1003, (3,), datetime.now(UTC), "live"),)
        )
    assert operation.options == ("1", "2", "3", "4", "5")

    # 2. A valid semantic string retains numeric wire conversion in each transport.
    await operation.set_value("4")
    if backend == "cloud":
        activation = controller.activate_program_with_commands_for_stove.await_args
        commands = activation.args[4]
        assert commands[0].Value == 4
    else:
        writer.assert_awaited_once_with(1003, 4)
    controller.activate_program_with_commands_for_stove.reset_mock()
    writer.reset_mock()

    # 3. Unknown inputs, narrowed model choices and missing metadata cannot produce traffic.
    for invalid in ("0", "6", "1.5", "01", "unknown"):
        with pytest.raises(FeatureUnavailable, match="declare this option"):
            await operation.set_value(invalid)
    control.min, control.max = "2", "3"
    assert operation.options == ("2", "3")
    with pytest.raises(FeatureUnavailable, match="declare this option"):
        await operation.set_value("4")
    control.max = None
    with pytest.raises(FeatureUnavailable, match="usable options"):
        await operation.set_value("3")
    controller.activate_program_with_commands_for_stove.assert_not_awaited()
    writer.assert_not_awaited()


@pytest.mark.parametrize(
    "value", [-1, 121, 17.9, float("nan"), float("inf"), True, "17"]
)
async def test_cloud_numeric_setting_rejects_invalid_semantic_requests(
    stove, controller, value
):
    """The backend contract must reject invalid values even when no Home Assistant service validates them."""
    # 1. Hold the real integer setting and its declared limits.
    operation = prepare_cloud_features(stove, lambda: UTC).numbers[0].operation
    assert operation.bounds == NumericRange(0, 120, True)

    # 2. Invalid input must fail before Cloud conversion can truncate or send it.
    with pytest.raises(FeatureUnavailable, match="numeric limits"):
        await operation.set_value(value)

    # 3. The controller receives no invalid value.
    controller.activate_program_with_commands_for_stove.assert_not_awaited()


@pytest.mark.parametrize("kind,value", [("int", 0), ("int", 120.0), ("double", 17.5)])
async def test_cloud_numeric_setting_preserves_valid_integer_and_decimal_commands(
    stove, controller, kind, value
):
    """Validated boundary values and declared decimal inputs must retain their exact Cloud command meaning."""
    # 1. The model advertises an integer or decimal setting through its existing bounds decoder.
    operation = prepare_cloud_features(stove, lambda: UTC).numbers[0].operation
    command = stove.match_supported(feature_bindings.supported_numeric_settings)[0][1]
    command.configuration.type = kind

    # 2. Send a value that satisfies those actual declared constraints.
    await operation.set_value(value)
    activation = controller.activate_program_with_commands_for_stove.await_args
    commands = activation.args[4]

    # 3. Integer conversion is lossless; decimal values are not rounded.
    assert commands[0].Value == value
    assert type(commands[0].Value) is (int if kind == "int" else float)


async def test_cloud_choice_aliases_validate_semantics_without_requiring_readback(
    stove, controller
):
    """Cloud choice commands retain canonical aliases and independent permission when the current reading is missing."""
    # 1. The tone model maps canonical text options to numeric Cloud values.
    operation = next(
        item.operation
        for item in prepare_cloud_features(stove, lambda: UTC).choices
        if item.presentation_key == "tones"
    )
    stove.Status.toni_buzz = None
    assert operation.value is None
    assert operation.writable

    # 2. The supported text alias still writes its existing numeric command.
    await operation.set_value("high")
    activation = controller.activate_program_with_commands_for_stove.await_args
    commands = activation.args[4]
    assert commands[0].Value == 2
    controller.activate_program_with_commands_for_stove.reset_mock()

    # 3. A wire number is not an advertised semantic choice and cannot bypass the contract.
    with pytest.raises(FeatureUnavailable, match="declare this option"):
        await operation.set_value("2")
    controller.activate_program_with_commands_for_stove.assert_not_awaited()


def test_configured_entries_are_the_entries_bound_and_owned_by_the_stove(
    stove, controller
):
    """Keep one control entry from model interpretation through ordinary stove access."""
    # 1. Prepare Cloud operations before any HA platform is created.
    calls_before_setup = list(controller.mock_calls)
    configured = prepare_cloud_features(stove, lambda: UTC)
    shared = MaestroStove(
        lambda: stove.identity, lambda: stove.is_connected, features=configured
    )
    number = configured.numbers[0]

    # 2. Read the stove repeatedly and reconcile an unchanged cached model.
    first_read = shared.features
    second_read = shared.features
    repeated_setup = prepare_cloud_features(stove, lambda: UTC)

    # 3. No numbered join, extra wrapper or fetch stands between the operation and HA.
    assert first_read is second_read
    assert repeated_setup.numbers[0] is number
    assert stove._model_features.numbers[0].feature is number
    assert shared.features.numbers[0] is number
    assert controller.mock_calls == calls_before_setup


def test_model_loading_replaces_initial_empty_configuration(stove):
    """A stove created before its model arrives must gain controls on the next setup update."""
    # 1. Account discovery knows the stove before the initial model request completes.
    model = stove.Model
    stove._model = None
    empty = prepare_cloud_features(stove, lambda: UTC)
    assert not empty.numbers
    assert not prepare_cloud_features(stove, lambda: UTC).numbers

    # 2. The normal model request completes; no saved fallback or platform parsing is needed.
    stove._model = model
    configured = prepare_cloud_features(stove, lambda: UTC)

    # 3. The next runtime update supplies actual controls, with no invented old values.
    assert configured.numbers
    assert configured is not empty
