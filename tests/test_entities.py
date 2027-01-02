"""Cloud entity discovery, state, availability, IDs and commands on all platforms."""

import importlib
import json
import logging
from collections import Counter
from copy import copy
from dataclasses import asdict, replace
from datetime import UTC, datetime
from pathlib import Path
from string import Formatter
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch
from zoneinfo import ZoneInfo

import pytest
from homeassistant.components.climate import ClimateEntityFeature, HVACAction, HVACMode
from homeassistant.components.fan import FanEntityFeature
from homeassistant.components.number import NumberMode
from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass
from homeassistant.const import STATE_UNAVAILABLE, Platform, UnitOfTemperature
from homeassistant.exceptions import (
    ConfigEntryAuthFailed,
    HomeAssistantError,
    ServiceValidationError,
)
from homeassistant.helpers.entity import Entity, EntityCategory
from homeassistant.helpers.entity_component import EntityComponent
from homeassistant.helpers.update_coordinator import UpdateFailed
from homeassistant.util import dt as dt_util

from custom_components.maestro_mcz import PLATFORMS
from custom_components.maestro_mcz.binary_sensor import MczBinarySensorEntity
from custom_components.maestro_mcz.button import (
    MczButtonEntity,
    MczTimeSyncButtonEntity,
)
from custom_components.maestro_mcz.climate import MczClimateEntity
from custom_components.maestro_mcz.const import CONF_BLE_ASSOCIATIONS, MOCKED_FOLDER
from custom_components.maestro_mcz.entity import prevent_duplicate_unique_ids
from custom_components.maestro_mcz.entity_description import StoveEntityDescription
from custom_components.maestro_mcz.entity_descriptions import (
    ENTITY_DESCRIPTIONS,
    get_entity_description,
)
from custom_components.maestro_mcz.entity_setup import (
    action_features,
    connection_features,
    sensor_features,
)
from custom_components.maestro_mcz.maestro.ble.controller.controller_interface import (
    MaestroBleControllerInterface,
)
from custom_components.maestro_mcz.maestro.cloud import (
    binding_types,
    feature_bindings,
)
from custom_components.maestro_mcz.maestro.cloud.binding_types import ControlValueType
from custom_components.maestro_mcz.maestro.cloud.controller.controller import (
    MaestroAuthenticationException,
    MaestroConnectionException,
)
from custom_components.maestro_mcz.maestro.cloud.features import (
    prepare_features as prepare_cloud_features,
)
from custom_components.maestro_mcz.maestro.cloud.model_value_reader import (
    get_response_value,
    normalize_sensor_value,
    read_response_value,
)
from custom_components.maestro_mcz.maestro.cloud.operations.actions import CloudAction
from custom_components.maestro_mcz.maestro.cloud.operations.clock import CloudClock
from custom_components.maestro_mcz.maestro.cloud.operations.readings import CloudReading
from custom_components.maestro_mcz.maestro.cloud.responses.model import (
    Configuration,
    ModelConfiguration,
    SensorConfiguration,
)
from custom_components.maestro_mcz.maestro.cloud.responses.state import State
from custom_components.maestro_mcz.maestro.cloud.responses.status import Status
from custom_components.maestro_mcz.maestro.connection import (
    ConnectionState,
    TransportConnectionStatus,
)
from custom_components.maestro_mcz.maestro.features.catalogue import (
    ResolvedFeature,
    StoveFeatures,
)
from custom_components.maestro_mcz.maestro.features.definitions import FEATURES
from custom_components.maestro_mcz.maestro.features.errors import FeatureUnavailable
from custom_components.maestro_mcz.maestro.features.types import (
    CachedReading,
    NumericRange,
)
from custom_components.maestro_mcz.maestro.stove import MaestroStove
from custom_components.maestro_mcz.sensor import MczSensorEntity

CLIMATE_PRESENTATION = StoveEntityDescription(
    identity_suffix="climate", name=None, translation_key="main_climate"
)


def cloud_climate(stove):
    """Bind climate through the common model path, without requiring HA platform setup."""
    stove._model_features = None
    features = prepare_cloud_features(stove, lambda: UTC)
    return features.climates[0].operation if features.climates else None


def matched_fan_control(stove, group="Manuale", name="set_vent_v1"):
    """Find advertised fan metadata without reaching through an HA entity."""
    configuration = stove.find_control(group, name)
    assert configuration is not None
    return configuration.configuration


@pytest.mark.parametrize("uppercase", [False, True])
async def test_both_advertised_button_bindings_preserve_ids_and_commands(
    hass, entry, coordinator, stove, configuration, controller, uppercase
):
    """Keep both advertised reset controls distinct, even with the default generation."""
    # 1. A model without a ping advertises both concrete reset command names.
    stove.Model.model_configurations = [
        ModelConfiguration(
            {
                "ConfigurationName": "Reset Allarme",
                "ConfigurationId": "reset-group",
                "Timed": False,
                "Limitations": None,
                "Configurations": [
                    configuration(
                        name,
                        ControlValueType.BOOLEAN.value,
                        SensorName=name.upper() if uppercase else name,
                    )
                    for name in ["m1_com_reset_allarm", "com_reset_allarm"]
                ],
            }
        )
    ]
    assert stove.model_generation is binding_types.StoveGeneration.M2_PLUS

    # 2. Discover buttons from the one shared definition, then press each one.
    module = importlib.import_module("custom_components.maestro_mcz.button")
    added = Mock()
    coordinator.reconcile_features()
    await module.async_setup_entry(hass, entry, added)
    buttons = [
        entity
        for entity in added.call_args.args[0]
        if entity.translation_key == "alarm_reset"
    ]
    commands = []
    for button in buttons:
        controller.activate_program_with_commands_for_stove.reset_mock()
        await button.async_press()
        activation = controller.activate_program_with_commands_for_stove.await_args
        command = activation.args[4][0]
        commands.append((activation.args[2], command.SensorId, command.Value))

    # 3. Preserve M2-first ordering, concrete unique IDs and both exact command routes.
    assert [button.unique_id for button in buttons] == [
        f"{stove.UniqueCode}-com_reset_allarm",
        f"{stove.UniqueCode}-m1_com_reset_allarm",
    ]
    assert commands == [
        ("reset-group", "id-com_reset_allarm", True),
        ("reset-group", "id-m1_com_reset_allarm", True),
    ]


@pytest.mark.parametrize(
    "control_name,older_names,expected",
    [
        ("newer", None, "auto"),
        ("older", None, "auto"),
        ("older", {}, "dynamic"),
        ("OLDER", {"dynamic": "turbo"}, "turbo"),
    ],
)
async def test_shared_climate_definition_uses_matched_command_names(
    coordinator,
    stove,
    configuration,
    controller,
    monkeypatch,
    control_name,
    older_names,
    expected,
):
    """Use each stove's display names without rewriting settings shared with other stoves."""
    # 1. Both generations share names unless the older control explicitly overrides them.
    definition = binding_types.CloudClimateModeBinding(
        sensor_get_name="mod_lav_att",
        sensor_set_config_name="set_mod",
        api_mappings_key_rename={"dynamic": "auto"},
        sensor_set_name_m1="older",
        sensor_set_name_m2="newer",
        api_mappings_key_rename_m1=older_names,
        feature=FEATURES["operating_mode"],
        binding_id=feature_bindings.supported_climate_modes[0].binding_id,
    )
    original_definition = asdict(definition)
    monkeypatch.setattr(feature_bindings, "supported_climate_modes", [definition])
    stove.Model.model_configurations = [
        stove.find_group("Spegnimento"),
        ModelConfiguration(
            {
                "ConfigurationName": "set_mod",
                "ConfigurationId": "mode-group",
                "Timed": False,
                "Limitations": None,
                "Configurations": [
                    configuration(
                        control_name,
                        Variants=["manual", "dynamic"],
                        Mappings={"manual": 0, "dynamic": 1},
                    )
                ],
            }
        ),
    ]
    stove.Status.mod_lav_att = "dynamic"

    # 2. Create the heating control and select the mode shown to this stove's user.
    feature = cloud_climate(stove)
    climate = MczClimateEntity(
        coordinator, stove.UniqueCode, feature, CLIMATE_PRESENTATION
    )
    await climate.async_set_preset_mode(expected)
    command = last_sent_command(controller)

    # 3. Labels, reading and command agree, while the shared declaration is unchanged.
    assert climate.preset_modes == ["manual", expected]
    assert climate.preset_mode == expected
    assert command.SensorId == f"id-{control_name}"
    assert command.Value == 1
    assert asdict(definition) == original_definition


@pytest.fixture
async def entities(hass, entry, coordinator):
    """Set up each real HA platform and collect the controls it creates."""
    coordinator.reconcile_features()
    entities_by_platform = {}
    for platform in PLATFORMS:
        module = importlib.import_module(f"custom_components.maestro_mcz.{platform}")
        add_entities = Mock()
        await module.async_setup_entry(hass, entry, add_entities)
        add_entities.assert_called_once()
        entities_by_platform[str(platform)] = add_entities.call_args.args[0]
    return entities_by_platform


@pytest.mark.parametrize(
    "platform,factory",
    [
        ("binary_sensor", "_create_stove_entities"),
        ("button", "_create_stove_entities"),
        ("climate", "_create_stove_entities"),
        ("datetime", "_create_stove_entities"),
        ("fan", "_create_stove_entities"),
        ("number", "_create_stove_entities"),
        ("select", "_create_stove_entities"),
        ("sensor", "_create_stove_entities"),
        ("switch", "_create_stove_entities"),
        ("water_heater", "_create_stove_entities"),
    ],
)
async def test_each_platform_keeps_the_first_entity_for_a_unique_id(
    hass, entry, coordinator, monkeypatch, caplog, platform, factory
):
    """Skip conflicting definitions without hiding other settings or other stoves."""
    # 1. Discovery supplies one duplicate, another setting and another stove.
    candidates = []
    for unique_id in (
        "SERIAL-001-setting",
        "SERIAL-001-setting",
        "SERIAL-001-other",
        "SERIAL-002-setting",
    ):
        candidate = Entity()
        candidate._attr_unique_id = unique_id
        candidates.append(candidate)
    module = importlib.import_module(f"custom_components.maestro_mcz.{platform}")
    monkeypatch.setattr(module, factory, Mock(return_value=candidates))
    # 2. Run the real platform setup, including its shared discovery guard.
    added = Mock()
    await module.async_setup_entry(hass, entry, added)

    # 3. Only the later collision is omitted, with a useful warning.
    loaded_entities = added.call_args.args[0]
    assert loaded_entities == [candidates[0], candidates[2], candidates[3]]
    warnings = [
        record.message
        for record in caplog.records
        if record.name == "custom_components.maestro_mcz.entity"
    ]
    assert len(warnings) == 1
    assert f"{platform} unique ID SERIAL-001-setting" in warnings[0]


def test_duplicate_guard_preserves_platform_scope_and_missing_ids(caplog):
    """Allow legal cross-platform IDs and anonymous entities, even in later batches."""
    # 1. Two platforms have independent identities; some entities have no stable ID.
    sensor_added = Mock()
    button_added = Mock()
    add_sensors = prevent_duplicate_unique_ids(Platform.SENSOR, sensor_added)
    add_buttons = prevent_duplicate_unique_ids(Platform.BUTTON, button_added)
    candidates = []
    for unique_id in ("same-id", "same-id", None, None, "", ""):
        candidate = Entity()
        candidate._attr_unique_id = unique_id
        candidates.append(candidate)

    # 2. A later sensor batch repeats the ID, while a button legitimately shares it.
    add_sensors([candidates[0]])
    add_sensors(
        candidates[1:], update_before_add=True, config_subentry_id="test-subentry"
    )
    add_sensors([candidates[1]])
    add_buttons([candidates[1]])

    # 3. Anonymous entities survive; each platform retains its own first match.
    assert sensor_added.call_args_list[0].args[0] == [candidates[0]]
    assert sensor_added.call_args_list[1].args[0] == candidates[2:]
    assert sensor_added.call_args_list[1].args[1] is True
    assert (
        sensor_added.call_args_list[1].kwargs["config_subentry_id"] == "test-subentry"
    )
    assert sensor_added.call_args_list[2].args[0] == []
    assert button_added.call_args.args[0] == [candidates[1]]
    warnings = [
        record.message
        for record in caplog.records
        if record.name == "custom_components.maestro_mcz.entity"
    ]
    assert len(warnings) == 1
    assert "sensor unique ID same-id" in warnings[0]


async def test_later_sensor_discovery_cannot_duplicate_an_existing_reading(
    hass, entry, coordinator, stove, monkeypatch, caplog
):
    """Keep live readings when a later diagnostic reuses the same sensor identity."""
    # 1. A live room reading exists before the colliding diagnostic becomes known.
    diagnostic = copy(
        next(
            definition
            for definition in feature_bindings.SENSOR_READINGS
            if definition.sensor_get_name == "temp_amb_install"
        )
    )
    original_description = get_entity_description(diagnostic.binding_id)
    diagnostic.binding_id = "late-diagnostic"
    monkeypatch.setitem(
        ENTITY_DESCRIPTIONS,
        diagnostic.binding_id,
        replace(original_description, name="Late diagnostic"),
    )
    monkeypatch.setattr(
        feature_bindings, "supported_device_info_readings", [diagnostic]
    )
    module = importlib.import_module("custom_components.maestro_mcz.sensor")
    added = Mock()
    with patch.object(
        stove.device_metadata, "get_sensor_value", return_value=None
    ) as read:
        coordinator.reconcile_features()
        await module.async_setup_entry(hass, entry, added)
        initial_entities = added.call_args.args[0]
        initial_ids = {candidate.unique_id for candidate in initial_entities}
        assert f"{stove.UniqueCode}-temp_amb_install" in initial_ids

        # 2. The diagnostic arrives through the normal deferred-discovery listener.
        read.return_value = "reported later"
        coordinator.reconcile_features()
        coordinator.async_update_listeners()
        coordinator.async_update_listeners()

    # 3. No second entity replaces the reading, and repeated refreshes do not spam logs.
    assert added.call_count == 2
    assert added.call_args.args[0] == []
    warnings = [
        record.message
        for record in caplog.records
        if record.name == "custom_components.maestro_mcz.entity"
    ]
    assert len(warnings) == 1
    assert "Late diagnostic" in warnings[0]
    assert f"sensor unique ID {stove.UniqueCode}-temp_amb_install" in warnings[0]


@pytest.mark.parametrize(
    ("platform", "family"),
    [
        ("binary_sensor", "binary_readings"),
        ("button", "actions"),
        ("climate", "climates"),
        ("datetime", "clocks"),
        ("fan", "fans"),
        ("number", "numbers"),
        ("select", "choices"),
        ("sensor", "system_info"),
        ("switch", "switches"),
    ],
)
async def test_late_ordinary_features_use_the_existing_platform_identity_guard(
    hass, entry, coordinator, stove, caplog, platform, family
):
    """Discover late capabilities once while rejecting collisions through the ordinary platform guard."""
    # 1. This family is not yet declared when its platform subscribes.
    shared_stove = coordinator.stoves[stove.UniqueCode]
    declarations = getattr(shared_stove.features, family)
    assert declarations
    setattr(shared_stove.features, family, [])
    module = importlib.import_module(f"custom_components.maestro_mcz.{platform}")
    added = Mock()
    await module.async_setup_entry(hass, entry, added)
    initial_ids = {candidate.unique_id for candidate in added.call_args.args[0]}
    added.reset_mock()

    # 2. A later publication includes the newly eligible family and a conflicting definition.
    setattr(shared_stove.features, family, [*declarations, declarations[0]])
    coordinator.async_update_listeners()
    coordinator.async_update_listeners()

    # 3. Existing entities survive and only the first definition for each new ID is emitted.
    added.assert_called_once()
    discovered = added.call_args.args[0]
    discovered_ids = [candidate.unique_id for candidate in discovered]
    assert discovered_ids
    assert len(discovered_ids) == len(set(discovered_ids))
    assert initial_ids.isdisjoint(discovered_ids)
    expected_ids = {
        candidate.unique_id
        for candidate in module._create_stove_entities(coordinator, shared_stove)
    }
    assert set(discovered_ids) == expected_ids - initial_ids
    warnings = [
        record.message
        for record in caplog.records
        if record.name == "custom_components.maestro_mcz.entity"
    ]
    assert len(warnings) == 1
    assert f"{platform} unique ID" in warnings[0]


def entity(entities, platform, cls=None):
    """Find one control on a platform, optionally selecting a particular kind."""
    for candidate in entities[platform]:
        if cls is None or isinstance(candidate, cls):
            return candidate
    raise AssertionError(f"No matching entity found on the {platform} platform")


async def test_resolved_features_work_without_entity_command_dispatch(
    coordinator, stove, controller
):
    """Resolve usable operations before any platform runs, without adding requests or requiring entity discovery."""
    # 1. Runtime composition already exposes operations before creating any HA entity.
    requests_before_resolution = list(controller.mock_calls)
    shared_stove = coordinator.stoves[stove.UniqueCode]
    assert shared_stove.features.numbers
    feature_groups = (
        shared_stove.features.readings,
        shared_stove.features.binary_readings,
        shared_stove.features.numbers,
        shared_stove.features.switches,
        shared_stove.features.choices,
        shared_stove.features.clocks,
    )
    for features in feature_groups:
        assert features
        for feature in features:
            assert feature.operation.definition.key in FEATURES
    assert controller.mock_calls == requests_before_resolution

    # 2. Read and change a setting directly, without calling an HA entity.
    stove.Status.rit_usc_standby = 7
    delay = next(
        item.operation
        for item in shared_stove.features.numbers
        if item.operation.definition.key == "ignition_delay"
    )
    assert delay.value == 7
    await delay.set_value(8.0)

    # 3. Valid integer conversion is lossless; HA refresh scheduling remains outside it.
    command = last_sent_command(controller)
    assert command.SensorId == "id-rit_usc_standby"
    assert command.Value == 8
    assert type(command.Value) is int
    coordinator.update_data_after_set.assert_not_awaited()

    # 4. Platform composition and later consumers get the same operation, not a second dispatch path.
    platform = importlib.import_module("custom_components.maestro_mcz.number")
    numbers = platform._create_stove_entities(coordinator, shared_stove)
    indicator = next(
        item for item in numbers if item._feature.definition.key == "ignition_delay"
    )
    assert indicator._feature is delay
    assert (
        next(
            item.operation
            for item in shared_stove.features.numbers
            if item.operation.definition.key == "ignition_delay"
        )
        is delay
    )


async def test_neutral_stove_operations_preserve_instances_and_work_without_cloud(
    coordinator, stove
):
    """Present and command two independent instances of one meaning without a Cloud model, DTO or controller."""

    # 1. An in-memory implementation supplies two operations with the same semantic key.
    class MemorySetting:
        definition = FEATURES["ignition_delay"]
        supported = True
        available = True
        writable = True
        bounds = NumericRange(0, 60, True)

        def __init__(self, value):
            self.value = value

        async def set_value(self, value):
            self.value = value

    first = MemorySetting(5)
    second = MemorySetting(10)
    identity = coordinator.stoves[stove.UniqueCode].identity
    shared = MaestroStove(
        lambda: identity,
        lambda: True,
        features=StoveFeatures(
            numbers=[
                ResolvedFeature(first, "ignition_delay", "memory-1"),
                ResolvedFeature(second, "ignition_delay", "memory-2"),
            ]
        ),
    )
    coordinator._stoves[stove.UniqueCode] = shared
    platform = importlib.import_module("custom_components.maestro_mcz.number")

    # 2. Ordinary HA composition reads only the physical stove's resolved operations.
    with (
        patch.object(
            coordinator,
            "cloud_stove",
            side_effect=AssertionError("no Cloud implementation"),
        ),
    ):
        controls = platform._create_stove_entities(coordinator, shared)
        await controls[1].async_set_native_value(12)
        controls[1]._handle_coordinator_update_internal()

    # 3. Neither instance is dropped or replaced, and writes reach only the requested one.
    assert [item.unique_id for item in controls] == [
        "SERIAL-001-memory-1",
        "SERIAL-001-memory-2",
    ]
    assert controls[0]._feature is first
    assert controls[1]._feature is second
    assert first.value == 5
    assert second.value == 12
    assert controls[1].native_value == 12
    assert all(item.available for item in controls)
    assert all(item.translation_key == "ignition_delay" for item in controls)
    assert len(shared.features.numbers) == 2


def test_deferred_readings_reuse_resolved_stove_operations(coordinator, stove):
    """Keep the original cached reading when a value disappears and returns, instead of leaving consumers on stale instances."""
    # 1. The source resolves a known reading before HA has selected a platform.
    shared = coordinator.stoves[stove.UniqueCode]
    initial = next(
        item
        for item in shared.features.readings
        if item.operation.definition.key == "room_temperature"
    )
    # 2. Missing data does not remove an already-discovered, still-supported reading.
    previous_temperature = stove.State.temp_amb_install
    stove.State.temp_amb_install = None
    shared = coordinator.stoves[stove.UniqueCode]
    missing = next(
        item
        for item in shared.features.readings
        if item.operation.definition.key == "room_temperature"
    )
    assert missing.operation is initial.operation
    assert missing.operation.value is None
    stove.State.temp_amb_install = previous_temperature
    shared = coordinator.stoves[stove.UniqueCode]
    returned = next(
        item
        for item in shared.features.readings
        if item.operation.definition.key == "room_temperature"
    )
    # 3. Both the semantic facade and HA adapter retain the original reading object.
    platform = importlib.import_module("custom_components.maestro_mcz.sensor")
    controls = platform._create_stove_entities(coordinator, shared)
    room = next(
        item for item in controls if item._feature.definition.key == "room_temperature"
    )
    assert returned.operation is initial.operation
    assert room._feature is initial.operation


