"""Use confirmed saved models for entity creation, never for fictional live data."""

import importlib
from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime
from unittest.mock import patch

import pytest
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er

from custom_components.maestro_mcz import PLATFORMS, async_setup_saved_model_stoves
from custom_components.maestro_mcz.const import DOMAIN, M1_BOARD_TYPES
from custom_components.maestro_mcz.coordinator import (
    MczAccountCoordinator,
    MczRuntimeData,
)
from custom_components.maestro_mcz.diagnostics import async_get_config_entry_diagnostics
from custom_components.maestro_mcz.maestro.cloud.model_metadata import (
    SavedModelError,
    SavedModelRequest,
)
from custom_components.maestro_mcz.maestro.cloud.responses.model import Model
from custom_components.maestro_mcz.maestro.features.errors import FeatureUnavailable
from custom_components.maestro_mcz.maestro.features.identity import StoveIdentity
from custom_components.maestro_mcz.model_cache import ModelCache


@pytest.fixture
async def saved_request(hass, hass_storage, model_payload):
    """Save a complete model for an independently known physical stove."""
    request = SavedModelRequest(
        StoveIdentity("SERIAL-001", "Living Room", "Synthetic Air Stove"),
        "model-1",
        "sensors-1",
    )
    await ModelCache(hass).async_save_model(
        request.identity.unique_code,
        request.model_id,
        request.sensor_set_type_id,
        Model(deepcopy(model_payload)),
    )
    return request


@pytest.fixture
async def metadata_coordinator(hass, entry, saved_request):
    """Use actual storage loading and the ordinary coordinator, without an account."""
    saved = await ModelCache(hass).async_load_model(saved_request)
    coordinator = MczAccountCoordinator(
        hass, entry, "Saved model", account=None, saved_models=[saved]
    )
    entry.runtime_data = MczRuntimeData(account=None, coordinator=coordinator)
    await coordinator.async_refresh()
    yield coordinator
    await coordinator.async_shutdown()


def create_entities(platform, coordinator):
    """Use each ordinary platform's stove factory, not a BLE entity hierarchy."""
    module = importlib.import_module(f"custom_components.maestro_mcz.{platform}")
    stove = coordinator.stoves["SERIAL-001"]
    return module._create_stove_entities(coordinator, stove)


async def test_real_platform_setup_from_storage_needs_no_transport(
    hass, entry, saved_request
):
    """Register real HA entities from a saved model without creating any live client."""

    # 1. Supply the confirmed association explicitly, without adding an onboarding mode.
    async def setup_metadata(hass, entry):
        return await async_setup_saved_model_stoves(hass, entry, [saved_request])

    with (
        patch(
            "custom_components.maestro_mcz.async_setup_entry",
            side_effect=setup_metadata,
        ),
        patch(
            "custom_components.maestro_mcz.MaestroController",
            side_effect=AssertionError,
        ),
        patch(
            "custom_components.maestro_mcz.MaestroAccount", side_effect=AssertionError
        ),
        patch(
            "custom_components.maestro_mcz.maestro.ble.controller.controller.MaestroBleController",
            side_effect=AssertionError,
        ),
    ):
        # 2. Run HA's entry lifecycle and all existing platform setup functions.
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        # 3. Model-backed entities exist with existing identities and unavailable states.
        coordinator = entry.runtime_data.coordinator
        assert entry.runtime_data.account is None
        assert coordinator.update_interval is None
        assert not coordinator.stoves["SERIAL-001"].is_connected
        assert all(
            source.counters is None for source in coordinator.cloud_sources.values()
        )
        assert not coordinator.consumption_coordinators
        registry = er.async_get(hass)
        registered = [
            item
            for item in registry.entities.values()
            if item.config_entry_id == entry.entry_id
        ]
        assert registered
        assert registry.async_get_entity_id("climate", DOMAIN, "SERIAL-001") is not None
        assert (
            registry.async_get_entity_id("number", DOMAIN, "SERIAL-001-rit_usc_standby")
            is not None
        )
        assert (
            registry.async_get_entity_id("fan", DOMAIN, "SERIAL-001-set_vent_v1")
            is not None
        )
        assert all(
            item.domain not in {"sensor", "binary_sensor", "water_heater"}
            for item in registered
        )
        active = [item for item in registered if item.disabled_by is None]
        assert active
        for item in active:
            state = hass.states.get(item.entity_id)
            assert state is not None
            assert state.state == STATE_UNAVAILABLE
        assert await hass.config_entries.async_unload(entry.entry_id)


