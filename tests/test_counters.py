"""Lifetime statistics stay correctly scaled and separate from live controls."""

import asyncio
import json
from copy import deepcopy
from dataclasses import asdict, replace
from datetime import timedelta
from unittest.mock import AsyncMock, Mock, PropertyMock, patch

import pytest
from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorStateClass,
    async_rounded_state,
)
from homeassistant.const import UnitOfTime
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant.common import async_fire_time_changed

from custom_components.maestro_mcz.const import DOMAIN
from custom_components.maestro_mcz.diagnostics import async_get_config_entry_diagnostics
from custom_components.maestro_mcz.entity_description import StoveEntityDescription
from custom_components.maestro_mcz.entity_descriptions import ENTITY_DESCRIPTIONS
from custom_components.maestro_mcz.maestro.cloud import (
    feature_bindings,
)
from custom_components.maestro_mcz.maestro.cloud.binding_types import (
    CloudCounterBinding,
    CloudResponseSource,
    StoveGeneration,
)
from custom_components.maestro_mcz.maestro.cloud.controller.controller import (
    MaestroAuthenticationException,
    MaestroConnectionException,
)
from custom_components.maestro_mcz.maestro.cloud.controller.mocked_controller import (
    MockedController,
)
from custom_components.maestro_mcz.maestro.cloud.features import prepared_sources
from custom_components.maestro_mcz.maestro.cloud.model_value_reader import (
    get_response_value,
)
from custom_components.maestro_mcz.maestro.cloud.operations.readings import CloudReading
from custom_components.maestro_mcz.maestro.cloud.responses.counters import Counters
from custom_components.maestro_mcz.maestro.cloud.responses.model import (
    ModelConfiguration,
)
from custom_components.maestro_mcz.maestro.cloud.responses.stove_info import (
    StoveInfo,
)
from custom_components.maestro_mcz.maestro.features.types import (
    FeatureDefinition,
    ValueKind,
)
from custom_components.maestro_mcz.sensor import MczSensorEntity


@pytest.fixture
def counters_payload():
    """Provide M2+ hours, a genuine zero bucket, and a separate maintenance countdown."""
    return {
        "num_acc": 123,
        "cont_tot_h_lavoro": 1000,
        "cont_tot_t_lav1": 0,
        "cont_tot_t_lav2": 10,
        "cont_tot_t_lav3": 20,
        "cont_tot_t_lav4": 30,
        "cont_tot_t_lav5": 40,
        "ore_prox_manut": -3,
        "IsConnected": False,
    }


def _counter_bindings():
    """Select the endpoint-backed definitions from the ordinary Cloud sensor collection."""
    return tuple(
        binding
        for binding in feature_bindings.SENSOR_READINGS
        if isinstance(binding, CloudCounterBinding)
    )


async def _refresh_counters(hass, coordinator):
    """Request another manual update outside the previous request's debounce window."""
    coordinator._debounced_refresh.async_cancel()
    for acquisition in (
        source.counters
        for source in coordinator.cloud_sources.values()
        if source.counters is not None
    ):
        acquisition._debounced_refresh.async_cancel()
    await coordinator.async_request_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)


@pytest.mark.parametrize(
    ("total", "expected"),
    [
        ({}, None),
        ({"cont_tot_h_lavoro": 0}, 0),
        ({"cont_tot_h_lavoro": 0, "cont_tot_t_lavoro": 5400}, 0),
        ({"cont_tot_t_lavoro": 5400}, 1.5),
        ({"cont_tot_h_lavoro": 2, "cont_tot_t_lavoro": 7200}, 2),
    ],
)
def test_totals_preserve_units_zero_and_missing_values(total, expected):
    """Use the explicitly named total without inventing time from incomplete power buckets."""
    # 1. Give the service a total and a power bucket that need not cover all operation.
    payload = total | {"cont_tot_t_lav1": 999}
    original = deepcopy(payload)

    # 2. Parse the saved reading without altering it.
    counters = Counters(payload)
    total_definition = next(
        definition
        for definition in _counter_bindings()
        if definition.sensor_get_name == "total_operating_hours"
    )
    operating_hours = get_response_value(
        total_definition, None, None, StoveGeneration.M2_PLUS, counters=counters
    )

    # 3. Missing values stay missing, and seconds are converted only for the seconds total.
    assert operating_hours == expected
    assert counters.num_acc is None
    assert counters.cont_tot_t_lav1 == 999
    assert payload == original