def test_observation_discovery_requires_evidence_and_removes_unsupported_sources(
    coordinator, stove
):
    """Unknown metadata is not discovered early, and real support loss cannot keep a stale source."""
    # 1. A new model has no usable diagnostic metadata yet.
    stove._model_features = None
    metadata = stove.device_metadata
    metadata.firmware_version = None
    metadata.active_database = None
    metadata.panel_firmware = None
    coordinator.reconcile_features()
    assert not coordinator.stoves[stove.UniqueCode].features.system_info
    # 2. Genuine source evidence discovers diagnostics even while their connection is unavailable.
    metadata.firmware_version = "01.02"
    metadata.active_database = "SAMPLE-DB"
    metadata.panel_firmware = "03.04"
    coordinator.reconcile_features()
    initial = coordinator.stoves[stove.UniqueCode].features.system_info
    initial_sources = list(stove._model_features.extras.system_info)
    assert len(initial) == 3
    # 3. Support loss removes sources. Recovery retains consumers over fresh readers.
    with patch.object(stove, "is_feature_supported", return_value=False):
        coordinator.reconcile_features()
        assert not coordinator.stoves[stove.UniqueCode].features.system_info
        assert not stove._model_features.extras.system_info
    coordinator.reconcile_features()
    restored = coordinator.stoves[stove.UniqueCode].features.system_info
    assert len(restored) == 3
    for previous, current in zip(initial, restored, strict=True):
        assert current.presentation_key == previous.presentation_key
        assert current.operation is previous.operation
    restored_sources = stove._model_features.extras.system_info
    for previous, current in zip(initial_sources, restored_sources, strict=True):
        assert current.operation is not previous.operation


@pytest.mark.parametrize(
    "platform,group,attribute",
    [
        ("number", "numbers", "_feature"),
        ("switch", "switches", "_feature"),
        ("select", "choices", "_feature"),
        ("button", "actions", "_action"),
        ("datetime", "clocks", "_clock"),
        ("sensor", "readings", "_feature"),
        ("binary_sensor", "binary_readings", "_feature"),
        ("climate", "climates", "_feature"),
        ("fan", "fans", "_fan"),
    ],
)
def test_platforms_consume_the_already_resolved_stove_operations(
    coordinator, stove, platform, group, attribute
):
    """Keep entity commands and direct stove consumers on the exact same resolved operation objects across all live feature families."""
    # 1. Runtime resolution supplies a feature family before its platform is imported.
    shared = coordinator.stoves[stove.UniqueCode]
    operations = [item.operation for item in getattr(shared.features, group)]
    assert operations
    module = importlib.import_module(f"custom_components.maestro_mcz.{platform}")
    # 2. Presentation cannot consult a concrete Cloud stove or construct another source.
    with patch.object(
        coordinator,
        "cloud_stove",
        side_effect=AssertionError("use resolved operations"),
    ):
        controls = module._create_stove_entities(coordinator, shared)
    # 3. Every resolved operation is the same one actually consumed by an HA entity.
    for operation in operations:
        assert any(
            getattr(control, attribute, None) is operation for control in controls
        )


def last_sent_command(controller):
    """Read the first setting command from the controller's last recorded request."""
    activation = controller.activate_program_with_commands_for_stove.await_args
    sent_commands = activation.args[4]
    return sent_commands[0]


@pytest.fixture
def m1_mode_stove(stove, configuration):
    """Provide an M1 stove exposing both mode commands, as the affected cloud model does."""
    sensor_names = {
        "com_on_off": "m1_stato_stufa",
        "mod_funz": "m1_mod_lav_att",
        "set_vent_v1": "m1_set_vent_v1",
        "cod_for_spe_mqtt": "m1_cod_for_spe_mqtt",
    }
    for group in stove.Model.model_configurations:
        if group.configuration_name == "cod_for_spe_mqtt":
            group.configuration_name = "PING STOVE"
            group.configurations[0].mappings = {
                "C|RecuperoParametri": 0,
                "C|RecuperoInfo": 1,
            }
        elif group.configuration_name == "Auto":
            group.configuration_name = "Dynamic"
            group.configurations[0].enabled = True
        elif group.configuration_name == "set_mod":
            group.configurations[0].variants.extend(["overnight", "power"])
            group.configurations[0].mappings.update({"overnight": 3, "power": 4})
        for sensor in group.configurations:
            if sensor.sensor_name in sensor_names:
                sensor.sensor_name = sensor_names[sensor.sensor_name]
                sensor.sensor_id = f"id-{sensor.sensor_name}"
    stove.Model.model_configurations.append(
        ModelConfiguration(
            {
                "ConfigurationName": "Cambio_mod_2MOD",
                "ConfigurationId": "legacy-mode-config",
                "Timed": False,
                "Limitations": None,
                "Configurations": [configuration("m1_automode", "boolean")],
            }
        )
    )
    stove.Model.model_configurations.append(
        ModelConfiguration(
            {
                "ConfigurationName": "Ricetta Pellet",
                "ConfigurationId": "legacy-recipe-config",
                "Timed": False,
                "Limitations": None,
                "Configurations": [
                    configuration(
                        "m1_mod_lav_att",
                        Variants=["manual", "dynamic", "overnight", "comfort", "power"],
                        Mappings={
                            "manual": 10,
                            "dynamic": 11,
                            "overnight": 12,
                            "comfort": 13,
                            "power": 14,
                        },
                    )
                ],
            }
        )
    )
    stove.Status.sm_vs_bootloader = "1.2"
    return stove


@pytest.fixture(
    params=[
        binding_types.StoveGeneration.M1,
        binding_types.StoveGeneration.M2_PLUS,
    ],
    ids=["older", "newer"],
)
def hydro_stove(stove, configuration, request):
    """Describe a hydro stove whose room fan appears in several control groups.

    The direct room-fan group lacks presets, while the boiler group exposes
    Auto and Silent. Distinct command IDs reveal which group receives changes.
    """
    fan_sensor_name = "set_vent_v1"
    if request.param is binding_types.StoveGeneration.M1:
        fan_sensor_name = "m1_set_vent_v1"
    stove.Model.model_name = "Synthetic Hydro Stove - 1 Fan"
    stove.State.mode = None
    stove.Status.mod_lav_att = None
    stove.State.conf_imp = 1
    stove.Model.model_configurations = [
        group
        for group in stove.Model.model_configurations
        if group.configuration_name not in {"Manuale", "Auto", "set_mod"}
    ]
    for group_name in (
        "PUFFER",
        "BOILER",
        "ACQUA_SANITARIA",
        "CALDAIA_STUFA",
        "set_vent_room",
    ):
        variants = ["auto", "silent"]
        mappings = {"auto": 6, "silent": -1}
        if group_name == "set_vent_room":
            variants = []
            mappings = {}
        stove.Model.model_configurations.append(
            ModelConfiguration(
                {
                    "ConfigurationName": group_name,
                    "ConfigurationId": f"config-{group_name}",
                    "Timed": False,
                    "Limitations": None,
                    "Configurations": [
                        configuration(
                            fan_sensor_name,
                            SensorId=f"fan-sensor-{group_name}",
                            Min="0",
                            Max="5",
                            Variants=variants,
                            Mappings=mappings,
                        )
                    ],
                }
            )
        )
    return stove


@pytest.fixture
async def hydro_fans(hass, entry, coordinator, hydro_stove):
    """Discover hydro ventilation through the real Home Assistant fan platform."""
    module = importlib.import_module("custom_components.maestro_mcz.fan")
    add_entities = Mock()
    coordinator.reconcile_features()
    await module.async_setup_entry(hass, entry, add_entities)
    return add_entities.call_args.args[0]


def test_all_platforms_discover_supported_entities_and_keep_legacy_ids(entities):
    """Keep supported controls and their existing IDs so users do not lose saved automations."""
    # 1. List the controls expected from our example stove.
    expected = {
        "climate": {"SERIAL-001"},
        "fan": {"SERIAL-001-set_vent_v1"},
        "number": {"SERIAL-001-rit_usc_standby"},
        "select": {"SERIAL-001-set_pot_man", "SERIAL-001-toni_buzz"},
        "switch": {"SERIAL-001-att_eco"},
        "button": {"SERIAL-001-com_reset_allarm", "SERIAL-001-giorno"},
        "datetime": {"SERIAL-001-giorno"},
        "binary_sensor": {
            "SERIAL-001-is_in_error",
            "SERIAL-001-Cloud_Connection_Status",
            "SERIAL-001-Device_Connection_Status",
        },
    }
    # 2. Each platform creates the correct controls with stable identifiers.
    for platform, expected_ids in expected.items():
        discovered_ids = {control.unique_id for control in entities[platform]}
        assert discovered_ids == expected_ids
    sensor_ids = {sensor.unique_id for sensor in entities["sensor"]}
    assert sensor_ids >= {
        "SERIAL-001-temp_amb_install",
        "SERIAL-001-last_alarm",
        "SERIAL-001-mode",
    }
    # 3. All controls belong to the same physical stove in HA.
    for platform_entities in entities.values():
        for item in platform_entities:
            assert item.device_info.identifiers == {("maestro_mcz", "SERIAL-001")}


@pytest.mark.parametrize("support_kind", ["none", "single", "by-generation"])
@pytest.mark.parametrize(
    "platform,catalogue,sensor_name,actions",
    [
        (
            "climate",
            "supported_power_settings",
            "stato_stufa",
            [
                ("async_set_hvac_mode", {"hvac_mode": HVACMode.OFF}),
                ("async_set_temperature", {"temperature": 23}),
                ("async_set_preset_mode", {"preset_mode": "auto"}),
            ],
        ),
        (
            "fan",
            "supported_fans",
            "set_vent_v1",
            [
                ("async_turn_on", {}),
                ("async_turn_off", {}),
                ("async_set_percentage", {"percentage": 50}),
                ("async_set_preset_mode", {"preset_mode": "auto"}),
            ],
        ),
        (
            "number",
            "supported_numeric_settings",
            "rit_usc_standby",
            [("async_set_native_value", {"value": 20})],
        ),
        (
            "select",
            "supported_power_levels",
            "set_pot_man",
            [("async_select_option", {"option": "2"})],
        ),
        (
            "select",
            "supported_choice_settings",
            "toni_buzz",
            [("async_select_option", {"option": "high"})],
        ),
        (
            "switch",
            "supported_boolean_settings",
            "att_eco",
            [("async_turn_on", {}), ("async_turn_off", {})],
        ),
        ("button", "supported_actions", None, [("async_press", {})]),
        ("button", "supported_clock_sync", "giorno", [("async_press", {})]),
        (
            "datetime",
            "supported_clocks",
            "giorno",
            [
                (
                    "async_set_value",
                    {"value": datetime(2026, 11, 30, 10, 15, tzinfo=UTC)},
                )
            ],
        ),
        ("binary_sensor", "BINARY_READINGS", "is_in_error", []),
        ("sensor", "SENSOR_READINGS", "temp_amb_install", []),
        ("sensor", "supported_device_info_readings", "sm_vs_app", []),
    ],
)
async def test_catalogue_support_is_consistent_across_platforms(
    hass,
    entry,
    coordinator,
    stove,
    controller,
    monkeypatch,
    platform,
    catalogue,
    sensor_name,
    actions,
    support_kind,
):
    """Apply optional installation support without restricting other entities."""
    # 1. Add a support declaration to one otherwise unchanged advertised feature.
    definition = copy(
        next(
            item
            for item in getattr(feature_bindings, catalogue)
            if item.sensor_get_name == sensor_name
        )
    )
    has_rule = support_kind != "none"
    if support_kind == "single":
        definition.installation_rule = feature_bindings.HEATING_WATER_INSTALLATIONS[
            binding_types.StoveGeneration.M2_PLUS
        ]
    elif support_kind == "by-generation":
        definition.installation_rule = feature_bindings.HEATING_WATER_INSTALLATIONS
    monkeypatch.setattr(feature_bindings, catalogue, [definition])
    stove.Model.model_name = "Synthetic Hydro Stove"
    if platform == "fan":
        manual_group = next(
            group
            for group in stove.Model.model_configurations
            if group.configuration_name == "Manuale"
        )
        manual_group.configurations[0].mappings = {"auto": 0}
        manual_group.configurations[0].variants = ["auto"]
    module = importlib.import_module(f"custom_components.maestro_mcz.{platform}")
    added = Mock()
    expected_translation_key = (
        "main_climate"
        if platform == "climate"
        else get_entity_description(definition.binding_id).translation_key
    )

    # 2. Unsupported definitions stay absent; unrestricted ones still appear.
    stove.State.conf_imp = 255
    coordinator.reconcile_features()
    await module.async_setup_entry(hass, entry, added)
    initially_present = any(
        item.translation_key == expected_translation_key
        for item in added.call_args.args[0]
    )
    assert initially_present is not has_rule
    stove.State.conf_imp = 1
    coordinator.reconcile_features()
    await module.async_setup_entry(hass, entry, added)
    control = next(
        item
        for item in added.call_args.args[0]
        if item.translation_key == expected_translation_key
    )
    # Enable configuration entities that are normally disabled so HA publishes them.
    control.entity_registry_enabled_default = True
    component = EntityComponent(logging.getLogger(__name__), platform, hass)
    await component.async_add_entities([control])
    assert control.available
    for action, arguments in actions:
        controller.activate_program_with_commands_for_stove.reset_mock()
        await getattr(control, action)(**arguments)
        controller.activate_program_with_commands_for_stove.assert_awaited_once()

    # 3. Lost support blocks every action before HA has published the change.
    stove.State.conf_imp = 255
    assert control.available is not has_rule
    for action, arguments in actions:
        controller.activate_program_with_commands_for_stove.reset_mock()
        coordinator.update_data_after_set.reset_mock()
        if has_rule:
            with pytest.raises(ServiceValidationError) as raised:
                await getattr(control, action)(**arguments)
            assert raised.value.translation_key == "feature_unavailable"
            controller.activate_program_with_commands_for_stove.assert_not_awaited()
            coordinator.update_data_after_set.assert_not_awaited()
        else:
            await getattr(control, action)(**arguments)
            controller.activate_program_with_commands_for_stove.assert_awaited_once()
    control._handle_coordinator_update()
    published = hass.states.get(control.entity_id)
    assert (published.state == STATE_UNAVAILABLE) is has_rule

    # 4. Restoring support reuses the same entity and its existing identity.
    original_id = control.unique_id
    stove.State.conf_imp = 1
    control._handle_coordinator_update()
    assert control.available
    assert control.unique_id == original_id
    assert hass.states.get(control.entity_id).state != STATE_UNAVAILABLE


@pytest.mark.parametrize(
    "catalogue,feature",
    [
        ("supported_room_thermostats", ClimateEntityFeature.TARGET_TEMPERATURE),
        ("supported_climate_modes", ClimateEntityFeature.PRESET_MODE),
    ],
)
async def test_climate_optional_controls_follow_their_own_support(
    hass, entry, coordinator, stove, monkeypatch, catalogue, feature
):
    """Omit unsupported climate capabilities without hiding unrestricted stove power."""
    # 1. Restrict only one optional control, leaving the shared power control unchanged.
    definition = copy(getattr(feature_bindings, catalogue)[0])
    definition.installation_rule = feature_bindings.HEATING_WATER_INSTALLATIONS
    monkeypatch.setattr(feature_bindings, catalogue, [definition])
    stove.Model.model_name = "Synthetic Hydro Stove"
    stove.State.conf_imp = 255
    module = importlib.import_module("custom_components.maestro_mcz.climate")
    added = Mock()

    # 2. Climate remains available, but does not advertise an unsupported capability.
    coordinator.reconcile_features()
    await module.async_setup_entry(hass, entry, added)
    control = added.call_args.args[0][0]
    assert control.available
    assert not control.supported_features & feature

    # 3. A supported installation supplies the capability through normal matching.
    stove.State.conf_imp = 1
    coordinator.reconcile_features()
    await module.async_setup_entry(hass, entry, added)
    supported_control = added.call_args.args[0][0]
    assert supported_control.available
    assert supported_control.supported_features & feature
    stove.State.conf_imp = 255
    assert not supported_control.available


async def test_fixed_fan_follows_shared_installation_support(
    hass, entry, coordinator, stove, controller, monkeypatch
):
    """Keep directly addressed fans as safe as fans whose commands depend on mode."""
    # 1. Bind a fan directly to an advertised command and a supported configuration.
    definition = copy(feature_bindings.supported_fans[0])
    definition.sensor_set_config_name = "Manuale"
    definition.installation_rule = feature_bindings.HEATING_WATER_INSTALLATIONS
    monkeypatch.setattr(feature_bindings, "supported_fans", [definition])
    stove.Model.model_name = "Synthetic Hydro Stove"
    stove.State.conf_imp = 1
    module = importlib.import_module("custom_components.maestro_mcz.fan")
    added = Mock()
    coordinator.reconcile_features()
    await module.async_setup_entry(hass, entry, added)
    control = added.call_args.args[0][0]
    assert control.available
    stove.Status.mod_lav_att = "unknown"
    control._handle_coordinator_update_internal()
    assert control.speed_count == 5
    await control.async_set_percentage(40)
    activation = controller.activate_program_with_commands_for_stove.await_args
    assert activation.args[2] == "config-Manuale"
    assert last_sent_command(controller).Value == 2
    controller.activate_program_with_commands_for_stove.reset_mock()

    # 2. A changed installation immediately invalidates the previously matched command.
    stove.State.conf_imp = 255
    assert not control.available
    with pytest.raises(ServiceValidationError):
        await control.async_turn_on()
    controller.activate_program_with_commands_for_stove.assert_not_awaited()
    coordinator.reconcile_features()
    await module.async_setup_entry(hass, entry, added)
    assert added.call_args.args[0] == []


def test_shared_support_requires_a_declared_generation(hydro_hysteresis_stove):
    """Do not borrow another generation's rule when a definition lacks this stove."""
    # 1. Declare support only for the other generation, despite valid installation data.
    stove = hydro_hysteresis_stove
    other_generation = (
        binding_types.StoveGeneration.M2_PLUS
        if stove.model_generation is binding_types.StoveGeneration.M1
        else binding_types.StoveGeneration.M1
    )
    definition = binding_types.CloudFeatureBinding(
        stove_model_generation=None,
        installation_rule={
            other_generation: feature_bindings.HEATING_WATER_INSTALLATIONS[
                other_generation
            ]
        },
        feature=FEATURES["room_setpoint_1"],
        binding_id="synthetic-control",
    )
    stove.State.conf_imp = 1

    # 2. Both availability checks and direct commands reject the unsupported family.
    assert not stove.is_feature_supported(definition)
    with pytest.raises(FeatureUnavailable):
        stove.require_feature_support(definition)


@pytest.mark.parametrize(
    "language",
    sorted(
        path.stem
        for path in Path("custom_components/maestro_mcz/translations").glob("*.json")
    ),
)
def test_translations_preserve_all_fields_and_placeholders(language):
    """Keep every language complete and able to display account details, errors and fan numbers."""
    # 1. Compare every interface field, including setup and errors, with the source.
    directory = Path("custom_components/maestro_mcz")
    source = json.loads((directory / "strings.json").read_text(encoding="utf-8"))
    translated = json.loads(
        (directory / "translations" / f"{language}.json").read_text(encoding="utf-8")
    )
    for key in ("ble_status", "cloud_status"):
        assert set(translated["entity"]["sensor"][key]["state"]) == set(ConnectionState)
    assert (
        translated["entity"]["sensor"]["ble_status"]["state"]
        == translated["entity"]["sensor"]["cloud_status"]["state"]
    )
    pending = [((), source, translated)]

    # 2. Each nested section has exactly the same fields and nonempty text.
    while pending:
        path, original, localized = pending.pop()
        if isinstance(original, dict):
            assert isinstance(localized, dict), path
            assert original.keys() == localized.keys(), path
            for key, value in original.items():
                pending.append(((*path, key), value, localized[key]))
            continue
        assert isinstance(localized, str), path
        assert localized.strip(), path

        # 3. Translations preserve substitutions and resolve shared source labels.
        original_fields = Counter(
            (field, spec, conversion)
            for _, field, spec, conversion in Formatter().parse(original)
            if field is not None
        )
        localized_fields = Counter(
            (field, spec, conversion)
            for _, field, spec, conversion in Formatter().parse(localized)
            if field is not None
        )
        assert localized_fields == original_fields, path
        assert "[%key:" not in localized, path


@pytest.mark.parametrize(
    "language",
    sorted(
        path.stem
        for path in Path("custom_components/maestro_mcz/translations").glob("*.json")
    ),
)
def test_catalogue_names_and_icons_cover_every_entity(language):
    """Give every supported control a translated name without losing its existing icons."""
    # 1. Load both naming and icon definitions alongside every entity catalogue.
    icons = json.loads(
        Path("custom_components/maestro_mcz/icons.json").read_text(encoding="utf-8")
    )["entity"]
    source = json.loads(
        Path("custom_components/maestro_mcz/strings.json").read_text(encoding="utf-8")
    )["entity"]
    translations = json.loads(
        (
            Path("custom_components/maestro_mcz/translations") / f"{language}.json"
        ).read_text(encoding="utf-8")
    )["entity"]
    catalogues = {
        "binary_sensor": feature_bindings.BINARY_READINGS,
        "button": [
            *feature_bindings.supported_actions,
            *feature_bindings.supported_clock_sync,
        ],
        "datetime": feature_bindings.supported_clocks,
        "fan": feature_bindings.supported_fans,
        "number": feature_bindings.supported_numeric_settings,
        "select": [
            *feature_bindings.supported_choice_settings,
            *feature_bindings.supported_power_levels,
        ],
        "sensor": [
            *feature_bindings.SENSOR_READINGS,
            *feature_bindings.supported_device_info_readings,
        ],
        "switch": feature_bindings.supported_boolean_settings,
    }
    source_states = source["sensor"]["current_state"]["state"]
    translated_states = translations["sensor"]["current_state"]["state"]
    assert set(source_states) == feature_bindings.SUPPORTED_CURRENT_STATES
    assert set(translated_states) == feature_bindings.SUPPORTED_CURRENT_STATES
    current_state = next(
        definition
        for definition in feature_bindings.SENSOR_READINGS
        if definition.feature.key == "current_state"
    )
    assert current_state.api_value_renames is not None
    assert (
        set(current_state.api_value_renames.values())
        <= feature_bindings.SUPPORTED_CURRENT_STATES
    )
    for alias in current_state.api_value_renames:
        assert alias == alias.casefold()
    if language == "en":
        assert translated_states == source_states
    for token, label in translated_states.items():
        if token.startswith("alarm-a"):
            assert token.removeprefix("alarm-").upper() in label.split()
    for labels in (source_states, translated_states):
        alarm_codes = [
            token.split("-")[1] for token in labels if token.startswith("alarm-a")
        ]
        assert alarm_codes == sorted(alarm_codes)
        assert len(alarm_codes) == len(set(alarm_codes))

    # 2. Names cover every variant, including numbered fans and distinct temperatures.
    for domain, definitions in catalogues.items():
        for definition in definitions:
            description = get_entity_description(definition.binding_id)
            key = description.translation_key
            assert key is not None
            placeholders = description.translation_placeholders or {}
            source_name = source[domain][key]["name"].format(**placeholders)
            translated_name = translations[domain][key]["name"].format(**placeholders)
            assert source_name == description.name
            assert translated_name
            if language == "en":
                assert translated_name == source_name
            if key not in icons[domain]:
                assert domain == "sensor"
                assert description.sensor_device_class == "temperature"
            else:
                assert icons[domain][key]["default"]
            assert not hasattr(definition, "icon")
            assert not hasattr(definition, "unavailable_icon")

    # 3. Shared fan/climate icons retain their presets without backend icon fields.
    for definition in feature_bindings.supported_fans:
        assert not hasattr(definition, "icon")
        assert not hasattr(definition, "unavailable_icon")
    climate_presets = icons["climate"]["main_climate"]["state_attributes"][
        "preset_mode"
    ]
    assert set(climate_presets["state"]) == {
        "manual",
        "auto",
        "overnight",
        "comfort",
        "turbo",
    }
    fan_presets = icons["fan"]["main_fan"]["state_attributes"]["preset_mode"]
    assert set(fan_presets["state"]) == {"auto", "silent"}