async def test_model_only_preserves_ids_bounds_options_and_unknown_values(
    metadata_coordinator, coordinator
):
    """Build the same controls as Cloud, without using its readings or granting writes."""
    # 1. Both paths describe the same model; only the ordinary Cloud path has observations.
    for platform in (
        "number",
        "switch",
        "select",
        "button",
        "datetime",
        "climate",
        "fan",
    ):
        expected = create_entities(platform, coordinator)
        actual = create_entities(platform, metadata_coordinator)
        # 2. Reuse the same platform classes and exact registry identities.
        assert [type(entity) for entity in actual] == [
            type(entity) for entity in expected
        ]
        assert [entity.unique_id for entity in actual] == [
            entity.unique_id for entity in expected
        ]
        assert all(not entity.available for entity in actual)

    # 3. Static controls survive; no current value, date, preset or measured temperature is invented.
    number = create_entities("number", metadata_coordinator)[0]
    assert number.native_min_value == 0
    assert number.native_max_value == 120
    assert number.native_value is None
    tones = next(
        entity
        for entity in create_entities("select", metadata_coordinator)
        if entity.unique_id.endswith("-toni_buzz")
    )
    assert tones.options == ["normal", "high"]
    assert tones.current_option is None
    climate = create_entities("climate", metadata_coordinator)[0]
    assert climate.min_temp == 5
    assert climate.max_temp == 35
    assert climate.preset_modes == ["manual", "auto", "comfort"]
    assert climate.current_temperature is None
    assert climate.target_temperature is None
    assert climate.hvac_mode is None
    fan = create_entities("fan", metadata_coordinator)[0]
    assert fan.is_on is None
    assert fan.percentage is None
    assert fan.preset_mode is None
    assert fan.preset_modes is None
    clock = create_entities("datetime", metadata_coordinator)[0]
    assert clock.native_value is None
    switch = create_entities("switch", metadata_coordinator)[0]
    assert switch.is_on is None


@pytest.mark.parametrize(
    ("platform", "method", "args"),
    [
        ("number", "async_set_native_value", (10,)),
        ("select", "async_select_option", ("1",)),
        ("switch", "async_turn_on", ()),
        ("button", "async_press", ()),
        ("datetime", "async_set_value", (datetime(2026, 1, 2, tzinfo=UTC),)),
        ("climate", "async_set_hvac_mode", ("heat",)),
        ("climate", "async_set_preset_mode", ("auto",)),
        ("fan", "async_turn_on", ()),
        ("fan", "async_turn_off", ()),
        ("fan", "async_set_preset_mode", ("auto",)),
    ],
)
async def test_model_only_entities_reject_commands(
    metadata_coordinator, platform, method, args
):
    """Even a direct service-method call cannot treat advertised metadata as a working control."""
    # 1. The entity exists, but neither a live reading nor a command implementation does.
    entity = create_entities(platform, metadata_coordinator)[0]
    assert not entity.available
    # 2. Bypassing HA's availability guard still produces an explicit service error.
    with pytest.raises(ServiceValidationError):
        await getattr(entity, method)(*args)
    # 3. The stove remains disconnected and no delayed command refresh was scheduled.
    assert not metadata_coordinator.stoves["SERIAL-001"].is_connected
    assert metadata_coordinator._command_refresh_task is None


async def test_model_only_operations_reject_direct_commands(metadata_coordinator):
    """Keep the shared operation boundary honest even without HA's service-error mapping."""
    # 1. Runtime setup already resolved the unavailable operations before any platform runs.
    stove = metadata_coordinator.stoves["SERIAL-001"]
    number = stove.features.numbers[0].operation
    assert not number.supported
    assert not number.writable
    assert number.value is None
    fan = stove.features.fans[0].operation
    climate = stove.features.climates[0].operation
    assert climate is not None
    # 2. Call each distinct family action directly.
    commands = [
        lambda: number.set_value(10),
        lambda: stove.features.switches[0].operation.set_value(True),
        lambda: stove.features.choices[0].operation.set_value("1"),
        lambda: next(
            item.operation
            for item in stove.features.actions
            if item.operation.definition.key == "alarm_reset"
        ).invoke(),
        lambda: stove.features.clocks[0].operation.set_value(
            datetime(2026, 1, 2, tzinfo=UTC)
        ),
        lambda: climate.set_heating_enabled(True),
        lambda: climate.set_target_temperature(23),
        lambda: climate.set_preset("auto"),
        lambda: fan.set_speed(3),
        lambda: fan.set_preset("auto"),
        fan.turn_off,
    ]
    for command in commands:
        with pytest.raises(FeatureUnavailable):
            await command()
    # 3. Rejected actions have not changed any observation or availability.
    assert number.value is None
    assert climate.state.current_temperature is None
    assert climate.state.target_temperature is None
    assert not climate.available
    assert not fan.reading_available
    assert not fan.write_available


