"""Scenarios for one physical stove's model features across execution backends."""

import ast
from copy import deepcopy
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from importlib.util import resolve_name
from pathlib import Path
from unittest.mock import PropertyMock, patch

import pytest

from custom_components.maestro_mcz.entity_setup import number_features
from custom_components.maestro_mcz.maestro.ble import feature_bindings as ble_bindings
from custom_components.maestro_mcz.maestro.ble.controller.controller_interface import (
    BleRegisterValues,
)
from custom_components.maestro_mcz.maestro.ble.data import BleData
from custom_components.maestro_mcz.maestro.ble.readings import BleReading
from custom_components.maestro_mcz.maestro.cloud import feature_bindings
from custom_components.maestro_mcz.maestro.cloud.binding_types import (
    CloudInstallationRule,
    StoveGeneration,
)
from custom_components.maestro_mcz.maestro.cloud.model_features import (
    decode_model_features,
    get_cloud_features,
    installation_facts,
)
from custom_components.maestro_mcz.maestro.cloud.model_metadata import SavedModelRequest
from custom_components.maestro_mcz.maestro.feature_mappings import (
    _wire_readings,
)
from custom_components.maestro_mcz.maestro.features.catalogue import (
    ResolvedFeature,
    StoveFeatures,
)
from custom_components.maestro_mcz.maestro.features.definitions import FEATURES
from custom_components.maestro_mcz.maestro.features.errors import FeatureUnavailable
from custom_components.maestro_mcz.maestro.features.identity import StoveIdentity
from custom_components.maestro_mcz.maestro.features.installation import (
    InstallationSupport,
)
from custom_components.maestro_mcz.maestro.features.types import (
    CachedReading,
    FeatureDefinition,
    NumericRange,
)
from custom_components.maestro_mcz.maestro.stove import MaestroStove
from custom_components.maestro_mcz.model_cache import ModelCache
from custom_components.maestro_mcz.transport_failover import TransportFailover


@pytest.mark.parametrize("owner", ["cloud", "ble", "features"])
def test_transport_and_shared_modules_keep_dependency_direction(owner):
    """Each transport must work without importing the other, and shared features must know neither."""
    # 1. Inspect the real imports, including each owner's helper modules.
    maestro_root = Path(feature_bindings.__file__).parent.parent
    source_paths = sorted((maestro_root / owner).rglob("*.py"))
    if owner == "features":
        source_paths.extend([maestro_root / "stove.py", maestro_root / "connection.py"])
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