@pytest.mark.parametrize("prop,value", [("state", "working"), ("mode", "manual")])
async def test_operating_sensors_are_regular_entities(
    hass, entry, coordinator, stove, prop, value
):
    """Show everyday operating readings as regular sensors without changing their IDs or values."""
    # 1. Give the information response an operating reading to discover.
    setattr(stove.State, prop, value)
    module = importlib.import_module("custom_components.maestro_mcz.sensor")
    # 2. Discover the sensors through the Home Assistant platform.
    add_entities = Mock()
    coordinator.reconcile_features()
    await module.async_setup_entry(hass, entry, add_entities)
    discovered_sensors = add_entities.call_args.args[0]
    operating_sensor = next(
        sensor for sensor in discovered_sensors if sensor._prop == prop
    )
    # 3. Keep the reading enabled with its existing ID, outside diagnostics.
    assert operating_sensor.entity_category is None
    assert operating_sensor.unique_id == f"SERIAL-001-{prop}"
    assert operating_sensor.entity_registry_enabled_default is True
    assert operating_sensor.native_value == value


@pytest.mark.parametrize(
    "key,field,value,identity_suffix,unit",
    [
        ("active_actual", "pressione", 324, "active_actual", None),
        ("active_setpoint", "pressione_imp", 365, "active_setpoint", None),
        ("active_actual", "pressione", 0, "active_actual", None),
        ("active_setpoint", "pressione_imp", 0, "active_setpoint", None),
        (
            "exhaust_fan_speed_target",
            "vel_imp_ventola_fumi",
            2800,
            "vel_imp_ventola_fumi",
            "rpm",
        ),
        (
            "transport_screw_speed_target",
            "vel_imp_coclea",
            1500,
            "vel_imp_coclea",
            "rpm",
        ),
        (
            "exhaust_fan_speed_target",
            "vel_imp_ventola_fumi",
            0,
            "vel_imp_ventola_fumi",
            "rpm",
        ),
        ("transport_screw_speed_target", "vel_imp_coclea", 0, "vel_imp_coclea", "rpm"),
    ],
)
async def test_state_diagnostics_discover_independently_and_retain_missing_readings(
    hass, entry, coordinator, stove, key, field, value, identity_suffix, unit
):
    """Discover each diagnostic from its own State value, preserving units and identity through gaps."""
    # 1. Status values alone must not substitute for the app's State readings.
    stove.State.pressione = None
    stove.State.pressione_imp = None
    stove.State.vel_imp_ventola_fumi = None
    stove.State.vel_imp_coclea = None
    stove.Status.pressione = 999
    stove.Status.pressione_imp = 888
    stove.Status.pressione_pascal = 777
    stove.Status.vel_imp_ventola_fumi = 666
    stove.Status.vel_imp_coclea = 555
    keys = {
        "active_actual",
        "active_setpoint",
        "exhaust_fan_speed_target",
        "transport_screw_speed_target",
    }
    coordinator.reconcile_features()
    module = importlib.import_module("custom_components.maestro_mcz.sensor")
    added = Mock()
    await module.async_setup_entry(hass, entry, added)
    initial = [
        sensor
        for batch in added.call_args_list
        for sensor in batch.args[0]
        if sensor.translation_key in keys
    ]
    assert initial == []
    added.reset_mock()

    # 2. A later single reading, including zero, discovers exactly its own diagnostic.
    setattr(stove.State, field, value)
    coordinator.reconcile_features()
    coordinator.async_update_listeners()
    discovered = [
        sensor
        for batch in added.call_args_list
        for sensor in batch.args[0]
        if sensor.translation_key in keys
    ]
    assert len(discovered) == 1
    sensor = discovered[0]
    assert sensor.translation_key == key
    assert sensor.unique_id == f"{stove.UniqueCode}-{identity_suffix}"
    assert sensor.native_value == value
    assert sensor.native_unit_of_measurement == unit
    assert sensor.device_class is None
    assert sensor.state_class is SensorStateClass.MEASUREMENT
    assert sensor.entity_category is EntityCategory.DIAGNOSTIC
    assert sensor.entity_registry_enabled_default is True
    assert sensor.available is True
    operation = sensor._feature

    # 3. Missing data stays unknown; recovery reuses the operation and never duplicates it.
    setattr(stove.State, field, None)
    coordinator.reconcile_features()
    sensor._handle_coordinator_update_internal()
    assert sensor.native_value is None
    assert sensor.available is True
    setattr(stove.State, field, value)
    coordinator.reconcile_features()
    sensor._handle_coordinator_update_internal()
    coordinator.async_update_listeners()
    assert sensor._feature is operation
    assert sensor.native_value == value
    assert sensor.available is True
    assert (
        sum(
            entity.translation_key == key
            for batch in added.call_args_list
            for entity in batch.args[0]
        )
        == 1
    )
    coordinator.last_update_success = False
    assert sensor.available is False


@pytest.mark.parametrize("generation", list(binding_types.StoveGeneration))
@pytest.mark.parametrize("value", [0, 3, 5])
async def test_power_level_discovers_the_app_reading_and_retains_it_through_gaps(
    hass, entry, coordinator, stove, controller, generation, value
):
    """Show the app's operating level on both generations without substituting a requested level or duplicating sensors."""
    # 1. Only Status and unrelated State fields have values before discovery.
    if generation is binding_types.StoveGeneration.M1:
        ping_group = stove.find_group("cod_for_spe_mqtt")
        ping_group.configuration_name = "PING STOVE"
        ping_group.configurations[0].sensor_name = "m1_cod_for_spe_mqtt"
    assert stove.model_generation is generation
    stove.State.potenza_att = None
    stove.State.potenza_counter = 123
    stove.Status.potenza_att = 4
    stove.Status.set_pot_man = 2
    requests = list(controller.mock_calls)
    module = importlib.import_module("custom_components.maestro_mcz.sensor")
    added = Mock()
    coordinator.reconcile_features()
    await module.async_setup_entry(hass, entry, added)
    assert [
        entity
        for batch in added.call_args_list
        for entity in batch.args[0]
        if entity.translation_key == "power_level"
    ] == []
    added.reset_mock()

    # 2. The first State reading, including zero, adds a regular unitless sensor.
    stove.State.potenza_att = value
    coordinator.reconcile_features()
    coordinator.async_update_listeners()
    sensors = [
        entity
        for batch in added.call_args_list
        for entity in batch.args[0]
        if entity.translation_key == "power_level"
    ]
    assert len(sensors) == 1
    sensor = sensors[0]
    assert sensor.unique_id == f"{stove.UniqueCode}-power_level"
    assert sensor.native_value == value
    assert sensor.native_unit_of_measurement is None
    assert sensor.device_class is None
    assert sensor.state_class is SensorStateClass.MEASUREMENT
    assert sensor.entity_category is None
    assert sensor.entity_registry_enabled_default is True
    operation = sensor._feature

    # 3. Missing data is unknown; recovery keeps the same operation and entity.
    stove.State.potenza_att = None
    coordinator.reconcile_features()
    sensor._handle_coordinator_update_internal()
    assert sensor.native_value is None
    assert sensor.available is True
    stove.State.potenza_att = value
    coordinator.reconcile_features()
    sensor._handle_coordinator_update_internal()
    coordinator.async_update_listeners()
    assert sensor.native_value == value
    assert sensor._feature is operation
    discoveries = sum(
        entity.translation_key == "power_level"
        for batch in added.call_args_list
        for entity in batch.args[0]
    )
    assert discoveries == 1
    assert controller.mock_calls == requests
    coordinator.last_update_success = False
    assert sensor.available is False


@pytest.mark.parametrize("active", [True, False])
@pytest.mark.parametrize("value", [241, 0])
async def test_m1_active_status_disambiguates_target_sensors(
    hass, entry, coordinator, stove, controller, active, value
):
    """Show M1's reused target as combustion or RPM only with explicit Active evidence, preserving IDs through gaps."""
    # 1. M1 reports Active status, but only Status has a requested target.
    ping_group = stove.find_group("cod_for_spe_mqtt")
    ping_group.configuration_name = "PING STOVE"
    ping_group.configurations[0].sensor_name = "m1_cod_for_spe_mqtt"
    assert stove.model_generation is binding_types.StoveGeneration.M1
    stove.State.vel_imp_ventola_fumi = None
    stove.State.pressione_imp = None
    stove.Status.vel_imp_ventola_fumi = 2800
    stove.Status.act = active
    keys = {"active_setpoint", "exhaust_fan_speed_target"}
    module = importlib.import_module("custom_components.maestro_mcz.sensor")
    added = Mock()
    requests = list(controller.mock_calls)
    coordinator.reconcile_features()
    await module.async_setup_entry(hass, entry, added)
    assert [
        sensor
        for batch in added.call_args_list
        for sensor in batch.args[0]
        if sensor.translation_key in keys
    ] == []
    added.reset_mock()

    # 2. A later target, including zero, creates exactly the sensor with the reported meaning.
    stove.State.vel_imp_ventola_fumi = value
    coordinator.reconcile_features()
    coordinator.async_update_listeners()
    targets = [
        sensor
        for batch in added.call_args_list
        for sensor in batch.args[0]
        if sensor.translation_key in keys
    ]
    assert len(targets) == 1
    sensor = targets[0]
    expected_key = "active_setpoint" if active else "exhaust_fan_speed_target"
    expected_suffix = "active_setpoint" if active else "vel_imp_ventola_fumi"
    assert sensor.translation_key == expected_key
    assert sensor.unique_id == f"{stove.UniqueCode}-{expected_suffix}"
    assert sensor.native_value == value
    assert sensor.native_unit_of_measurement == (None if active else "rpm")
    assert sensor.state_class is SensorStateClass.MEASUREMENT
    assert sensor.entity_registry_enabled_default is True
    operation = sensor._feature

    # 3. Missing or malformed Active status never assigns a meaning or substitutes another target.
    stove.State.pressione_imp = 365
    for unknown_active in (None, 1, 0):
        stove.Status.act = unknown_active
        coordinator.reconcile_features()
        sensor._handle_coordinator_update_internal()
        coordinator.async_update_listeners()
        assert sensor.native_value is None
        assert sensor.available is True
        assert sensor._feature is operation
    stove.Status.act = active
    stove.State.vel_imp_ventola_fumi = None
    coordinator.reconcile_features()
    sensor._handle_coordinator_update_internal()
    assert sensor.native_value is None
    stove.State.vel_imp_ventola_fumi = value
    coordinator.reconcile_features()
    sensor._handle_coordinator_update_internal()
    assert sensor.native_value == value

    # 4. Switching Active changes the value's meaning without duplicating or replacing existing entities.
    stove.Status.act = not active
    coordinator.reconcile_features()
    sensor._handle_coordinator_update_internal()
    coordinator.async_update_listeners()
    assert sensor.native_value is None
    assert sensor._feature is operation
    targets = [
        entity
        for batch in added.call_args_list
        for entity in batch.args[0]
        if entity.translation_key in keys
    ]
    assert len(targets) == 2
    other = next(entity for entity in targets if entity is not sensor)
    assert other.translation_key != expected_key
    other_suffix = "vel_imp_ventola_fumi" if active else "active_setpoint"
    assert other.unique_id == f"{stove.UniqueCode}-{other_suffix}"
    assert other.native_value == value
    assert other.native_unit_of_measurement == ("rpm" if active else None)
    assert controller.mock_calls == requests


@pytest.mark.parametrize("active", [True, False, None])
def test_m2_targets_use_independent_fields_regardless_of_active_status(stove, active):
    """Keep both M2 targets independent of Active status rather than applying M1's reused-field interpretation."""
    # 1. M2 reports distinct combustion and fan targets with any Active status.
    assert stove.model_generation is binding_types.StoveGeneration.M2_PLUS
    stove.Status.act = active
    stove.State.pressione_imp = 365
    stove.State.vel_imp_ventola_fumi = 2800

    # 2. Prepare ordinary cached readings without replacing either target with the other.
    features = prepare_cloud_features(stove, lambda: UTC)
    targets = {
        feature.operation.definition.key: feature.operation
        for feature in features.readings
        if feature.operation.definition.key
        in {"active_setpoint", "exhaust_fan_speed_target"}
    }

    # 3. Both targets remain readable with their own reported values.
    assert targets["active_setpoint"].value == 365
    assert targets["exhaust_fan_speed_target"].value == 2800


@pytest.mark.parametrize("command_name", ["com_reset_allarm", "m1_com_reset_allarm"])
async def test_alarm_reset_is_a_configuration_button(
    hass, entry, coordinator, stove, controller, configuration, command_name
):
    """Put alarm reset under Configuration on both stove generations without changing its command."""
    # 1. Give the stove the alarm-reset command used by this generation.
    reset_group = next(
        group
        for group in stove.Model.model_configurations
        if group.configuration_name == "Reset Allarme"
    )
    reset_group.configurations = [Configuration(configuration(command_name, "boolean"))]
    if command_name == "m1_com_reset_allarm":
        ping_group = stove.find_group("cod_for_spe_mqtt")
        ping_group.configuration_name = "PING STOVE"
        ping_sensor = ping_group.configurations[0]
        ping_sensor.sensor_name = "m1_cod_for_spe_mqtt"
        ping_sensor.mappings = {"C|RecuperoParametri": 0, "C|RecuperoInfo": 1}
    module = importlib.import_module("custom_components.maestro_mcz.button")
    # 2. Discover the reset button through the Home Assistant platform.
    add_entities = Mock()
    coordinator.reconcile_features()
    await module.async_setup_entry(hass, entry, add_entities)
    discovered_buttons = add_entities.call_args.args[0]
    reset_button = next(
        button for button in discovered_buttons if button._prop == command_name
    )
    # 3. Keep the button enabled with its existing ID and reset behavior.
    assert reset_button.entity_category is EntityCategory.CONFIG
    assert reset_button.unique_id == f"SERIAL-001-{command_name}"
    assert reset_button.entity_registry_enabled_default is True
    await reset_button.async_press()
    command = last_sent_command(controller)
    assert command.SensorId == f"id-{command_name}"
    assert command.Value is True
    activation = controller.activate_program_with_commands_for_stove.await_args
    assert activation.args[2] == "config-Reset Allarme"
    coordinator.update_data_after_set.assert_awaited_once()


@pytest.mark.parametrize("platform", [str(platform) for platform in PLATFORMS])
async def test_empty_model_does_not_invent_controls(
    hass, entry, coordinator, stove, platform
):
    """Avoid unsupported controls while retaining connection indicators and known firmware."""
    # 1. Remove all supported controls and available readings from the model.
    stove.Model.model_configurations = []
    stove._cloud_provider._state = SimpleNamespace()
    stove._cloud_provider._status = SimpleNamespace()
    stove.device_metadata.update_from_status(
        None, stove.SensorSetTypeId, stove.model_generation
    )
    stove._cloud_provider._is_stove_connected = False
    module = importlib.import_module(f"custom_components.maestro_mcz.{platform}")
    # 2. Set up the selected HA platform for this empty model.
    add_entities = Mock()
    coordinator.reconcile_features()
    await module.async_setup_entry(hass, entry, add_entities)
    discovered_entities = add_entities.call_args.args[0]
    # 3. Connection indicators and already known firmware do not invent new readings.
    if platform == "binary_sensor":
        assert len(discovered_entities) == 2
    elif platform == "sensor":
        assert len(discovered_entities) == 2
        firmware_sensor = next(
            sensor
            for sensor in discovered_entities
            if sensor.unique_id == "SERIAL-001-sm_vs_app"
        )
        assert firmware_sensor.unique_id == "SERIAL-001-sm_vs_app"
        assert firmware_sensor.native_value == "DM2.AIR.01.02.003"
        assert not firmware_sensor.available
    else:
        assert len(discovered_entities) == 0


@pytest.mark.parametrize(
    "platform",
    [
        str(platform)
        for platform in PLATFORMS
        if str(platform) not in {"water_heater", "update"}
    ],
)
def test_regular_entities_require_coordinator_and_stove_connectivity(
    entities, coordinator, stove, platform
):
    """Make controls unavailable when either HA, the cloud, or the stove cannot communicate."""
    # 1. AIR has no water controls; independently acquired update diagnostics have their own contract.
    regular_controls = [
        control
        for control in entities[platform]
        if control.translation_key
        not in {"cloud_connection", "device_connection", "cloud_status", "ble_status"}
    ]
    assert regular_controls
    for item in regular_controls:
        assert item.available
    # 2. Break each communication link in turn.
    for coordinator_ok, cloud_ok, device_ok in (
        (False, True, True),
        (True, False, True),
        (True, True, False),
    ):
        coordinator.last_update_success = coordinator_ok
        stove._cloud_provider._is_cloud_connected = cloud_ok
        stove._cloud_provider._is_stove_connected = device_ok
        # 3. None of the ordinary controls should claim to be usable.
        for item in regular_controls:
            if platform == "fan":
                item._handle_coordinator_update_internal()
            assert not item.available


@pytest.mark.parametrize("platform", [str(platform) for platform in PLATFORMS])
def test_coordinator_updates_write_entity_state(entities, platform):
    """Publish refreshed values to HA so users actually see new readings."""
    # 1. Record whether each control publishes its changed state.
    for item in entities[platform]:
        with patch.object(item, "async_write_ha_state") as write:
            # 2. Notify the control that new stove data has arrived.
            item._handle_coordinator_update()
        # 3. It should publish exactly once.
        write.assert_called_once()


def test_connectivity_diagnostics_are_independent(entities, coordinator, stove):
    """Keep connection indicators informative even when ordinary controls are unavailable."""
    # 1. Select the indicators for HA-to-cloud and stove-to-cloud communication.
    cloud = next(
        item
        for item in entities["binary_sensor"]
        if item.translation_key == "cloud_connection"
    )
    device = next(
        item
        for item in entities["binary_sensor"]
        if item.translation_key == "device_connection"
    )
    # 2. Try a working stove, an offline stove, and an unreachable cloud.
    for account_ok, cloud_ok, device_ok in (
        (True, True, True),
        (True, True, False),
        (True, False, False),
        (False, True, True),
    ):
        coordinator.last_update_success = account_ok
        stove._cloud_provider._is_cloud_connected = cloud_ok
        stove._cloud_provider._is_stove_connected = device_ok
        cloud._handle_coordinator_update_internal()
        device._handle_coordinator_update_internal()
        # 3. The indicators should explain which link is still reachable.
        assert cloud.available
        assert cloud.is_on is (account_ok and cloud_ok)
        assert device.available is (account_ok and cloud_ok)
        assert device.is_on is device_ok


@pytest.mark.parametrize(
    "coordinator_ok,requires_success,reading_available,expected_available",
    [
        (True, True, True, True),
        (False, True, True, False),
        (False, False, True, True),
        (True, False, False, False),
    ],
)
def test_binary_platform_presents_prepared_features_without_transport_knowledge(
    coordinator,
    stove,
    coordinator_ok,
    requires_success,
    reading_available,
    expected_available,
):
    """Present any prepared boolean and its availability policy without choosing a connection or reading a transport."""
    # 1. Composition supplies a cached boolean with an independent availability rule.
    code = stove.UniqueCode
    identity = coordinator.stoves[code].identity
    coordinator._stoves[code] = MaestroStove(lambda: identity, lambda: True)
    state = SimpleNamespace(value=False, available=reading_available)
    feature = CachedReading(
        FEATURES["alarm"],
        read=lambda: state.value,
        is_available=lambda: state.available,
    )
    description = StoveEntityDescription(
        identity_suffix="prepared_boolean",
        name="Prepared boolean",
        requires_coordinator_success=requires_success,
    )
    coordinator.last_update_success = coordinator_ok
    # 2. Create and update the ordinary platform entity with no transport implementation.
    with patch.object(
        coordinator, "cloud_stove", side_effect=AssertionError("not a platform concern")
    ):
        indicator = MczBinarySensorEntity(coordinator, code, feature, description)
        assert indicator.is_on is False
        state.value = True
        indicator._handle_coordinator_update_internal()
    # 3. The displayed value and availability follow only the prepared contract.
    assert indicator.unique_id == f"{code}-prepared_boolean"
    assert indicator.is_on is True
    assert indicator.available is expected_available