@pytest.mark.parametrize(
    "payload",
    [
        None,
        [],
        "",
        {"num_acc": True},
        {"num_acc": "3"},
        {"num_acc": -1},
        {"cont_tot_h_lavoro": -1},
        {"cont_tot_t_lav1": 1.5},
        {"cont_tot_t_lav2": float("nan")},
        {"cont_tot_t_lav3": float("inf")},
        {"cont_tot_t_lav4": 10**400},
        {"ore_prox_manut": False},
    ],
)
def test_invalid_counters_fail_explicitly(payload):
    """Reject malformed statistics so broken responses cannot become credible lifetime totals."""
    # 1. Use this case's invalid response or reading.
    # 2. Parsing must report a failure rather than manufacture a zero.
    with pytest.raises((TypeError, ValueError)):
        Counters(payload)


async def test_counters_keep_the_owner_cache_contract_with_independent_availability(
    hass, controller, stove, coordinator, counters_payload
):
    """Lifetime sensors share the normal reader, but fresh live replies cannot revive failed counters."""
    # 1. One normal refresh publishes all seven lifetime sensors from the independent cache.
    controller.get_counters_for_stove.return_value = Counters(counters_payload)
    await _refresh_counters(hass, coordinator)
    operations = {
        item.operation.definition.key: item.operation
        for item in coordinator.stoves[stove.UniqueCode].features.readings
    }
    sources = {
        item.operation.definition.key: item.operation
        for item in prepared_sources(stove).readings
    }
    for binding in _counter_bindings():
        assert binding.value_response_source is CloudResponseSource.COUNTERS
        operation = operations[binding.feature.key]
        source = sources[binding.feature.key]
        assert operation.value == source.value
        assert operation.available == source.available
    ignition = operations["ignition_count"]
    assert ignition.value == 123
    assert ignition.raw_text is None
    assert ignition.available
    cache = stove._cloud_provider
    original_time = cache.counters_updated_at

    # 2. The same scalar reader can distinguish a counter field from conflicting live Status.
    stove.Status.ore_prox_manut = 99
    binding = replace(
        feature_bindings.NEXT_MAINTENANCE,
        value_response_source=CloudResponseSource.COUNTERS,
    )
    counter_field = CloudReading(stove, binding.feature, binding)
    assert counter_field.value == -3
    assert (
        CloudReading(stove, binding.feature, feature_bindings.NEXT_MAINTENANCE).value
        == 99
    )

    # 3. Fresh live updates retain the failed cache's real age and cannot make it available.
    cache.counters_update_success = False
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert coordinator.last_update_success
    assert not ignition.available
    assert ignition.value == 123
    assert cache.counters_updated_at == original_time
    cache.counters = None
    cache.counters_update_success = True
    assert ignition.value is None
    assert not ignition.available
    assert counter_field.value is None


@pytest.mark.parametrize(
    ("generation", "has_counters", "expected"),
    [
        (StoveGeneration.M1, True, 99),
        (StoveGeneration.M2_PLUS, True, -3),
        (None, True, -3),
        (StoveGeneration.M2_PLUS, False, None),
    ],
)
def test_counter_source_generation_selection_has_no_live_cache_fallback(
    stove, generation, has_counters, expected
):
    """An explicit counter source must stay unknown when missing, never borrow a live Status value."""
    # 1. Two caches deliberately disagree about the same declared field.
    stove.Status.ore_prox_manut = 99
    counters = Counters({"ore_prox_manut": -3}) if has_counters else None
    binding = replace(
        feature_bindings.NEXT_MAINTENANCE,
        value_response_source={
            StoveGeneration.M1: CloudResponseSource.STATUS,
            StoveGeneration.M2_PLUS: CloudResponseSource.COUNTERS,
        },
    )
    # 2. Select only the source declared for this generation.
    value = get_response_value(
        binding, stove.State, stove.Status, generation, counters=counters
    )
    # 3. Missing counters stay unknown; the historical default generation remains M2.
    assert value == expected


@pytest.mark.parametrize(
    ("generation", "raw_power", "expected"),
    [
        (StoveGeneration.M1, 5400, 1.5),
        (StoveGeneration.M2_PLUS, 3, 3),
    ],
)
async def test_power_units_follow_controller_family(
    hass, controller, stove, coordinator, generation, raw_power, expected
):
    """Display both families in hours so their operating times can be compared safely."""
    # 1. The cloud has a reading even though the physical stove is disconnected.
    controller.get_counters_for_stove.return_value = Counters(
        {"cont_tot_t_lav1": raw_power, "num_acc": 0}
    )
    stove.Status.is_connected = False
    shared_stove = coordinator.stoves[stove.UniqueCode]
    available_counters = [
        (
            CloudReading(stove, binding.feature, binding),
            ENTITY_DESCRIPTIONS[binding.binding_id],
        )
        for binding in _counter_bindings()
    ]
    power_feature, power_description = available_counters[2]
    power_sensor = MczSensorEntity(
        coordinator, shared_stove.UniqueCode, power_feature, power_description
    )
    assert power_sensor.native_value is None
    assert not power_sensor.available

    # 2. Read the lifetime counters with this case's identified control family.
    with patch.object(
        type(stove), "model_generation", new_callable=PropertyMock
    ) as family:
        family.return_value = generation
        await _refresh_counters(hass, coordinator)
        power_sensor._handle_coordinator_update_internal()

        # 3. Cloud statistics remain readable with correctly normalized units.
        assert power_sensor.native_value == expected
        assert power_sensor.available is (expected is not None)
        ignition_feature, ignition_description = available_counters[0]
        ignition_sensor = MczSensorEntity(
            coordinator, shared_stove.UniqueCode, ignition_feature, ignition_description
        )
        assert ignition_sensor.native_value == 0
        assert ignition_sensor.available
    controller.get_counters_for_stove.assert_awaited_once_with(
        "device-1", "Living Room"
    )