@pytest.mark.parametrize("with_cloud", [False, True])
def test_mapping_assembly_retains_all_owned_readings_without_io(with_cloud):
    """All implemented observations share stable operations, with or without prepared Cloud readings."""
    # 1. Cloud supplies prepared readings; BLE mappings remain in their own collection.
    features = StoveFeatures()
    if with_cloud:
        for binding in ble_bindings.SENSOR_READINGS:
            features.readings.append(
                ResolvedFeature(
                    CachedReading(binding.feature, lambda: 12, lambda: True),
                    binding.presentation_key,
                    binding.identity_suffix,
                )
            )
        for binding in ble_bindings.BINARY_READINGS:
            features.binary_readings.append(
                ResolvedFeature(
                    CachedReading(binding.feature, lambda: False, lambda: True),
                    binding.presentation_key,
                    binding.identity_suffix,
                )
            )
    cloud_entries = (*features.readings, *features.binary_readings)
    cloud_operations = [
        entry.operation for entry in (*features.readings, *features.binary_readings)
    ]
    policy = TransportFailover()
    readings = []
    binary_readings = []
    system_info = []

    # 2. Assemble twice, as after a refresh, retaining the same prepared operations.
    _wire_readings(
        features, policy, readings, binary_readings, lambda: False, system_info
    )
    entries = (*features.readings, *features.binary_readings)
    operations = [entry.operation for entry in entries]
    _wire_readings(
        features, policy, readings, binary_readings, lambda: False, system_info
    )
    retained_entries = (
        *features.readings,
        *features.binary_readings,
    )

    # 3. Each shared feature keeps its owned mapping, presentation and operation.
    for original, retained in zip(entries, retained_entries, strict=True):
        assert retained is original
    if with_cloud:
        for original, retained in zip(cloud_entries, retained_entries, strict=True):
            assert retained is original
    configured = (*readings, *binary_readings)
    bindings = (
        *ble_bindings.SENSOR_READINGS,
        *ble_bindings.BINARY_READINGS,
    )
    cloud_bindings = (
        *feature_bindings.SENSOR_READINGS,
        *feature_bindings.BINARY_READINGS,
    )
    assert len(configured) == 16
    assert len(features.readings) == 15
    assert len(features.binary_readings) == 1
    for index, (entry, resource, binding) in enumerate(
        zip(entries, configured, bindings, strict=True)
    ):
        cloud_binding = next(
            item for item in cloud_bindings if item.feature.key == binding.feature.key
        )
        assert binding.feature is cloud_binding.feature
        assert resource.ble.binding is binding
        assert entry.operation is resource.operation
        assert entry.operation.definition is FEATURES[binding.feature.key]
        assert entry.presentation_key == binding.presentation_key
        assert entry.identity_suffix == binding.identity_suffix
        assert entry.operation is operations[index]
        if with_cloud:
            assert resource.cloud is cloud_operations[index]
            assert entry.operation.value == cloud_operations[index].value
        else:
            assert resource.cloud is None
            assert entry.operation.value is None
        assert resource.ble.data.registers == ()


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
        features = get_cloud_features(stove, lambda: UTC)
        entries = {item.operation.definition.key: item for item in features.readings}
        original = entries[ble_binding.feature.key]

        # 2. Resolve the same model again without replacing its operation.
        repeated = get_cloud_features(stove, lambda: UTC)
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
        features = get_cloud_features(stove, lambda: UTC)
        entry = next(
            item
            for item in features.readings
            if item.operation.definition.key == "exhaust_temperature"
        )
        cloud = entry.operation
        keys = [item.operation.definition.key for item in features.readings]

        # 2. Resolve Cloud again and decode the corresponding independent BLE sample.
        repeated = get_cloud_features(stove, lambda: UTC)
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
        features = get_cloud_features(stove, lambda: UTC)
        cloud = next(
            entry.operation
            for entry in features.readings
            if entry.operation.definition.key == "current_state"
        )
        keys = [entry.operation.definition.key for entry in features.readings]

        # 2. Resolve again and independently decode BLE startup without its finer Cloud phases.
        repeated = get_cloud_features(stove, lambda: UTC)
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
    features = get_cloud_features(stove, lambda: UTC)
    cloud = next(
        entry.operation
        for entry in features.binary_readings
        if entry.operation.definition.key == "alarm"
    )

    # 2. Resolve the model again without changing the Cloud source.
    repeated = get_cloud_features(stove, lambda: UTC)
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
        features = get_cloud_features(stove, lambda: UTC)
        keys = [entry.operation.definition.key for entry in features.readings]
        cloud = next(
            entry.operation
            for entry in features.readings
            if entry.operation.definition.key == "current_mode"
        )

        # 2. Enumerate again and also decode the shared meaning from BLE's actual offset.
        repeated = get_cloud_features(stove, lambda: UTC)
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
        features = get_cloud_features(stove, lambda: UTC)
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
        facts=installation_facts(stove),
        operating_mode=lambda: "manual",
    )

    # 2. Resolve with real Cloud operations and with no reading/write implementation.
    cloud_features = get_cloud_features(stove, lambda: UTC)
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
    live = get_cloud_features(stove, lambda: UTC)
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


async def test_held_numeric_operation_refuses_writes_after_limits_become_incomplete(
    stove, controller
):
    """An existing entity must not reuse old limits to send a command after metadata becomes unusable."""
    # 1. An entity already holds a supported operation with valid model bounds.
    features = get_cloud_features(stove, lambda: UTC)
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
    features = get_cloud_features(stove, lambda: UTC)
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