async def test_later_binary_features_share_the_initial_discovery_id_guard(
    hass, entry, coordinator, monkeypatch, caplog
):
    """Keep the original boolean when a later prepared feature collides, while still adding unrelated new diagnostics once."""
    # 1. One prepared feature exists before a differently named feature becomes eligible.
    composition = importlib.import_module("custom_components.maestro_mcz.entity_setup")
    platform = importlib.import_module("custom_components.maestro_mcz.binary_sensor")
    first = CachedReading(
        FEATURES["alarm"], read=lambda: False, is_available=lambda: True
    )
    later = CachedReading(
        FEATURES["pump_running"], read=lambda: True, is_available=lambda: True
    )
    description = StoveEntityDescription(
        identity_suffix="shared_boolean", name="Original indicator"
    )
    prepared = [(first, description)]
    monkeypatch.setattr(composition, "binary_features", lambda *_: iter(prepared))
    monkeypatch.setattr(platform, "binary_features", lambda *_: iter(prepared))
    added = Mock()
    await platform.async_setup_entry(hass, entry, added)
    original = added.call_args.args[0][0]
    # 2. Configuration makes a colliding feature and a genuinely new indicator eligible.
    prepared.extend(
        [
            (later, replace(description, name="Later indicator")),
            (
                later,
                replace(
                    description, identity_suffix="new_boolean", name="New indicator"
                ),
            ),
        ]
    )
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, "test_revision": 1}
    )
    await hass.async_block_till_done()
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, "test_revision": 2}
    )
    await hass.async_block_till_done()
    # 3. The original survives, the new identity appears once, and the collision is explained.
    assert added.call_count == 2
    additions = added.call_args.args[0]
    assert [item.unique_id for item in additions] == ["SERIAL-001-new_boolean"]
    assert original.is_on is False
    assert additions[0].is_on is True
    warnings = [
        record.message
        for record in caplog.records
        if record.name == "custom_components.maestro_mcz.entity"
    ]
    assert len(warnings) == 1
    assert "Original indicator" in warnings[0]
    assert "Later indicator" in warnings[0]


@pytest.mark.parametrize(
    "association_kind",
    [
        "confirmed",
        "absent",
        "other_stove",
        "wrong_serial",
        "wrong_model",
        "wrong_sensor_set",
        "m1",
        "unconfirmed",
        "mocked",
    ],
)
async def test_bluetooth_diagnostic_requires_this_stoves_confirmed_link(
    hass, entry, coordinator, stove, request, association_kind
):
    """Only this account's confirmed M2 link should expose Bluetooth health, never an ordinary Cloud stove or mismatched saved details."""
    # 1. Start with one stove and vary the evidence saved by Bluetooth setup.
    association = {
        "address": "AA:BB:CC:DD:EE:FF",
        "serial_number": stove.UniqueCode,
        "model_id": stove.ModelId,
        "sensor_set_type_id": stove.SensorSetTypeId,
    }
    if association_kind == "m1":
        request.getfixturevalue("m1_mode_stove")
    elif association_kind == "unconfirmed":
        stove.Model.model_configurations = []
    if association_kind == "wrong_serial":
        association["serial_number"] = "OTHER"
    elif association_kind == "wrong_model":
        association["model_id"] = "another-model"
    elif association_kind == "wrong_sensor_set":
        association["sensor_set_type_id"] = "another-sensor-set"
    data = dict(entry.data)
    if association_kind != "absent":
        code = "OTHER" if association_kind == "other_stove" else stove.UniqueCode
        data[CONF_BLE_ASSOCIATIONS] = {code: association}
    if association_kind == "mocked":
        data[MOCKED_FOLDER] = "saved-reports"
    hass.config_entries.async_update_entry(entry, data=data)
    # 2. Discover diagnostics without constructing or starting Bluetooth.
    module = importlib.import_module("custom_components.maestro_mcz.binary_sensor")
    added = Mock()
    with patch(
        "custom_components.maestro_mcz.maestro.ble.controller.controller.MaestroBleController"
    ) as hardware:
        await module.async_setup_entry(hass, entry, added)
    discovered = added.call_args.args[0]
    bluetooth = [
        item for item in discovered if item.translation_key == "ble_connection"
    ]
    # 3. Only a genuine saved link gets one disconnected diagnostic, leaving Cloud diagnostics intact.
    assert len(bluetooth) == (1 if association_kind == "confirmed" else 0)
    cloud = next(
        item for item in discovered if item.translation_key == "cloud_connection"
    )
    device = next(
        item for item in discovered if item.translation_key == "device_connection"
    )
    assert cloud.unique_id == f"{stove.UniqueCode}-Cloud_Connection_Status"
    assert device.unique_id == f"{stove.UniqueCode}-Device_Connection_Status"
    if bluetooth:
        assert bluetooth[0].unique_id == f"{stove.UniqueCode}-BLE_Connection_Status"
        assert bluetooth[0].available
        assert bluetooth[0].is_on is False
    status_readings = [
        pair
        for pair in sensor_features(coordinator, coordinator.stoves[stove.UniqueCode])
        if pair[1].translation_key == "ble_status"
    ]
    assert len(status_readings) == len(bluetooth)
    hardware.assert_not_called()


def test_cloud_status_reports_cached_failures_without_hiding_diagnostics(
    coordinator, stove
):
    """Cloud-only failures remain distinguishable without starting a transport or hiding status."""
    # 1. The ordinary sensor adapter presents a separate diagnostic with the common enum.
    code = stove.UniqueCode
    feature, description = next(
        pair
        for pair in sensor_features(coordinator, coordinator.stoves[code])
        if pair[1].translation_key == "cloud_status"
    )
    diagnostic = MczSensorEntity(coordinator, code, feature, description)
    assert diagnostic.unique_id == f"{code}-cloud_status"
    assert diagnostic.device_class is SensorDeviceClass.ENUM
    assert diagnostic.options == list(ConnectionState)
    assert diagnostic.native_value == "connected"
    assert diagnostic.available

    # 2. Report a stove-side outage separately from an account failure, using existing caches.
    stove._cloud_provider._is_stove_connected = False
    diagnostic._handle_coordinator_update_internal()
    assert diagnostic.native_value == "disconnected"
    assert (
        diagnostic.extra_state_attributes["transition_reason"] == "stove_disconnected"
    )
    coordinator.last_update_success = False
    coordinator.last_exception = ConfigEntryAuthFailed("Sample sign-in required")
    diagnostic._handle_coordinator_update_internal()
    assert diagnostic.native_value == "authentication_required"
    assert diagnostic.available

    # 3. Native retry metadata is a wait snapshot, not an extra scheduler or optimistic success.
    coordinator.last_exception = UpdateFailed("Sample server delay", retry_after=45)
    diagnostic._handle_coordinator_update_internal()
    assert diagnostic.native_value == "retry_wait"
    assert diagnostic.extra_state_attributes["retry_in_seconds"] == 45
    coordinator.last_exception = UpdateFailed("Sample outage")
    diagnostic._handle_coordinator_update_internal()
    assert diagnostic.native_value == "disconnected"
    assert "retry_in_seconds" not in diagnostic.extra_state_attributes
    coordinator.last_exception = None
    coordinator.last_update_success = True
    stove._cloud_provider._is_stove_connected = True
    diagnostic._handle_coordinator_update_internal()
    assert diagnostic.native_value == "connected"
    assert diagnostic.extra_state_attributes == {}


def test_bluetooth_connection_consumes_stove_facade_without_cloud_dependency(
    coordinator, stove
):
    """Bluetooth health must follow the stove's connection source, not Cloud outages or a previous setup check."""
    # 1. No runtime controller is owned today, including after a saved identity check.
    shared = coordinator.stoves[stove.UniqueCode]
    shared.ble = TransportConnectionStatus(configured=lambda: True)
    feature, description = next(
        pair
        for pair in connection_features(coordinator, shared)
        if pair[1].translation_key == "ble_connection"
    )
    diagnostic = MczBinarySensorEntity(
        coordinator, stove.UniqueCode, feature, description
    )
    assert diagnostic.is_on is False
    controller = Mock(spec=MaestroBleControllerInterface)
    controller.identity = stove.identity
    controller.is_connected = True
    diagnostic._handle_coordinator_update_internal()
    assert diagnostic.is_on is False
    # 2. Exercise the connection-source boundary without implementing or connecting hardware.
    shared.ble = TransportConnectionStatus(
        configured=lambda: True, connected=lambda: controller.is_connected
    )
    coordinator.last_update_success = False
    stove._cloud_provider._is_cloud_connected = False
    diagnostic._handle_coordinator_update_internal()
    assert diagnostic.available
    assert diagnostic.is_on is True
    controller.is_connected = False
    diagnostic._handle_coordinator_update_internal()
    assert diagnostic.is_on is False
    # 3. Releasing runtime ownership cannot retain an old connected state.
    shared.ble = None
    diagnostic._handle_coordinator_update_internal()
    assert diagnostic.is_on is False


@pytest.mark.parametrize(
    "cloud_ok,stove_cloud_ok,ble_ok",
    [
        (True, False, False),
        (False, True, False),
        (False, False, True),
        (False, False, False),
    ],
)
def test_connection_diagnostics_share_the_stove_facade(
    coordinator, stove, cloud_ok, stove_cloud_ok, ble_ok
):
    """All three diagnostics must consume the physical stove facade without reaching into Cloud implementations or coupling distinct links."""
    # 1. Composition supplies three independent connection assessments for one physical stove.
    shared = coordinator.stoves[stove.UniqueCode]
    shared.cloud = TransportConnectionStatus(
        configured=lambda: True,
        connected=lambda: cloud_ok and stove_cloud_ok,
        service_connected=lambda: cloud_ok,
        stove_connected=lambda: stove_cloud_ok,
    )
    shared.ble = TransportConnectionStatus(
        configured=lambda: True, connected=lambda: ble_ok
    )
    # 2. Read the common entity adapter without allowing a direct Cloud implementation lookup.
    with patch.object(
        coordinator, "cloud_stove", side_effect=AssertionError("use the stove facade")
    ):
        readings = {
            description.translation_key: feature
            for feature, description in connection_features(coordinator, shared)
        }
    # 3. No connection is substituted for another, including Cloud-down/Bluetooth-up.
    assert readings["cloud_connection"].value is cloud_ok
    assert readings["device_connection"].value is stove_cloud_ok
    assert readings["ble_connection"].value is ble_ok
    assert shared.cloud.configured
    assert shared.cloud.connected is (cloud_ok and stove_cloud_ok)
    assert shared.ble.configured
    assert shared.ble.connected is ble_ok
    assert shared.ble.service_connected is None
    assert shared.ble.stove_connected is None


@pytest.mark.parametrize(
    "platform,prop,value_property,value",
    [
        ("sensor", "temp_amb_install", "native_value", 19.25),
        ("sensor", "temp_amb_install", "native_value", 0),
        ("number", "rit_usc_standby", "native_value", 0),
        ("switch", "att_eco", "is_on", False),
        ("binary_sensor", "is_in_error", "is_on", True),
        ("binary_sensor", "is_in_error", "is_on", False),
    ],
)
def test_declared_response_and_missing_values(
    entities, stove, platform, prop, value_property, value
):
    """Use each control's declared response, preserving zero and False without guessing."""
    # 1. Give the preferred response a reading and the other response a different one.
    item = next(
        control
        for control in entities[platform]
        if getattr(control, "_prop", None) == prop
    )
    primary = "_state" if platform == "sensor" else "_status"
    secondary = "_status" if platform == "sensor" else "_state"
    setattr(stove._cloud_provider, primary, SimpleNamespace(**{prop: value}))
    setattr(
        stove._cloud_provider, secondary, SimpleNamespace(**{prop: "other response"})
    )
    item._handle_coordinator_update_internal()
    assert getattr(item, value_property) == value
    # 2. A missing preferred reading must not substitute an unrelated response.
    setattr(stove._cloud_provider, primary, SimpleNamespace())
    item._handle_coordinator_update_internal()
    assert getattr(item, value_property) is None
    # 3. Without either reading, show no value instead of an old or guessed value.
    setattr(stove._cloud_provider, secondary, SimpleNamespace())
    item._handle_coordinator_update_internal()
    assert getattr(item, value_property) is None


@pytest.mark.parametrize(
    "source,state_value,status_value,expected",
    [
        (binding_types.CloudResponseSource.STATUS, 12, 0, 0),
        (binding_types.CloudResponseSource.STATE, 0, 12, 0),
        (binding_types.CloudResponseSource.STATUS, True, False, False),
        (binding_types.CloudResponseSource.STATE, False, True, False),
        (binding_types.CloudResponseSource.STATUS, None, None, None),
        (binding_types.CloudResponseSource.STATUS, 12, None, None),
        (binding_types.CloudResponseSource.STATE, None, 12, None),
    ],
)
def test_response_source_preserves_values_without_fallback(
    source, state_value, status_value, expected
):
    """Read only the chosen response, preserving zero, false and missing readings."""
    # 1. Parse simultaneous endpoint replies with deliberately different readings.
    sensor_name = "att_eco" if isinstance(status_value, bool) else "set_amb1"
    state = State({sensor_name: state_value})
    status = Status({sensor_name: status_value})

    # 2. Read the setting from the one declared response.
    reading = read_response_value(source, state, status, sensor_name)

    # 3. Preserve the chosen value rather than substituting a truthy alternative.
    assert reading == expected
    assert type(reading) is type(expected)


@pytest.mark.parametrize("source", list(binding_types.CloudResponseSource))
def test_response_policy_handles_absent_endpoint_caches(source):
    """An absent response must not produce a made-up setting or a stale reading."""
    # 1. Neither endpoint has supplied a response.
    state = None
    status = None

    # 2. Read the setting with each supported source policy.
    reading = read_response_value(source, state, status, "set_vent_v1")

    # 3. Missing caches remain unknown rather than becoming display strings.
    assert reading is None


@pytest.mark.parametrize(
    "status_present,status_value,state_value,expected",
    [(False, None, 0, None), (True, None, 2, None), (True, False, 2, False)],
)
def test_older_tones_do_not_stringify_null_or_use_another_response(
    status_present, status_value, state_value, expected
):
    """Leave missing tones unknown rather than showing another reply or the word None."""
    # 1. Supply conflicting replies with missing or empty tone settings.
    state = SimpleNamespace(toni_buzz=state_value)
    status = SimpleNamespace()
    if status_present:
        status.toni_buzz = status_value
    tones = next(
        item
        for item in feature_bindings.supported_choice_settings
        if item.sensor_get_name == "toni_buzz"
    )

    # 2. Resolve the control's single declared response.
    reading = get_response_value(tones, state, status, binding_types.StoveGeneration.M1)

    # 3. Keep False as a reading, while absent and null values stay unknown.
    assert reading == expected
    assert type(reading) is type(expected)


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("A21 - Allarme Pressostati (sic 3)", "alarm-a21"),
        ("A24 - Unfamiliar wording", "alarm-a24"),
        ("A06 - Unfamiliar wording", "A06 - Unfamiliar wording"),
        ("Potenza 2", "power-2"),
    ],
)
def test_sensor_interpretation_preserves_the_cloud_response(raw, expected):
    """Interpret stove readings independently of entity names while retaining the original reply."""
    # 1. A cached stove reply is paired with an unrelated presentation label.
    definition = copy(feature_bindings.CURRENT_STATE)
    description = replace(
        get_entity_description(definition.binding_id),
        translation_key="another_display_name",
    )
    cloud_state = State({"state": raw})

    # 2. Read and interpret the value without a platform or a running coordinator.
    original = get_response_value(definition, cloud_state, None)
    interpreted = normalize_sensor_value(definition, original)

    # 3. Only the interpreted value changes; the API reply stays untouched.
    assert interpreted == expected
    assert original == raw
    assert cloud_state.state == raw
    assert description.translation_key == "another_display_name"


def test_unconfigured_response_name_is_not_guessed():
    """Reject an incomplete control definition instead of displaying another setting."""
    # 1. A definition has no response property to identify its reading.
    control = binding_types.CloudFeatureBinding(
        stove_model_generation=binding_types.StoveGeneration.M1,
        feature=FEATURES["room_setpoint_1"],
        binding_id="synthetic-control",
    )
    state = State({"set_amb1": 18})
    status = Status({"set_amb1": 22})

    # 2. Reading it must report the configuration error rather than inventing a source.
    with pytest.raises(ValueError, match="requires a sensor name"):
        get_response_value(control, state, status)


@pytest.mark.parametrize("value", [0, None])
async def test_current_control_and_information_temperatures_have_distinct_sources(
    hass, entry, coordinator, hydro_stove, value
):
    """Use current readings for heating and the generation-specific source for information."""
    # 1. Discover controls while both endpoint replies contain different temperatures.
    hydro_stove.State.temp_amb_install = 17
    hydro_stove.Status.temp_amb_install = 20
    sensor_module = importlib.import_module("custom_components.maestro_mcz.sensor")
    climate_module = importlib.import_module("custom_components.maestro_mcz.climate")
    add_sensors = Mock()
    add_climates = Mock()
    await sensor_module.async_setup_entry(hass, entry, add_sensors)
    await climate_module.async_setup_entry(hass, entry, add_climates)
    ambient = next(
        sensor
        for sensor in add_sensors.call_args.args[0]
        if sensor._prop == "temp_amb_install"
    )
    heating = add_climates.call_args.args[0][0]

    # 2. Update the current reading and target, leaving the information reply distinct.
    hydro_stove.Status.temp_amb_install = value
    hydro_stove.Status.set_amb1 = 25
    hydro_stove.State.set_amb1 = 29
    ambient._handle_coordinator_update_internal()
    heating._handle_coordinator_update_internal()

    # 3. Heating uses Status; the older information view does too, unlike the newer one.
    expected_information = 17
    if hydro_stove.model_generation is binding_types.StoveGeneration.M1:
        expected_information = value
    assert ambient.native_value == expected_information
    assert heating.native_current_temperature == value
    assert heating.native_target_temperature == 25


@pytest.mark.parametrize("mode_field", ["mod_lav_att", "configured_mode"])
def test_fan_uses_status_mode_without_rewriting_information(
    entities, stove, monkeypatch, mode_field
):
    """Use the fan's configured mode field without mutating the separate information reply."""
    # 1. Only the configured field reports Manual; other replies are unfamiliar.
    fan = entity(entities, "fan")
    monkeypatch.setattr(
        feature_bindings.supported_fans[0], "mode_sensor_get_name", mode_field
    )
    stove.State.mode = "unrecognized"
    stove.Status.mod_lav_att = "unrecognized"
    setattr(stove.Status, mode_field, "manual")

    # 2. Refresh through the semantic fan while keeping the information reply intact.
    with patch.object(fan, "async_write_ha_state"):
        fan._handle_coordinator_update()

    # 3. Use Manual's settings without rewriting the separate information reply.
    assert fan.available
    assert fan.speed_count == 5
    assert stove.State.mode == "unrecognized"
    assert fan.supported_features & FanEntityFeature.SET_SPEED

    # 4. Missing current mode does not substitute the information response.
    setattr(stove.Status, mode_field, None)
    stove.State.mode = "manual"
    with patch.object(fan, "async_write_ha_state"):
        fan._handle_coordinator_update()
    assert not fan.available
    assert fan.speed_count == 0
    assert not fan.supported_features & FanEntityFeature.SET_SPEED
    assert stove.State.mode == "manual"


def test_fan_missing_reading_and_silent_flag_do_not_use_information_fallback(
    entities, stove
):
    """Do not mistake missing fan data for an enabled fan or another reply's silent setting."""
    # 1. Information disagrees with the current response about silence and speed.
    fan = entity(entities, "fan")
    stove.State.silent_enabled = True
    stove.State.set_vent_v1 = 5
    stove.Status.silent_enabled = False
    stove.Status.set_vent_v1 = 0

    # 2. Refresh the fan using current control data.
    fan._handle_coordinator_update_internal()

    # 3. False and zero remain genuine readings rather than falling through.
    assert fan.available
    assert fan.is_on is False
    stove.Status.set_vent_v1 = None
    fan._handle_coordinator_update_internal()
    assert fan.is_on is False
    assert fan.preset_mode is None


@pytest.mark.parametrize("generation", list(binding_types.StoveGeneration))
def test_probe_and_maintenance_do_not_substitute_another_response(generation):
    """Keep missing selected readings unknown instead of using another response's values."""
    # 1. Only the other response supplies these synthetic information readings.
    state = SimpleNamespace(sondaWifi=0, ore_prox_manut=0)
    status = SimpleNamespace(sondaWifi=None, ore_prox_manut=None)
    probe = next(
        item
        for item in feature_bindings.SENSOR_READINGS
        if item.sensor_get_name == "sondaWifi"
    )
    maintenance = next(
        item
        for item in feature_bindings.SENSOR_READINGS
        if item.sensor_get_name == "ore_prox_manut"
    )

    # 2. Read each existing entity's declared generation-specific policy.
    probe_value = get_response_value(probe, state, status, generation)
    maintenance_value = get_response_value(maintenance, state, status, generation)

    # 3. An empty selected response does not fall back to the other response.
    assert probe_value is None
    assert maintenance_value is None
    # 4. Genuine selected zero readings remain visible.
    status.sondaWifi = 0
    status.ore_prox_manut = 0
    assert get_response_value(probe, state, status, generation) == 0
    assert get_response_value(maintenance, state, status, generation) == 0


@pytest.mark.parametrize(
    "generation,status_values,state_values,expected_readings",
    [
        (
            binding_types.StoveGeneration.M1,
            {
                "mod_lav_att": "manual",
                "set_amb1": 22,
                "set_amb2": None,
                "set_amb3": None,
                "set_vent_v1": "auto",
                "temp_min_circ_on": None,
                "toni_buzz": 0,
                "sondaWifi": 255,
                "ore_prox_manut": 937,
                "temp_caldaia": None,
                "temp_puffer": None,
            },
            {"mod_lav_att": "manual", "set_amb1": 22, "last_alarm": None},
            {
                "last_alarm": None,
                "sondaWifi": 255,
                "ore_prox_manut": 937,
                "temp_caldaia": None,
                "temp_puffer": None,
            },
        ),
        (
            binding_types.StoveGeneration.M2_PLUS,
            {
                "mod_lav_att": None,
                "set_amb1": 25,
                "set_amb2": None,
                "set_amb3": None,
                "set_vent_v1": 5,
                "temp_min_circ_on": 45,
                "toni_buzz": 2,
                "sondaWifi": None,
                "ore_prox_manut": 1302,
                "temp_caldaia": 34.7,
                "temp_puffer": 0,
            },
            {
                "mod_lav_att": None,
                "set_amb1": 25,
                "last_alarm": "A99",
                "temp_caldaia": 34.7,
                "temp_puffer": 0,
            },
            {
                "last_alarm": "A99",
                "sondaWifi": None,
                "ore_prox_manut": 1302,
                "temp_caldaia": 34.7,
                "temp_puffer": 0,
            },
        ),
    ],
    ids=["older-air-diagnostic", "newer-hydro-diagnostic"],
)
def test_diagnostic_readings_use_their_declared_response(
    generation, status_values, state_values, expected_readings
):
    """Keep the supplied diagnostic readings intact without treating null fields as values."""
    # 1. Reconstruct a small non-identifying subset of the paired diagnostic replies.
    # The diagnostic's normalized State mode is represented by its original wire name.
    state = State(state_values)
    status = Status(status_values)

    # 2. Read existing controls using their declared response, not field presence alone.
    for sensor_name, expected in expected_readings.items():
        sensor = next(
            item
            for item in feature_bindings.SENSOR_READINGS
            if item.sensor_get_name == sensor_name
        )
        reading = get_response_value(sensor, state, status, generation)
        assert reading == expected
    tones = next(
        item
        for item in feature_bindings.supported_choice_settings
        if item.sensor_get_name == "toni_buzz"
    )
    pump = next(
        item
        for item in feature_bindings.supported_numeric_settings
        if item.sensor_get_name == "temp_min_circ_on"
    )

    # 3. Keep the older zero tones and newer pump value; older absent pump stays unknown.
    assert (
        get_response_value(tones, state, status, generation)
        == status_values["toni_buzz"]
    )
    assert (
        get_response_value(pump, state, status, generation)
        == status_values["temp_min_circ_on"]
    )
    assert state.unknown_fields is None
    assert status.unknown_fields is None