@pytest.mark.parametrize("family", ["m1", "m2", "missing-ping"])
async def test_real_platform_uses_m1_seconds_and_m2_default(
    hass, entry, controller, configuration, family
):
    """Show whole hours on both families while keeping precise readings for history."""
    # 1. Identify M1 by its command, or keep the normal M2+ fallback.
    model = controller.get_stove_model_for_stove.return_value
    model.model_configurations = [
        group
        for group in model.model_configurations
        if family == "m2" or group.configuration_name != "cod_for_spe_mqtt"
    ]
    if family == "m1":
        model.model_configurations.append(
            ModelConfiguration(
                {
                    "ConfigurationName": "PING STOVE",
                    "ConfigurationId": "config-m1-ping",
                    "Timed": False,
                    "Limitations": None,
                    "Configurations": [
                        configuration(
                            "m1_cod_for_spe_mqtt",
                            Mappings={"C|RecuperoParametri": 0, "C|RecuperoInfo": 1},
                        )
                    ],
                }
            )
        )
    raw_time = 5400 if family == "m1" else 2
    total_key = "cont_tot_t_lavoro" if family == "m1" else "cont_tot_h_lavoro"
    counter_values = {"num_acc": 0, total_key: raw_time}
    for power in range(1, 6):
        counter_values[f"cont_tot_t_lav{power}"] = raw_time
    controller.get_counters_for_stove.return_value = Counters(counter_values)
    with (
        patch(
            "custom_components.maestro_mcz.MaestroController", return_value=controller
        ),
        patch("custom_components.maestro_mcz._has_mocked_folder", return_value=None),
        patch(
            "custom_components.maestro_mcz.maestro.cloud.provider.CloudStoveProvider.async_ping_m1_configuration",
            new_callable=AsyncMock,
        ),
    ):
        # 2. Load real platforms without waiting through M1's command delays.
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)

    # 3. All time counters display whole hours while keeping precise hour readings.
    registry = er.async_get(hass)
    expected_hours = 1.5 if family == "m1" else 2
    counter_keys = ["total_operating_hours"]
    counter_keys.extend(f"cont_tot_t_lav{power}" for power in range(1, 6))
    for key in counter_keys:
        entity_id = registry.async_get_entity_id("sensor", DOMAIN, f"SERIAL-001-{key}")
        assert isinstance(
            hass.data["entity_components"]["sensor"].get_entity(entity_id),
            MczSensorEntity,
        )
        state = hass.states.get(entity_id)
        assert float(state.state) == expected_hours
        assert state.attributes["unit_of_measurement"] == "h"
        displayed_hours = async_rounded_state(hass, entity_id, state)
        assert displayed_hours == "2"
    controller.get_counters_for_stove.assert_awaited_once_with(
        "device-1", "Living Room"
    )
    if family == "m1":
        controller.get_consumption_for_stove.assert_not_awaited()
    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize("restricted", [False, True])