def test_oversized_live_numeric_limit_defers_only_its_control(stove):
    """An unrepresentably large source number must not crash discovery of the stove's healthy controls."""
    # 1. A source number cannot be represented as a finite adjustment limit.
    command = stove.find_control("Start&Stop", "rit_usc_standby")
    command.configuration.min = 10**400

    # 2. Interpret the live definition through the same safe feature decoder.
    features = get_cloud_features(stove, lambda: UTC)

    # 3. Only this unusable control is deferred; unrelated controls remain discoverable.
    assert "ignition_delay" in features.deferred
    assert not any(
        entry.presentation_key == "ignition_delay" for entry in features.numbers
    )
    assert features.switches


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
    initial_features = get_cloud_features(stove, lambda: UTC)
    assert not initial_features.numbers
    assert "ignition_delay" in initial_features.deferred

    # 2. Confirm support, lose the observation, then confirm the same installation again.
    stove.State.conf_imp = 1
    initial = get_cloud_features(stove, lambda: UTC).numbers[0].operation
    stove.State.conf_imp = None
    assert not get_cloud_features(stove, lambda: UTC).numbers
    stove.State.conf_imp = 1
    restored = get_cloud_features(stove, lambda: UTC).numbers[0].operation

    # 3. The declaration recovers, but absent execution never becomes a live value.
    assert restored is initial
    assert restored.value == 15
    assert restored.available
    stove.State.conf_imp = 255
    unsupported = get_cloud_features(stove, lambda: UTC)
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
    initial = get_cloud_features(stove, lambda: UTC).fans
    assert [item.presentation_key for item in initial] == ["first", "second"]

    # 2. Confirm the fixed alternative, then return to the mode-only installation.
    stove.State.conf_imp = 1
    fixed = get_cloud_features(stove, lambda: UTC).fans
    assert [item.presentation_key for item in fixed] == ["fixed"]
    assert fixed[0].operation.read_state().speed_count == 5
    stove.State.conf_imp = 255
    restored = get_cloud_features(stove, lambda: UTC).fans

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
    cloud_features = get_cloud_features(stove, lambda: UTC)
    live_actions = cloud_features.actions
    saved_actions = saved.actions

    # 3. Neither origin exposes a reset that has no safe model-declared value.
    assert all(item.presentation_key != binding.binding_id for item in live_actions)
    assert all(item.presentation_key != binding.binding_id for item in saved_actions)
    assert binding.feature.key in cloud_features.deferred
    assert binding.feature.key in saved.deferred


async def test_bound_settings_reject_lost_metadata_without_a_wire_command(
    stove, controller
):
    """Already-created settings must not write after their required metadata becomes invalid."""
    # 1. Hold the same numeric and choice operations already handed to entities.
    features = get_cloud_features(stove, lambda: UTC)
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


def test_configured_entries_are_the_entries_bound_and_owned_by_the_stove(
    stove, controller
):
    """Keep one control entry from model interpretation through ordinary stove access."""
    # 1. Prepare Cloud operations before any HA platform is created.
    calls_before_setup = list(controller.mock_calls)
    configured = get_cloud_features(stove, lambda: UTC)
    shared = MaestroStove(
        lambda: stove.identity, lambda: stove.is_connected, features=configured
    )
    number = configured.numbers[0]

    # 2. Read the stove repeatedly and reconcile an unchanged cached model.
    first_read = shared.features
    second_read = shared.features
    repeated_setup = get_cloud_features(stove, lambda: UTC)

    # 3. No numbered join, extra wrapper or fetch stands between the operation and HA.
    assert first_read is second_read
    assert repeated_setup is configured
    assert stove._model_features.numbers[0].feature is number
    assert shared.features.numbers[0] is number
    assert controller.mock_calls == calls_before_setup


def test_model_loading_replaces_initial_empty_configuration(stove):
    """A stove created before its model arrives must gain controls on the next setup update."""
    # 1. Account discovery knows the stove before the initial model request completes.
    model = stove.Model
    stove._model = None
    empty = get_cloud_features(stove, lambda: UTC)
    assert not empty.numbers
    assert get_cloud_features(stove, lambda: UTC) is empty

    # 2. The normal model request completes; no saved fallback or platform parsing is needed.
    stove._model = model
    configured = get_cloud_features(stove, lambda: UTC)

    # 3. The next runtime update supplies actual controls, with no invented old values.
    assert configured.numbers
    assert configured is not empty