@pytest.mark.parametrize(
    "generation",
    [
        binding_types.StoveGeneration.M1,
        binding_types.StoveGeneration.M2_PLUS,
    ],
)
@pytest.mark.parametrize("sensor_name", ["set_amb2", "set_amb3"])
def test_additional_thermostat_targets_do_not_use_saved_information_values(
    generation, sensor_name
):
    """Keep unused targets unknown until current data supplies a real reading."""
    # 1. Both diagnostics have null current targets and no corresponding State fields.
    status = Status({sensor_name: None})
    state = State({sensor_name: 28}, True)
    thermostat = next(
        item
        for item in feature_bindings.supported_room_thermostats
        if item.sensor_get_name == sensor_name
    )

    # 2. An old saved information value cannot substitute for the absent current target.
    assert get_response_value(thermostat, state, status, generation) is None

    # 3. A synthetic future current reading, including zero, uses the declared field.
    setattr(status, sensor_name, 0)
    assert get_response_value(thermostat, state, status, generation) == 0


async def test_three_fan_capture_targets_do_not_advertise_extra_thermostats(
    hass, entry, coordinator, stove
):
    """Do not infer adjustable extra thermostats from reported default temperatures alone."""
    # 1. Original three-fan captures report 20 for extra targets but configure only target 1.
    stove.Model.model_name = "Air Stove - 3 Fan"
    stove.Status.set_amb2 = 20
    stove.Status.set_amb3 = 20
    assert not hasattr(stove.State, "set_amb2")
    assert not hasattr(stove.State, "set_amb3")

    # 2. Discover climate using the existing enabled model descriptors.
    module = importlib.import_module("custom_components.maestro_mcz.climate")
    add_entities = Mock()
    await module.async_setup_entry(hass, entry, add_entities)
    climates = add_entities.call_args.args[0]
    extra_targets = [
        item
        for item in feature_bindings.supported_room_thermostats
        if item.sensor_get_name in {"set_amb2", "set_amb3"}
    ]
    matching_extra_targets = stove.match_supported(extra_targets)

    # 3. The configured thermostat remains target 1; reported values are not capabilities.
    assert len(climates) == 1
    assert climates[0].native_target_temperature == stove.Status.set_amb1
    assert climates[0].native_target_temperature != stove.Status.set_amb2
    assert matching_extra_targets is None


@pytest.mark.parametrize(
    "fan_value,silent_enabled,available",
    [("auto", False, True), (1, True, False)],
    ids=["reported-auto", "whole-stove-silent"],
)
async def test_original_m1_hydro_boiler_descriptor_routes_room_fan(
    hass,
    entry,
    coordinator,
    stove,
    configuration,
    controller,
    fan_value,
    silent_enabled,
    available,
):
    """Use the captured older boiler fan descriptor without inventing mode or ping metadata."""
    # 1. Both original older hydro models have this descriptor and no populated stove ping.
    stove.Model.model_name = "Hydro Stove - 1 Fan"
    stove.Status.sm_vs_bootloader = "1.3"
    stove.Status.mod_lav_att = None
    stove.State.mode = None
    stove.Status.set_vent_v1 = fan_value
    stove.Status.silent_enabled = silent_enabled
    stove.Model.model_configurations = [
        ModelConfiguration(
            {
                "ConfigurationName": "BOILER",
                "ConfigurationId": "captured-boiler-test",
                "Timed": False,
                "Limitations": None,
                "Configurations": [
                    configuration(
                        "m1_set_vent_v1",
                        Enabled=True,
                        Min="0",
                        Max="5",
                        Variants=["auto", "silent"],
                        Mappings={"auto": 6, "silent": -1},
                    )
                ],
            }
        )
    ]

    # 2. Discover the fixed fan from its actual sensor and group, not inferred generation.
    module = importlib.import_module("custom_components.maestro_mcz.fan")
    add_entities = Mock()
    coordinator.reconcile_features()
    await module.async_setup_entry(hass, entry, add_entities)
    fans = add_entities.call_args.args[0]
    assert stove.model_generation is binding_types.StoveGeneration.M2_PLUS
    assert len(fans) == 1
    room_fan = fans[0]

    # 3. Preserve advertised bounds/presets, and respect the separate whole-stove silent flag.
    advertised_control = matched_fan_control(stove, "BOILER", "m1_set_vent_v1")
    assert advertised_control.sensor_name == "m1_set_vent_v1"
    assert room_fan.translation_key == "room_fan"
    assert room_fan.speed_count == 5
    assert room_fan.preset_modes == ["auto", "silent"]
    assert room_fan.available is available
    if available:
        assert room_fan.preset_mode == "auto"
        # 4. Send the advertised preset name through the existing path, not a guessed numeric command.
        await room_fan.async_set_preset_mode("silent")
        command = last_sent_command(controller)
        activation = controller.activate_program_with_commands_for_stove.await_args
        assert command.SensorId == "id-m1_set_vent_v1"
        assert command.Value == "silent"
        assert advertised_control.mappings["silent"] == -1
        assert activation.args[2] == "captured-boiler-test"


@pytest.mark.parametrize("raw", [None, "", "  ", "unknown", "unavailable"])
async def test_missing_current_states_do_not_warn(coordinator, stove, caplog, raw):
    """Keep absent readings quiet instead of asking users to report a missing translation."""
    # 1. A previously reported stove phase is replaced by an absent reading.
    definition = next(
        sensor
        for sensor in feature_bindings.SENSOR_READINGS
        if sensor.feature.key == "current_state"
    )
    stove.State.state = "on"
    item = MczSensorEntity(
        coordinator,
        stove.UniqueCode,
        CloudReading(stove, definition.feature, definition),
        get_entity_description(definition.binding_id),
    )
    stove.State.state = raw
    caplog.clear()

    # 2. Repeated updates keep the original absence value.
    for _ in range(2):
        await coordinator._async_update_data()
        item._handle_coordinator_update_internal()

    # 3. No missing-translation warning is emitted for absence sentinels.
    expected_attributes = {"raw_state": raw} if isinstance(raw, str) else {}
    assert item.native_value == raw
    assert item.extra_state_attributes == expected_attributes
    assert not [
        record
        for record in caplog.records
        if record.message.startswith("Current state")
    ]


@pytest.mark.parametrize(
    "raw",
    [
        "Potenza 6",
        "Start 2 a Caldo",
        "A06 - OSTRUZIONE",
        "prefix A02 - NO FIAMMA",
        "A02-NO FIAMMA",
        "_EVT_2 - NO FIAMMA",
        "A02",
        "A02 - ",
        "A02 - \t ",
        "A02 - Description\nextra",
        "A02 - Description\r",
    ],
)
async def test_unrecognized_or_malformed_states_stay_visible(
    coordinator, stove, caplog, raw
):
    """Keep unknown codes and malformed readings visible so users can report their exact text."""
    # 1. The stove reports an unsupported phase/code or an incomplete alarm message.
    definition = next(
        sensor
        for sensor in feature_bindings.SENSOR_READINGS
        if sensor.feature.key == "current_state"
    )
    item = MczSensorEntity(
        coordinator,
        stove.UniqueCode,
        CloudReading(stove, definition.feature, definition),
        get_entity_description(definition.binding_id),
    )
    stove.State.state = raw
    caplog.clear()

    # 2. Several polls encounter the same unfamiliar detailed state.
    for _ in range(3):
        await coordinator._async_update_data()
        item._handle_coordinator_update_internal()

    # 3. Preserve the text and emit one actionable translation warning.
    assert item.native_value == raw
    assert item.extra_state_attributes == {"raw_state": raw}
    warnings = [
        record
        for record in caplog.records
        if record.message.startswith("Current state")
    ]
    assert len(warnings) == 1
    assert repr(raw) in warnings[0].message


@pytest.mark.parametrize(
    "raw,expected",
    [("dynamic", "auto"), ("power", "turbo"), ("manual", "manual"), (None, None)],
)
def test_sensor_mode_aliases(entities, stove, raw, expected):
    """Translate cloud mode names to familiar HA names without inventing a missing mode."""
    # 1. Give the stove the cloud mode chosen by this case.
    item = next(sensor for sensor in entities["sensor"] if sensor._prop == "mode")
    stove.State.mode = raw
    # 2. Refresh the sensor; it should display the corresponding HA mode.
    item._handle_coordinator_update_internal()
    assert item.native_value == expected


@pytest.mark.parametrize("value", [0.0, 17.0])
async def test_number_int_commands_are_converted_and_refreshed(
    entities, controller, coordinator, value
):
    """Send whole-number settings as integers and then request updated readings."""
    # 1. Choose a numeric control whose stove command requires a whole number.
    await entity(entities, "number").async_set_native_value(value)
    # 2. Inspect the command rather than assuming the input's original type was correct.
    activation = controller.activate_program_with_commands_for_stove.await_args
    sent_commands = activation.args[4]
    assert activation.args[2] == "config-Start&Stop"
    assert len(sent_commands) == 1
    command = sent_commands[0]
    assert command.SensorId == "id-rit_usc_standby"
    assert command.Value == int(value)
    assert type(command.Value) is int
    # 3. HA should read back the changed setting.
    coordinator.update_data_after_set.assert_awaited_once()


@pytest.mark.parametrize("value", [17.9, -1, 121, float("nan"), float("inf"), True])
async def test_number_rejects_invalid_direct_requests_without_commands(
    entities, controller, coordinator, value
):
    """Direct entity calls must enforce integer limits without truncation or network traffic."""
    # 1. The ordinary integer number advertises the range zero through 120.
    control = entity(entities, "number")
    assert control.native_min_value == 0
    assert control.native_max_value == 120

    # 2. Invalid semantic inputs are rejected through the normal HA command error path.
    with pytest.raises(ServiceValidationError):
        await control.async_set_native_value(value)

    # 3. Neither a command nor a post-command refresh hides the rejected request.
    controller.activate_program_with_commands_for_stove.assert_not_awaited()
    coordinator.update_data_after_set.assert_not_awaited()


@pytest.fixture(params=["M1", "M2"])
def hydro_hysteresis_stove(stove, configuration, request):
    """Identify each HYDRO generation using its real model command metadata."""
    stove.Model.model_name = "Synthetic Hydro Stove"
    if request.param == "M1":
        stove.Model.model_configurations.append(
            ModelConfiguration(
                {
                    "ConfigurationName": "PING STOVE",
                    "ConfigurationId": "m1-ping",
                    "Timed": False,
                    "Limitations": None,
                    "Configurations": [configuration("m1_cod_for_spe_mqtt")],
                }
            )
        )
    return stove


@pytest.mark.parametrize(
    "translation_prefix,suffix,m2_group",
    [
        ("buffer", "puffer", "RA_puffer"),
        ("heating_water", "cald", "Set isteresi caldaia"),
        ("domestic_hot_water", "boiler", "RA_Boiler"),
    ],
)
@pytest.mark.parametrize(
    "direction,reading,maximum,expected_state",
    [
        ("neg", 15, 20, "15"),
        ("pos", 0, 10, "0"),
        ("pos", 6.0, 10, "6"),
        ("pos", 6.5, 10, "6.5"),
    ],
)
@pytest.mark.parametrize("thermostat", [False, True], ids=["probe", "thermostat"])
async def test_hydro_hysteresis_uses_advertised_number_controls(
    hass,
    entry,
    coordinator,
    hydro_hysteresis_stove,
    controller,
    configuration,
    translation_prefix,
    suffix,
    m2_group,
    direction,
    reading,
    maximum,
    expected_state,
    thermostat,
):
    """Keep supported HYDRO temperature margins within the model's limits."""
    # 1. The HYDRO installation configuration supports this temperature setting.
    stove = hydro_hysteresis_stove
    is_m1 = stove.model_generation is binding_types.StoveGeneration.M1
    prefix = "m1_" if is_m1 else ""
    group = "temp_avanzate" if is_m1 else m2_group
    if prefix:
        stove.State.conf_imp = -1
        stove.State.ingr_ntc2 = int(thermostat)
        stove.State.ingr_ntc3 = int(thermostat)
    else:
        stove.State.conf_imp = {
            "puffer": 5 if thermostat else 6,
            "boiler": 3 if thermostat else 4,
            "cald": 1,
        }[suffix]
    field = f"ist_{direction}_{suffix}"
    command_name = f"{prefix}{field}"
    stove.Model.model_configurations.append(
        ModelConfiguration(
            {
                "ConfigurationName": group,
                "ConfigurationId": "water-margins",
                "Timed": False,
                "Limitations": None,
                "Configurations": [
                    configuration(command_name, "double", Min="0", Max=str(maximum))
                ],
            }
        )
    )
    setattr(stove.Status, field, reading)
    setattr(stove.State, field, 99)  # Existing hysteresis numbers read Status.
    start_stop_group = next(
        group
        for group in stove.Model.model_configurations
        if group.configuration_name == "Start&Stop"
    )
    start_stop_group.configurations.append(
        Configuration(configuration(f"{prefix}ist_eco_{direction}_amb", "double"))
    )

    # 2. Use normal number discovery, keeping unavailable sibling controls absent.
    platform = importlib.import_module("custom_components.maestro_mcz.number")
    added = Mock()
    coordinator.reconcile_features()
    await platform.async_setup_entry(hass, entry, added)
    controls = [
        item
        for item in added.call_args.args[0]
        if item.translation_key
        in {
            f"{translation_prefix}_negative_hysteresis",
            f"{translation_prefix}_positive_hysteresis",
        }
    ]
    assert len(controls) == 1
    control = controls[0]
    assert control.unique_id == f"{stove.UniqueCode}-{field}"
    assert control.native_value == reading
    assert control.native_min_value == 0
    assert control.native_max_value == maximum
    expected_step = 1 if prefix else 0.1
    assert control.native_step == expected_step
    assert control.mode == NumberMode.AUTO
    assert control.native_unit_of_measurement == UnitOfTemperature.CELSIUS
    component = EntityComponent(logging.getLogger(__name__), "number", hass)
    await component.async_add_entities([control])
    published = hass.states.get(control.entity_id)
    assert published.state == expected_state
    assert published.attributes["step"] == expected_step
    assert published.attributes["mode"] == NumberMode.AUTO
    assert published.attributes["min"] == 0
    assert published.attributes["max"] == maximum
    direction_name = "negative" if direction == "neg" else "positive"
    start_stop = next(
        item
        for item in added.call_args.args[0]
        if item.translation_key == f"start_stop_{direction_name}_hysteresis"
    )
    assert start_stop.native_step == 1
    assert start_stop.mode == NumberMode.AUTO

    # 3. Fractional writes retain their value and use the advertised command addresses.
    await control.async_set_native_value(4.5)
    activation = controller.activate_program_with_commands_for_stove.await_args
    assert activation.args[2] == "water-margins"
    command = last_sent_command(controller)
    assert command.SensorId == f"id-{command_name}"
    assert command.Value == 4.5
    coordinator.update_data_after_set.assert_awaited_once()

    # 4. A changed HYDRO installation configuration withdraws this setting safely.
    controller.activate_program_with_commands_for_stove.reset_mock()
    coordinator.update_data_after_set.reset_mock()
    if not prefix:
        stove.State.conf_imp = 255
    elif suffix == "puffer":
        stove.State.ingr_ntc2 = 255
    elif suffix == "boiler":
        stove.State.ingr_ntc3 = 255
    else:
        stove.Model.model_name = "Synthetic Air Stove"
    with pytest.raises(ServiceValidationError) as raised:
        await control.async_set_native_value(4.5)
    assert raised.value.translation_key == "feature_unavailable"
    control._handle_coordinator_update()
    assert not control.available
    assert control.native_value is None
    assert hass.states.get(control.entity_id).state == STATE_UNAVAILABLE
    assert start_stop.available
    controller.activate_program_with_commands_for_stove.assert_not_awaited()
    coordinator.update_data_after_set.assert_not_awaited()
    added.reset_mock()
    coordinator.reconcile_features()
    await platform.async_setup_entry(hass, entry, added)
    assert control.unique_id not in {item.unique_id for item in added.call_args.args[0]}


@pytest.mark.parametrize(
    "buffer_input,storage_input,layout,expected_m1,expected_m2",
    [
        (0, 255, 6, {"cald", "puffer"}, {"cald", "puffer"}),
        (1, 255, 5, {"cald", "puffer"}, {"cald", "puffer"}),
        (255, 0, 4, {"cald", "boiler"}, {"cald", "boiler"}),
        (255, 1, 3, {"cald", "boiler"}, {"cald", "boiler"}),
        (255, 255, 1, {"cald"}, {"cald"}),
        (255, 255, 2, {"cald"}, {"cald"}),
        (255, 255, 255, {"cald"}, set()),
        (None, None, None, {"cald"}, set()),
    ],
    ids=[
        "buffer-probe",
        "buffer-thermostat",
        "storage-probe",
        "storage-thermostat",
        "heating-only",
        "instantaneous-water-not-storage",
        "disconnected-inputs-or-invalid-layout",
        "missing-inputs-or-layout",
    ],
)
@pytest.mark.parametrize("air_model", [False, True], ids=["hydro", "air"])
async def test_hydro_hysteresis_discovery_follows_installation_configuration(
    hass,
    entry,
    coordinator,
    hydro_hysteresis_stove,
    configuration,
    buffer_input,
    storage_input,
    layout,
    expected_m1,
    expected_m2,
    air_model,
):
    """Use the HYDRO installation configuration, not advertised commands alone."""
    # 1. Advertise all water-temperature margins, regardless of the installation.
    stove = hydro_hysteresis_stove
    is_m1 = stove.model_generation is binding_types.StoveGeneration.M1
    prefix = "m1_" if is_m1 else ""
    groups = {
        "cald": "temp_avanzate" if is_m1 else "Set isteresi caldaia",
        "boiler": "temp_avanzate" if is_m1 else "RA_Boiler",
        "puffer": "temp_avanzate" if is_m1 else "RA_puffer",
    }
    controls_by_group = {}
    for suffix, group in groups.items():
        controls_by_group.setdefault(group, []).extend(
            configuration(f"{prefix}ist_{direction}_{suffix}", "double")
            for direction in ("neg", "pos")
        )
    for group, controls in controls_by_group.items():
        stove.Model.model_configurations.append(
            ModelConfiguration(
                {
                    "ConfigurationName": group,
                    "ConfigurationId": f"margins-{group}",
                    "Timed": False,
                    "Limitations": None,
                    "Configurations": controls,
                }
            )
        )
    stove.State.ingr_ntc2 = buffer_input
    stove.State.ingr_ntc3 = storage_input
    stove.State.conf_imp = layout
    if air_model:
        stove.Model.model_name = "Synthetic Air Stove"

    # 2. Discover numbers through the normal platform setup.
    platform = importlib.import_module("custom_components.maestro_mcz.number")
    added = Mock()
    coordinator.reconcile_features()
    await platform.async_setup_entry(hass, entry, added)
    actual_fields = {
        item._prop
        for item in added.call_args.args[0]
        if item._prop.endswith(("_cald", "_boiler", "_puffer"))
    }

    # 3. Tank thermostats retain settings; absent tanks and AIR models do not.
    expected_water_controls = expected_m1 if is_m1 else expected_m2
    if air_model:
        expected_water_controls = set()
    expected_fields = {
        f"ist_{direction}_{suffix}"
        for suffix in expected_water_controls
        for direction in ("neg", "pos")
    }
    assert actual_fields == expected_fields


@pytest.mark.parametrize(
    "suffix",
    ["puffer", "cald", "boiler"],
    ids=["buffer", "heating-water", "domestic-hot-water"],
)
async def test_hydro_hysteresis_is_absent_without_advertised_commands(
    hass,
    entry,
    coordinator,
    hydro_hysteresis_stove,
    suffix,
):
    """Do not create adjustable water margins merely because readings are present."""
    # 1. Cached readings alone do not advertise a writable setting.
    hydro_hysteresis_stove.State.ingr_ntc2 = 0
    hydro_hysteresis_stove.State.ingr_ntc3 = 0
    hydro_hysteresis_stove.State.conf_imp = {
        "puffer": 6,
        "cald": 1,
        "boiler": 4,
    }[suffix]
    setattr(hydro_hysteresis_stove.Status, f"ist_neg_{suffix}", 15)
    setattr(hydro_hysteresis_stove.Status, f"ist_pos_{suffix}", 0)
    # 2. Normal discovery has no matching water hysteresis command.
    platform = importlib.import_module("custom_components.maestro_mcz.number")
    added = Mock()
    await platform.async_setup_entry(hass, entry, added)
    controls = [
        item
        for item in added.call_args.args[0]
        if item.translation_key
        in {
            "buffer_negative_hysteresis",
            "buffer_positive_hysteresis",
            "heating_water_negative_hysteresis",
            "heating_water_positive_hysteresis",
            "domestic_hot_water_negative_hysteresis",
            "domestic_hot_water_positive_hysteresis",
        }
    ]
    # 3. Keep both controls absent instead of guessing command addresses.
    assert controls == []


async def test_number_double_command_and_bounds(entities, controller, stove):
    """Preserve fractional settings and show the model's allowed adjustment range."""
    # 1. Describe this number control as accepting fractional values.
    item = entity(entities, "number")
    control = next(
        control
        for control in stove._model_features.numbers
        if control.binding.feature == item._feature.definition
    )
    control.command.configuration.type = "double"
    assert item.native_min_value == 0
    assert item.native_max_value == 120
    assert item.native_step == 1
    assert item.mode == NumberMode.AUTO
    # 2. Enter a fractional value; it must not be rounded to a whole number.
    await item.async_set_native_value(17.5)
    command = last_sent_command(controller)
    assert command.Value == 17.5