async def test_failover_metadata_uses_one_physical_stove_and_unchanged_cloud_entities(
    hass, entry, saved_request, coordinator, controller
):
    """Adding a saved definition must not duplicate entities or replace working Cloud operations."""
    # 1. The future failover definition refers to the same stove/model as live Cloud.
    saved = await ModelCache(hass).async_load_model(saved_request)
    failover = MczAccountCoordinator(
        hass,
        entry,
        "Failover metadata",
        entry.runtime_data.account,
        saved_models=[saved],
    )
    controller.reset_mock()
    # 2. Construct every platform through the same shared discovery functions.
    assert list(failover.stoves) == ["SERIAL-001"]
    for platform in PLATFORMS:
        expected = create_entities(platform, coordinator)
        actual = create_entities(platform, failover)
        assert [type(entity) for entity in actual] == [
            type(entity) for entity in expected
        ]
        assert [entity.unique_id for entity in actual] == [
            entity.unique_id for entity in expected
        ]
    # 3. No second Cloud fetch occurs and the existing live implementation wins.
    assert failover.has_cloud_stove("SERIAL-001")
    assert failover.stoves["SERIAL-001"].is_connected
    controller.get_stove_model_for_stove.assert_not_called()
    controller.get_stove_state_for_stove.assert_not_called()
    await failover.async_shutdown()


async def test_failover_metadata_rejects_conflicting_confirmed_association(
    hass, entry, saved_request, coordinator
):
    """Never use a stove code alone to combine definitions for different confirmed models."""
    # 1. A supplied definition disagrees with the currently linked model identity.
    saved = await ModelCache(hass).async_load_model(saved_request)
    conflicting = replace(saved, request=replace(saved.request, model_id="other-model"))
    # 2. Explicit initial reconciliation validates the association before publishing stoves.
    with pytest.raises(SavedModelError, match="conflicts"):
        MczAccountCoordinator(
            hass,
            entry,
            "Failover metadata",
            entry.runtime_data.account,
            saved_models=[conflicting],
        )
    # 3. No duplicate entities or mismatched fallback model have been created.
    assert list(coordinator.stoves) == ["SERIAL-001"]


async def test_m1_model_does_not_guess_bootloader_dependent_presets(
    hass, entry, hass_storage, model_payload
):
    """Known M1 hardware still needs a real bootloader version before choosing legacy presets."""
    # 1. The persisted model is associated with a confirmed M1 board, not a live report.
    sensor_set = next(iter(M1_BOARD_TYPES))
    model_payload["SensorSetTypeId"] = sensor_set
    request = SavedModelRequest(
        StoveIdentity("SERIAL-001", "Living Room", None), "model-1", sensor_set
    )
    cache = ModelCache(hass)
    await cache.async_save_model(
        "SERIAL-001", "model-1", sensor_set, Model(model_payload)
    )
    saved = await cache.async_load_model(request)
    coordinator = MczAccountCoordinator(
        hass, entry, "Saved M1", account=None, saved_models=[saved]
    )
    # 2. Create the composite climate through the same ordinary platform factory.
    climate = create_entities("climate", coordinator)[0]
    metadata = coordinator.stoves["SERIAL-001"].features
    # 3. Preserve the target and identity, but do not claim unknown legacy mode support.
    assert climate.unique_id == "SERIAL-001"
    assert climate.min_temp == 5
    assert climate.max_temp == 35
    assert climate.preset_modes is None
    assert not climate.available
    assert "climate_presets" in metadata.deferred
    await coordinator.async_shutdown()