async def test_new_counter_definition_drives_discovery_and_presentation(
    hass, entry, controller, monkeypatch, restricted
):
    """Support another counter through its definition without changing sensor code."""
    # 1. Describe a different counter that displays a saved seconds field in minutes.
    custom_counter = CloudCounterBinding(
        feature=FeatureDefinition("custom_operating_time", ValueKind.NUMBER, "minutes"),
        binding_id="custom_operating_time",
        sensor_get_name="custom_operating_time",
        value_sources={"cont_tot_t_lav3": 60},
        installation_rule=(
            feature_bindings.HEATING_WATER_INSTALLATIONS if restricted else None
        ),
    )
    monkeypatch.setitem(
        ENTITY_DESCRIPTIONS,
        custom_counter.binding_id,
        StoveEntityDescription(
            name="Custom operating time",
            identity_suffix="custom_operating_time",
            unit=UnitOfTime.MINUTES,
            display_precision=1,
            sensor_device_class=SensorDeviceClass.DURATION,
            state_class=SensorStateClass.TOTAL,
        ),
    )
    controller.get_stove_model_for_stove.return_value.model_name = (
        "Synthetic Hydro Stove"
    )
    state_response = controller.get_stove_state_for_stove.return_value
    state_response.conf_imp = 1
    monkeypatch.setattr(feature_bindings, "SENSOR_READINGS", [custom_counter])
    controller.get_counters_for_stove.return_value = Counters(
        {"cont_tot_t_lav3": 5400, "num_acc": 123}
    )
    with (
        patch(
            "custom_components.maestro_mcz.MaestroController", return_value=controller
        ),
        patch("custom_components.maestro_mcz._has_mocked_folder", return_value=None),
    ):
        # 2. Load the normal platform using only the replacement definition.
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)

    # 3. The definition controls discovery, identity, conversion, and presentation.
    registry = er.async_get(hass)
    entity_id = registry.async_get_entity_id(
        "sensor", DOMAIN, "SERIAL-001-custom_operating_time"
    )
    state = hass.states.get(entity_id)
    assert state.name == "Living Room Custom operating time"
    assert float(state.state) == 90
    assert state.attributes["unit_of_measurement"] == "min"
    assert state.attributes["state_class"] == "total"
    assert "icon" not in state.attributes
    assert registry.async_get(entity_id).entity_category is None
    assert registry.async_get_entity_id("sensor", DOMAIN, "SERIAL-001-num_acc") is None

    # 4. Optional support follows live configuration without fetching statistics again.
    initial_requests = controller.get_counters_for_stove.await_count
    account = entry.runtime_data.coordinator
    state_response.conf_imp = 255
    await account.async_refresh()
    await hass.async_block_till_done()
    changed_state = hass.states.get(entity_id).state
    if restricted:
        assert changed_state == "unavailable"
    else:
        assert float(changed_state) == 90
    state_response.conf_imp = 1
    await account.async_refresh()
    await hass.async_block_till_done()
    assert float(hass.states.get(entity_id).state) == 90
    assert controller.get_counters_for_stove.await_count == initial_requests
    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize(
    ("error", "message", "reauth"),
    [
        (
            MaestroAuthenticationException("expired"),
            "Authentication failed while fetching",
            True,
        ),
        (
            MaestroConnectionException("offline"),
            "Error fetching",
            False,
        ),
        (ValueError("invalid"), "Error fetching", False),
        (TypeError("invalid shape"), "Error fetching", False),
    ],
)
async def test_counters_errors_are_classified(
    hass, entry, coordinator, controller, caplog, error, message, reauth
):
    """Distinguish login, connection, and data problems so HA can handle each appropriately."""
    # 1. Only the optional statistics request fails.
    controller.get_counters_for_stove.side_effect = error

    # 2. Request statistics through the same main coordinator used by live sensors.
    await _refresh_counters(hass, coordinator)

    # 3. Report the classified failure without failing live data, and offer sign-in when needed.
    assert coordinator.last_update_success
    assert not coordinator.cloud_stove(
        "SERIAL-001"
    )._cloud_provider.counters_update_success
    assert any(message in record.getMessage() for record in caplog.records)
    flows = hass.config_entries.flow.async_progress()
    assert len(flows) == int(reauth)
    if reauth:
        assert flows[0]["context"]["entry_id"] == entry.entry_id


@pytest.mark.parametrize("maintenance_hours", [937, 0, -3])
async def test_live_maintenance_is_a_duration_without_changing_reported_hours(
    hass, entry, controller, maintenance_hours
):
    """Treat the maintenance countdown as time without changing zero or overdue readings."""
    # 1. The stove reports hours until servicing through its usual live response.
    live_status = controller.get_stove_status_for_stove.return_value
    live_status.ore_prox_manut = maintenance_hours
    with (
        patch(
            "custom_components.maestro_mcz.MaestroController", return_value=controller
        ),
        patch("custom_components.maestro_mcz._has_mocked_folder", return_value=None),
    ):
        # 2. Load the real sensor so Home Assistant applies its duration metadata.
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)

    # 3. Hours and statistics behavior stay intact under the same enabled diagnostic entity.
    registry = er.async_get(hass)
    maintenance_id = registry.async_get_entity_id(
        "sensor", DOMAIN, "SERIAL-001-ore_prox_manut"
    )
    registered = registry.async_get(maintenance_id)
    reading = hass.states.get(maintenance_id)
    assert registered.translation_key == "next_maintenance"
    assert registered.entity_category is er.EntityCategory.DIAGNOSTIC
    assert registered.disabled_by is None
    assert reading.state == str(maintenance_hours)
    assert reading.attributes["device_class"] == SensorDeviceClass.DURATION
    assert reading.attributes["unit_of_measurement"] == UnitOfTime.HOURS
    assert reading.attributes["state_class"] == SensorStateClass.MEASUREMENT
    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize("polling_disabled", [False, True])