@pytest.mark.parametrize(
    "sensor_name",
    ["m1_temp_min_circ_on", "temp_min_circ_on"],
    ids=["older", "newer"],
)
@pytest.mark.parametrize(
    "status_payload,state_value,expected",
    [
        (None, 45, None),
        ({}, 45, None),
        ({"temp_min_circ_on": None}, 45, None),
        ({"temp_min_circ_on": 55}, 45, 55),
        ({"temp_min_circ_on": 0}, 45, 0),
        ({}, 0, None),
        ({}, None, None),
        (None, None, None),
    ],
    ids=[
        "missing-status",
        "missing-status-reading",
        "null-status-reading",
        "status-priority",
        "zero-status-priority",
        "zero-state-does-not-substitute",
        "neither-reading",
        "neither-response-reading",
    ],
)
async def test_pump_activation_temperature_readback(
    hass,
    entry,
    coordinator,
    stove,
    configuration,
    sensor_name,
    status_payload,
    state_value,
    expected,
):
    """Read each generation's pump setting from Status and never substitute information data."""
    # 1. The stove exposes its pump threshold as an adjustable number.
    expected_generation = binding_types.StoveGeneration.M2_PLUS
    if sensor_name == "m1_temp_min_circ_on":
        expected_generation = binding_types.StoveGeneration.M1
        ping = next(
            group
            for group in stove.Model.model_configurations
            if group.configuration_name == "cod_for_spe_mqtt"
        )
        ping.configuration_name = "PING STOVE"
        ping.configurations[0].sensor_name = "m1_cod_for_spe_mqtt"
    stove.Status.temp_min_circ_on = 60
    stove.Model.model_configurations.append(
        ModelConfiguration(
            {
                "ConfigurationName": "temp_avanzate",
                "ConfigurationId": "config-pump-temperature",
                "Timed": False,
                "Limitations": None,
                "Configurations": [configuration(sensor_name, Min="0", Max="80")],
            }
        )
    )
    module = importlib.import_module("custom_components.maestro_mcz.number")
    add_entities = Mock()
    coordinator.reconcile_features()
    await module.async_setup_entry(hass, entry, add_entities)
    discovered_numbers = add_entities.call_args.args[0]
    pump_temperature = next(
        number for number in discovered_numbers if number._prop == "temp_min_circ_on"
    )
    assert stove.model_generation is expected_generation
    assert pump_temperature.native_value == 60
    # 2. Parse the cloud readings and refresh the displayed pump threshold.
    stove._cloud_provider._status = (
        Status(status_payload) if status_payload is not None else None
    )
    stove._cloud_provider._state = State({"temp_min_circ_on": state_value})
    pump_temperature._handle_coordinator_update_internal()
    # 3. Keep a genuine Status zero, but clear a missing current reading.
    assert pump_temperature.native_value == expected
    # 4. Even an old saved State reading must not restore the unsupported fallback.
    stove._cloud_provider._state = State({"temp_min_circ_on": state_value}, True)
    pump_temperature._handle_coordinator_update_internal()
    assert pump_temperature.native_value == expected


@pytest.mark.parametrize("enabled", [False, True])
async def test_switch_commands_are_boolean(entities, controller, coordinator, enabled):
    """Send a real yes/no switch value so the stove cannot confuse it with another command."""
    # 1. Select the switch and perform the on or off action chosen by this case.
    item = entity(entities, "switch")
    if enabled:
        await item.async_turn_on()
    else:
        await item.async_turn_off()
    # 2. The command keeps both its correct sensor ID and boolean value.
    command = last_sent_command(controller)
    assert command.SensorId == "id-att_eco"
    assert command.Value is enabled
    coordinator.update_data_after_set.assert_awaited_once()


async def test_select_options_round_trip(entities, controller, coordinator, stove):
    """Keep tone values language-independent while sending the correct sound level to the stove."""
    # 1. The tone dropdown starts on its normal setting.
    item = next(
        selector for selector in entities["select"] if selector._prop == "toni_buzz"
    )
    assert item.options == ["normal", "high"]
    assert item.current_option == "normal"
    # 2. Choosing the high setting sends value 2 and requests an updated reading.
    await item.async_select_option("high")
    command = last_sent_command(controller)
    assert command.SensorId == "id-toni_buzz"
    assert command.Value == 2
    coordinator.update_data_after_set.assert_awaited_once()
    # 3. Reading value 2 back preserves the language-independent high option.
    stove.Status.toni_buzz = 2
    item._handle_coordinator_update_internal()
    assert item.current_option == "high"


async def test_manual_power_selector_is_numeric(entities, controller):
    """Keep recognizable power choices and send the selected power level as a number."""
    # 1. The stove supports five power levels and currently reports level three.
    item = next(
        selector for selector in entities["select"] if selector._prop == "set_pot_man"
    )
    assert item.options == ["1", "2", "3", "4", "5"]
    assert item.current_option == "3"
    # 2. Selecting the text label "5" sends numeric power level 5.
    await item.async_select_option("5")
    command = last_sent_command(controller)
    # 3. The stove receives a number and the control points to its frontend icons.
    assert command.Value == 5
    assert item.translation_key == "manual_power"
    assert item.icon is None


@pytest.mark.parametrize("kind,value", [("boolean", True), ("int", 7)])
async def test_alarm_button_commands(
    entities, controller, stove, configuration, kind, value
):
    """Reset alarms using the value type the model expects, rather than a guessed button value."""
    # 1. Describe an alarm-reset button with either a boolean or integer command.
    item = entity(entities, "button", MczButtonEntity)
    reset_description = configuration(
        "reset", kind, Variants=["reset"], Mappings={"reset": 7}
    )
    reset_sensor = Configuration(reset_description)
    reset_configuration = SensorConfiguration(reset_sensor, "reset-config")
    binding = next(
        control.binding
        for control in stove._model_features.actions
        if control.binding.feature == item._action.definition
    )
    item._action = CloudAction(stove, binding, reset_configuration)
    # 2. Press the button and inspect the command sent to the stove.
    await item.async_press()
    command = last_sent_command(controller)
    assert command.SensorId == "id-reset"
    assert command.Value == value
    assert type(command.Value) is type(value)


@pytest.mark.parametrize("kind", ["int", "string"])
async def test_unknown_action_encodings_are_not_writable(
    stove, coordinator, controller, configuration, kind
):
    """Do not offer or report a successful action when its command value is unknown."""
    # 1. The model describes a command, but not a usable reset value.
    binding = feature_bindings.supported_actions[0]
    command = SensorConfiguration(
        Configuration(
            configuration("reset", kind, Variants=["other"], Mappings={"other": 7})
        ),
        "reset-config",
    )
    action = CloudAction(stove, binding, command)

    # 2. Discovery omits it, and direct invocation rejects the unsupported action.
    stove.Model.model_configurations = [
        ModelConfiguration(
            {
                "ConfigurationName": binding.sensor_set_config_name,
                "ConfigurationId": "reset-config",
                "Timed": False,
                "Limitations": None,
                "Configurations": [
                    configuration(
                        binding.sensor_set_name or binding.sensor_set_name_m2,
                        kind,
                        Variants=["other"],
                        Mappings={"other": 7},
                    )
                ],
            }
        )
    ]
    coordinator.reconcile_features()
    discovered = list(
        action_features(coordinator, coordinator.stoves[stove.UniqueCode])
    )
    with pytest.raises(FeatureUnavailable):
        await action.invoke()

    # 3. Neither an available control nor a successful command is manufactured.
    assert discovered == []
    assert not action.supported
    assert not action.available
    controller.activate_program_with_commands_for_stove.assert_not_awaited()


async def test_command_failures_do_not_trigger_success_refresh(
    entities, controller, coordinator
):
    """Do not run success-only follow-up work when the stove rejected a setting change."""
    # 1. Make a setting command fail.
    controller.activate_program_with_commands_for_stove.side_effect = RuntimeError(
        "command failed"
    )
    # 2. Attempt the change; the error must reach the caller.
    with pytest.raises(RuntimeError, match="command failed"):
        await entity(entities, "number").async_set_native_value(20)
    # 3. A success refresh must not disguise the failed command.
    coordinator.update_data_after_set.assert_not_awaited()


@pytest.mark.parametrize(
    "platform,action,arguments",
    [
        ("climate", "async_set_temperature", {"temperature": 23}),
        ("climate", "async_set_hvac_mode", {"hvac_mode": HVACMode.OFF}),
        ("climate", "async_set_preset_mode", {"preset_mode": "auto"}),
        ("fan", "async_turn_on", {}),
        ("fan", "async_turn_off", {}),
        ("fan", "async_set_percentage", {"percentage": 40}),
        ("fan", "async_set_preset_mode", {"preset_mode": "auto"}),
        ("number", "async_set_native_value", {"value": 20}),
        ("switch", "async_turn_on", {}),
        ("switch", "async_turn_off", {}),
        ("select", "async_select_option", {"option": "high"}),
        ("button", "async_press", {}),
        (
            "datetime",
            "async_set_value",
            {
                "value": datetime(2026, 12, 31, 23, 58, tzinfo=UTC),
            },
        ),
    ],
)
@pytest.mark.parametrize(
    "failure_type", [MaestroAuthenticationException, MaestroConnectionException]
)
async def test_user_commands_report_terminal_ha_errors(
    entities,
    controller,
    coordinator,
    entry,
    stove,
    platform,
    action,
    arguments,
    failure_type,
):
    """Explain failed controls in HA and request a new password only for rejected credentials."""
    # 1. Select a usable control whose controller has already reported final failure.
    item = entity(entities, platform)
    if platform == "button":
        item = entity(entities, platform, MczButtonEntity)
    if platform == "select":
        item = next(
            control for control in entities[platform] if control._prop == "toni_buzz"
        )
    if platform == "fan" and action == "async_set_preset_mode":
        fan_configuration = matched_fan_control(stove)
        fan_configuration.variants = ["auto"]
        fan_configuration.mappings = {"auto": 6}
        item._handle_coordinator_update_internal()
    failure = failure_type("service unavailable")
    command = controller.activate_program_with_commands_for_stove
    command.side_effect = failure

    # 2. Try the setting as a user would, without launching a real sign-in flow.
    with (
        patch.object(type(entry), "async_start_reauth") as start_reauth,
        pytest.raises(HomeAssistantError) as raised,
    ):
        await getattr(item, action)(**arguments)

    # 3. Platforms translate the final failure without adding retries or a success refresh.
    reported_error = raised.value
    assert reported_error.__cause__ is failure
    assert reported_error.translation_domain == "maestro_mcz"
    if failure_type is MaestroAuthenticationException:
        assert reported_error.translation_key == "command_invalid_auth"
        start_reauth.assert_called_once_with(coordinator.hass)
    else:
        assert reported_error.translation_key == "command_cannot_connect"
        assert reported_error.translation_placeholders == {
            "error": "service unavailable"
        }
        start_reauth.assert_not_called()
    command.assert_awaited_once()
    coordinator.update_data_after_set.assert_not_awaited()


@pytest.mark.parametrize(
    "generation,state,phase,mode,action",
    [
        (1, -1, None, HVACMode.OFF, HVACAction.OFF),
        (1, 0, None, HVACMode.OFF, HVACAction.OFF),
        (1, 1, None, HVACMode.OFF, HVACAction.IDLE),
        (1, 3, None, HVACMode.HEAT, HVACAction.PREHEATING),
        (1, 40, None, HVACMode.OFF, HVACAction.IDLE),
        (1, 41, None, HVACMode.OFF, HVACAction.IDLE),
        (1, 46, None, HVACMode.HEAT, HVACAction.IDLE),
        (1, 51, None, HVACMode.OFF, HVACAction.OFF),
        (1, 9, None, HVACMode.HEAT, HVACAction.HEATING),
        (2, -1, None, HVACMode.OFF, HVACAction.OFF),
        (2, 0, None, HVACMode.OFF, HVACAction.OFF),
        (2, 1, "turning-off", HVACMode.OFF, HVACAction.IDLE),
        (2, 1, None, HVACMode.OFF, HVACAction.OFF),
        (2, 2, "turning-off", HVACMode.HEAT, HVACAction.IDLE),
        (2, 2, None, HVACMode.HEAT, HVACAction.IDLE),
        (2, 3, "turning-on", HVACMode.HEAT, HVACAction.PREHEATING),
        (2, 3, "working", HVACMode.HEAT, HVACAction.HEATING),
        (2, 99, None, HVACMode.HEAT, HVACAction.HEATING),
        (3, 3, "working", HVACMode.HEAT, HVACAction.HEATING),
        (2, None, None, HVACMode.OFF, HVACAction.OFF),
    ],
)
def test_climate_generation_state_machine(
    entities, stove, generation, state, phase, mode, action
):
    """Show the correct heating activity for each model, avoiding misleading on/off indications."""
    # 1. Describe the model's ping protocol and reported operating state.
    item = entity(entities, "climate")
    stove.Model.model_name = f"M{generation} example"
    if generation == 1:
        ping_group = stove.find_group("cod_for_spe_mqtt")
        ping_group.configuration_name = "PING STOVE"
        ping_sensor = ping_group.configurations[0]
        ping_sensor.sensor_name = "m1_cod_for_spe_mqtt"
        ping_sensor.mappings = {"C|RecuperoParametri": 0, "C|RecuperoInfo": 1}
    stove.Status.stato_stufa = state
    stove.Status.fase_op = phase
    # 2. Translate that report into HA's heating mode and current activity.
    item._handle_coordinator_update_internal()
    # 3. Both the requested mode and actual activity must match the scenario.
    assert item.hvac_mode == mode
    assert item.hvac_action == action


def test_climate_uses_default_generation_without_ping_controls(entities, stove):
    """Continue interpreting newer-model readings when no identifying controls are available."""
    # 1. A previously recognized stove now exposes an unfamiliar control layout.
    item = entity(entities, "climate")
    assert item.hvac_action == HVACAction.HEATING
    stove.Model.model_configurations.clear()

    # 2. Process the same readings using the default generation.
    item._handle_coordinator_update_internal()

    # 3. Missing ping information still uses the M2+ heating interpretation.
    assert stove.model_generation is binding_types.StoveGeneration.M2_PLUS
    assert item.hvac_mode == HVACMode.HEAT
    assert item.hvac_action == HVACAction.HEATING


async def test_climate_targets_presets_and_toggle_guard(
    entities, controller, coordinator, stove
):
    """Respect existing heating state and send only valid changes to temperature and mode."""
    # 1. Check the initial temperatures, available modes, and allowed range.
    item = entity(entities, "climate")
    assert item.native_current_temperature == 20.5
    assert item.native_target_temperature == 22
    assert item.hvac_modes == [HVACMode.OFF, HVACMode.HEAT]
    assert item.preset_modes == ["manual", "auto", "comfort"]
    assert item.min_temp == 5
    assert item.max_temp == 35
    # 2. Asking an already-heating stove to heat must not toggle its power.
    await item.async_set_hvac_mode(HVACMode.HEAT)
    controller.activate_program_with_commands_for_stove.assert_not_awaited()
    await item.async_set_hvac_mode(HVACMode.OFF)
    command = last_sent_command(controller)
    assert command.SensorId == "id-com_on_off"
    assert command.Value is True
    # 3. Temperature and preset changes send their correct stove values.
    await item.async_set_temperature(temperature=23.5)
    assert last_sent_command(controller).Value == 23.5
    await item.async_set_preset_mode("auto")
    assert last_sent_command(controller).Value == 1
    # 4. Ignore an unknown preset; translate a returned cloud mode back to Auto.
    previous_command_count = (
        controller.activate_program_with_commands_for_stove.await_count
    )
    await item.async_set_preset_mode("invalid")
    assert (
        controller.activate_program_with_commands_for_stove.await_count
        == previous_command_count
    )
    stove.State.mode = "dynamic"
    stove.Status.mod_lav_att = "dynamic"
    item._handle_coordinator_update_internal()
    assert item.preset_mode == "auto"


@pytest.mark.parametrize(
    "bootloader,legacy",
    [
        ("1.2", True),
        ("1.2.9", True),
        ("1.3", False),
        ("1.10", False),
        ("2.0", False),
        (None, False),
        ("", False),
        ("unknown", False),
        ("1", False),
        ("1.2beta", False),
    ],
)
async def test_m1_mode_commands_follow_bootloader(
    m1_mode_stove, coordinator, controller, bootloader, legacy, caplog
):
    """Use confirmed firmware for preset commands and defer them when compatibility is unknown."""
    # 1. Standard and older controls exist, and the cloud advertises five modes.
    stove = m1_mode_stove
    stove.Status.sm_vs_bootloader = bootloader

    # 2. Create the heating control and switch in both directions.
    feature = cloud_climate(stove)
    item = MczClimateEntity(
        coordinator, stove.UniqueCode, feature, CLIMATE_PRESENTATION
    )
    if bootloader in (None, "", "unknown", "1", "1.2beta"):
        # 3. Unknown compatibility preserves heating but must not guess preset commands.
        assert item.preset_modes is None
        assert not item.supported_features & ClimateEntityFeature.PRESET_MODE
        assert feature.capabilities.power_control
        assert feature.capabilities.target_temperature_range == (5, 35)
        assert not await feature.set_preset("auto")
        controller.activate_program_with_commands_for_stove.assert_not_awaited()
        assert "preset controls are deferred" in caplog.text
        return
    assert item.supported_features & ClimateEntityFeature.PRESET_MODE
    assert item.preset_modes == ["manual", "auto", "comfort", "overnight", "turbo"]
    if legacy:
        expected_sensor = "id-m1_automode"
        expected_configuration = "legacy-mode-config"
        expected_values = [True, False]
    else:
        expected_sensor = "id-m1_mod_lav_att"
        expected_configuration = "config-set_mod"
        expected_values = [1, 0]
    for preset, expected_value in zip(("auto", "manual"), expected_values, strict=True):
        await item.async_set_preset_mode(preset)

        # 3. Send the correct sensor, group and exact value type to the cloud.
        command = last_sent_command(controller)
        assert command.SensorId == expected_sensor
        assert command.Value == expected_value
        assert type(command.Value) is type(expected_value)
        activation = controller.activate_program_with_commands_for_stove.await_args
        assert activation.args[2] == expected_configuration
    for preset, reported_mode, standard_value, legacy_value in (
        ("comfort", "comfort", 2, 13),
        ("overnight", "overnight", 3, 12),
        ("turbo", "power", 4, 14),
    ):
        await item.async_set_preset_mode(preset)
        command = last_sent_command(controller)
        assert command.SensorId == "id-m1_mod_lav_att"
        expected_value = legacy_value if legacy else standard_value
        assert command.Value == expected_value
        assert type(command.Value) is int
        activation = controller.activate_program_with_commands_for_stove.await_args
        expected_configuration = "legacy-recipe-config" if legacy else "config-set_mod"
        assert activation.args[2] == expected_configuration
        stove.State.mode = reported_mode
        stove.Status.mod_lav_att = reported_mode
        item._handle_coordinator_update_internal()
        assert item.preset_mode == preset
        assert stove.State.mode == reported_mode
    assert coordinator.update_data_after_set.await_count == 5


async def test_legacy_mode_switch_preserves_mode_based_fans(
    hass, entry, m1_mode_stove, coordinator, controller
):
    """Keep fan commands attached to the reported mode when an older stove switches to automatic."""
    # 1. An older stove starts in manual mode with its ordinary M1 fan controls.
    stove = m1_mode_stove
    climate_module = importlib.import_module("custom_components.maestro_mcz.climate")
    fan_module = importlib.import_module("custom_components.maestro_mcz.fan")
    added_climates = Mock()
    added_fans = Mock()
    await climate_module.async_setup_entry(hass, entry, added_climates)
    await fan_module.async_setup_entry(hass, entry, added_fans)
    climate = added_climates.call_args.args[0][0]
    fan = added_fans.call_args.args[0][0]
    await fan.async_set_percentage(50)
    manual_activation = controller.activate_program_with_commands_for_stove.await_args
    assert manual_activation.args[2] == "config-Manuale"

    # 2. Switch the stove to auto; its next report still calls that mode dynamic.
    await climate.async_set_preset_mode("auto")
    assert last_sent_command(controller).Value is True
    stove.State.mode = "dynamic"
    stove.Status.mod_lav_att = "dynamic"
    climate._handle_coordinator_update_internal()
    fan._handle_coordinator_update_internal()
    await fan.async_set_percentage(50)

    # 3. Display Auto without changing the raw mode or the numeric fan command.
    assert climate.preset_mode == "auto"
    assert stove.State.mode == "dynamic"
    assert fan.available is True
    dynamic_activation = controller.activate_program_with_commands_for_stove.await_args
    assert dynamic_activation.args[2] == "config-Auto"
    command = last_sent_command(controller)
    assert command.SensorId == "id-m1_set_vent_v1"
    assert command.Value == 3
    assert type(command.Value) is int


@pytest.mark.parametrize(
    "legacy_problem",
    ["missing", "disabled", "wrong_type", "missing_sensor_id", "missing_group_id"],
)
async def test_legacy_mode_without_valid_command_keeps_standard_commands(
    m1_mode_stove, coordinator, controller, caplog, legacy_problem
):
    """Keep existing controls working when the cloud omits or cannot use the older command."""
    # 1. The cloud still advertises standard modes, but its older command is unusable.
    stove = m1_mode_stove
    legacy_group = stove.find_group("Cambio_mod_2MOD")
    if legacy_problem == "missing":
        stove.Model.model_configurations.remove(legacy_group)
    elif legacy_problem == "disabled":
        legacy_group.configurations[0].enabled = False
    elif legacy_problem == "wrong_type":
        legacy_group.configurations[0].type = "int"
    elif legacy_problem == "missing_sensor_id":
        legacy_group.configurations[0].sensor_id = None
    else:
        legacy_group.configuration_id = None

    # 2. Create the heating control and switch between automatic and manual.
    feature = cloud_climate(stove)
    item = MczClimateEntity(
        coordinator, stove.UniqueCode, feature, CLIMATE_PRESENTATION
    )
    for preset, expected_value in (("auto", 1), ("manual", 0)):
        await item.async_set_preset_mode(preset)

        # 3. Keep all advertised presets and send the standard numeric command.
        command = last_sent_command(controller)
        assert command.SensorId == "id-m1_mod_lav_att"
        assert command.Value == expected_value
        assert type(command.Value) is int
        activation = controller.activate_program_with_commands_for_stove.await_args
        assert activation.args[2] == "config-set_mod"
    assert item.preset_modes == ["manual", "auto", "comfort", "overnight", "turbo"]
    assert item.supported_features & ClimateEntityFeature.PRESET_MODE
    assert "retaining standard mode commands" in caplog.text
    await item.async_set_preset_mode("comfort")
    assert last_sent_command(controller).Value == 13
    recipe_activation = controller.activate_program_with_commands_for_stove.await_args
    assert recipe_activation.args[2] == "legacy-recipe-config"