@pytest.mark.parametrize("model_name", ["Synthetic HYDRO Stove", "Synthetic Air Stove"])
async def test_m1_model_only_water_rule_does_not_invent_optional_tanks(
    hass, entry, hass_storage, model_payload, configuration, model_name
):
    """Create the inherent M1 HYDRO water heater, but defer tanks needing probe-input facts."""
    # 1. This model declares heating water and an optional tank; only the model type is known.
    sensor_set = next(iter(M1_BOARD_TYPES))
    model_payload["ModelName"] = model_name
    model_payload["SensorSetTypeId"] = sensor_set
    model_payload["ModelConfigurations"].append(
        {
            "ConfigurationName": "temp_avanzate",
            "ConfigurationId": "water-targets",
            "Timed": False,
            "Limitations": None,
            "Configurations": [
                configuration("m1_set_cald", "int", Min="45", Max="80"),
                configuration("m1_set_boiler", "int", Min="10", Max="75"),
            ],
        }
    )
    request = SavedModelRequest(
        StoveIdentity("SERIAL-001", "Living Room", None), "model-1", sensor_set
    )
    cache = ModelCache(hass)
    await cache.async_save_model(
        "SERIAL-001", "model-1", sensor_set, Model(model_payload)
    )
    saved = await cache.async_load_model(request)
    coordinator = MczAccountCoordinator(
        hass, entry, "Saved water controls", account=None, saved_models=[saved]
    )
    # 2. Use the existing water-heater platform with no fabricated live installation response.
    entities = create_entities("water_heater", coordinator)
    metadata = coordinator.stoves["SERIAL-001"].features
    # 3. Model-only eligibility is sufficient only for the inherent HYDRO heating water.
    if "HYDRO" in model_name:
        assert [entity.unique_id for entity in entities] == ["SERIAL-001-set_cald"]
        water = entities[0]
        assert water.min_temp == 45
        assert water.max_temp == 80
        assert water.current_temperature is None
        assert water.target_temperature is None
        assert water.current_operation is None
        assert not water.available
        feature = next(
            item.operation
            for item in coordinator.stoves["SERIAL-001"].features.water_heaters
            if item.operation.definition.key == "heating_water_setpoint"
        )
        assert not feature.write_available
        with pytest.raises(FeatureUnavailable):
            await feature.set_target(60)
        with pytest.raises(ServiceValidationError):
            await water.async_set_temperature(temperature=60)
        assert "domestic_hot_water_setpoint" in metadata.deferred
    else:
        assert entities == []
        assert "domestic_hot_water_setpoint" not in metadata.deferred
    await coordinator.async_shutdown()


async def test_model_only_binding_aliases_preserve_priority_and_button_ids(
    hass, entry, hass_storage, model_payload, configuration
):
    """M1 and M2 aliases retain their established order without changing physical identity."""
    # 1. Advertise both generations, with deliberately different target limits.
    groups = {
        group["ConfigurationName"]: group
        for group in model_payload["ModelConfigurations"]
    }
    groups["Set_amb_temp"]["Configurations"].append(
        configuration("m1_set_amb1", "double", Min="10", Max="30")
    )
    groups["Reset Allarme"]["Configurations"].append(
        configuration("m1_com_reset_allarm", "boolean")
    )
    cache = ModelCache(hass)
    await cache.async_save_model(
        "SERIAL-001", "model-1", "sensors-1", Model(model_payload)
    )
    request = SavedModelRequest(
        StoveIdentity("SERIAL-001", "Living Room", None), "model-1", "sensors-1"
    )
    saved = await cache.async_load_model(request)
    coordinator = MczAccountCoordinator(
        hass, entry, "Saved aliases", account=None, saved_models=[saved]
    )
    # 2. Build the ordinary climate and buttons from the stored model.
    climate = create_entities("climate", coordinator)[0]
    buttons = [
        button
        for button in create_entities("button", coordinator)
        if button.translation_key == "alarm_reset"
    ]
    # 3. The first target wins and reset actions keep their distinct canonical aliases.
    assert climate.min_temp == 5
    assert climate.max_temp == 35
    assert [button.unique_id for button in buttons] == [
        "SERIAL-001-com_reset_allarm",
        "SERIAL-001-m1_com_reset_allarm",
    ]
    assert list(coordinator.stoves) == ["SERIAL-001"]
    await coordinator.async_shutdown()