async def test_discovery_recovery_polling_and_unload(
    hass, entry, controller, counters_payload, freezer, polling_disabled
):
    """Discover counters later, keep their identities, and never couple their schedule to controls."""
    # 1. Live controls and maintenance work while the optional endpoint initially fails.
    freezer.move_to("2026-11-15T12:00:00+00:00")
    hass.config_entries.async_update_entry(entry, pref_disable_polling=polling_disabled)
    controller.get_stove_status_for_stove.return_value.ore_prox_manut = 937
    controller.get_counters_for_stove.side_effect = MaestroConnectionException(
        "offline"
    )
    with (
        patch(
            "custom_components.maestro_mcz.MaestroController", return_value=controller
        ),
        patch("custom_components.maestro_mcz._has_mocked_folder", return_value=None),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
    coordinator = entry.runtime_data.coordinator
    registry = er.async_get(hass)
    assert registry.async_get_entity_id("sensor", DOMAIN, "SERIAL-001-num_acc") is None
    maintenance_id = registry.async_get_entity_id(
        "sensor", DOMAIN, "SERIAL-001-ore_prox_manut"
    )
    assert hass.states.get(maintenance_id).state == "937"

    # 2. A later partial response reveals just one real zero; a full reply adds the rest.
    controller.get_counters_for_stove.side_effect = None
    controller.get_counters_for_stove.return_value = Counters({"num_acc": 0})
    await _refresh_counters(hass, coordinator)
    await hass.async_block_till_done()
    ignition_id = registry.async_get_entity_id("sensor", DOMAIN, "SERIAL-001-num_acc")
    assert hass.states.get(ignition_id).state == "0"
    assert (
        registry.async_get_entity_id(
            "sensor", DOMAIN, "SERIAL-001-total_operating_hours"
        )
        is None
    )
    controller.get_counters_for_stove.return_value = Counters(counters_payload)
    await _refresh_counters(hass, coordinator)
    await hass.async_block_till_done()

    # 3. All seven counters share the stove, with translated names and lifetime statistics.
    for definition in _counter_bindings():
        unique_id = f"SERIAL-001-{definition.sensor_get_name}"
        entity_id = registry.async_get_entity_id("sensor", DOMAIN, unique_id)
        state = hass.states.get(entity_id)
        assert state.attributes["state_class"] == "total_increasing"
        assert (
            registry.async_get(entity_id).entity_category
            is er.EntityCategory.DIAGNOSTIC
        )
        assert (
            registry.async_get(entity_id).device_id
            == registry.async_get(maintenance_id).device_id
        )
        if definition.sensor_get_name != "num_acc":
            assert state.attributes["unit_of_measurement"] == "h"
            assert state.attributes["device_class"] == "duration"
    assert hass.states.get(ignition_id).name == "Living Room Ignition count"
    power_id = registry.async_get_entity_id(
        "sensor", DOMAIN, "SERIAL-001-cont_tot_t_lav1"
    )
    assert float(hass.states.get(power_id).state) == 0
    assert hass.states.get(maintenance_id).state == "937"

    # 4. Missing readings become unavailable; a failed refresh affects only statistics.
    controller.get_counters_for_stove.return_value = Counters({})
    await _refresh_counters(hass, coordinator)
    assert hass.states.get(ignition_id).state == "unavailable"
    controller.get_counters_for_stove.side_effect = MaestroConnectionException(
        "offline"
    )
    await _refresh_counters(hass, coordinator)
    climate_id = registry.async_get_entity_id("climate", DOMAIN, "SERIAL-001")
    assert hass.states.get(climate_id).state == "heat"
    assert hass.states.get(maintenance_id).state == "937"
    controller.get_counters_for_stove.side_effect = None
    controller.get_counters_for_stove.return_value = Counters(counters_payload)
    await _refresh_counters(hass, coordinator)
    await hass.async_block_till_done()
    matching = [
        item
        for item in er.async_entries_for_config_entry(registry, entry.entry_id)
        if item.unique_id == "SERIAL-001-num_acc"
    ]
    assert len(matching) == 1
    assert hass.states.get(ignition_id).state == "123"

    # 5. Live refresh and the first 59 minutes do not request the slow-changing counters.
    request_count = controller.get_counters_for_stove.await_count
    await coordinator.async_refresh()
    freezer.tick(timedelta(minutes=59))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done(wait_background_tasks=True)
    assert controller.get_counters_for_stove.await_count == request_count
    freezer.tick(timedelta(minutes=2))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done(wait_background_tasks=True)
    expected_count = request_count + 1
    assert controller.get_counters_for_stove.await_count == expected_count

    # 6. Unloading cancels all future statistics requests.
    assert await hass.config_entries.async_unload(entry.entry_id)
    freezer.tick(timedelta(hours=2))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done(wait_background_tasks=True)
    assert controller.get_counters_for_stove.await_count == expected_count


@pytest.mark.parametrize("polling_disabled", [False, True])
async def test_counter_availability_follows_cloud_without_extra_requests(
    hass, entry, controller, polling_disabled
):
    """Hide cached counters during cloud outages and restore them without hourly requests."""
    # 1. Discover a genuine zero through the real platforms and normal startup request.
    hass.config_entries.async_update_entry(entry, pref_disable_polling=polling_disabled)
    controller.get_counters_for_stove.return_value = Counters({"num_acc": 0})
    with (
        patch(
            "custom_components.maestro_mcz.MaestroController", return_value=controller
        ),
        patch("custom_components.maestro_mcz._has_mocked_folder", return_value=None),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
    account = entry.runtime_data.coordinator
    cache = account.cloud_stove("SERIAL-001")._cloud_provider
    registry = er.async_get(hass)
    ignition_id = registry.async_get_entity_id("sensor", DOMAIN, "SERIAL-001-num_acc")
    assert hass.states.get(ignition_id).state == "0"
    initial_requests = controller.get_counters_for_stove.await_count
    assert initial_requests == 1

    # 2. A live cloud failure immediately hides counters, before their hourly refresh.
    controller.get_stove_state_for_stove.side_effect = MaestroConnectionException(
        "cloud unavailable"
    )
    await account.async_refresh()
    await hass.async_block_till_done()
    assert not account.last_update_success
    assert cache.counters_update_success
    assert hass.states.get(ignition_id).state == "unavailable"
    assert controller.get_counters_for_stove.await_count == initial_requests

    # 3. Cloud recovery restores the saved zero without another statistics request.
    controller.get_stove_state_for_stove.side_effect = None
    await account.async_refresh()
    await hass.async_block_till_done()
    assert account.last_update_success
    assert hass.states.get(ignition_id).state == "0"
    assert controller.get_counters_for_stove.await_count == initial_requests

    # 4. An offline physical stove does not hide statistics when cloud access still works.
    controller.get_stove_status_for_stove.return_value.is_connected = False
    await account.async_refresh()
    await hass.async_block_till_done()
    assert account.last_update_success
    assert not account.stoves["SERIAL-001"].is_connected
    assert hass.states.get(ignition_id).state == "0"
    assert controller.get_counters_for_stove.await_count == initial_requests

    # 5. A statistics-only failure stays unavailable despite successful live updates.
    controller.get_counters_for_stove.side_effect = MaestroConnectionException(
        "statistics unavailable"
    )
    await _refresh_counters(hass, account)
    await account.async_refresh()
    await hass.async_block_till_done()
    assert account.last_update_success
    assert not cache.counters_update_success
    assert hass.states.get(ignition_id).state == "unavailable"
    assert controller.get_counters_for_stove.await_count == initial_requests + 1

    # 6. Unloading removes the shared listener and prevents later counter requests.
    assert account._listeners
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert not account._listeners
    account.async_set_updated_data(None)
    await hass.async_block_till_done()
    assert controller.get_counters_for_stove.await_count == initial_requests + 1


async def test_slow_counters_do_not_delay_controls(hass, entry, controller):
    """Slow statistics must not delay live updates or commands, and unloading must cancel them."""
    # 1. Statistics never finish, although ordinary stove requests work.
    started = asyncio.Event()
    cancelled = asyncio.Event()

    async def delayed_counters(_device_id, _device_name):
        """Represent a slow cloud reply without real network access."""
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    controller.get_counters_for_stove.side_effect = delayed_counters
    with (
        patch(
            "custom_components.maestro_mcz.MaestroController", return_value=controller
        ),
        patch("custom_components.maestro_mcz._has_mocked_folder", return_value=None),
    ):
        # 2. Setup finishes even while statistics are still loading.
        assert await hass.config_entries.async_setup(entry.entry_id)
        await asyncio.wait_for(started.wait(), timeout=1)

    # 3. A live update and real command finish while the counter endpoint is still waiting.
    registry = er.async_get(hass)
    climate_id = registry.async_get_entity_id("climate", DOMAIN, "SERIAL-001")
    assert hass.states.get(climate_id).state == "heat"
    coordinator = entry.runtime_data.coordinator
    await asyncio.wait_for(coordinator.async_refresh(), timeout=1)
    # Skip the ordinary post-command delay, not the actual command or its admission lock.
    with patch.object(coordinator, "update_data_after_set", new_callable=AsyncMock):
        await asyncio.wait_for(
            hass.services.async_call(
                "climate",
                "set_hvac_mode",
                {"entity_id": climate_id, "hvac_mode": "off"},
                blocking=True,
            ),
            timeout=1,
        )
    controller.activate_program_with_commands_for_stove.assert_awaited_once()
    assert controller.get_counters_for_stove.await_count == 1

    # 4. Removing the integration joins and cancels the outstanding independent request.
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert cancelled.is_set()
    assert all(
        item._fetch_task is None
        for item in (
            source.counters
            for source in coordinator.cloud_sources.values()
            if source.counters is not None
        )
    )


async def test_native_counter_interval_retries_without_live_polling(
    hass, entry, controller, freezer
):
    """A counter-only failure must wait its own hour, leaving frequent live updates healthy."""
    # 1. A normal Cloud setup gets live readings but its initial counter request fails.
    freezer.move_to("2026-01-02T03:04:05+00:00")
    controller.get_counters_for_stove.side_effect = MaestroConnectionException(
        "statistics unavailable"
    )
    with (
        patch(
            "custom_components.maestro_mcz.MaestroController", return_value=controller
        ),
        patch("custom_components.maestro_mcz._has_mocked_folder", return_value=None),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
    coordinator = entry.runtime_data.coordinator
    cache = coordinator.cloud_stove("SERIAL-001")._cloud_provider
    assert controller.get_counters_for_stove.await_count == 1
    assert coordinator.last_update_success
    assert not cache.counters_update_success
    assert cache.counters_updated_at is None
    acquisition = coordinator.cloud_sources["SERIAL-001"].counters
    assert not acquisition.last_update_success
    coordinator.update_interval = None
    coordinator._async_unsub_refresh()

    # 2. Live polling is off; native counter scheduling still waits its own hourly interval.
    for seconds in (10, 10, 3579):
        freezer.tick(timedelta(seconds=seconds))
        async_fire_time_changed(hass, dt_util.utcnow())
        await hass.async_block_till_done(wait_background_tasks=True)
        assert coordinator.last_update_success
        assert controller.get_counters_for_stove.await_count == 1

    # 3. The native interval recovers counters without a live poll and keeps their own time.
    controller.get_counters_for_stove.side_effect = None
    controller.get_counters_for_stove.return_value = Counters({"num_acc": 0})
    freezer.tick(timedelta(seconds=2))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done(wait_background_tasks=True)
    assert controller.get_counters_for_stove.await_count == 2
    captured = cache.counters_updated_at
    assert captured == dt_util.utcnow()
    freezer.tick(timedelta(seconds=10))
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    report = await async_get_config_entry_diagnostics(hass, entry)
    assert (
        report["devices"]["Living Room"]["cloud"]["counters"]["last_successful_update"]
        == captured.isoformat()
    )
    assert controller.get_counters_for_stove.await_count == 2
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_native_counter_retry_after_precedes_the_hourly_interval(
    hass, entry, controller, freezer
):
    """An explicit server pause must set the native retry time without restarting live polling."""
    # 1. Only the initial counter endpoint fails and asks for a two-minute pause.
    freezer.move_to("2026-01-02T03:04:05+00:00")
    hass.config_entries.async_update_entry(entry, pref_disable_polling=True)
    failure = MaestroConnectionException("statistics busy", retry_after=120)
    controller.get_counters_for_stove.side_effect = failure
    with (
        patch(
            "custom_components.maestro_mcz.MaestroController", return_value=controller
        ),
        patch("custom_components.maestro_mcz._has_mocked_folder", return_value=None),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
    coordinator = entry.runtime_data.coordinator
    acquisition = coordinator.cloud_sources["SERIAL-001"].counters
    assert acquisition.last_exception.retry_after == 120
    assert coordinator.last_update_success
    live_requests = controller.get_stove_status_for_stove.await_count

    # 2. The native callback does not run before the server's requested delay.
    controller.get_counters_for_stove.side_effect = None
    controller.get_counters_for_stove.return_value = Counters({"num_acc": 0})
    freezer.tick(timedelta(seconds=119))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done(wait_background_tasks=True)
    assert controller.get_counters_for_stove.await_count == 1

    # 3. After the delay, the ordinary sensor recovers without another live request.
    freezer.tick(timedelta(seconds=2))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done(wait_background_tasks=True)
    assert controller.get_counters_for_stove.await_count == 2
    assert acquisition.last_update_success
    assert controller.get_stove_status_for_stove.await_count == live_requests
    ignition = er.async_get(hass).async_get_entity_id(
        "sensor", DOMAIN, "SERIAL-001-num_acc"
    )
    assert hass.states.get(ignition).state == "0"
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_one_stoves_failure_does_not_break_anothers_statistics(
    hass, entry, controller, stove_info_payload
):
    """Keep counters isolated per stove when one cloud endpoint is unavailable."""
    # 1. Two stoves share an account, but only the second returns statistics.
    bedroom_payload = deepcopy(stove_info_payload)
    bedroom_payload["Node"].update(
        {"Id": "device-2", "UniqueCode": "SERIAL-002", "Name": "Bedroom"}
    )
    controller.retrieve_linked_stove_infos.return_value.append(
        StoveInfo(bedroom_payload)
    )

    async def counters_for_stove(device_id, _device_name):
        """Reject only the first stove's optional endpoint."""
        if device_id == "device-1":
            raise MaestroConnectionException("offline")
        return Counters({"num_acc": 7})

    controller.get_counters_for_stove.side_effect = counters_for_stove
    with (
        patch(
            "custom_components.maestro_mcz.MaestroController", return_value=controller
        ),
        patch("custom_components.maestro_mcz._has_mocked_folder", return_value=None),
    ):
        # 2. Load both devices through the real platforms.
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)

    # 3. The supported counter appears while both stoves retain working heating controls.
    registry = er.async_get(hass)
    assert registry.async_get_entity_id("sensor", DOMAIN, "SERIAL-001-num_acc") is None
    bedroom_id = registry.async_get_entity_id("sensor", DOMAIN, "SERIAL-002-num_acc")
    assert hass.states.get(bedroom_id).state == "7"
    for unique_code in ("SERIAL-001", "SERIAL-002"):
        climate_id = registry.async_get_entity_id("climate", DOMAIN, unique_code)
        assert hass.states.get(climate_id).state == "heat"
    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize("snapshot", ["unqueried", "recorded", "failed"])
async def test_diagnostics_and_mocked_preserve_counters(
    hass,
    entry,
    coordinator,
    controller,
    counters_payload,
    tmp_path,
    snapshot,
):
    """Make statistics problems reproducible without exporting serial numbers or changing units."""
    # 1. Attach unqueried, recorded, or failed counters to the account.
    cache = coordinator.cloud_stove("SERIAL-001")._cloud_provider
    controller.get_counters_for_stove.return_value = Counters(counters_payload)
    if snapshot != "unqueried":
        await _refresh_counters(hass, coordinator)
    if snapshot == "failed":
        controller.get_counters_for_stove.side_effect = MaestroConnectionException(
            "offline"
        )
        await _refresh_counters(hass, coordinator)

    # 2. Save the normal diagnostics download and read it with the mocked controller.
    report = await async_get_config_entry_diagnostics(hass, entry)
    statistics = report["devices"]["Living Room"]["cloud"]["counters"]
    assert "SERIAL-001" not in json.dumps(report)
    assert statistics["last_update_success"] is (snapshot == "recorded")
    (tmp_path / "report.json").write_text(
        json.dumps({"data": report}), encoding="utf-8"
    )
    mocked = MockedController(str(tmp_path))
    await mocked.retrieve_linked_stove_infos()
    restored = await mocked.get_counters_for_stove("device-1", "Living Room")

    # 3. Known values retain original units; unqueried snapshots and unknown stoves stay empty.
    if snapshot == "unqueried":
        assert restored == Counters({})
        assert statistics["last_successful_update"] is None
    else:
        assert asdict(restored) == statistics["values"]
        assert restored.ore_prox_manut == -3
        assert (
            statistics["last_successful_update"]
            == cache.counters_updated_at.isoformat()
        )
    assert await mocked.get_counters_for_stove("missing", "unknown") == Counters({})


@pytest.mark.parametrize(
    "saved", [None, [], {"values": []}, {"values": {"num_acc": "bad"}}]
)
async def test_mocked_handles_old_reports_and_rejects_malformed_counters(saved):
    """Read older diagnostics without inventing statistics and reject invalid saved data."""
    # 1. Describe an older or malformed saved statistics section for one stove.
    mocked = MockedController(None)
    mocked._mocked_stoves[("device-1", "Living Room")] = Mock(counters=saved)

    # 2. Old reports stay empty; malformed reports must fail rather than hide corrupt readings.
    if saved is None:
        restored = await mocked.get_counters_for_stove("device-1", "Living Room")
        assert restored == Counters({})
    else:
        with pytest.raises((TypeError, ValueError)):
            await mocked.get_counters_for_stove("device-1", "Living Room")