@pytest.mark.parametrize(
    "recipe_problem",
    [
        "missing",
        "disabled",
        "wrong_type",
        "missing_sensor_id",
        "missing_group_id",
        "missing_mapping",
        "missing_mappings",
        "boolean_mapping",
        "missing_variant",
        "missing_variants",
    ],
)
async def test_legacy_recipe_without_valid_command_keeps_standard_commands(
    m1_mode_stove, coordinator, controller, caplog, recipe_problem
):
    """Keep presets usable when an older stove's alternate preset command cannot be used safely."""
    # 1. The ordinary controls work, but the older recipe control has a problem.
    stove = m1_mode_stove
    recipe_group = stove.find_group("Ricetta Pellet")
    recipe_sensor = recipe_group.configurations[0]
    if recipe_problem == "missing":
        stove.Model.model_configurations.remove(recipe_group)
    elif recipe_problem == "disabled":
        recipe_sensor.enabled = False
    elif recipe_problem == "wrong_type":
        recipe_sensor.type = "boolean"
    elif recipe_problem == "missing_sensor_id":
        recipe_sensor.sensor_id = None
    elif recipe_problem == "missing_group_id":
        recipe_group.configuration_id = None
    elif recipe_problem == "missing_mapping":
        del recipe_sensor.mappings["comfort"]
    elif recipe_problem == "missing_mappings":
        recipe_sensor.mappings = None
    elif recipe_problem == "boolean_mapping":
        recipe_sensor.mappings["comfort"] = True
    elif recipe_problem == "missing_variants":
        recipe_sensor.variants = None
    else:
        recipe_sensor.variants.remove("comfort")

    # 2. Request a preset whose older command is unavailable or invalid.
    feature = cloud_climate(stove)
    item = MczClimateEntity(
        coordinator, stove.UniqueCode, feature, CLIMATE_PRESENTATION
    )
    await item.async_set_preset_mode("comfort")

    # 3. Use its standard command without hiding modes or breaking Manual/Auto.
    command = last_sent_command(controller)
    assert command.SensorId == "id-m1_mod_lav_att"
    assert command.Value == 2
    assert type(command.Value) is int
    activation = controller.activate_program_with_commands_for_stove.await_args
    assert activation.args[2] == "config-set_mod"
    assert item.preset_modes == ["manual", "auto", "comfort", "overnight", "turbo"]
    assert "retaining standard" in caplog.text
    await item.async_set_preset_mode("auto")
    assert last_sent_command(controller).Value is True
    auto_activation = controller.activate_program_with_commands_for_stove.await_args
    assert auto_activation.args[2] == "legacy-mode-config"
    if recipe_problem in ("missing_mapping", "boolean_mapping", "missing_variant"):
        await item.async_set_preset_mode("turbo")
        assert last_sent_command(controller).Value == 14
        turbo_activation = (
            controller.activate_program_with_commands_for_stove.await_args
        )
        assert turbo_activation.args[2] == "legacy-recipe-config"


async def test_legacy_recipe_uses_model_mapping_values(
    m1_mode_stove, coordinator, controller
):
    """Follow the stove's own preset values instead of assuming every older model uses the same numbers."""
    # 1. This model assigns Comfort a different value in its older control.
    stove = m1_mode_stove
    recipe_group = stove.find_group("Ricetta Pellet")
    recipe_group.configurations[0].mappings["comfort"] = 23

    # 2. Create the heating control and choose Comfort.
    feature = cloud_climate(stove)
    item = MczClimateEntity(
        coordinator, stove.UniqueCode, feature, CLIMATE_PRESENTATION
    )
    await item.async_set_preset_mode("comfort")

    # 3. Send this model's value, not a fixed number or the standard mapping.
    command = last_sent_command(controller)
    assert command.SensorId == "id-m1_mod_lav_att"
    assert command.Value == 23
    assert type(command.Value) is int
    activation = controller.activate_program_with_commands_for_stove.await_args
    assert activation.args[2] == "legacy-recipe-config"


@pytest.mark.parametrize("legacy_enabled", [True, False])
async def test_legacy_only_mode_configuration(
    m1_mode_stove, coordinator, controller, legacy_enabled
):
    """Offer two presets only when the cloud's sole mode control is a usable older command."""
    # 1. No standard mode control exists, and the older command may be disabled.
    stove = m1_mode_stove
    stove.Model.model_configurations = [
        group
        for group in stove.Model.model_configurations
        if group.configuration_name != "set_mod"
    ]
    legacy_group = stove.find_group("Cambio_mod_2MOD")
    legacy_group.configurations[0].enabled = legacy_enabled

    # 2. Create the heating control and request each basic mode.
    feature = cloud_climate(stove)
    item = MczClimateEntity(
        coordinator, stove.UniqueCode, feature, CLIMATE_PRESENTATION
    )
    for preset, expected_value in (("auto", True), ("manual", False)):
        await item.async_set_preset_mode(preset)

        # 3. Send boolean values only if the sole command is enabled.
        if legacy_enabled:
            assert item.preset_modes == ["manual", "auto"]
            command = last_sent_command(controller)
            assert command.SensorId == "id-m1_automode"
            assert command.Value is expected_value
            activation = controller.activate_program_with_commands_for_stove.await_args
            assert activation.args[2] == "legacy-mode-config"
        else:
            assert item.preset_modes is None
            assert not item.supported_features & ClimateEntityFeature.PRESET_MODE
            controller.activate_program_with_commands_for_stove.assert_not_awaited()
    previous_command_count = (
        controller.activate_program_with_commands_for_stove.await_count
    )
    await item.async_set_preset_mode("comfort")
    assert (
        controller.activate_program_with_commands_for_stove.await_count
        == previous_command_count
    )


@pytest.mark.parametrize("current,target", [(18.5, 23.5), (0, 0), (None, None)])
def test_climate_temperature_updates_use_core_api(entities, stove, current, target):
    """Keep temperatures fresh in HA, including zero and unknown readings."""
    # 1. Read the initial temperatures before the stove sends a changed report.
    item = entity(entities, "climate")
    assert item.native_current_temperature == 20.5
    assert item.native_target_temperature == 22

    # 2. Refresh the control with the new room temperature and heating target.
    stove.Status.temp_amb_install = current
    stove.Status.set_amb1 = target
    stove.State.temp_amb_install = 10
    stove.State.set_amb1 = 15
    item._handle_coordinator_update_internal()

    # 3. HA must read the new values in Celsius, not cached values or a different unit.
    assert item.native_current_temperature == current
    assert item.native_target_temperature == target
    assert item.native_temperature_unit == UnitOfTemperature.CELSIUS


def test_climate_does_not_override_deprecated_temperature_properties():
    """Let HA handle display units without deprecated temperature overrides."""
    # 1. Inspect only the integration's own members, not Core's compatibility aliases.
    own_members = vars(MczClimateEntity)

    # 2. The integration must not define deprecated properties or store legacy values.
    for property_name in (
        "current_temperature",
        "target_temperature",
        "temperature_unit",
    ):
        assert property_name not in own_members
        assert f"_attr_{property_name}" not in own_members


async def test_climate_integer_power_mapping(stove, controller, configuration):
    """Use the older model's explicit off value rather than the newer boolean power command."""
    # 1. Describe a power control that uses numeric on/off values.
    power_description = configuration(
        "m1_stato_stufa",
        "int",
        Variants=["on", "off"],
        Mappings={"on": 1, "off": 0},
    )
    power_sensor = Configuration(power_description)
    stove.find_group("Spegnimento").configurations[0] = power_sensor
    feature = cloud_climate(stove)
    # 2. Turn heating off; this model expects value 0 on its own sensor.
    assert await feature.set_heating_enabled(False)
    command = last_sent_command(controller)
    assert command.SensorId == "id-m1_stato_stufa"
    assert command.Value == 0
    assert type(command.Value) is int


async def test_climate_without_usable_controls_does_not_send_commands(
    coordinator, stove, controller, monkeypatch
):
    """Avoid guessed commands or success refreshes when climate controls are unusable."""
    # 1. No target or preset is bound, and the power control has an unsupported type.
    power = stove.match_first_supported(feature_bindings.supported_power_settings)
    power[1].configuration.type = "string"
    monkeypatch.setattr(feature_bindings, "supported_room_thermostats", [])
    monkeypatch.setattr(feature_bindings, "supported_climate_modes", [])
    feature = cloud_climate(stove)
    item = MczClimateEntity(
        coordinator, stove.UniqueCode, feature, CLIMATE_PRESENTATION
    )

    # 2. Request each climate action without a usable command binding.
    await item.async_set_hvac_mode(HVACMode.OFF)
    await item.async_set_temperature(temperature=22)
    await item.async_set_preset_mode("auto")

    # 3. Missing capabilities never turn into guessed commands or a success refresh.
    assert not feature.capabilities.power_control
    assert feature.capabilities.target_temperature_range is None
    assert feature.capabilities.presets is None
    controller.activate_program_with_commands_for_stove.assert_not_awaited()
    coordinator.update_data_after_set.assert_not_awaited()


def test_climate_missing_values_clear_state(entities, stove, monkeypatch):
    """Clear missing heating information so old temperatures or modes are not shown as current."""
    # 1. Remove both sources of stove readings.
    item = entity(entities, "climate")
    stove._cloud_provider._state = SimpleNamespace()
    stove._cloud_provider._status = SimpleNamespace()
    # 2. Refresh the control; each missing value should be empty.
    item._handle_coordinator_update_internal()
    assert item.hvac_mode is None
    assert item.hvac_action is None
    assert item.native_target_temperature is None
    assert item.preset_mode is None
    # 3. Without a thermostat binding, no target reading or target control is advertised.
    monkeypatch.setattr(feature_bindings, "supported_room_thermostats", [])
    feature = cloud_climate(stove)
    assert feature is not None
    assert feature.capabilities.target_temperature_range is None
    assert feature.state.target_temperature is None


@pytest.mark.parametrize(
    "value,on,percentage",
    [(0, False, None), (1, True, 20), (3, True, 60), (5, True, 100)],
)
def test_fan_speed_conversion(entities, stove, value, on, percentage):
    """Convert stove fan levels into the on/off state and percentage users see in HA."""
    # 1. Give the stove one of its reported fan speed levels.
    item = entity(entities, "fan")
    stove.Status.set_vent_v1 = value
    # 2. Refresh the fan control and check its readable speed.
    item._handle_coordinator_update_internal()
    assert item.is_on == on
    assert item.percentage == percentage
    assert item.speed_count == 5
    assert item.supported_features & FanEntityFeature.SET_SPEED


@pytest.mark.parametrize("percentage,expected", [(1, 1), (20, 1), (60, 3), (100, 5)])
async def test_fan_percentage_commands(entities, controller, percentage, expected):
    """Convert a requested fan percentage to a supported stove level."""
    # 1. Request the percentage selected by this test case.
    await entity(entities, "fan").async_set_percentage(percentage)
    # 2. The stove receives its numeric speed level, not the raw percentage.
    command = last_sent_command(controller)
    assert command.SensorId == "id-set_vent_v1"
    assert command.Value == expected


async def test_fan_turn_on_off_and_presets(entities, stove, controller):
    """Keep fan on/off, percentage, and preset actions consistent with the stove's controls."""
    # 1. Without a requested speed, turning on selects the maximum level.
    item = entity(entities, "fan")
    await item.async_turn_on()
    assert last_sent_command(controller).Value == 5
    # 2. An explicit percentage changes the level; turning off sends zero.
    await item.async_turn_on(percentage=40)
    assert last_sent_command(controller).Value == 2
    await item.async_turn_off()
    assert last_sent_command(controller).Value == 0
    # 3. Add supported presets; reject an unknown preset without sending anything.
    config = matched_fan_control(stove)
    config.variants = ["auto", "silent"]
    config.mappings = {"auto": 6, "silent": 7}
    item._handle_coordinator_update_internal()
    assert item.preset_modes == ["auto", "silent"]
    await item.async_turn_on(preset_mode="auto")
    assert last_sent_command(controller).Value == "auto"
    previous_command_count = (
        controller.activate_program_with_commands_for_stove.await_count
    )
    with pytest.raises(ServiceValidationError):
        await item.async_set_preset_mode("invalid")
    assert (
        controller.activate_program_with_commands_for_stove.await_count
        == previous_command_count
    )


def test_fan_mode_changes_and_silent_disable_availability(entities, stove):
    """Disable unavailable fan controls when silent mode or the operating mode forbids them."""
    # 1. A manual-mode fan starts available with frontend-managed icons.
    item = entity(entities, "fan")
    assert item.available
    assert item.translation_key == "main_fan"
    assert item.icon is None
    # 2. Silent mode makes manual fan adjustment unavailable.
    stove.Status.silent_enabled = True
    item._handle_coordinator_update_internal()
    assert not item.available
    assert item.icon is None
    # 3. Automatic or unknown operating modes must not invent manual fan controls.
    stove.Status.silent_enabled = False
    stove.State.mode = "auto"
    stove.Status.mod_lav_att = "auto"
    item._handle_coordinator_update_internal()
    assert not item.available
    assert item.speed_count == 0
    stove.State.mode = "unknown"
    stove.Status.mod_lav_att = "unknown"
    item._handle_coordinator_update_internal()
    assert not item.available
    assert item.speed_count == 0
    # 4. Returning to manual mode restores the supported control.
    stove.State.mode = "manual"
    stove.Status.mod_lav_att = "manual"
    item._handle_coordinator_update_internal()
    assert item.available


@pytest.mark.parametrize("mode", [None, "manual", "auto", "unknown"])
async def test_hydro_room_fan_does_not_require_an_operating_mode(
    hydro_fans, hydro_stove, controller, mode
):
    """Keep one hydro room-fan control usable without relying on air-stove presets."""
    # 1. A hydro stove starts without a reported operating mode.
    assert len(hydro_fans) == 1
    room_fan = hydro_fans[0]
    assert room_fan.available is True
    assert room_fan.translation_key == "room_fan"
    assert room_fan.unique_id == "SERIAL-001-set_vent_v1"
    # 2. Change the reported mode without changing the stove's fan controls.
    hydro_stove.State.mode = mode
    hydro_stove.Status.mod_lav_att = mode
    room_fan._handle_coordinator_update_internal()
    # 3. The same boiler-backed fan retains its speeds and fan presets.
    assert room_fan.available is True
    assert room_fan.speed_count == 5
    assert room_fan.preset_modes == ["auto", "silent"]
    assert room_fan.supported_features & FanEntityFeature.SET_SPEED
    assert room_fan.supported_features & FanEntityFeature.PRESET_MODE
    await room_fan.async_set_percentage(40)
    activation = controller.activate_program_with_commands_for_stove.await_args
    assert activation.args[2] == "config-BOILER"
    assert last_sent_command(controller).SensorId == "fan-sensor-BOILER"


async def test_hydro_room_fan_speed_and_power_commands(hydro_fans, controller):
    """Send hydro speed and off requests to the boiler control, not another fan group."""
    # 1. Turning on without a speed requests the highest supported level.
    room_fan = hydro_fans[0]
    await room_fan.async_turn_on()
    on_command = last_sent_command(controller)
    assert on_command.Value == 5
    assert on_command.SensorId == "fan-sensor-BOILER"
    on_activation = controller.activate_program_with_commands_for_stove.await_args
    assert on_activation.args[2] == "config-BOILER"
    # 2. A lower percentage uses the same control and its numeric speed range.
    await room_fan.async_set_percentage(40)
    speed_command = last_sent_command(controller)
    assert speed_command.Value == 2
    assert speed_command.SensorId == "fan-sensor-BOILER"
    speed_activation = controller.activate_program_with_commands_for_stove.await_args
    assert speed_activation.args[2] == "config-BOILER"
    # 3. Turning the room fan off sends zero to that same control.
    await room_fan.async_turn_off()
    off_command = last_sent_command(controller)
    assert off_command.Value == 0
    assert off_command.SensorId == "fan-sensor-BOILER"
    off_activation = controller.activate_program_with_commands_for_stove.await_args
    assert off_activation.args[2] == "config-BOILER"


@pytest.mark.parametrize("preset", ["auto", "silent"])
async def test_hydro_room_fan_preset_commands(
    hydro_fans, controller, coordinator, preset
):
    """Preserve the hydro fan's Auto and Silent options when sending a change."""
    # 1. The stove exposes fan presets even though it has no climate presets.
    room_fan = hydro_fans[0]
    assert room_fan.preset_modes == ["auto", "silent"]
    # 2. Select a supported fan preset.
    await room_fan.async_set_preset_mode(preset)
    # 3. Send the preset through the boiler group and request fresh readings.
    command = last_sent_command(controller)
    assert command.SensorId == "fan-sensor-BOILER"
    assert command.Value == preset
    activation = controller.activate_program_with_commands_for_stove.await_args
    assert activation.args[2] == "config-BOILER"
    coordinator.update_data_after_set.assert_awaited_once()


@pytest.mark.parametrize(
    "value,on,percentage,preset",
    [
        (0, False, None, None),
        (3, True, 60, None),
        (6, True, None, "auto"),
        (-1, True, None, "silent"),
    ],
)
def test_hydro_room_fan_readings(
    hydro_fans, hydro_stove, value, on, percentage, preset
):
    """Display hydro fan levels and special settings without inventing a speed."""
    # 1. The room-fan control is present without an operating mode.
    room_fan = hydro_fans[0]
    # 2. Refresh after the stove reports a new room-fan setting.
    hydro_stove.Status.set_vent_v1 = value
    room_fan._handle_coordinator_update_internal()
    # 3. Auto and Silent are shown as presets, not ordinary speed percentages.
    assert room_fan.is_on is on
    assert room_fan.percentage == percentage
    assert room_fan.preset_mode == preset


@pytest.mark.parametrize("missing_capability", ["group", "sensor", "disabled"])
async def test_hydro_room_fan_requires_enabled_boiler_control(
    hass, entry, coordinator, hydro_stove, missing_capability
):
    """Do not invent a hydro room fan from another group when its boiler control is absent."""
    # 1. Remove or disable the boiler fan while leaving the other groups intact.
    boiler_group = hydro_stove.find_group("BOILER")
    if missing_capability == "group":
        hydro_stove.Model.model_configurations.remove(boiler_group)
    elif missing_capability == "sensor":
        boiler_group.configurations.clear()
    else:
        boiler_group.configurations[0].enabled = False
    # 2. Discover the stove's available fan controls.
    module = importlib.import_module("custom_components.maestro_mcz.fan")
    add_entities = Mock()
    coordinator.reconcile_features()
    await module.async_setup_entry(hass, entry, add_entities)
    # 3. Other hydro groups must not create a guessed fan or lose its presets.
    assert add_entities.call_args.args[0] == []


@pytest.mark.parametrize("boiler_enabled", [True, False])
async def test_hydro_room_fan_shares_one_id_with_mode_based_ventilation(
    hass, entry, coordinator, hydro_stove, configuration, controller, boiler_enabled
):
    """Keep one fan control when boiler and operating-mode groups describe the same fan."""
    # 1. The stove exposes the same room fan through boiler and manual controls.
    boiler_group = hydro_stove.find_group("BOILER")
    boiler_sensor = boiler_group.configurations[0]
    boiler_sensor.enabled = boiler_enabled
    hydro_stove.Model.model_configurations.append(
        ModelConfiguration(
            {
                "ConfigurationName": "Manuale",
                "ConfigurationId": "config-Manuale",
                "Timed": False,
                "Limitations": None,
                "Configurations": [
                    configuration(
                        boiler_sensor.sensor_name,
                        SensorId="fan-sensor-Manuale",
                    )
                ],
            }
        )
    )
    hydro_stove.State.mode = "manual"
    hydro_stove.Status.mod_lav_att = "manual"
    # 2. Discover ventilation and send a speed request through the single control.
    module = importlib.import_module("custom_components.maestro_mcz.fan")
    add_entities = Mock()
    coordinator.reconcile_features()
    await module.async_setup_entry(hass, entry, add_entities)
    discovered_fans = add_entities.call_args.args[0]
    assert len(discovered_fans) == 1
    room_fan = discovered_fans[0]
    await room_fan.async_set_percentage(40)
    # 3. Prefer enabled boiler ventilation; otherwise retain the ordinary air-fan control.
    assert room_fan.unique_id == "SERIAL-001-set_vent_v1"
    expected_translation_key = "room_fan" if boiler_enabled else "main_fan"
    expected_group = "BOILER" if boiler_enabled else "Manuale"
    assert room_fan.translation_key == expected_translation_key
    command = last_sent_command(controller)
    activation = controller.activate_program_with_commands_for_stove.await_args
    assert command.SensorId == f"fan-sensor-{expected_group}"
    assert activation.args[2] == f"config-{expected_group}"
    assert command.Value == 2


def test_hydro_room_fan_becomes_unavailable_when_disabled(hydro_fans, hydro_stove):
    """Respect disabled hydro ventilation even when its fixed control remains discoverable."""
    # 1. The room fan starts enabled and connected.
    room_fan = hydro_fans[0]
    assert room_fan.available is True
    boiler_group = hydro_stove.find_group("BOILER")
    # 2. The stove disables its boiler fan control.
    boiler_group.configurations[0].enabled = False
    room_fan._handle_coordinator_update_internal()
    # 3. Home Assistant no longer offers speed or preset adjustments.
    assert room_fan.available is False
    assert room_fan.speed_count == 0
    assert room_fan.preset_modes is None