@pytest.mark.parametrize("missing", [None, "", " "])
async def test_incomplete_control_metadata_never_supplies_default_capabilities(
    hass, entry, hass_storage, model_payload, missing
):
    """Nullable model fields cannot justify invented bounds, options or action values."""
    # 1. The full model schema is intact, but several concrete controls lack useful details.
    groups = {
        group["ConfigurationName"]: group
        for group in model_payload["ModelConfigurations"]
    }
    number = groups["Start&Stop"]["Configurations"][1]
    number["Min"] = missing
    choice = groups["Toni"]["Configurations"][0]
    choice["Min"] = missing
    action = groups["Reset Allarme"]["Configurations"][0]
    action["Type"] = "int"
    action["Variants"] = None if missing is None else []
    model_payload["ModelConfigurations"] = [
        group
        for group in model_payload["ModelConfigurations"]
        if group["ConfigurationName"] != "Spegnimento"
    ]
    cache = ModelCache(hass)
    await cache.async_save_model(
        "SERIAL-001", "model-1", "sensors-1", Model(model_payload)
    )
    request = SavedModelRequest(
        StoveIdentity("SERIAL-001", "Living Room", None), "model-1", "sensors-1"
    )
    saved = await cache.async_load_model(request)
    coordinator = MczAccountCoordinator(
        hass, entry, "Incomplete controls", account=None, saved_models=[saved]
    )
    # 2. Discover only controls whose static descriptions can actually be established.
    assert create_entities("number", coordinator) == []
    assert create_entities("climate", coordinator) == []
    choices = create_entities("select", coordinator)
    buttons = create_entities("button", coordinator)
    metadata = coordinator.stoves["SERIAL-001"].features
    # 3. Unconfirmed controls are deferred, not given generic HA ranges or fabricated values.
    assert all(not choice.unique_id.endswith("-toni_buzz") for choice in choices)
    assert all(button.translation_key != "alarm_reset" for button in buttons)
    assert "tones" in metadata.deferred
    assert "alarm_reset" in metadata.deferred
    assert choices
    assert metadata.switches
    assert metadata.clocks
    await coordinator.async_shutdown()


async def test_model_alone_defers_hydro_and_reports_its_limits(
    hass, entry, hass_storage, model_payload, configuration
):
    """Tank commands do not prove which HYDRO installation or measured probes are fitted."""
    # 1. A HYDRO model declares a tank target but stores no live installation or probe facts.
    model_payload["ModelName"] = "Synthetic HYDRO Stove"
    model_payload["ModelConfigurations"].append(
        {
            "ConfigurationName": "RA_Boiler",
            "ConfigurationId": "domestic-water",
            "Timed": False,
            "Limitations": None,
            "Configurations": [
                configuration("set_boiler", "double", Min="10", Max="75")
            ],
        }
    )
    request = SavedModelRequest(
        StoveIdentity("SERIAL-001", "Living Room", None), "model-1", "sensors-1"
    )
    cache = ModelCache(hass)
    await cache.async_save_model(
        "SERIAL-001", "model-1", "sensors-1", Model(model_payload)
    )
    saved = await cache.async_load_model(request)
    coordinator = MczAccountCoordinator(
        hass, entry, "Saved HYDRO", account=None, saved_models=[saved]
    )
    entry.runtime_data = MczRuntimeData(account=None, coordinator=coordinator)
    await coordinator.async_refresh()
    # 2. Discover entities and request diagnostics without an account or live responses.
    assert create_entities("water_heater", coordinator) == []
    assert create_entities("sensor", coordinator) == []
    assert create_entities("binary_sensor", coordinator) == []
    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    device = diagnostics["devices"]["Living Room"]
    # 3. Preserve the advertised target while explaining why its entity is deferred.
    assert not coordinator.stoves["SERIAL-001"].features.water_heaters
    assert device["model"]["fetched_at"] == saved.fetched_at.isoformat()
    saved_snapshot = next(
        envelope["data"]
        for key, envelope in hass_storage.items()
        if key.startswith("maestro_mcz.model_definition.")
    )
    assert device["model"]["definition"] == saved_snapshot["model"]
    assert device["cloud"] is None
    assert device["ble"]["snapshot"] is None
    assert device["connection"]["active_transport"] is None
    assert "domestic_hot_water_setpoint" in device["model"]["deferred_features"]
    assert "sensor_readings" in device["model"]["deferred_features"]
    assert "room_fan_1" in device["model"]["deferred_features"]
    await coordinator.async_shutdown()