def test_date_time_reading_and_invalid_date(entities, stove):
    """Display a valid stove clock but reject impossible dates instead of guessing a date."""
    # 1. The initial stove report contains a valid date and time.
    item = entity(entities, "datetime")
    assert item.native_value == datetime(
        2026, 10, 30, 14, 20, 10, tzinfo=dt_util.DEFAULT_TIME_ZONE
    )
    assert item.weekday == 4
    assert item.am_pm is True
    # 2. Month 13 and month 0 are both invalid; neither should display a clock value.
    stove.Status.mese = 13
    item._handle_coordinator_update_internal()
    assert item.native_value is None
    stove.Status.mese = 0
    item._handle_coordinator_update_internal()
    assert item.native_value is None


@pytest.mark.parametrize(
    "time_zone,year,month,day,hour,weekday",
    [("UTC", 2026, 12, 31, 23, 3), ("Europe/Brussels", 2027, 1, 1, 0, 4)],
)
async def test_date_time_command_batch_and_time_zone(
    entities, controller, coordinator, time_zone, year, month, day, hour, weekday
):
    """Set the stove clock in the user's local time, including dates crossing New Year."""
    # 1. Select UTC or Brussels as HA's local time zone.
    item = entity(entities, "datetime")
    with patch.object(dt_util, "DEFAULT_TIME_ZONE", ZoneInfo(time_zone)):
        await item.async_set_value(datetime(2026, 12, 31, 23, 58, 57, tzinfo=UTC))
    # 2. The single clock command includes all converted date and time parts.
    activation = controller.activate_program_with_commands_for_stove.await_args
    sent_commands = activation.args[4]
    clock_values = [(command.SensorId, command.Value) for command in sent_commands]
    assert activation.args[2] == "config-Orodatario"
    assert clock_values[:7] == [
        ("id-giorno_sett", weekday),
        ("id-anno", year),
        ("id-mese", month),
        ("id-giorno", day),
        ("id-ore", hour),
        ("id-minuti", 58),
        ("id-secondi", 57),
    ]
    coordinator.update_data_after_set.assert_awaited_once()


async def test_time_sync_delegates_current_utc_time(entities, coordinator, stove):
    """Make the sync button use the current time rather than a stored or guessed time."""
    # 1. Fix "now" to an example time so the expected result is predictable.
    item = entity(entities, "button", MczTimeSyncButtonEntity)
    source = next(
        control.feature.operation
        for control in stove._model_features.clock_sync
        if control.binding.feature == item._clock.definition
    )
    now = datetime(2026, 10, 30, 15, 0, tzinfo=UTC)
    with (
        patch("custom_components.maestro_mcz.button.dt_util.utcnow", return_value=now),
        patch.object(source, "set_value", new_callable=AsyncMock) as set_value,
    ):
        # 2. Press the clock-sync button.
        await item.async_press()
    # 3. The clock setter receives that exact time and schedules a reading refresh.
    set_value.assert_awaited_once_with(now)
    assert coordinator.update_data_after_set.await_count == 2


@pytest.mark.parametrize(
    "value,expected",
    [
        (6, "auto"),
        ("6", "auto"),
        (7, "boost"),
        ("7", "boost"),
        (3, None),
        (0, None),
        ("0", None),
        (None, None),
    ],
)
def test_fan_numeric_preset_reverse_lookup(entities, stove, value, expected):
    """Display a known fan preset from its reported value without guessing unknown presets."""
    # 1. Two names share value 6; the first declared name should win.
    item = entity(entities, "fan")
    matched_fan_control(stove).mappings = {
        "auto": 6,
        "boost": 7,
        "alternate_auto": 6,
    }
    # 2. Give the fan a numeric, text, unknown, or missing value from the test table.
    stove.Status.set_vent_v1 = value
    item._handle_coordinator_update_internal()
    assert item.preset_mode == expected


@pytest.mark.parametrize("flag", [False, True])
async def test_date_time_command_preserves_am_pm_flag(
    entities, controller, stove, flag
):
    """Preserve the stove's AM/PM flag as a boolean when setting its clock."""
    # 1. Choose the flag the stove should receive.
    item = entity(entities, "datetime")
    stove.Status.am_pm = flag
    await item.async_set_value(datetime(2026, 10, 30, 15, 0, tzinfo=UTC))
    # 2. Read the AM/PM command from the outgoing clock update.
    activation = controller.activate_program_with_commands_for_stove.await_args
    commands = activation.args[4]
    am_pm_command = next(
        command for command in commands if command.SensorId == "id-am_pm"
    )
    assert am_pm_command.Value is flag


async def test_generation_one_date_time_optional_components(
    coordinator, stove, controller
):
    """Set an older stove's clock even when weekday, seconds, and AM/PM controls are absent."""
    from custom_components.maestro_mcz.datetime import MczDateTimeEntity
    from custom_components.maestro_mcz.maestro.features.types import ClockCapabilities

    # 1. Describe an M1 clock without its optional components.
    group = stove.find_group("Orodatario")
    group.configurations = [
        config
        for config in group.configurations
        if config.sensor_name not in {"giorno_sett", "secondi", "am_pm"}
    ]
    for config in group.configurations:
        config.sensor_name = f"m1_{config.sensor_name}"
    date_config = stove.find_control("Orodatario", "m1_giorno")
    item = MczDateTimeEntity(
        coordinator,
        stove.UniqueCode,
        CloudClock(
            stove,
            feature_bindings.supported_clocks[1],
            date_config,
            lambda: dt_util.DEFAULT_TIME_ZONE,
            ClockCapabilities(("year", "month", "day", "hour", "minute")),
        ),
        get_entity_description(feature_bindings.supported_clocks[1].binding_id),
    )
    # 2. Reading the clock should leave unsupported parts empty.
    assert item.native_value.second == 0
    assert item.weekday is None
    assert item.am_pm is None
    # 3. Setting the clock must send only the components this model supports.
    await item.async_set_value(datetime(2026, 10, 30, 15, 0, tzinfo=UTC))
    activation = controller.activate_program_with_commands_for_stove.await_args
    commands = activation.args[4]
    assert {command.SensorId for command in commands} == {
        "id-anno",
        "id-mese",
        "id-giorno",
        "id-ore",
        "id-minuti",
    }


async def test_date_time_missing_fields_and_configuration(entities, stove, controller):
    """Clear an unreadable clock and avoid setting it without a valid command description."""
    # 1. Remove the stove's clock readings.
    item = entity(entities, "datetime")
    stove._cloud_provider._status = SimpleNamespace()
    item._handle_coordinator_update_internal()
    assert item.native_value is None
    assert item.weekday is None
    assert item.am_pm is None

    # 2. Remove the clock's command description before trying to set a new time.
    with (
        patch.object(stove, "is_feature_supported", return_value=False),
        pytest.raises(ServiceValidationError),
    ):
        await item.async_set_value(datetime(2026, 10, 30, 15, 0, tzinfo=UTC))
    # 3. No unaddressed clock command may be sent.
    controller.activate_program_with_commands_for_stove.assert_not_awaited()


def test_fan_string_preset_uses_current_response_and_clears_missing_value(
    entities, stove
):
    """Read a current fan preset and clear it without using a different response."""
    # 1. Put different presets in current and information replies.
    item = entity(entities, "fan")
    matched_fan_control(stove).mappings = {"auto": 6}
    stove._cloud_provider._status = SimpleNamespace(
        set_vent_v1="auto", mod_lav_att="manual"
    )
    stove.State.silent_enabled = False
    stove.State.set_vent_v1 = "silent"
    item._handle_coordinator_update_internal()
    assert item.available
    assert item.is_on
    assert item.preset_mode == "auto"
    assert item.percentage is None
    # 2. Remove the fan reading; the previous preset must not remain on screen.
    stove._cloud_provider._status = SimpleNamespace(mod_lav_att="manual")
    item._handle_coordinator_update_internal()
    assert item.is_on is False
    assert item.preset_mode is None
    assert item.percentage is None


def test_selector_uses_current_response_and_clears_missing_value(entities, stove):
    """Read current power and clear its choice without substituting information data."""
    # 1. Supply different power levels in the two responses.
    item = next(
        selector for selector in entities["select"] if selector._prop == "set_pot_man"
    )
    stove._cloud_provider._status = SimpleNamespace(set_pot_man=4)
    stove._cloud_provider._state = SimpleNamespace(set_pot_man=5)
    item._handle_coordinator_update_internal()
    assert item.current_option == "4"
    # 2. Remove that reading, then also try an unsupported value type.
    stove._cloud_provider._status = SimpleNamespace()
    item._handle_coordinator_update_internal()
    assert item.current_option is None
    control = next(
        control
        for control in stove._model_features.choices
        if control.binding.feature == item._feature.definition
    )
    control.command.configuration.type = "string"
    item._handle_coordinator_update_internal()
    assert item.current_option is None


async def test_controls_without_configuration_do_not_send_commands(
    entities, controller, stove
):
    """Reject unsupported settings rather than guessing addresses or claiming a successful write."""
    # 1. Withdraw support after discovery before asking the existing controls to act.
    number_control = entity(entities, "number")
    selector = entity(entities, "select")
    switch = entity(entities, "switch")
    alarm_button = entity(entities, "button", MczButtonEntity)
    time_sync_button = entity(entities, "button", MczTimeSyncButtonEntity)
    with patch.object(stove, "is_feature_supported", return_value=False):
        requests = [
            (number_control.async_set_native_value, (10,)),
            (selector.async_select_option, ("3",)),
            (switch.async_turn_on, ()),
            (switch.async_turn_off, ()),
            (alarm_button.async_press, ()),
            (time_sync_button.async_press, ()),
        ]
        for action, arguments in requests:
            with pytest.raises(ServiceValidationError) as raised:
                await action(*arguments)
            assert raised.value.translation_key == "feature_unavailable"

    fan_control = entity(entities, "fan")
    stove.Status.mod_lav_att = "unknown"
    fan_control._handle_coordinator_update_internal()
    command_count_before_fan_requests = (
        controller.activate_program_with_commands_for_stove.await_count
    )
    await fan_control.async_turn_on()
    await fan_control.async_turn_off()
    await fan_control.async_set_percentage(100)
    await fan_control.async_set_preset_mode("auto")
    assert (
        controller.activate_program_with_commands_for_stove.await_count
        == command_count_before_fan_requests
    )
    # 2. None of these actions may send a command without its required description.
    controller.activate_program_with_commands_for_stove.assert_not_awaited()


@pytest.mark.parametrize(
    "platform,prop,value_property,state_value,expected",
    [
        ("sensor", "temp_amb_install", "native_value", 20.5, 20.5),
        ("binary_sensor", "is_in_error", "is_on", False, None),
    ],
)
def test_sensor_declared_source_when_status_is_null(
    entities, stove, platform, prop, value_property, state_value, expected
):
    """Keep information readings separate from current alarm data when Status is empty."""
    # 1. The status field is empty while the state field contains a reading.
    setattr(stove.Status, prop, None)
    assert getattr(stove.State, prop) == state_value
    item = next(
        control
        for control in entities[platform]
        if getattr(control, "_prop", None) == prop
    )
    item._handle_coordinator_update_internal()
    assert getattr(item, value_property) == expected
    # 2. If the alternate reading also disappears, the displayed value must clear.
    setattr(stove.State, prop, None)
    item._handle_coordinator_update_internal()
    assert getattr(item, value_property) is None


async def setup_binary_sensors(hass, entry):
    """Set up the binary sensor platform and return the controls it creates."""
    module = importlib.import_module("custom_components.maestro_mcz.binary_sensor")
    add_entities = Mock()
    entry.runtime_data.coordinator.reconcile_features()
    await module.async_setup_entry(hass, entry, add_entities)
    return add_entities.call_args.args[0]


@pytest.fixture(params=["M1", "M2_PLUS"])
def pump_stove(stove, request):
    """Provide each HYDRO generation without requiring optional tank probes."""
    stove.Model.model_name = "Hydro Stove - 1 Fan"
    if request.param == "M1":
        ping = next(
            group
            for group in stove.Model.model_configurations
            if group.configuration_name == "cod_for_spe_mqtt"
        )
        ping.configuration_name = "PING STOVE"
        ping.configurations[0].sensor_name = "m1_cod_for_spe_mqtt"
    stove.State.ingr_ntc2 = 255
    stove.State.ingr_ntc3 = 255
    return stove


@pytest.mark.parametrize("installation", [None, -1, 0, 1, 2, 3, 4, 5, 6])
async def test_pump_status_does_not_depend_on_tank_configuration(
    hass, entry, coordinator, pump_stove, installation
):
    """Keep the pump indication on HYDRO stoves even without installed tank probes."""
    # 1. The pump reports an active output independently of tank configuration.
    pump_stove.State.conf_imp = installation
    pump_stove.State.pompa = 54
    pump_stove.Status.pompa = 0
    pump_stove.Status.is_pump_active = False

    # 2. Discover the read-only status through the normal platform setup.
    controls = await setup_binary_sensors(hass, entry)
    pump = next(
        control for control in controls if control.translation_key == "pump_running"
    )

    # 3. Use the live State indication, not the similarly named Status fields.
    assert pump.unique_id == "SERIAL-001-pompa"
    assert pump.is_on is True
    assert pump.available is True
    assert pump.entity_registry_enabled_default is True


@pytest.mark.parametrize(
    "reading,expected",
    [
        (0, False),
        (1, True),
        (54, True),
        (78, True),
        (100, True),
        (None, None),
        (-1, None),
        ("0", None),
        ("unknown", None),
        (False, None),
        (0.0, None),
    ],
)
async def test_pump_status_follows_numeric_output_without_guessing(
    hass, entry, coordinator, pump_stove, reading, expected
):
    """Distinguish stopped and active pump outputs without turning missing data into Off."""
    # 1. Start with a running pump and contradictory, unused Status readings.
    pump_stove.State.pompa = 54
    pump_stove.Status.pompa = 78
    pump_stove.Status.is_pump_active = True
    controls = await setup_binary_sensors(hass, entry)
    pump = next(
        control for control in controls if control.translation_key == "pump_running"
    )

    # 2. Receive the next pump reading, including malformed or missing data.
    pump_stove.State.pompa = reading
    pump._handle_coordinator_update_internal()

    # 3. Preserve unknown data instead of borrowing another response or stove power.
    assert pump.is_on is expected
    assert pump.available is True


async def test_pump_status_starts_unknown_without_a_reading(
    hass, entry, coordinator, pump_stove, controller
):
    """Avoid reporting a stopped pump before the stove sends its first pump reading."""
    # 1. A HYDRO stove has no State pump reading, even though Status suggests running.
    pump_stove.State.pompa = None
    pump_stove.Status.pompa = 78
    controller.activate_program_with_commands_for_stove.reset_mock()

    # 2. Discover the pump indicator.
    controls = await setup_binary_sensors(hass, entry)
    pump = next(
        control for control in controls if control.translation_key == "pump_running"
    )

    # 3. Leave the state unknown until this response supplies a valid value.
    assert pump.is_on is None
    controller.activate_program_with_commands_for_stove.assert_not_awaited()


async def test_pump_status_is_unavailable_after_disconnect_or_support_loss(
    hass, entry, coordinator, pump_stove
):
    """Do not present a stale pump indication as available after losing the stove or support."""
    # 1. A connected HYDRO stove reports a running pump.
    pump_stove.State.pompa = 78
    controls = await setup_binary_sensors(hass, entry)
    pump = next(
        control for control in controls if control.translation_key == "pump_running"
    )
    assert pump.available is True

    # 2. Lose each communication link, then recover.
    pump_stove._cloud_provider._is_stove_connected = False
    assert pump.available is False
    pump_stove._cloud_provider._is_stove_connected = True
    pump_stove._cloud_provider._is_cloud_connected = False
    assert pump.available is False
    pump_stove._cloud_provider._is_cloud_connected = True
    coordinator.last_update_success = False
    assert pump.available is False
    coordinator.last_update_success = True

    # 3. A replacement model without HYDRO support must clear the old indication.
    pump_stove.Model.model_name = "Air Stove - 1 Fan"
    pump._handle_coordinator_update_internal()
    assert pump.available is False
    assert pump.is_on is None


async def test_non_hydro_stove_has_no_pump_status(hass, entry, coordinator, stove):
    """Keep ordinary air stoves unchanged even if their response contains a pump field."""
    # 1. An air stove includes an otherwise plausible pump value.
    stove.State.pompa = 54

    # 2. Discover its normal binary sensors.
    controls = await setup_binary_sensors(hass, entry)
    discovered_ids = {control.unique_id for control in controls}

    # 3. Keep the existing sensors without adding a HYDRO-only indicator.
    assert discovered_ids == {
        "SERIAL-001-is_in_error",
        "SERIAL-001-Cloud_Connection_Status",
        "SERIAL-001-Device_Connection_Status",
    }


@pytest.fixture(params=["sens_liv_pellet", "m1_sens_liv_pellet"])
def pellet_probe_configuration(stove, configuration, request):
    """Describe the optional probe setting for each stove generation, not a physical probe."""
    probe_group = ModelConfiguration(
        {
            "ConfigurationName": "Sensore Livello Pellet",
            "ConfigurationId": "config-pellet-probe",
            "Timed": False,
            "Limitations": None,
            "Configurations": [configuration(request.param)],
        }
    )
    stove.Model.model_configurations.append(probe_group)
    return probe_group


@pytest.mark.parametrize("probe_reading", [True, False])
async def test_pellet_level_low_appears_only_when_stove_reports_its_probe(
    hass, entry, coordinator, stove, pellet_probe_configuration, probe_reading
):
    """Show the pellet warning only when an enabled probe supplies a reading."""
    # 1. The probe is enabled, but the stove has not sent a reading yet.
    stove.Status.sens_liv_pellet = True
    assert stove.Status.sens_liv_pel is None
    controls_without_probe = await setup_binary_sensors(hass, entry)
    ids_without_probe = {control.unique_id for control in controls_without_probe}
    assert "SERIAL-001-sens_liv_pel" not in ids_without_probe
    # 2. The stove now sends a reading from its pellet level probe.
    stove.Status.sens_liv_pel = probe_reading
    controls_with_probe = await setup_binary_sensors(hass, entry)
    ids_with_probe = {control.unique_id for control in controls_with_probe}
    # 3. The pellet warning appears, and the existing alarm keeps its ID.
    assert "SERIAL-001-sens_liv_pel" in ids_with_probe
    assert "SERIAL-001-is_in_error" in ids_with_probe


@pytest.mark.parametrize(
    "status_enabled,state_enabled,expected_sensor",
    [
        (False, False, False),
        (False, True, False),
        (None, False, False),
        (None, None, False),
        (True, False, True),
        (None, True, False),
    ],
)
async def test_pellet_probe_setting_controls_discovery(
    hass,
    entry,
    coordinator,
    stove,
    pellet_probe_configuration,
    status_enabled,
    state_enabled,
    expected_sensor,
):
    """Avoid false low-pellet warnings when a stove without an enabled probe still reports false."""
    # 1. Like the supplied M1 and M2 reports, the stove sends a false probe reading.
    stove.Status.sens_liv_pel = False
    stove.Status.sens_liv_pellet = status_enabled
    stove.State.sens_liv_pellet = state_enabled
    # 2. Discover controls only when the current response confirms an enabled probe.
    controls = await setup_binary_sensors(hass, entry)
    discovered_ids = {control.unique_id for control in controls}
    # 3. Only a confirmed enabled probe gets a warning entity; the alarm stays intact.
    has_pellet_sensor = "SERIAL-001-sens_liv_pel" in discovered_ids
    assert has_pellet_sensor is expected_sensor
    assert "SERIAL-001-is_in_error" in discovered_ids


async def test_pellet_sensor_requires_a_supported_probe_configuration(
    hass, entry, coordinator, stove, pellet_probe_configuration
):
    """Do not offer a pellet warning when the model has no matching probe configuration."""
    # 1. Readings alone suggest a working probe, but its model configuration is absent.
    stove.Status.sens_liv_pellet = True
    stove.Status.sens_liv_pel = False
    stove.Model.model_configurations.remove(pellet_probe_configuration)
    # 2. Discover the stove's supported binary sensors.
    controls = await setup_binary_sensors(hass, entry)
    discovered_ids = {control.unique_id for control in controls}
    # 3. Omit the unsupported pellet sensor without removing the normal alarm.
    assert "SERIAL-001-sens_liv_pel" not in discovered_ids
    assert "SERIAL-001-is_in_error" in discovered_ids


@pytest.mark.parametrize(
    "probe_reading,expected_warning",
    [
        (True, False),  # enough pellets: no warning
        (False, True),  # reserve reached: the stove beeps, so warn
        (None, None),  # no reading: unknown, never a guessed warning
    ],
)
async def test_pellet_level_low_turns_on_when_the_reserve_is_reached(
    hass,
    entry,
    coordinator,
    stove,
    pellet_probe_configuration,
    probe_reading,
    expected_warning,
):
    """Turn the warning on exactly when the probe reports that pellets are running out."""
    # 1. Start with a stove that has a pellet level probe.
    stove.Status.sens_liv_pellet = True
    stove.Status.sens_liv_pel = True
    controls = await setup_binary_sensors(hass, entry)
    pellet_warning = next(
        control
        for control in controls
        if getattr(control, "_prop", None) == "sens_liv_pel"
    )
    # 2. The probe sends a new reading (or none at all).
    stove.Status.sens_liv_pel = probe_reading
    pellet_warning._handle_coordinator_update_internal()
    # 3. The warning follows the probe, inverted: False from the probe means "low".
    assert pellet_warning.is_on is expected_warning


@pytest.mark.parametrize("enabled", [False, None])
async def test_pellet_warning_clears_when_probe_is_no_longer_enabled(
    hass, entry, coordinator, stove, pellet_probe_configuration, enabled
):
    """Stop showing a low-pellet warning if an existing probe is disabled or its setting is missing."""
    # 1. An enabled probe reports low pellets.
    stove.Status.sens_liv_pellet = True
    stove.Status.sens_liv_pel = False
    controls = await setup_binary_sensors(hass, entry)
    pellet_warning = next(
        control
        for control in controls
        if getattr(control, "_prop", None) == "sens_liv_pel"
    )
    assert pellet_warning.is_on is True
    # 2. The enable setting disappears or is turned off, but the raw reading stays false.
    stove.Status.sens_liv_pellet = enabled
    pellet_warning._handle_coordinator_update_internal()
    # 3. Show no reading until the stove confirms the probe is enabled again.
    assert pellet_warning.is_on is None
    stove.Status.sens_liv_pellet = True
    pellet_warning._handle_coordinator_update_internal()
    assert pellet_warning.is_on is True
