"""Exercise provisional transport policy through real HA lifecycle and ownership."""

import asyncio
import logging
from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from functools import partial
from unittest.mock import AsyncMock, Mock, call, patch
from zoneinfo import ZoneInfo

import pytest
from bleak.backends.device import BLEDevice
from bleak.exc import BleakError
from bleak_retry_connector import BleakOutOfConnectionSlotsError
from habluetooth import BaseHaScanner, BluetoothScannerDevice, HaBluetoothConnector
from homeassistant.components import bluetooth
from homeassistant.components.climate import ClimateEntityFeature
from homeassistant.components.fan import FanEntityFeature
from homeassistant.components.labs import async_update_preview_feature
from homeassistant.const import EVENT_STATE_CHANGED, UnitOfTemperature, UnitOfTime
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.update_coordinator import UpdateFailed
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed

from custom_components.maestro_mcz import async_unload_entry
from custom_components.maestro_mcz.const import (
    CONF_BLE_ASSOCIATIONS,
    CONF_CONNECTION_PREFERENCE,
    CONF_STOVE_METADATA,
    DOMAIN,
    PREVIEW_BLE_PAIRING,
)
from custom_components.maestro_mcz.const import (
    BleConnectionPreference as Mode,
)
from custom_components.maestro_mcz.coordinator import (
    BlePairingConnection,
    MczAccountCoordinator,
    MczRuntimeData,
    StoveTransportState,
    async_close_ble_pairing,
    ble_pairing_connections,
)
from custom_components.maestro_mcz.diagnostics import async_get_config_entry_diagnostics
from custom_components.maestro_mcz.maestro.ble import binding_types
from custom_components.maestro_mcz.maestro.ble import feature_bindings as ble_bindings
from custom_components.maestro_mcz.maestro.ble.binding_types import BleReadingBinding
from custom_components.maestro_mcz.maestro.ble.ble_client import (
    MczBleAuthError,
    MczBleClient,
    MczBleConfigurationError,
    MczBleModbusError,
    MczBleProtocolError,
)
from custom_components.maestro_mcz.maestro.ble.controller import (
    controller as ble_controller,
)
from custom_components.maestro_mcz.maestro.ble.controller.controller_interface import (
    BleRegisterValues,
)
from custom_components.maestro_mcz.maestro.ble.data import BleData
from custom_components.maestro_mcz.maestro.ble.operations.readings import BleReading
from custom_components.maestro_mcz.maestro.cloud.binding_types import (
    CloudResponseSource,
)
from custom_components.maestro_mcz.maestro.cloud.controller.controller import (
    MaestroAuthenticationException,
    MaestroConnectionException,
)
from custom_components.maestro_mcz.maestro.cloud.controller.mocked_controller import (
    MockedController,
)
from custom_components.maestro_mcz.maestro.cloud.model_features import (
    decode_model_features,
)
from custom_components.maestro_mcz.maestro.cloud.model_metadata import SavedModelError
from custom_components.maestro_mcz.maestro.cloud.operations.readings import CloudReading
from custom_components.maestro_mcz.maestro.cloud.responses.consumption import (
    ConsumptionHistory,
)
from custom_components.maestro_mcz.maestro.cloud.responses.counters import Counters
from custom_components.maestro_mcz.maestro.cloud.responses.model import (
    Configuration,
    Model,
    ModelConfiguration,
)
from custom_components.maestro_mcz.maestro.cloud.responses.stove_info import StoveInfo
from custom_components.maestro_mcz.maestro.features.catalogue import StoveFeatures
from custom_components.maestro_mcz.maestro.features.errors import FeatureUnavailable
from custom_components.maestro_mcz.maestro.features.identity import StoveIdentity
from custom_components.maestro_mcz.maestro.features.installation import ModelRequirement
from custom_components.maestro_mcz.maestro.features.types import (
    FeatureDefinition,
    NumericRange,
    ValueKind,
)
from custom_components.maestro_mcz.maestro.features.water_heater import (
    WaterHeaterTargetError,
)
from custom_components.maestro_mcz.model_cache import ModelCache
from custom_components.maestro_mcz.runtime.ble import BleSourceRuntime
from custom_components.maestro_mcz.transport_failover import TransportFailover

CODE = "SERIAL-001"


async def test_confirmed_ble_address_identifies_existing_stove_without_pinning_proxy(
    hass, entry, pilot, device_registry
):
    """HA must match a verified Bluetooth address to the existing stove while owning route selection."""
    # 1. A paired stove stays Cloud-only; exposing its identity must not connect or scan.
    start, clients, _, _ = pilot
    coordinator = await start(Mode.CLOUD_ONLY)
    device = device_registry.async_get_device_by_identifier(
        (DOMAIN, CODE), entry.entry_id
    )
    assert device is not None
    assert device.connections == {(dr.CONNECTION_BLUETOOTH, "AA:BB:CC:DD:EE:FF")}
    assert device.via_device_id is None
    assert not clients
    original_id = device.id
    device_registry.async_update_device(
        original_id,
        name_by_user="Sample stove",
        new_connections={
            *device.connections,
            (dr.CONNECTION_NETWORK_MAC, "00:11:22:33:44:55"),
        },
    )
    # 2. A changed confirmed address updates only identity, preserving other registry data.
    association = {
        **entry.data[CONF_BLE_ASSOCIATIONS][CODE],
        "address": "AA:BB:CC:DD:EE:01",
    }
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, CONF_BLE_ASSOCIATIONS: {CODE: association}}
    )
    await coordinator.async_reconcile_transports(reset=True)
    device = device_registry.async_get(original_id)
    assert device is not None
    assert device.connections == {
        (dr.CONNECTION_BLUETOOTH, "AA:BB:CC:DD:EE:01"),
        (dr.CONNECTION_NETWORK_MAC, "00:11:22:33:44:55"),
    }
    assert device.name_by_user == "Sample stove"
    assert device.via_device_id is None
    assert not clients
    # 3. Revoked association removes only Bluetooth identity, not the stove or other connections.
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, CONF_BLE_ASSOCIATIONS: {}}
    )
    await coordinator.async_reconcile_transports(reset=True)
    device = device_registry.async_get(original_id)
    assert device is not None
    assert device.connections == {(dr.CONNECTION_NETWORK_MAC, "00:11:22:33:44:55")}
    assert device.name_by_user == "Sample stove"


async def test_unconfirmed_ble_association_does_not_publish_bluetooth_identity(
    hass, entry, pilot, device_registry
):
    """An address alone must not identify a stove whose physical serial confirmation does not match."""
    # 1. Existing ordinary entities share one registered physical stove.
    start, clients, _, _ = pilot
    coordinator = await start(Mode.CLOUD_ONLY)
    original = device_registry.async_get_device_by_identifier(
        (DOMAIN, CODE), entry.entry_id
    )
    assert original is not None
    # 2. Invalidate the serial confirmation while leaving the address in configuration.
    association = {
        **entry.data[CONF_BLE_ASSOCIATIONS][CODE],
        "serial_number": "ANOTHER-STOVE",
    }
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, CONF_BLE_ASSOCIATIONS: {CODE: association}}
    )
    await coordinator.async_reconcile_transports(reset=True)
    # 3. No Bluetooth match or physical connection is fabricated from that unconfirmed address.
    device = device_registry.async_get(original.id)
    assert device is not None
    assert not device.connections
    assert not clients


@pytest.fixture
def pellet_probe_model(controller, configuration):
    """Advertise a probe capability without claiming the accessory is currently enabled."""
    group = ModelConfiguration(
        {
            "ConfigurationName": "Sensore Livello Pellet",
            "ConfigurationId": "sample-probe-group",
            "Timed": False,
            "Limitations": None,
            "Configurations": [configuration("sens_liv_pellet")],
        }
    )
    controller.get_stove_model_for_stove.return_value.model_configurations.append(group)
    return group


async def test_ble_pellet_warning_retains_existing_entity_and_cloud_behavior(
    hass, entry, controller, pilot, entity_registry, pellet_probe_model
):
    """A native warning must use the existing probe entity and batches while retaining Cloud's own observations."""
    # 1. A customized registry entry predates a first BLE sample, with no Cloud probe reading.
    original = entity_registry.async_get_or_create(
        "binary_sensor", DOMAIN, f"{CODE}-sens_liv_pel", config_entry=entry
    )
    entity_registry.async_update_entity(
        original.entity_id, name="Sample hopper warning"
    )
    live, settings = sample_live_values(), [0] * 48
    settings[23], live[17] = 1, 0
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY, settings_words=settings, live_words=live)
    entity = hass.data["entity_components"]["binary_sensor"].get_entity(
        original.entity_id
    )
    operation = entity._feature
    assert hass.states.get(original.entity_id).state == "on"
    controller.get_stove_state_for_stove.assert_not_awaited()
    controller.get_stove_status_for_stove.assert_not_awaited()

    # 2. Fresh input clears the warning through the same operation and five normal batches.
    clients[0].read_registers.reset_mock()
    live[17] = 1 << 7
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(original.entity_id).state == "off"
    assert clients[0].read_registers.await_args_list == [
        call(800, 67),
        call(700, 30),
        call(1000, 48),
        call(1789, 2),
        call(900, 11),
    ]
    assert entity._feature is operation
    assert entity_registry.async_get(original.entity_id).id == original.id
    assert entity_registry.async_get(original.entity_id).name == "Sample hopper warning"

    # 3. Cloud mode uses its existing source and inverted meaning without a duplicate entity.
    controller.get_stove_status_for_stove.return_value.sens_liv_pellet = True
    controller.get_stove_status_for_stove.return_value.sens_liv_pel = False
    association = {
        **entry.data[CONF_BLE_ASSOCIATIONS][CODE],
        CONF_CONNECTION_PREFERENCE: Mode.CLOUD_ONLY.value,
    }
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, CONF_BLE_ASSOCIATIONS: {CODE: association}}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(original.entity_id).state == "on"
    assert entity._feature is operation
    assert entity_registry.async_get(original.entity_id).id == original.id
    clients[0].write_register.assert_not_awaited()


@pytest.mark.parametrize("enabled", [0, 2, 0xFFFF])
async def test_saved_pellet_probe_discovers_late_and_retains_identity(
    hass, entry, controller, pilot, entity_registry, pellet_probe_model, enabled
):
    """Saved metadata plus later native equipment evidence must discover once without needing Cloud samples."""
    # 1. Restart from saved metadata while native configuration does not establish an enabled probe.
    live, settings = sample_live_values(), [0] * 48
    settings[23], live[17] = enabled, 0
    start, clients, _, _ = pilot
    await start(Mode.BLE_ONLY, settings_words=settings, live_words=live)
    controller.reset_mock()
    controller.retrieve_linked_stove_infos.side_effect = AssertionError(
        "Unexpected Cloud discovery"
    )
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    coordinator = entry.runtime_data.coordinator
    assert (
        entity_registry.async_get_entity_id(
            "binary_sensor", DOMAIN, f"{CODE}-sens_liv_pel"
        )
        is None
    )

    # 2. Current native configuration enables the probe and ordinary publication adds its entity.
    settings[23] = 1
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    entity_id = entity_registry.async_get_entity_id(
        "binary_sensor", DOMAIN, f"{CODE}-sens_liv_pel"
    )
    original = entity_registry.async_get(entity_id)
    assert hass.states.get(entity_id).state == "on"
    entity_registry.async_update_entity(entity_id, name="Sample reserve warning")
    entity = hass.data["entity_components"]["binary_sensor"].get_entity(entity_id)
    operation = entity._feature

    # 3. Equipment revocation and restoration change availability, never truth to a fabricated OK.
    settings[23] = enabled
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(entity_id).state == "unavailable"
    settings[23], live[17] = 1, 1 << 7
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(entity_id).state == "off"
    assert entity._feature is operation
    assert entity_registry.async_get(entity_id).id == original.id
    assert entity_registry.async_get(entity_id).name == "Sample reserve warning"
    controller.get_stove_state_for_stove.assert_not_awaited()
    controller.get_stove_status_for_stove.assert_not_awaited()
    controller.get_stove_model_for_stove.assert_not_awaited()
    controller.retrieve_linked_stove_infos.assert_not_awaited()
    clients[-1].write_register.assert_not_awaited()


async def test_ble_pellet_probe_needs_model_capability_and_restores_same_entity(
    hass, controller, pilot, entity_registry, pellet_probe_model
):
    """Plausible inputs alone cannot establish model support, and support changes must not replace the consumer."""
    # 1. Enabled equipment and low input arrive without the model's probe declaration.
    model = controller.get_stove_model_for_stove.return_value
    model.model_configurations.remove(pellet_probe_model)
    live, settings = sample_live_values(), [0] * 48
    settings[23], live[17] = 1, 0
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY, settings_words=settings, live_words=live)
    assert (
        entity_registry.async_get_entity_id(
            "binary_sensor", DOMAIN, f"{CODE}-sens_liv_pel"
        )
        is None
    )

    # 2. Adding actual model support allows late ordinary discovery with native evidence.
    cloud = coordinator.cloud_stove(CODE)
    cloud.Model.model_configurations.append(pellet_probe_model)
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    entity_id = entity_registry.async_get_entity_id(
        "binary_sensor", DOMAIN, f"{CODE}-sens_liv_pel"
    )
    original = entity_registry.async_get(entity_id)
    assert hass.states.get(entity_id).state == "on"
    entity = hass.data["entity_components"]["binary_sensor"].get_entity(entity_id)
    operation = entity._feature

    # 3. Removing model support revokes availability; restoration preserves identity.
    cloud.Model.model_configurations.remove(pellet_probe_model)
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(entity_id).state == "unavailable"
    cloud.Model.model_configurations.append(pellet_probe_model)
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(entity_id).state == "on"
    assert entity._feature is operation
    assert entity_registry.async_get(entity_id).id == original.id
    clients[0].write_register.assert_not_awaited()


async def test_alarm_reset_keeps_button_identity_and_observed_alarm_state(
    hass, entry, controller, pilot, entity_registry, immediate_command_refreshes
):
    """The existing button must request BLE reset without fabricating fault clearance or replacing its registry entry."""
    # 1. A customized existing button belongs to a stove with a current alarm.
    original = entity_registry.async_get_or_create(
        "button", DOMAIN, f"{CODE}-com_reset_allarm", config_entry=entry
    )
    entity_registry.async_update_entity(original.entity_id, name="Sample reset")
    words = [0] * 67
    words[:4] = [0, 0xFFFF, 4, 5]
    words[6] = 210
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY, status_words=words)
    cloud = coordinator.cloud_stove(CODE)
    cloud._cloud_provider._status = deepcopy(
        controller.get_stove_status_for_stove.return_value
    )
    cloud.Status.last_alarm = "A05"
    operation = coordinator.stoves[CODE].features.actions[0].operation
    alarm_id = "binary_sensor.living_room_alarm"
    before = hass.states.get("sensor.living_room_current_state").state
    assert hass.states.get(alarm_id).state == "on"

    # 2. A normal button press requests exactly one reset and refreshes actual observations.
    clients[0].read_registers.reset_mock()
    await hass.services.async_call(
        "button", "press", {"entity_id": original.entity_id}, blocking=True
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    clients[0].write_register.assert_awaited_once_with(907, 1)
    clients[0].write_registers.assert_not_awaited()
    controller.activate_program_with_commands_for_stove.assert_not_awaited()
    assert hass.states.get(alarm_id).state == "on"
    assert hass.states.get("sensor.living_room_current_state").state == before
    assert cloud.Status.last_alarm == "A05"
    assert entity_registry.async_get(original.entity_id).id == original.id
    assert entity_registry.async_get(original.entity_id).name == "Sample reset"
    assert coordinator.stoves[CODE].features.actions[0].operation is operation

    # 3. Only a fresh status update reports clearance, without changing historical evidence.
    words[2:4] = [0, 0]
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(alarm_id).state == "off"
    assert cloud.Status.last_alarm == "A05"
    assert clients[0].write_register.await_count == 1

    # 4. Switching sources keeps that same button and restores its existing Cloud command.
    association = {
        **entry.data[CONF_BLE_ASSOCIATIONS][CODE],
        CONF_CONNECTION_PREFERENCE: Mode.CLOUD_ONLY.value,
    }
    cloud.Status.is_connected = True
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, CONF_BLE_ASSOCIATIONS: {CODE: association}}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    await hass.services.async_call(
        "button", "press", {"entity_id": original.entity_id}, blocking=True
    )
    controller.activate_program_with_commands_for_stove.assert_awaited_once()
    assert clients[0].write_register.await_count == 1
    assert coordinator.stoves[CODE].features.actions[0].operation is operation
    assert entity_registry.async_get(original.entity_id).id == original.id
    assert entity_registry.async_get(original.entity_id).name == "Sample reset"


@pytest.mark.parametrize(
    "change", ["disabled", "unusable", "missing", "disconnected", "ineligible", "cloud"]
)
async def test_alarm_reset_revalidates_queued_model_and_connection(pilot, change):
    """An explicit reset queued behind another command must not outlive model support or BLE ownership."""
    # 1. Hold admission after the supported action has been selected.
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY)
    cloud = coordinator.cloud_stove(CODE)
    operation = coordinator.stoves[CODE].features.actions[0].operation
    group = cloud.find_group("Reset Allarme")
    async with coordinator._transport_lock:
        command = asyncio.create_task(operation.invoke())
        await asyncio.sleep(0)
        assert not command.done()

        # 2. Revoke the relevant permission or connection before the queued request enters.
        if change == "disabled":
            group.configurations[0].enabled = False
        elif change == "unusable":
            group.configurations[0].type = "int"
            group.configurations[0].mappings = {}
        elif change == "missing":
            cloud.Model.model_configurations.remove(group)
            coordinator.prepare_transport_features()
        elif change == "disconnected":
            clients[0].is_connected = False
        elif change == "ineligible":
            cloud.Model.sensor_set_type_id = "different-sensor-set"
        else:
            coordinator.transports[CODE].phase = "cloud"

    # 3. No stale command, Cloud replay or neighbouring write reaches either boundary.
    with pytest.raises(FeatureUnavailable):
        await command
    clients[0].write_register.assert_not_awaited()
    clients[0].write_registers.assert_not_awaited()


@pytest.mark.parametrize("failure", ["timeout", "malformed", "cancelled"])
async def test_alarm_reset_uncertainty_closes_without_replay(
    controller, pilot, failure
):
    """A possibly executed reset must close its BLE session and retain failure evidence without repeating the action."""
    # 1. A physical boundary records submission but cannot confirm the reset.
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY)
    operation = coordinator.stoves[CODE].features.actions[0].operation
    submitted = asyncio.Event()

    async def write(address, value):
        submitted.set()
        if failure == "cancelled":
            await asyncio.Event().wait()
        if failure == "timeout":
            raise TimeoutError("Uncertain acknowledgment")
        raise MczBleProtocolError("Mismatched acknowledgment")

    clients[0].write_register.side_effect = write

    # 2. Propagate the original uncertainty or cancellation to the explicit caller.
    command = asyncio.create_task(operation.invoke())
    await submitted.wait()
    if failure == "cancelled":
        command.cancel()
        expected = asyncio.CancelledError
    else:
        expected = TimeoutError if failure == "timeout" else MczBleProtocolError
    with pytest.raises(expected):
        await command

    # 3. Cleanup and safe diagnostics do not resend, reroute or claim observed success.
    clients[0].write_register.assert_awaited_once_with(907, 1)
    clients[0].write_registers.assert_not_awaited()
    clients[0].disconnect.assert_awaited_once()
    controller.activate_program_with_commands_for_stove.assert_not_awaited()
    assert not operation.available
    assert coordinator.transports[CODE].last_failure.stage == "command"


async def test_saved_model_reset_needs_no_cloud_or_current_alarm(
    hass, entry, controller, pilot, entity_registry, immediate_command_refreshes
):
    """Saved reset metadata must enable the existing BLE button without Cloud readings or a current fault."""
    # 1. Save a confirmed model, then prevent Cloud discovery during the next setup.
    start, clients, _, _ = pilot
    await start(Mode.BLE_ONLY)
    original = entity_registry.async_get("button.living_room_alarm_reset")
    assert original is not None
    controller.reset_mock()
    controller.retrieve_linked_stove_infos.side_effect = AssertionError(
        "Unexpected Cloud request"
    )

    # 2. Account-free setup restores the ordinary button and accepts an explicit request.
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    coordinator = entry.runtime_data.coordinator
    with pytest.raises(FeatureUnavailable, match="No Cloud account"):
        coordinator.cloud_stove(CODE)
    await hass.services.async_call(
        "button", "press", {"entity_id": original.entity_id}, blocking=True
    )

    # 3. No Cloud request, alarm-class prerequisite or replacement identity is introduced.
    clients[-1].write_register.assert_awaited_once_with(907, 1)
    assert entity_registry.async_get(original.entity_id).id == original.id
    controller.retrieve_linked_stove_infos.assert_not_awaited()
    controller.get_stove_model_for_stove.assert_not_awaited()
    controller.get_stove_status_for_stove.assert_not_awaited()
    controller.activate_program_with_commands_for_stove.assert_not_awaited()


async def test_alarm_reset_model_removal_and_restore_reuses_operation(hass, pilot):
    """Removing advertised reset support must revoke retained requests and restoring it must reuse the consumer."""
    # 1. Retain the operation already handed to the ordinary button.
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY)
    cloud = coordinator.cloud_stove(CODE)
    operation = coordinator.stoves[CODE].features.actions[0].operation
    original_model = deepcopy(cloud.Model)
    reduced = deepcopy(original_model)
    reduced.model_configurations = [
        group
        for group in reduced.model_configurations
        if group.configuration_name != "Reset Allarme"
    ]

    # 2. Support loss disables the old consumer instead of leaving a command behind.
    cloud._model = reduced
    await coordinator.async_reconcile_transports()
    assert not operation.available
    with pytest.raises(FeatureUnavailable):
        await operation.invoke()
    clients[0].write_register.assert_not_awaited()

    # 3. Restoring model support reconnects the retained operation, not a second button.
    cloud._model = original_model
    await coordinator.async_reconcile_transports()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert coordinator.stoves[CODE].features.actions[0].operation is operation
    await operation.invoke()
    clients[0].write_register.assert_awaited_once_with(907, 1)


@pytest.mark.parametrize(
    "zone,requested,expected_words,expected_local",
    [
        (
            "UTC",
            "2026-12-31T23:58:57+00:00",
            (0x0C1F, 2026, 0x3A17, 0x0339, 0x0101),
            "2026-12-31T23:58:57+00:00",
        ),
        (
            "Europe/Brussels",
            "2026-12-31T23:58:57+00:00",
            (0x0101, 2027, 0x3A00, 0x0439, 0x0101),
            "2027-01-01T00:58:57+01:00",
        ),
        (
            "UTC",
            "2000-02-29T00:00:00+00:00",
            (0x021D, 2000, 0, 0x0100, 0x0101),
            "2000-02-29T00:00:00+00:00",
        ),
        (
            "Europe/Brussels",
            "2028-06-30T22:12:34+00:00",
            (0x0701, 2028, 0x0C00, 0x0522, 0x0101),
            "2028-07-01T00:12:34+02:00",
        ),
    ],
)
async def test_existing_datetime_and_sync_share_ble_calendar_commands(
    hass,
    entry,
    controller,
    pilot,
    entity_registry,
    zone,
    requested,
    expected_words,
    expected_local,
):
    """Both existing controls must keep identity, timezone and observed state across Cloud/BLE switching."""
    # 1. A user has enabled and renamed the existing, default-disabled datetime entity.
    original = entity_registry.async_get_or_create(
        "datetime",
        DOMAIN,
        f"{CODE}-giorno",
        config_entry=entry,
    )
    entity_registry.async_update_entity(original.entity_id, name="Sample calendar")
    clock_words = sample_clock_values()
    start, clients, _, _ = pilot
    with patch.object(dt_util, "DEFAULT_TIME_ZONE", ZoneInfo(zone)):
        coordinator = await start(Mode.CLOUD_WITH_BLE_FAILOVER, clock_words=clock_words)
        cloud = coordinator.cloud_stove(CODE)
        entity_id = original.entity_id
        before = hass.states.get(entity_id)
        date_entity = hass.data["entity_components"]["datetime"].get_entity(entity_id)
        assert not date_entity._description.enabled_by_default
        assert date_entity.weekday == 4
        assert date_entity.am_pm is True
        sync_id = entity_registry.async_get_entity_id(
            "button", DOMAIN, f"{CODE}-giorno"
        )
        sync_registry = entity_registry.async_get(sync_id)
        operation = date_entity._clock

        # 2. Failover uses one shared capture and one atomic calendar write per explicit action.
        cloud.Status.is_connected = False
        await coordinator.async_refresh()
        await hass.async_block_till_done(wait_background_tasks=True)
        state = coordinator.transports[CODE]
        assert hass.states.get(entity_id).state == before.state
        assert (
            state.features.clocks[0].sources["ble"].data
            is state.features.clock_sync[0].sources["ble"].data
        )
        now = datetime.fromisoformat(requested)
        with (
            patch.object(
                coordinator, "update_data_after_set", new_callable=AsyncMock
            ) as refresh,
            patch.object(
                cloud, "activateProgramMultipleCommands", new_callable=AsyncMock
            ) as cloud_write,
            patch(
                "custom_components.maestro_mcz.button.dt_util.utcnow", return_value=now
            ),
        ):
            await hass.services.async_call(
                "datetime",
                "set_value",
                {"entity_id": entity_id, "datetime": requested},
                blocking=True,
            )
            await hass.services.async_call(
                "button",
                "press",
                {"entity_id": sync_id},
                blocking=True,
            )
        assert clients[0].write_registers.await_args_list == [
            call(900, expected_words),
            call(900, expected_words),
        ]
        clients[0].write_register.assert_not_awaited()
        cloud_write.assert_not_awaited()
        assert refresh.await_count == 3
        assert hass.states.get(entity_id).state == before.state

        # 3. Only a fresh complete batch changes readback; restoring Cloud retains both registry entries.
        clock_words[:5] = expected_words
        clock_words[4] = 1
        await coordinator.async_refresh()
        await hass.async_block_till_done(wait_background_tasks=True)
        assert date_entity.native_value == datetime.fromisoformat(expected_local)
        assert date_entity.weekday == expected_words[3] >> 8
        assert date_entity.am_pm is True
        assert date_entity._clock is operation
        association = dict(entry.data[CONF_BLE_ASSOCIATIONS][CODE])
        association[CONF_CONNECTION_PREFERENCE] = Mode.CLOUD_ONLY.value
        cloud.Status.is_connected = True
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_BLE_ASSOCIATIONS: {CODE: association}}
        )
        await hass.async_block_till_done(wait_background_tasks=True)
        await coordinator.async_refresh()
        await hass.async_block_till_done(wait_background_tasks=True)
        assert hass.states.get(entity_id).state == before.state
        assert entity_registry.async_get(entity_id).id == original.id
        assert entity_registry.async_get(entity_id).name == "Sample calendar"
        assert entity_registry.async_get(sync_id).id == sync_registry.id
        assert date_entity._clock is operation


async def test_clock_model_changes_revoke_and_restore_existing_operations(
    hass, entry, pilot, entity_registry
):
    """Partial or removed clock declarations cannot acquire extra writes from a captured calendar."""
    # 1. The ordinary BLE clock is backed by all model-advertised calendar components.
    original = entity_registry.async_get_or_create(
        "datetime", DOMAIN, f"{CODE}-giorno", config_entry=entry
    )
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY)
    cloud = coordinator.cloud_stove(CODE)
    state = coordinator.transports[CODE]
    operations = [
        state.features.clocks[0].operation,
        state.features.clock_sync[0].operation,
    ]
    original_model = deepcopy(cloud.Model)
    partial = deepcopy(original_model)
    group = next(
        group
        for group in partial.model_configurations
        if group.configuration_name == "Orodatario"
    )
    group.configurations = [
        control for control in group.configurations if control.sensor_name != "secondi"
    ]

    # 2. A missing component, then the whole group, revokes both commands without removing identity.
    for model in (partial, deepcopy(partial)):
        if model is not partial:
            model.model_configurations.remove(
                next(
                    group
                    for group in model.model_configurations
                    if group.configuration_name == "Orodatario"
                )
            )
        cloud._model = model
        await coordinator.async_reconcile_transports()
        for operation in operations:
            assert not operation.available
            with pytest.raises(FeatureUnavailable):
                await operation.set_value(datetime(2028, 1, 1, tzinfo=UTC))
    clients[0].write_registers.assert_not_awaited()

    # 3. Restoring declared support and fresh observations reuses the consumer operations.
    cloud._model = original_model
    await coordinator.async_reconcile_transports()
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert state.features.clocks[0].operation is operations[0]
    assert state.features.clock_sync[0].operation is operations[1]
    assert all(operation.available for operation in operations)
    assert entity_registry.async_get(original.entity_id).id == original.id


async def test_saved_model_clock_needs_no_cloud_implementation(
    hass, entry, controller, pilot, entity_registry
):
    """Saved declarations must allow both existing clock controls without inventing Cloud access."""
    # 1. A normal setup saves the complete model and existing registry identities.
    original = entity_registry.async_get_or_create(
        "datetime", DOMAIN, f"{CODE}-giorno", config_entry=entry
    )
    start, clients, _, _ = pilot
    await start(Mode.BLE_ONLY)
    original_state = hass.states.get(original.entity_id).state
    controller.reset_mock()
    controller.retrieve_linked_stove_infos.side_effect = AssertionError(
        "Unexpected Cloud request"
    )
    # 2. Account-free recovery prepares the same BLE clock from normalized model components.
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    coordinator = entry.runtime_data.coordinator
    state = coordinator.transports[CODE]
    for resource in (*state.features.clocks, *state.features.clock_sync):
        assert "cloud" not in resource.sources
    coordinator._wire_readings(CODE, coordinator.stoves[CODE], state)
    for resource in (*state.features.clocks, *state.features.clock_sync):
        assert resource.operation.available
        assert resource.operation.writable
        await resource.operation.set_value(
            datetime(2028, 1, 1, tzinfo=dt_util.DEFAULT_TIME_ZONE)
        )
    # 3. Only the exact calendar commit is sent, and neither a host default nor Cloud supplies readback.
    assert clients[-1].write_registers.await_args_list == [
        call(900, (0x0101, 2028, 0, 0x0500, 0x0101)),
        call(900, (0x0101, 2028, 0, 0x0500, 0x0101)),
    ]
    assert hass.states.get(original.entity_id).state == original_state
    assert entity_registry.async_get(original.entity_id).id == original.id
    controller.retrieve_linked_stove_infos.assert_not_awaited()
    controller.get_stove_model_for_stove.assert_not_awaited()


@pytest.mark.parametrize("outcome", ["acknowledged", "cancelled", "uncertain"])
async def test_calendar_command_is_joined_before_unload(hass, entry, pilot, outcome):
    """Unload must join one pending calendar command; cancellation or uncertain acknowledgment never replays it."""
    # 1. Hold the physical boundary after one calendar command has been submitted.
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY)
    submitted, release = asyncio.Event(), asyncio.Event()

    async def write(address, values):
        submitted.set()
        await release.wait()
        if outcome == "uncertain":
            raise MczBleProtocolError("Uncertain calendar acknowledgment")

    clients[0].write_registers.side_effect = write
    operation = coordinator.transports[CODE].features.clocks[0].operation
    command = asyncio.create_task(operation.set_value(datetime(2028, 1, 1, tzinfo=UTC)))
    await submitted.wait()
    # 2. Unload cannot release this client or overlap it with another owner.
    unload = asyncio.create_task(hass.config_entries.async_unload(entry.entry_id))
    await asyncio.sleep(0)
    assert not unload.done()
    assert clients[0].is_connected
    if outcome == "cancelled":
        command.cancel()
        with pytest.raises(asyncio.CancelledError):
            await command
    else:
        release.set()
        if outcome == "uncertain":
            with pytest.raises(MczBleProtocolError):
                await command
        else:
            await command
    # 3. Cleanup joins the command without retry, rollback or Cloud replay.
    assert await unload
    assert not clients[0].is_connected
    clients[0].write_registers.assert_awaited_once()
    clients[0].write_register.assert_not_awaited()


def set_climate_model(controller, *, target_number=1):
    """Select an existing room thermostat alternative and the ordinary M2 preset list."""
    model = controller.get_stove_model_for_stove.return_value
    for group in model.model_configurations:
        if group.configuration_name == "Set_amb_temp":
            group.configurations[0].sensor_name = f"set_amb{target_number}"
        if group.configuration_name == "set_mod":
            control = group.configurations[0]
            control.variants = ["manual", "dynamic", "overnight", "comfort", "turbo"]
            control.mappings = dict(zip(control.variants, range(5), strict=True))
    setattr(
        controller.get_stove_status_for_stove.return_value,
        f"set_amb{target_number}",
        22.0,
    )


@pytest.mark.parametrize("target_number", [1, 2, 3])
async def test_existing_climate_keeps_identity_and_all_commands_on_ble(
    hass, entry, controller, pilot, entity_registry, target_number
):
    """The ordinary thermostat must retain its complete model-supported UI and registry identity over BLE."""
    # 1. Cloud exposes the existing composite and selected target alternative.
    set_climate_model(controller, target_number=target_number)
    start, clients, _, _ = pilot
    coordinator = await start(Mode.CLOUD_WITH_BLE_FAILOVER, powered_off=True)
    cloud = coordinator.cloud_stove(CODE)
    operation = coordinator.stoves[CODE].features.climates[0].operation
    entity_id = entity_registry.async_get_entity_id("climate", DOMAIN, CODE)
    original = entity_registry.async_get(entity_id)
    original_state = hass.states.get(entity_id)
    assert original_state.state == "heat"
    assert original_state.attributes["preset_modes"] == [
        "manual",
        "auto",
        "overnight",
        "comfort",
        "turbo",
    ]
    with (
        patch.object(coordinator, "update_data_after_set", new_callable=AsyncMock),
        patch.object(cloud, "activateProgram", new_callable=AsyncMock) as cloud_write,
    ):
        await hass.services.async_call(
            "climate",
            "set_temperature",
            {"entity_id": entity_id, "temperature": 21.5},
            blocking=True,
        )
        assert cloud_write.await_args.args[2] == 21.5
        cloud_write.reset_mock()

        # 2. BLE executes all existing climate operations, without predicting their observed result.
        cloud.Status.is_connected = False
        await coordinator.async_refresh()
        await hass.async_block_till_done(wait_background_tasks=True)
        assert hass.states.get(entity_id).state == "off"
        for service, data, expected in (
            ("set_temperature", {"temperature": 21.5}, (1014 + target_number, 215)),
            ("set_hvac_mode", {"hvac_mode": "heat"}, (906, 1)),
            *(
                ("set_preset_mode", {"preset_mode": preset}, (1001, word))
                for word, preset in enumerate(
                    ("manual", "auto", "overnight", "comfort", "turbo")
                )
            ),
        ):
            clients[0].write_register.reset_mock()
            await hass.services.async_call(
                "climate", service, {"entity_id": entity_id, **data}, blocking=True
            )
            clients[0].write_register.assert_awaited_once_with(*expected)
        cloud_write.assert_not_called()
        clients[0].write_register.reset_mock()
        with pytest.raises(HomeAssistantError):
            await hass.services.async_call(
                "climate",
                "set_hvac_mode",
                {"entity_id": entity_id, "hvac_mode": "off"},
                blocking=True,
            )
        clients[0].write_register.assert_not_called()
        original_read = clients[0].read_registers.side_effect

        async def readback(address, count):
            words = list(await original_read(address, count))
            if address == 800:
                words[0], words[2], words[6], words[14] = 1, 3, 205, 3
            if address == 1000:
                words[14 + target_number] = 215
            return words

        clients[0].read_registers.side_effect = readback
        clients[0].read_registers.reset_mock()
        await coordinator.async_refresh()
        await hass.async_block_till_done(wait_background_tasks=True)
        observed = hass.states.get(entity_id)
        assert observed.state == "heat"
        assert observed.attributes["hvac_action"] == "preheating"
        assert observed.attributes["current_temperature"] == 20.5
        assert observed.attributes["temperature"] == 21.5
        assert observed.attributes["preset_mode"] == "comfort"
        await hass.services.async_call(
            "climate",
            "set_hvac_mode",
            {"entity_id": entity_id, "hvac_mode": "off"},
            blocking=True,
        )
        clients[0].write_register.assert_awaited_once_with(906, 1)

    # 3. No extra block, new entity or source-specific UI was introduced.
    assert clients[0].read_registers.await_args_list == [
        call(800, 67),
        call(700, 30),
        call(1000, 48),
        call(1789, 2),
        call(900, 11),
    ]
    assert operation is coordinator.stoves[CODE].features.climates[0].operation
    assert entity_registry.async_get(entity_id).id == original.id
    for attribute in (
        "min_temp",
        "max_temp",
        "hvac_modes",
        "preset_modes",
        "supported_features",
    ):
        assert observed.attributes[attribute] == original_state.attributes[attribute]
    cloud.Status.is_connected = True
    association = dict(entry.data[CONF_BLE_ASSOCIATIONS][CODE])
    association[CONF_CONNECTION_PREFERENCE] = Mode.CLOUD_ONLY.value
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, CONF_BLE_ASSOCIATIONS: {CODE: association}}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(entity_id).attributes["temperature"] == 22
    assert operation is coordinator.stoves[CODE].features.climates[0].operation
    assert not clients[0].is_connected
    with patch.object(cloud, "activateProgram", new_callable=AsyncMock) as cloud_write:
        assert await operation.set_target_temperature(23)
        assert cloud_write.await_args.args[2] == 23


@pytest.mark.parametrize("target_number", [1, 2, 3])
async def test_saved_climate_uses_declared_capabilities_without_cloud_execution(
    hass, entry, controller, pilot, entity_registry, target_number
):
    """A saved M2 model must preserve its selected target, presets and identity without fabricating a Cloud source."""
    # 1. Save a confirmed ordinary model and its thermostat entity.
    set_climate_model(controller, target_number=target_number)
    start, clients, _, _ = pilot
    await start(Mode.BLE_ONLY, powered_off=True)
    entity_id = entity_registry.async_get_entity_id("climate", DOMAIN, CODE)
    original = entity_registry.async_get(entity_id)
    controller.reset_mock()
    controller.retrieve_linked_stove_infos.side_effect = AssertionError(
        "Unexpected Cloud request"
    )

    # 2. An account-free reload prepares climate directly from the saved normalized declaration.
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    coordinator = entry.runtime_data.coordinator
    resource = coordinator.transports[CODE].features.climates[0]
    assert "cloud" not in resource.sources
    coordinator._wire_readings(
        CODE, coordinator.stoves[CODE], coordinator.transports[CODE]
    )
    assert resource.operation.available
    await resource.operation.set_target_temperature(20.5)
    await resource.operation.set_preset("comfort")
    await resource.operation.set_heating_enabled(True)

    # 3. Only the retained BLE owner sends the exact selected commands.
    assert clients[-1].write_register.await_args_list == [
        call(1014 + target_number, 205),
        call(1001, 3),
        call(906, 1),
    ]
    assert entity_registry.async_get(entity_id).id == original.id
    controller.retrieve_linked_stove_infos.assert_not_awaited()
    controller.get_stove_model_for_stove.assert_not_awaited()


async def test_climate_model_updates_refresh_existing_capabilities(
    hass, controller, pilot, entity_registry
):
    """Changed ranges, preset support and selected targets must reach the same retained thermostat."""
    # 1. The existing BLE entity starts with normal model capabilities.
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY, powered_off=True)
    stove = coordinator.stoves[CODE]
    operation = stove.features.climates[0].operation
    entity_id = entity_registry.async_get_entity_id("climate", DOMAIN, CODE)
    original = entity_registry.async_get(entity_id)
    model = deepcopy(coordinator.cloud_stove(CODE).Model)
    for group in model.model_configurations:
        if group.configuration_name == "Set_amb_temp":
            control = group.configurations[0]
            control.sensor_name, control.min, control.max = "set_amb2", "0", "25"
        if group.configuration_name == "set_mod":
            control = group.configurations[0]
            control.variants, control.mappings = (
                ["manual", "dynamic"],
                {"manual": 0, "dynamic": 1},
            )

    # 2. A genuine model change refreshes declarations and the existing operation, not the entity.
    cloud = coordinator.cloud_stove(CODE)
    cloud._model = model
    await coordinator.async_reconcile_transports()
    coordinator.async_update_listeners()
    await hass.async_block_till_done(wait_background_tasks=True)
    current = hass.states.get(entity_id)
    assert current.attributes["min_temp"] == 0
    assert current.attributes["max_temp"] == 25
    assert current.attributes["preset_modes"] == ["manual", "auto"]
    assert operation is stove.features.climates[0].operation
    await operation.set_target_temperature(0)
    with pytest.raises(FeatureUnavailable):
        await operation.set_preset("comfort")
    with pytest.raises(FeatureUnavailable):
        await operation.set_target_temperature(25.5)

    # 3. Declared zero targets remain valid and obsolete capabilities cannot send commands.
    clients[0].write_register.assert_awaited_once_with(1016, 0)
    assert entity_registry.async_get(entity_id).id == original.id
    incomplete = deepcopy(model)
    for group in incomplete.model_configurations:
        if group.configuration_name == "Set_amb_temp":
            group.configurations[0].min = None
    incomplete.model_configurations = [
        group
        for group in incomplete.model_configurations
        if group.configuration_name != "set_mod"
    ]
    cloud._model = incomplete
    await coordinator.async_reconcile_transports()
    coordinator.async_update_listeners()
    await hass.async_block_till_done(wait_background_tasks=True)
    limited = hass.states.get(entity_id)
    assert (
        not limited.attributes["supported_features"]
        & ClimateEntityFeature.TARGET_TEMPERATURE
    )
    assert (
        not limited.attributes["supported_features"] & ClimateEntityFeature.PRESET_MODE
    )
    assert limited.attributes.get("preset_modes") is None
    assert limited.attributes["min_temp"] != 0
    assert limited.attributes["max_temp"] != 25
    removed = deepcopy(model)
    removed.model_configurations = [
        group
        for group in removed.model_configurations
        if group.configuration_name != "Spegnimento"
    ]
    cloud._model = removed
    await coordinator.async_reconcile_transports()
    assert not operation.available
    with pytest.raises(FeatureUnavailable):
        await operation.set_heating_enabled(True)
    cloud._model = model
    await coordinator.async_reconcile_transports()
    assert operation is stove.features.climates[0].operation
    assert not operation.available
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert operation.available


@pytest.mark.parametrize("command", ["power", "temperature", "preset"])
@pytest.mark.parametrize(
    "error_type", [BleakError, MczBleProtocolError, asyncio.CancelledError]
)
async def test_uncertain_climate_commands_never_retry_on_either_transport(
    hass, controller, pilot, command, error_type, freezer
):
    """A missing climate acknowledgement must discard the session without replaying the toggle or another setting."""
    # 1. The selected owner has one verified live connection.
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_WITH_CLOUD_FAILOVER, powered_off=True)
    operation = coordinator.stoves[CODE].features.climates[0].operation
    clients[0].write_register.side_effect = error_type("uncertain acknowledgement")
    cloud = coordinator.cloud_stove(CODE)

    # 2. The command surfaces the first uncertainty through the existing lifecycle gate.
    with (
        patch.object(cloud, "activateProgram", new_callable=AsyncMock) as cloud_write,
        pytest.raises(error_type),
    ):
        if command == "power":
            await operation.set_heating_enabled(True)
        elif command == "temperature":
            await operation.set_target_temperature(22)
        else:
            await operation.set_preset("auto")

    # 3. There is one attempt, no fallback, and no optimistic heating state.
    clients[0].write_register.assert_awaited_once()
    cloud_write.assert_not_called()
    assert operation.state.heating_enabled is None
    retained_failure = coordinator.transports[CODE].last_failure
    assert retained_failure.stage == "command"
    assert retained_failure.category == (
        "protocol"
        if error_type is MczBleProtocolError
        else "cancelled"
        if error_type is asyncio.CancelledError
        else "connection"
    )
    # 4. A later automatic acquisition may reconnect, but never repeats the failed command.
    freezer.tick(timedelta(seconds=31))
    async_fire_time_changed(hass, datetime.now(UTC))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert coordinator.transports[CODE].phase == "ble"
    assert coordinator.transports[CODE].last_failure is retained_failure
    clients[0].write_register.assert_awaited_once()
    controller.activate_program_with_commands_for_stove.assert_not_awaited()
    if command == "power":
        # 5. Only a new explicit request may act on the fresh, verified replacement session.
        clients[0].write_register.side_effect = None
        assert await operation.set_heating_enabled(True)
        assert clients[0].write_register.await_count == 2


@pytest.mark.parametrize("completed_cycle", [False, True])
async def test_ble_power_toggle_waits_for_confirmed_readback(
    pilot, freezer, completed_cycle
):
    """Concurrent and repeated requests must not toggle twice while ignition or shutdown is still unobserved."""
    # 1. The first Heat command is held at the physical boundary with an observed Off state.
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY, powered_off=True)
    operation = coordinator.stoves[CODE].features.climates[0].operation
    submitted, acknowledged = asyncio.Event(), asyncio.Event()

    async def write(address, value):
        submitted.set()
        await acknowledged.wait()

    clients[0].write_register.side_effect = write
    first = asyncio.create_task(operation.set_heating_enabled(True))
    await submitted.wait()

    # 2. Neither a concurrent request nor a later unchanged Off reply proves the toggle is safe to repeat.
    try:
        for enabled in (True, False):
            with pytest.raises(FeatureUnavailable, match="not been observed"):
                await operation.set_heating_enabled(enabled)
    finally:
        acknowledged.set()
        await first
    freezer.tick(timedelta(seconds=1))
    await coordinator.async_refresh()
    await coordinator.hass.async_block_till_done(wait_background_tasks=True)
    for enabled in (True, False):
        with pytest.raises(FeatureUnavailable, match="not been observed"):
            await operation.set_heating_enabled(enabled)
    clients[0].write_register.assert_awaited_once_with(906, 1)
    assert operation.state.heating_enabled is False

    # 3. Only a fresh startup observation confirms Heat; Off can then cancel startup once.
    status = [0] * 67
    status[0], status[2], status[6] = 1, 0, 205
    set_status_words(clients[0], status)
    freezer.tick(timedelta(seconds=1))
    await coordinator.async_refresh()
    await coordinator.hass.async_block_till_done(wait_background_tasks=True)
    assert operation.state.heating_enabled is True
    clients[0].write_register.reset_mock()
    if completed_cycle:
        status[0], status[2] = 0, 1
        freezer.tick(timedelta(seconds=1))
        await coordinator.async_refresh()
        await coordinator.hass.async_block_till_done(wait_background_tasks=True)
        assert await operation.set_heating_enabled(True)
        clients[0].write_register.assert_awaited_once_with(906, 1)
        return
    assert not await operation.set_heating_enabled(True)
    assert await operation.set_heating_enabled(False)
    with pytest.raises(FeatureUnavailable, match="not been observed"):
        await operation.set_heating_enabled(False)
    clients[0].write_register.assert_awaited_once_with(906, 1)


async def test_stove_enumeration_is_read_only(pilot):
    """Reading the physical stove mapping must never rebuild features or mutate retained operation ownership."""
    # 1. A verified stove already has its ordinary retained operations.
    start, _, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY)
    physical = coordinator.stoves[CODE]
    operation = physical.features.climates[0].operation

    # 2. Consumers inspect identity, configured features and the mapping repeatedly.
    with (
        patch(
            "custom_components.maestro_mcz.coordinator.prepare_cloud_features",
            side_effect=AssertionError("Enumeration prepared Cloud features"),
        ),
        patch(
            "custom_components.maestro_mcz.runtime.ble.BleOperations.prepare",
            side_effect=AssertionError("Enumeration prepared BLE features"),
        ),
    ):
        mapping = coordinator.stoves
        assert coordinator.stoves is mapping
        assert mapping[CODE] is physical
        assert list(mapping.values()) == [physical]
        assert physical.features.climates[0].operation is operation


async def test_unchanged_ble_poll_does_not_decode_model_again(hass, pilot):
    """Ordinary complete publications should reuse normalized declarations, not reparse the model to plan reads."""
    # 1. Setup has already decoded the confirmed model and initial installation facts.
    start, _, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY)
    with (
        patch(
            "custom_components.maestro_mcz.coordinator.decode_model_features",
            wraps=decode_model_features,
        ) as runtime_decode,
        patch(
            "custom_components.maestro_mcz.maestro.cloud.features.decode_model_features",
            wraps=decode_model_features,
        ) as cloud_decode,
    ):
        # 2. Another complete batch has unchanged model metadata and facts.
        await coordinator.async_refresh()
        await hass.async_block_till_done(wait_background_tasks=True)

    # 3. Read acquisition and publication need no new model interpretation.
    runtime_decode.assert_not_called()
    cloud_decode.assert_not_called()


@pytest.mark.parametrize("saved", [False, True])
async def test_changed_ble_installation_projects_without_model_decode(
    hass, entry, pilot, controller, saved
):
    """Fresh installation facts must reuse parsed Cloud or saved declarations and retained consumers."""
    # 1. The physical stove has complete native data and an already parsed model.
    settings = [0] * 48
    settings[3] = 3
    start, _, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY, settings_words=settings)
    if saved:
        controller.retrieve_linked_stove_infos.side_effect = AssertionError(
            "Saved setup requested Cloud discovery"
        )
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
        coordinator = entry.runtime_data.coordinator
    physical = coordinator.stoves[CODE]
    choice = physical.features.choices[0].operation

    # 2. A complete later batch supplies a different confirmed installation selector.
    settings[43] = 1
    with (
        patch(
            "custom_components.maestro_mcz.coordinator.decode_model_features",
            wraps=decode_model_features,
        ) as runtime_decode,
        patch(
            "custom_components.maestro_mcz.maestro.cloud.features.decode_model_features",
            wraps=decode_model_features,
        ) as cloud_decode,
    ):
        await coordinator.async_refresh()
        await hass.async_block_till_done(wait_background_tasks=True)

    # 3. Projection publishes the new facts without replacing the consumer or parsing the model.
    assert coordinator.stoves[CODE] is physical
    assert physical.features.choices[0].operation is choice
    assert choice.value == "3"
    runtime_decode.assert_not_called()
    cloud_decode.assert_not_called()


@pytest.mark.parametrize("evidence", ["fresh", "missing", "stale"])
async def test_unobserved_power_request_recovers_after_verified_reconnect(
    hass, pilot, freezer, evidence
):
    """A retained climate must allow an explicit retry after reconnection, but never replay or trust old evidence."""
    # 1. An acknowledged Heat request never changes the reported Off state.
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY, powered_off=True)
    operation = coordinator.stoves[CODE].features.climates[0].operation
    assert await operation.set_heating_enabled(True)
    freezer.tick(timedelta(seconds=1))
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    with pytest.raises(FeatureUnavailable, match="not been observed"):
        await operation.set_heating_enabled(True)

    # 2. A lost connection requires verified identification and a complete fresh batch.
    clients[0].is_connected = False
    with pytest.raises(FeatureUnavailable):
        await operation.set_heating_enabled(True)
    freezer.tick(timedelta(seconds=11))
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert clients[0].connect.await_count == 2
    assert operation is coordinator.stoves[CODE].features.climates[0].operation
    assert operation.state.heating_enabled is False
    clients[0].write_register.assert_awaited_once_with(906, 1)
    source = coordinator.transports[CODE].features.climates[0].sources["ble"]
    fresh = source.data
    if evidence != "fresh":
        source.data = (
            BleData()
            if evidence == "missing"
            else BleData(
                tuple(
                    replace(
                        block, captured_at=datetime.now(UTC) - timedelta(seconds=31)
                    )
                    for block in fresh.registers
                )
            )
        )
        with pytest.raises(FeatureUnavailable):
            await operation.set_heating_enabled(True)
        clients[0].write_register.assert_awaited_once()
        source.data = fresh

    # 3. Off is already observed. Only another explicit Heat request sends a second toggle.
    assert not await operation.set_heating_enabled(False)
    assert await operation.set_heating_enabled(True)
    assert clients[0].write_register.await_args_list == [call(906, 1), call(906, 1)]


@pytest.mark.parametrize("change", ["started", "stale", "unsupported"])
async def test_ble_power_rechecks_permission_after_command_admission(pilot, change):
    """A command queued behind the lifecycle lock must not use an obsolete Off observation or model permission."""
    # 1. Heat is requested while another owner of the lifecycle lock delays dispatch.
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY, powered_off=True)
    state = coordinator.transports[CODE]
    operation = coordinator.stoves[CODE].features.climates[0].operation
    source = state.features.climates[0].sources["ble"]
    async with coordinator._transport_lock:
        command = asyncio.create_task(operation.set_heating_enabled(True))
        await asyncio.sleep(0)
        assert not command.done()

        # 2. Cached power, freshness or the actual model permission changes before admission.
        if change == "started":
            status = list(source.data.registers[0].values)
            status[0], status[2] = 1, 0
            source.data = BleData(
                (
                    BleRegisterValues(800, tuple(status), datetime.now(UTC), "live"),
                    *source.data.registers[1:],
                )
            )
        elif change == "stale":
            source.invalidate()
        else:
            source.capabilities = replace(source.capabilities, power_control=False)

    # 3. The guarded dispatch fails visibly without sending a stale toggle or optimistic state.
    with pytest.raises(FeatureUnavailable):
        await command
    clients[0].write_register.assert_not_called()


@pytest.mark.parametrize(
    "kind",
    [
        "boolean",
        "choice",
        "number",
        "climate_target",
        "climate_preset",
        "fan_speed",
        "fan_preset",
    ],
)
@pytest.mark.parametrize("change", ["stale", "model"])
async def test_ble_commands_prepare_from_current_owner_after_waiting(
    controller, model_payload, configuration, pilot, kind, change
):
    """Queued settings must use current observations and permissions, not bypass a revoked control."""
    # 1. A valid command waits behind the real lifecycle lock.
    words = set_configuration_model(controller, model_payload, configuration)
    set_climate_model(controller)
    add_fan_model(controller)
    words[18] = 3
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY, settings_words=words, powered_off=True)
    features = coordinator.transports[CODE].features
    family, key, method, value = {
        "boolean": ("settings", "start_stop", "set_value", True),
        "choice": ("choices", "manual_power", "set_value", "2"),
        "number": ("numbers", "ambient_negative_hysteresis", "set_value", 2),
        "climate_target": ("climates", "room_climate", "set_target_temperature", 22),
        "climate_preset": ("climates", "room_climate", "set_preset", "comfort"),
        "fan_speed": ("fans", "room_fan_1", "set_speed", 4),
        "fan_preset": ("fans", "room_fan_1", "set_preset", "auto"),
    }[kind]
    resources = getattr(features, family)
    resource = next(item for item in resources if item.operation.definition.key == key)
    source = resource.sources["ble"]
    async with coordinator._transport_lock:
        pending = asyncio.create_task(getattr(resource.operation, method)(value))
        await asyncio.sleep(0)
        assert not pending.done()

        # 2. The source loses freshness or its current advertised capability.
        if change == "stale":
            source.invalidate()
        elif kind == "choice":
            source._options = lambda: ("1", "3")
        elif kind == "number":
            source._bounds = lambda: NumericRange(0, 1)
        elif kind == "climate_target":
            source.capabilities = replace(
                source.capabilities, target_temperature_range=(5, 20)
            )
        elif kind == "climate_preset":
            source.capabilities = replace(source.capabilities, presets=("manual",))
        elif kind.startswith("fan"):
            source._modes = lambda: ()
        else:
            source.requirement = ModelRequirement(False)

    # 3. No obsolete word, sequence or fallback command reaches either transport.
    with pytest.raises(FeatureUnavailable):
        await pending
    clients[0].write_register.assert_not_awaited()


@pytest.mark.parametrize(
    "change", ["maximum", "minimum", "unknown", "corrective", "silent"]
)
async def test_fan_correction_rechecks_current_bounds_and_evidence_under_lock(
    controller, pilot, change
):
    """Corrective writes must honor the latest bounds and observations at admission, including global Silent."""
    # 1. Level 2 is requested while another owner holds the existing command lock.
    add_fan_model(controller)
    start, clients, _, _ = pilot
    settings = [0] * 48
    settings[18] = 3
    coordinator = await start(Mode.BLE_ONLY, settings_words=settings)
    resource = coordinator.transports[CODE].features.fans[0]
    source = resource.sources["ble"]
    async with coordinator._transport_lock:
        command = asyncio.create_task(resource.operation.set_speed(2))
        await asyncio.sleep(0)
        assert not command.done()
        modes = source._modes()
        if change in ("maximum", "minimum", "corrective"):
            minimum, maximum = {
                "maximum": (0, 1),
                "minimum": (3, 5),
                "corrective": (0, 2),
            }[change]
            current = tuple(
                (
                    name,
                    replace(
                        capabilities,
                        speed_count=maximum,
                        bounds=NumericRange(minimum, maximum),
                    )
                    if name == "manual"
                    else capabilities,
                )
                for name, capabilities in modes
            )
            source._modes = lambda: current
        else:
            address = 1000 if change == "unknown" else 800
            captures = []
            for block in source.data.registers:
                words = list(block.values)
                if block.address == address:
                    words[18] = 0xFFFF if change == "unknown" else 32
                captures.append(replace(block, values=tuple(words)))
            source.data = BleData(tuple(captures))

    # 2. Invalid requests or unknown raw state send nothing. Supported corrections clear Silent once.
    if change in ("maximum", "minimum", "unknown"):
        with pytest.raises(FeatureUnavailable):
            await command
        clients[0].write_register.assert_not_awaited()
    else:
        assert await command
        assert clients[0].write_register.await_args_list == [
            call(1004, 0),
            call(1018, 2),
        ]


@pytest.mark.parametrize("kind", ["boolean", "choice"])
@pytest.mark.parametrize("permission", ["enabled", "visible"])
async def test_ble_scalar_rechecks_current_model_command_permission(
    controller, pilot, kind, permission
):
    """A queued scalar write must honor revoked model permission without erasing its advertised choices."""
    # 1. Both commands have current readback and wait behind lifecycle admission.
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY)
    state = coordinator.transports[CODE]
    cloud = coordinator.cloud_stove(CODE)
    if kind == "boolean":
        resource = state.features.settings[0]
        control = cloud.find_control("Start&Stop", "att_eco").configuration
        value = True
    else:
        resource = state.features.choices[0]
        control = cloud.find_control("Set_pot", "set_pot_man").configuration
        value = "2"
    async with coordinator._transport_lock:
        pending = asyncio.create_task(resource.operation.set_value(value))
        await asyncio.sleep(0)
        assert not pending.done()

        # 2. Permission changes on the retained model before the command is admitted.
        setattr(control, permission, False)

    # 3. Readback and options survive, but the now-forbidden word is never dispatched.
    with pytest.raises(FeatureUnavailable):
        await pending
    assert resource.operation.available
    if kind == "choice":
        assert resource.operation.options == ("1", "2", "3", "4", "5")
    clients[0].write_register.assert_not_awaited()


async def test_ble_clock_prepares_current_format_after_command_admission(pilot):
    """A queued calendar commit must preserve the latest format flag rather than an obsolete pre-lock capture."""
    # 1. A valid calendar command waits while the old format flag is set.
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY)
    resource = coordinator.transports[CODE].features.clocks[0]
    source = resource.sources["ble"]
    target = datetime(2028, 2, 29, 17, 25, 30, tzinfo=UTC)
    assert source.afternoon is True
    async with coordinator._transport_lock:
        pending = asyncio.create_task(resource.operation.set_value(target))
        await asyncio.sleep(0)

        # 2. A newer complete capture changes only the format that must be preserved.
        source.data = BleData(
            tuple(
                replace(capture, values=(*capture.values[:4], 0, *capture.values[5:]))
                if capture.address == 900
                else capture
                for capture in source.data.registers
            )
        )

    # 3. One contiguous command uses the admitted capture, without altering observed time.
    await pending
    clients[0].write_registers.assert_awaited_once_with(
        900, ble_bindings.CLOCK.encode(target.astimezone(source._timezone()), False)
    )


async def test_ble_climate_rejects_reselected_target_after_admission(pilot):
    """A queued room-temperature request must not be sent to a different target after model replacement."""
    # 1. The ordinary first target is selected when the request starts waiting.
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY, powered_off=True)
    resource = coordinator.transports[CODE].features.climates[0]
    source = resource.sources["ble"]
    async with coordinator._transport_lock:
        pending = asyncio.create_task(resource.operation.set_target_temperature(22))
        await asyncio.sleep(0)

        # 2. Updated metadata selects a different physical target before dispatch.
        source.capabilities = replace(
            source.capabilities,
            target_definition=source._climate_binding.targets[1].feature,
        )

    # 3. Neither the old nor the newly selected target receives the queued request.
    with pytest.raises(FeatureUnavailable, match="target changed"):
        await pending
    clients[0].write_register.assert_not_awaited()


async def test_retained_runtime_controller_respects_temporary_pairing_owner(pilot):
    """A disconnected runtime controller must recheck address admission before reconnecting beside a pairing client."""
    # 1. Runtime retains its controller after releasing the physical connection.
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY)
    state = coordinator.transports[CODE]
    assert await coordinator._release_ble(state)
    client = Mock(spec=MczBleClient)
    client.disconnect = AsyncMock()
    connection = BlePairingConnection(client, None)
    address = "aa:bb:cc:dd:ee:ff"
    ble_pairing_connections(coordinator.hass)[address] = connection

    # 2. The normal connection task reaches a retained controller while pairing owns its address.
    await coordinator._async_update_connection(
        CODE, state, check_cloud=False, reason="ble_retry"
    )

    # 3. No second connect occurs, and only explicit cleanup releases temporary ownership.
    clients[0].connect.assert_awaited_once()
    assert coordinator._address_owned(address, state)
    assert await async_close_ble_pairing(coordinator.hass, address, connection)
    assert not coordinator._address_owned(address, state)


def add_fan_model(controller, *, fixed=False):
    """Offer three AIR fans, or the existing fixed HYDRO room-fan alternative."""
    model = controller.get_stove_model_for_stove.return_value
    manual = next(
        group
        for group in model.model_configurations
        if group.configuration_name == "Manuale"
    )
    template = deepcopy(manual)
    if fixed:
        template.configuration_name = "BOILER"
        template.configuration_id = "fixed-room-fan"
        model.model_configurations.append(template)
    groups = [
        group
        for group in model.model_configurations
        if group.configuration_name in ("Manuale", "Auto", "BOILER")
    ]
    for group in groups:
        if fixed and group.configuration_name != "BOILER":
            group.configurations = []
            continue
        first = deepcopy(template.configurations[0])
        first.enabled = True
        first.min = "0"
        first.max = "5"
        first.variants = ["auto", "silent"]
        first.mappings = {"auto": 6, "silent": -1}
        group.configurations = []
        for number in range(1, 2 if fixed else 4):
            control = deepcopy(first)
            control.sensor_name = f"set_vent_v{number}"
            control.sensor_id = f"fan-{number}"
            group.configurations.append(control)
            setattr(
                controller.get_stove_state_for_stove.return_value,
                f"set_vent_v{number}",
                3,
            )


@pytest.mark.parametrize("changed_mode", [False, True])
async def test_ble_poll_admits_fan_command_only_after_complete_publication(
    hass, controller, pilot, changed_mode
):
    """A queued fan command must use the completed batch, never its preceding mode."""
    # 1. Manual supports five levels; the next batch may select Auto with only one.
    add_fan_model(controller)
    auto = next(
        group
        for group in controller.get_stove_model_for_stove.return_value.model_configurations
        if group.configuration_name == "Auto"
    )
    auto.configurations[1].max = "1"
    status_words = [0] * 67
    settings_words = [0] * 48
    settings_words[19] = 2
    start, clients, _, _ = pilot
    coordinator = await start(
        Mode.BLE_ONLY, status_words=status_words, settings_words=settings_words
    )
    client = clients[0]
    original_read = client.read_registers.side_effect
    entered = asyncio.Event()
    release = asyncio.Event()
    exchanges = []

    async def read(address, count):
        exchanges.append(("read", address))
        if address == 800:
            entered.set()
            await release.wait()
        return await original_read(address, count)

    async def write(address, value):
        exchanges.append(("write", address))

    client.read_registers.side_effect = read
    client.write_register = AsyncMock(side_effect=write)
    if changed_mode:
        status_words[14] = 1
    state = coordinator.transports[CODE]
    fan = next(
        item.operation
        for item in coordinator.stoves[CODE].features.fans
        if item.operation.definition.key == "room_fan_2"
    )

    # 2. Queue a command after the first read, while the preceding snapshot stays visible.
    coordinator._schedule_connection_update(CODE, state)
    await entered.wait()
    command = hass.async_create_task(fan.set_speed(3))
    await asyncio.sleep(0)
    assert fan.reading_available
    release.set()
    if changed_mode:
        with pytest.raises(FeatureUnavailable):
            await command
    else:
        assert await command
    await hass.async_block_till_done(wait_background_tasks=True)

    # 3. No command cuts into the batch, and Auto never receives Manual's level.
    expected_reads = [("read", address) for address in (800, 700, 1000, 1789, 900)]
    assert exchanges[:5] == expected_reads
    assert exchanges[5:] == ([] if changed_mode else [("write", 1004), ("write", 1019)])


@pytest.mark.parametrize("reload_entry", [False, True])
@pytest.mark.parametrize("during_poll", [False, True])
async def test_ble_fan_two_accepts_its_first_toggle_with_fresh_observations(
    hass, entry, controller, pilot, entity_registry, reload_entry, during_poll
):
    """Keep the first explicit fan request usable after startup and during an ordinary atomic refresh."""
    # 1. Complete live observations establish the second fan before its first command.
    add_fan_model(controller)
    settings = [0] * 48
    settings[19] = 2
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY, wait=False, settings_words=settings)
    if reload_entry:
        assert await hass.config_entries.async_reload(entry.entry_id)
        coordinator = entry.runtime_data.coordinator
        assert not coordinator.has_cloud_stove(CODE)
        # Account-free setup starts acquisition independently; metadata alone is never live.
        await hass.async_block_till_done(wait_background_tasks=True)
    elif (initial_acquisition := coordinator.transports[CODE].source.task) is not None:
        # Entry setup may finish first; only the completed acquisition grants availability.
        await initial_acquisition
    coordinator.update_data_after_set = AsyncMock()
    entity_id = entity_registry.async_get_entity_id(
        "fan", DOMAIN, f"{CODE}-set_vent_v2"
    )
    fan_entity = hass.data["entity_components"]["fan"].get_entity(entity_id)
    assert fan_entity.available
    assert hass.states.get(entity_id).state == "on"
    client = clients[-1]
    entered, release = asyncio.Event(), asyncio.Event()
    original_reply = client.read_registers.side_effect

    async def hold_live_read(address, count):
        """A routine update must not revoke the previous still-fresh complete capture."""
        if address == 800:
            entered.set()
            await release.wait()
        return await original_reply(address, count)

    # 2. Optionally submit while the next complete batch is still being acquired.
    refresh = None
    if during_poll:
        client.read_registers.side_effect = hold_live_read
        refresh = hass.async_create_task(coordinator.async_refresh())
        await entered.wait()
    try:
        assert fan_entity.available
        command = hass.async_create_task(
            hass.services.async_call(
                "fan", "toggle", {"entity_id": entity_id}, blocking=True
            )
        )
        await asyncio.sleep(0)
    finally:
        release.set()
        if refresh is not None:
            await refresh
    await command

    # 3. HA admits the first toggle; admission still waits for the current batch and writes once.
    assert client.write_register.await_args_list == [
        call(1004, 0),
        call(1019, 0),
    ]
    controller.activate_program_with_commands_for_stove.assert_not_awaited()


@pytest.mark.parametrize("outcome", ["failure", "cancellation"])
async def test_failed_complete_poll_revokes_queued_fan_command(
    hass, controller, pilot, outcome
):
    """A failed or cancelled batch revokes old evidence before an awaiting command is admitted."""
    # 1. The previous complete batch is fresh, and a replacement is pending.
    add_fan_model(controller)
    start, clients, _, _ = pilot
    settings = [0] * 48
    settings[19] = 2
    coordinator = await start(Mode.BLE_ONLY, settings_words=settings)
    state = coordinator.transports[CODE]
    fan = coordinator.stoves[CODE].features.fans[1].operation
    entered, release = asyncio.Event(), asyncio.Event()
    original_read = clients[0].read_registers.side_effect

    async def failed_read(address, count):
        if address == 2780:
            return await original_read(address, count)
        assert address == 800
        entered.set()
        await release.wait()
        raise BleakError("Synthetic failed batch")

    clients[0].read_registers.side_effect = failed_read
    coordinator._schedule_connection_update(CODE, state)
    acquisition = state.source.task
    await entered.wait()
    request = hass.async_create_task(fan.set_speed(3))
    await asyncio.sleep(0)
    assert fan.reading_available

    # 2. Failure or explicit lifecycle cancellation finishes cleanup under admission.
    if outcome == "cancellation":
        acquisition.cancel()
        with pytest.raises(asyncio.CancelledError):
            await acquisition
    else:
        release.set()
        await acquisition

    # 3. No old snapshot can authorize the waiting command after cleanup.
    with pytest.raises(FeatureUnavailable):
        await request
    await hass.async_block_till_done(wait_background_tasks=True)
    assert not fan.reading_available
    assert not state.source.reserved
    clients[0].write_register.assert_not_awaited()
    assert clients[0].disconnect.await_count == (2 if outcome == "failure" else 1)


@pytest.mark.parametrize("mode", [Mode.CLOUD_ONLY, Mode.BLE_ONLY])
async def test_missing_fan_limits_keep_only_independent_commands(
    hass, controller, pilot, mode
):
    """Incomplete limits remove numbered-speed dispatch and UI, not declared presets or explicit Off."""
    # 1. Both model modes lack the second fan's numeric minimum.
    add_fan_model(controller)
    model = controller.get_stove_model_for_stove.return_value
    for group in model.model_configurations:
        for control in group.configurations:
            if control.sensor_name == "set_vent_v2":
                control.min = None
    start, clients, _, _ = pilot
    coordinator = await start(mode, settings_words=[0] * 48)
    fan = coordinator.stoves[CODE].features.fans[1].operation
    controller.activate_program_with_commands_for_stove.reset_mock()
    entity = hass.data["entity_components"]["fan"].get_entity("fan.living_room_fan_2")

    # 2. An explicit numbered speed cannot manufacture the absent range.
    with pytest.raises(FeatureUnavailable):
        await fan.set_speed(1)
    controller.activate_program_with_commands_for_stove.assert_not_awaited()
    if clients:
        clients[0].write_register.assert_not_awaited()
    assert entity.speed_count == 0
    assert not entity.supported_features & FanEntityFeature.SET_SPEED
    assert entity.supported_features & FanEntityFeature.TURN_OFF
    assert entity.preset_modes == ["auto", "silent"]

    # 3. Independently declared commands retain their existing wire values.
    assert await fan.set_preset("auto")
    assert await fan.turn_off()
    if clients:
        assert clients[0].write_register.await_args_list == [
            call(1004, 0),
            call(1019, 6),
            call(1004, 0),
            call(1019, 0),
        ]
    else:
        calls = controller.activate_program_with_commands_for_stove.await_args_list
        assert [item.args[4][0].Value for item in calls] == ["auto", 0]


@pytest.mark.parametrize(
    "fixed,number", [(False, 1), (False, 2), (False, 3), (True, 1)]
)
async def test_existing_fans_keep_identity_and_commands_on_ble(
    hass, controller, pilot, entity_registry, fixed, number
):
    """Every existing AIR fan and fixed room fan keeps its HA identity and presets through failover."""
    # 1. The ordinary Cloud fan already has its model-derived speed and preset UI.
    add_fan_model(controller, fixed=fixed)
    start, clients, _, _ = pilot
    coordinator = await start(Mode.CLOUD_WITH_BLE_FAILOVER)
    cloud = coordinator.cloud_stove(CODE)
    operation = coordinator.stoves[CODE].features.fans[number - 1].operation
    entity_id = entity_registry.async_get_entity_id(
        "fan", DOMAIN, f"{CODE}-set_vent_v{number}"
    )
    original = entity_registry.async_get(entity_id)
    assert hass.states.get(entity_id).attributes["preset_modes"] == ["auto", "silent"]
    with (
        patch.object(coordinator, "update_data_after_set", new_callable=AsyncMock),
        patch.object(
            controller,
            "activate_program_with_commands_for_stove",
            new_callable=AsyncMock,
        ) as cloud_write,
    ):
        await hass.services.async_call(
            "fan",
            "set_percentage",
            {"entity_id": entity_id, "percentage": 40},
            blocking=True,
        )
        assert cloud_write.await_args.args[4][0].Value == 2
        cloud_write.reset_mock()

        # 2. BLE operates the same fan with ordered, individually acknowledged words.
        cloud.Status.is_connected = False
        await coordinator.async_refresh()
        await hass.async_block_till_done(wait_background_tasks=True)
        assert hass.states.get(entity_id).state == "off"
        for service, data, expected in (
            ("set_percentage", {"percentage": 40}, [(1004, 0), (1017 + number, 2)]),
            (
                "set_preset_mode",
                {"preset_mode": "auto"},
                [(1004, 0), (1017 + number, 6)],
            ),
            ("set_preset_mode", {"preset_mode": "silent"}, [(1004, 1)]),
            ("turn_off", {}, [(1004, 0), (1017 + number, 0)]),
        ):
            clients[0].write_register.reset_mock()
            await hass.services.async_call(
                "fan", service, {"entity_id": entity_id, **data}, blocking=True
            )
            assert clients[0].write_register.await_args_list == [
                call(address, value) for address, value in expected
            ]
        cloud_write.assert_not_called()

    # 3. Commands are not optimistic, do not add acquisitions or replace entities.
    assert hass.states.get(entity_id).state == "off"
    assert operation is coordinator.stoves[CODE].features.fans[number - 1].operation
    assert entity_registry.async_get(entity_id).id == original.id
    assert not any(
        call.args[0] == 1533 for call in clients[0].read_registers.await_args_list
    )


@pytest.mark.parametrize("failure_index", [0, 1])
@pytest.mark.parametrize("error_type", [BleakError, asyncio.CancelledError])
async def test_uncertain_fan_sequence_never_replays_or_rolls_back(
    hass, controller, pilot, failure_index, error_type
):
    """A failed Silent-clear or selected fan write stops the composite without replay or Cloud fallback."""
    # 1. Three existing fans use the owned BLE session.
    add_fan_model(controller)
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_WITH_CLOUD_FAILOVER)
    operation = coordinator.stoves[CODE].features.fans[1].operation
    cloud = coordinator.cloud_stove(CODE)
    outcomes = [None] * failure_index + [error_type("uncertain acknowledgement")]
    clients[0].write_register.side_effect = outcomes
    # 2. An uncertain command is surfaced, even after the global change succeeded.
    with (
        patch.object(cloud, "activateProgram", new_callable=AsyncMock) as cloud_write,
        pytest.raises(error_type, match="uncertain"),
    ):
        await operation.set_speed(3)

    # 3. Neither a compensating write nor the other transport retries any part.
    assert clients[0].write_register.await_args_list == [
        call(1004, 0),
        *([call(1019, 3)] if failure_index else []),
    ]
    cloud_write.assert_not_called()
    assert not clients[0].is_connected
    assert not operation.reading_available


async def test_fan_sequence_joins_unload_until_all_acknowledgements(
    hass, entry, controller, pilot
):
    """Unload cannot release physical ownership between global Silent-clear and the selected fan write."""
    # 1. Pause the first acknowledgement of one existing fan command.
    add_fan_model(controller)
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY)
    entered, finish = asyncio.Event(), asyncio.Event()

    async def write(address, value):
        if address == 1004:
            entered.set()
            await finish.wait()
        assert clients[0].is_connected

    clients[0].write_register.side_effect = write
    operation = coordinator.stoves[CODE].features.fans[2].operation
    command = asyncio.create_task(operation.set_speed(4))
    await entered.wait()

    # 2. Unload must wait for the whole sequence, not merely the first word.
    unload = asyncio.create_task(hass.config_entries.async_unload(entry.entry_id))
    await asyncio.sleep(0)
    assert not unload.done()
    finish.set()
    assert await command
    assert await unload

    # 3. Both original acknowledgements complete before the one connection closes.
    assert clients[0].write_register.await_args_list == [call(1004, 0), call(1020, 4)]
    assert not clients[0].is_connected


@pytest.mark.parametrize("fixed", [False, True])
async def test_saved_fans_keep_all_entities_without_cloud_execution(
    hass, entry, controller, pilot, entity_registry, fixed
):
    """A saved M2 model supplies every existing fan's capabilities without requiring Cloud commands or observations."""
    # 1. Save normal fan metadata and their existing registry identities.
    add_fan_model(controller, fixed=fixed)
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY)
    identities = {
        number: entity_registry.async_get(
            entity_registry.async_get_entity_id(
                "fan", DOMAIN, f"{CODE}-set_vent_v{number}"
            )
        )
        for number in range(1, 2 if fixed else 4)
    }
    controller.reset_mock()
    controller.retrieve_linked_stove_infos.side_effect = AssertionError(
        "Unexpected Cloud request"
    )

    # 2. Account-free reload binds the same declarations directly to BLE's own operations.
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    coordinator = entry.runtime_data.coordinator
    state = coordinator.transports[CODE]
    for resource in state.features.fans:
        assert "cloud" not in resource.sources
    coordinator._wire_readings(CODE, coordinator.stoves[CODE], state)

    # 3. Every restored fan keeps its entity and supports its own ordinary command.
    for number, resource in enumerate(state.features.fans, start=1):
        assert resource.operation.reading_available
        assert resource.operation.read_state().presets == ("auto", "silent")
        await resource.operation.set_speed(number)
        assert (
            entity_registry.async_get(identities[number].entity_id).id
            == identities[number].id
        )
    assert clients[-1].write_register.await_args_list == [
        command
        for number in identities
        for command in (call(1004, 0), call(1017 + number, number))
    ]
    controller.retrieve_linked_stove_infos.assert_not_awaited()
    controller.get_stove_model_for_stove.assert_not_awaited()


async def test_fan_mode_and_model_updates_keep_existing_entity_capabilities(
    hass, controller, pilot, entity_registry, immediate_command_refreshes
):
    """Mode-specific and changed-model limits must reach the same fan entity without stale command permission."""
    # 1. Comfort has fewer speeds and presets than the same fan's Manual mode.
    add_fan_model(controller)
    model = controller.get_stove_model_for_stove.return_value
    comfort = deepcopy(
        next(
            group
            for group in model.model_configurations
            if group.configuration_name == "Manuale"
        )
    )
    comfort.configuration_name = "Comfort"
    comfort.configuration_id = "comfort-fans"
    for control in comfort.configurations:
        control.max = "3"
        control.variants = ["auto"]
    model.model_configurations.append(comfort)
    start, clients, _, _ = pilot
    settings = [0] * 48
    settings[18] = 5
    coordinator = await start(Mode.BLE_ONLY, settings_words=settings)
    resource = coordinator.transports[CODE].features.fans[0]
    operation = resource.operation
    entity_id = entity_registry.async_get_entity_id(
        "fan", DOMAIN, f"{CODE}-set_vent_v1"
    )
    identity = entity_registry.async_get(entity_id).id
    assert operation.read_state().speed_count == 5
    original_read = clients[0].read_registers.side_effect

    async def comfort_read(address, count):
        words = list(await original_read(address, count))
        if address == 800:
            words[14] = 3
        return words

    # 2. A real mode observation selects the existing model's Comfort metadata.
    clients[0].read_registers.side_effect = comfort_read
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert operation.read_state().speed_count == 3
    assert hass.states.get(entity_id).attributes["preset_modes"] == ["auto"]
    assert operation.read_state().speed is None
    assert hass.states.get(entity_id).state != "unavailable"
    await hass.services.async_call(
        "fan",
        "set_percentage",
        {"entity_id": entity_id, "percentage": 100},
        blocking=True,
    )
    assert clients[0].write_register.await_args_list == [
        call(1004, 0),
        call(1018, 3),
    ]
    clients[0].write_register.reset_mock()
    with pytest.raises(FeatureUnavailable):
        await operation.set_speed(4)
    with pytest.raises(FeatureUnavailable):
        await operation.set_preset("silent")
    clients[0].write_register.assert_not_called()

    # 3. A changed model narrows that declaration without replacing the entity or operation.
    cloud = coordinator.cloud_stove(CODE)
    narrowed = deepcopy(cloud.Model)
    for group in narrowed.model_configurations:
        if group.configuration_name == "Comfort":
            group.configurations[0].max = "2"
    cloud._model = narrowed
    await coordinator.async_reconcile_transports()
    coordinator.async_update_listeners()
    assert operation is coordinator.stoves[CODE].features.fans[0].operation
    assert operation.read_state().speed_count == 2
    assert entity_registry.async_get(entity_id).id == identity
    with pytest.raises(FeatureUnavailable):
        await operation.set_speed(3)

    # 4. Losing and restoring the declaration revokes then restores the same retained identity.
    removed = deepcopy(narrowed)
    for group in removed.model_configurations:
        group.configurations = [
            item for item in group.configurations if item.sensor_name != "set_vent_v1"
        ]
    cloud._model = removed
    await coordinator.async_reconcile_transports()
    assert not operation.write_available
    with pytest.raises(FeatureUnavailable):
        await operation.turn_off()
    cloud._model = narrowed
    await coordinator.async_reconcile_transports()
    assert coordinator.stoves[CODE].features.fans[0].operation is operation
    assert not operation.write_available
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert operation.write_available


def add_timer_model(controller):
    """Declare an existing schedule switch without inventing schedule contents."""
    model = controller.get_stove_model_for_stove.return_value
    group = deepcopy(
        next(
            item
            for item in model.model_configurations
            if item.configuration_name == "Start&Stop"
        )
    )
    group.configuration_name = "Crono"
    group.configuration_id = "schedule-enable"
    setting = group.configurations[0]
    setting.sensor_name = "att"
    setting.sensor_id = "timer-enable"
    group.configurations = [setting]
    model.model_configurations.append(group)
    controller.get_stove_status_for_stove.return_value.crono_enabled = True


@pytest.mark.parametrize(
    "key,suffix,address",
    [
        ("start_stop", "att_eco", 1022),
        ("timer", "crono_enabled", 2766),
    ],
)
@pytest.mark.parametrize("enabled", [False, True])
async def test_existing_switches_keep_identity_and_observe_ble_command_readback(
    hass, entry, controller, pilot, entity_registry, key, suffix, address, enabled
):
    """The same switch selects one command source and reports observations, not optimistic success."""
    # 1. Both switches already exist on Cloud; save their ordinary entity and operation.
    add_timer_model(controller)
    start, clients, _, _ = pilot
    coordinator = await start(Mode.CLOUD_WITH_BLE_FAILOVER)
    cloud = coordinator.cloud_stove(CODE)
    operation = next(
        item.operation
        for item in coordinator.stoves[CODE].features.switches
        if item.operation.definition.key == key
    )
    entity_id = entity_registry.async_get_entity_id(
        "switch", DOMAIN, f"{CODE}-{suffix}"
    )
    original = entity_registry.async_get(entity_id)
    service = "turn_on" if enabled else "turn_off"
    with (
        patch.object(coordinator, "update_data_after_set", new_callable=AsyncMock),
        patch.object(
            controller,
            "activate_program_with_commands_for_stove",
            new_callable=AsyncMock,
        ) as cloud_write,
    ):
        await hass.services.async_call(
            "switch", service, {"entity_id": entity_id}, blocking=True
        )
        assert cloud_write.await_args.args[4][0].Value is enabled
        cloud_write.reset_mock()

        # 2. BLE owns the same entities; one acknowledged write leaves state unchanged until a poll.
        cloud.Status.is_connected = False
        await coordinator.async_refresh()
        await hass.async_block_till_done(wait_background_tasks=True)
        assert hass.states.get(entity_id).state == "off"
        await hass.services.async_call(
            "switch", service, {"entity_id": entity_id}, blocking=True
        )
        clients[0].write_register.assert_awaited_once_with(address, int(enabled))
        assert hass.states.get(entity_id).state == "off"
        cloud_write.assert_not_called()
        original_read = clients[0].read_registers.side_effect

        async def readback(register, count):
            words = list(await original_read(register, count))
            if register == 1000 and key == "start_stop":
                words[22] = int(enabled)
            if register == 800 and key == "timer":
                words[18] = 64 if enabled else 0
                words[19] = 64  # The high-word bit must not select Timer.
            return words

        clients[0].read_registers.side_effect = readback
        await coordinator.async_refresh()
        await hass.async_block_till_done(wait_background_tasks=True)

    # 3. Readback changes the same operation and registry identity, without another command or schedule read.
    assert hass.states.get(entity_id).state == ("on" if enabled else "off")
    assert entity_registry.async_get(entity_id).id == original.id
    assert operation is next(
        item.operation
        for item in coordinator.stoves[CODE].features.switches
        if item.operation.definition.key == key
    )
    assert not any(
        call.args[0] == 2766 for call in clients[0].read_registers.await_args_list
    )


@pytest.mark.parametrize("level", ["1", "5"])
async def test_manual_power_keeps_select_identity_and_exact_ble_command(
    hass, controller, pilot, entity_registry, level
):
    """A model-declared power dropdown must keep its identity and wait for actual BLE readback."""
    # 1. Cloud supplies the existing string choices and converts a choice to a numeric command.
    start, clients, _, _ = pilot
    coordinator = await start(Mode.CLOUD_WITH_BLE_FAILOVER)
    entity_id = entity_registry.async_get_entity_id(
        "select", DOMAIN, f"{CODE}-set_pot_man"
    )
    original_entity = entity_registry.async_get(entity_id)
    operation = coordinator.stoves[CODE].features.choices[0].operation
    cloud = coordinator.cloud_stove(CODE)
    original_state = hass.states.get(entity_id)
    assert original_state.state == "3"
    assert original_state.attributes["options"] == ["1", "2", "3", "4", "5"]
    assert "unit_of_measurement" not in original_state.attributes
    with (
        patch.object(coordinator, "update_data_after_set", new_callable=AsyncMock),
        patch.object(
            controller,
            "activate_program_with_commands_for_stove",
            new_callable=AsyncMock,
        ) as cloud_write,
    ):
        await hass.services.async_call(
            "select",
            "select_option",
            {"entity_id": entity_id, "option": level},
            blocking=True,
        )
        assert cloud_write.await_args.args[4][0].Value == int(level)
        cloud_write.reset_mock()

        # 2. The same dropdown selects one acknowledged BLE word, with no optimistic state.
        cloud.Status.is_connected = False
        await coordinator.async_refresh()
        await hass.async_block_till_done(wait_background_tasks=True)
        assert hass.states.get(entity_id).state == "3"
        await hass.services.async_call(
            "select",
            "select_option",
            {"entity_id": entity_id, "option": level},
            blocking=True,
        )
        clients[0].write_register.assert_awaited_once_with(1003, int(level))
        cloud_write.assert_not_called()
        assert hass.states.get(entity_id).state == "3"
        original_read = clients[0].read_registers.side_effect

        async def readback(address, count):
            words = list(await original_read(address, count))
            if address == 1000:
                words[3] = int(level)
            return words

        clients[0].read_registers.side_effect = readback
        clients[0].read_registers.reset_mock()
        await coordinator.async_refresh()
        await hass.async_block_till_done(wait_background_tasks=True)

    # 3. Only complete live batches publish the new level to the retained entity.
    assert hass.states.get(entity_id).state == level
    assert (
        hass.states.get(entity_id).attributes["options"]
        == original_state.attributes["options"]
    )
    assert entity_registry.async_get(entity_id).id == original_entity.id
    assert operation is coordinator.stoves[CODE].features.choices[0].operation
    assert clients[0].read_registers.await_args_list == [
        call(800, 67),
        call(700, 30),
        call(1000, 48),
        call(1789, 2),
        call(900, 11),
    ]


@pytest.mark.parametrize("invalid", ["0", "6", "1.5", "-1", "nan", "65536", "01"])
async def test_manual_power_rejects_undeclared_levels_without_ble_traffic(
    hass, pilot, invalid
):
    """Discrete model choices must reject fractional and out-of-range requests before any write."""
    # 1. A verified BLE connection observes the model's supported level three.
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY)
    operation = coordinator.stoves[CODE].features.choices[0].operation
    assert operation.available
    assert operation.options == ("1", "2", "3", "4", "5")

    # 2. Direct feature calls receive the same explicit rejection as invalid service choices.
    with pytest.raises(FeatureUnavailable, match="declare this option"):
        await operation.set_value(invalid)

    # 3. No truncation, retry or Cloud command can turn the invalid choice into a write.
    clients[0].write_register.assert_not_called()
    assert operation.value == "3"


@pytest.mark.parametrize(
    "model_name,installation,temperature_keys",
    [
        ("Synthetic Hydro Stove", 1, {"water_temperature"}),
        ("Synthetic Hydro Stove", 3, {"water_temperature"}),
        (
            "Synthetic Hydro Stove",
            4,
            {"water_temperature", "domestic_hot_water_temperature"},
        ),
        ("Synthetic Hydro Stove", 5, {"water_temperature"}),
        ("Synthetic Hydro Stove", 6, {"water_temperature", "puffer_temperature"}),
        ("Synthetic Hydro Stove", None, set()),
        ("Synthetic Air Stove", 6, set()),
    ],
)
async def test_hydro_ble_readings_reuse_confirmed_equipment_and_entity_identity(
    hass,
    entry,
    controller,
    model_payload,
    pilot,
    entity_registry,
    monkeypatch,
    model_name,
    installation,
    temperature_keys,
):
    """Current native HYDRO equipment must preserve ordinary entities without trusting cached Cloud facts."""
    # 1. Cloud confirms the model, installation and observed equipment.
    payload = deepcopy(model_payload)
    payload["ModelName"] = model_name
    controller.get_stove_model_for_stove.return_value = Model(payload)
    cloud_state = controller.get_stove_state_for_stove.return_value
    cloud_status = controller.get_stove_status_for_stove.return_value
    cloud_state.conf_imp = installation
    fields = {
        "water_temperature": ("temp_caldaia", 703, 61.5),
        "domestic_hot_water_temperature": ("temp_bollitore", 706, 52.3),
        "puffer_temperature": ("temp_puffer", 704, 40.5),
    }
    words = sample_live_values()
    for field, address, value in fields.values():
        setattr(cloud_state, field, value)
        setattr(cloud_status, field, value)
        words[address - 700] = round(value * 10)
    cloud_state.pompa = 1
    words[28] = 1
    settings = [0] * 48
    settings[3] = 3
    settings[43] = installation if installation is not None else 255
    monkeypatch.setattr(
        "tests.test_transport_failover.sample_live_values", lambda: words
    )
    start, clients, _, _ = pilot
    coordinator = await start(Mode.CLOUD_WITH_BLE_FAILOVER, settings_words=settings)
    expected_keys = temperature_keys | (
        {"pump_running"} if "Hydro" in model_name else set()
    )
    identities = {}
    operations = {}
    for key in fields.keys() | {"pump_running"}:
        platform, suffix = (
            ("binary_sensor", "pompa")
            if key == "pump_running"
            else ("sensor", fields[key][0])
        )
        entity_id = entity_registry.async_get_entity_id(
            platform, DOMAIN, f"{CODE}-{suffix}"
        )
        if key not in expected_keys:
            assert entity_id is None
            continue
        identities[key] = entity_registry.async_get(entity_id)
        collection = (
            coordinator.stoves[CODE].features.binary_readings
            if key == "pump_running"
            else coordinator.stoves[CODE].features.readings
        )
        operations[key] = next(
            item.operation
            for item in collection
            if item.operation.definition.key == key
        )
        assert hass.states.get(entity_id).state == (
            "on" if key == "pump_running" else str(fields[key][2])
        )

    # 2. Failover reads the same full batches and uses the existing registry entries.
    coordinator.cloud_stove(CODE).Status.is_connected = False
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    resources = coordinator.transports[CODE].features
    ble_keys = {
        item.operation.definition.key
        for item in (*resources.readings, *resources.binary_readings)
        if "ble" in item.sources
    }
    assert ble_keys & (fields.keys() | {"pump_running"}) == expected_keys
    for key, original in identities.items():
        observed = hass.states.get(original.entity_id)
        assert entity_registry.async_get(original.entity_id).id == original.id
        assert observed.state == (
            "on" if key == "pump_running" else str(fields[key][2])
        )
        if key != "pump_running":
            assert (
                observed.attributes["unit_of_measurement"] == UnitOfTemperature.CELSIUS
            )
            assert observed.attributes["state_class"] == "measurement"
        collection = (
            coordinator.stoves[CODE].features.binary_readings
            if key == "pump_running"
            else coordinator.stoves[CODE].features.readings
        )
        retained_operation = next(
            item.operation
            for item in collection
            if item.operation.definition.key == key
        )
        assert retained_operation is operations[key]
    clients[0].write_register.assert_not_awaited()
    clients[0].write_registers.assert_not_awaited()
    clients[0].read_registers.reset_mock()
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert clients[0].read_registers.await_args_list == [
        call(800, 67),
        call(700, 30),
        call(1000, 48),
        call(1789, 2),
        call(900, 11),
    ]

    # 3. Missing values and unknown pump states cannot become measurements or false success.
    for _, address, _ in fields.values():
        words[address - 700] = 0xFFFF
    words[28] = 0xFFFF
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    for original in identities.values():
        assert hass.states.get(original.entity_id).state == "unavailable"
    for key in temperature_keys:
        _, address, _ = fields[key]
        words[address - 700] = 0
    words[28] = 0
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    for key, original in identities.items():
        assert hass.states.get(original.entity_id).state == (
            "off" if key == "pump_running" else "0.0"
        )

    # 4. Lost installation support withdraws BLE sources instead of trusting plausible words.
    settings[43] = 255
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    for key in temperature_keys:
        assert hass.states.get(identities[key].entity_id).state == "unavailable"


@pytest.mark.parametrize(
    "binding,words,expected",
    [
        (ble_bindings.WATER_TEMPERATURE, (0,), 0.0),
        (ble_bindings.WATER_TEMPERATURE, (615,), 61.5),
        (ble_bindings.DOMESTIC_HOT_WATER_TEMPERATURE, (523,), 52.3),
        (ble_bindings.PUFFER_TEMPERATURE, (0xFFF6,), -1.0),
        (ble_bindings.WATER_TEMPERATURE, (0xFFFF,), None),
        (ble_bindings.DOMESTIC_HOT_WATER_TEMPERATURE, (0xFFFF,), None),
        (ble_bindings.PUFFER_TEMPERATURE, (0xFFFF,), None),
        (ble_bindings.PUMP_RUNNING, (0,), False),
        (ble_bindings.PUMP_RUNNING, (1,), True),
        (ble_bindings.PUMP_RUNNING, (2,), None),
        (ble_bindings.PUMP_RUNNING, (0xFFFF,), None),
    ],
)
def test_hydro_ble_decoders_preserve_zero_and_reject_unknown_words(
    binding, words, expected
):
    """Water sentinels and unknown pump states must not masquerade as real observations."""
    result = binding.decode(words)
    assert result == expected


def set_water_target_model(
    controller, model_payload, configuration, installation, kind="double"
):
    """Provide model limits separately from current installation and measured water evidence."""
    payload = deepcopy(model_payload)
    payload["ModelName"] = "Synthetic Hydro Stove"
    settings = [0] * 48
    settings[3] = 3
    settings[43] = installation
    live = sample_live_values()
    for field, group, target_address, probe_field, probe_address in (
        ("set_cald", "cmd_temp_set_caldaia", 1030, "temp_caldaia", 703),
        ("set_boiler", "RA_Boiler", 1031, "temp_bollitore", 706),
        ("set_puffer", "RA_puffer", 1042, "temp_puffer", 704),
    ):
        payload["ModelConfigurations"].append(
            {
                "ConfigurationName": group,
                "ConfigurationId": f"group-{field}",
                "Timed": False,
                "Limitations": None,
                "Configurations": [configuration(field, kind, Min=40, Max=80)],
            }
        )
        settings[target_address - 1000] = 600
        live[probe_address - 700] = 550
        for response in (
            controller.get_stove_state_for_stove.return_value,
            controller.get_stove_status_for_stove.return_value,
        ):
            setattr(response, field, 60)
            setattr(response, probe_field, 55)
    controller.get_stove_model_for_stove.return_value = Model(payload)
    controller.get_stove_state_for_stove.return_value.conf_imp = installation
    controller.get_stove_status_for_stove.return_value.temp_max_mand = 75
    return settings, live


@pytest.mark.parametrize(
    "key,field,address,installation,has_probe",
    [
        ("heating_water_setpoint", "set_cald", 1030, 1, True),
        ("domestic_hot_water_setpoint", "set_boiler", 1031, 3, False),
        ("domestic_hot_water_setpoint", "set_boiler", 1031, 4, True),
        ("buffer_setpoint", "set_puffer", 1042, 5, False),
        ("buffer_setpoint", "set_puffer", 1042, 6, True),
    ],
)
@pytest.mark.parametrize("kind,value", [("int", 65), ("double", 65.5)])
async def test_water_targets_keep_cloud_identity_and_observed_ble_readback(
    hass,
    entry,
    controller,
    model_payload,
    configuration,
    pilot,
    entity_registry,
    key,
    field,
    address,
    installation,
    has_probe,
    kind,
    value,
):
    """Model-supported water targets must use one acknowledged word without inventing readback or tank power."""
    # 1. The existing Cloud water-heater entity already has model limits and a registry identity.
    settings, live = set_water_target_model(
        controller, model_payload, configuration, installation, kind
    )
    start, clients, _, _ = pilot
    coordinator = await start(
        Mode.CLOUD_WITH_BLE_FAILOVER,
        settings_words=settings,
        live_words=live,
        status_words=[2, 0, 0] + [0] * 64,
    )
    entity_id = entity_registry.async_get_entity_id(
        "water_heater", DOMAIN, f"{CODE}-{field}"
    )
    original = entity_registry.async_get(entity_id)
    operation = next(
        item.operation
        for item in coordinator.stoves[CODE].features.water_heaters
        if item.operation.definition.key == key
    )
    cloud = coordinator.cloud_stove(CODE)
    with patch.object(cloud, "activateProgram", new_callable=AsyncMock) as cloud_write:
        await operation.set_target(value)
    cloud_write.assert_awaited_once_with(f"id-{field}", f"group-{field}", value)

    # 2. BLE keeps the same entity, precision and limits; thermostat inputs have no measured temperature.
    cloud.Status.is_connected = False
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    before = operation.read_state()
    assert before.target_temperature == 60
    assert before.current_temperature == (55 if has_probe else None)
    assert operation.power_on is True
    assert before.bounds == (40, 75 if field == "set_cald" else 80)
    assert before.whole_degree_target is (kind == "int")
    assert entity_registry.async_get(entity_id).id == original.id
    assert hass.states.get(entity_id).attributes["target_temp_step"] == (
        1 if kind == "int" else 0.1
    )
    with patch.object(coordinator, "update_data_after_set", new_callable=AsyncMock):
        await hass.services.async_call(
            "water_heater",
            "set_temperature",
            {"entity_id": entity_id, "temperature": value},
            blocking=True,
        )
    clients[0].write_register.assert_awaited_once_with(address, round(value * 10))
    clients[0].write_registers.assert_not_awaited()
    assert operation.read_state().target_temperature == 60

    # 3. Only a fresh complete acquisition changes the target; no extra tank on/off command exists.
    settings[address - 1000] = round(value * 10)
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert operation.read_state().target_temperature == value
    assert hass.states.get(entity_id).attributes["temperature"] == value
    assert (
        next(
            item.operation
            for item in coordinator.stoves[CODE].features.water_heaters
            if item.operation.definition.key == key
        )
        is operation
    )
    assert call(1834, 1) in clients[0].read_registers.await_args_list
    clients[0].write_register.reset_mock()
    for invalid in (None, True, float("nan"), float("inf"), 39, 81, 255):
        with pytest.raises(WaterHeaterTargetError):
            await operation.set_target(invalid)
    if field == "set_cald":
        with pytest.raises(WaterHeaterTargetError) as capped:
            await operation.set_target(80)
        assert capped.value.bounds == (40, 75)
    with pytest.raises(WaterHeaterTargetError if kind == "int" else FeatureUnavailable):
        await operation.set_target(65.55)
    clients[0].write_register.assert_not_awaited()

    # 4. Revoked installation eligibility denies commands even while the old Cloud facts remain cached.
    settings[43] = 255
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert not operation.reading_available
    with pytest.raises((WaterHeaterTargetError, FeatureUnavailable)):
        await operation.set_target(value)
    clients[0].write_register.assert_not_awaited()


@pytest.mark.parametrize(
    "installation,expected",
    [
        (1, {"set_cald"}),
        (3, {"set_cald", "set_boiler"}),
        (6, {"set_cald", "set_puffer"}),
        (255, set()),
    ],
)
async def test_water_targets_recover_from_saved_model_and_live_installation_only(
    hass,
    entry,
    controller,
    model_payload,
    configuration,
    pilot,
    entity_registry,
    installation,
    expected,
):
    """BLE-only restart must reacquire installation evidence rather than require Cloud or restore old facts."""
    # 1. Save a genuine model and record the ordinary entity identities.
    settings, live = set_water_target_model(controller, model_payload, configuration, 4)
    start, clients, _, _ = pilot
    await start(Mode.BLE_ONLY, settings_words=settings, live_words=live)
    identities = {
        field: entity_registry.async_get_entity_id(
            "water_heater", DOMAIN, f"{CODE}-{field}"
        )
        for field in ("set_cald", "set_boiler", "set_puffer")
    }
    controller.reset_mock()
    controller.retrieve_linked_stove_infos.side_effect = AssertionError(
        "Unexpected Cloud request"
    )

    # 2. On restart only the saved model and the newly read native installation may grant support.
    settings[43] = installation
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    coordinator = entry.runtime_data.coordinator
    operations = coordinator.stoves[CODE].features.water_heaters
    observed_keys = {item.operation.definition.key for item in operations}
    expected_keys = {
        {
            "set_cald": "heating_water_setpoint",
            "set_boiler": "domestic_hot_water_setpoint",
            "set_puffer": "buffer_setpoint",
        }[field]
        for field in expected
    }
    assert observed_keys == expected_keys

    # 3. The same normal platform discovers newly eligible targets without a transport-specific entity.
    for field in expected:
        entity_id = entity_registry.async_get_entity_id(
            "water_heater", DOMAIN, f"{CODE}-{field}"
        )
        if identities[field] is not None:
            assert entity_id == identities[field]
        assert hass.states.get(entity_id).state != "unavailable"
    if operations:
        await operations[0].operation.set_target(65)
        assert clients[-1].write_register.await_count == 1
    else:
        clients[-1].write_register.assert_not_awaited()
    controller.retrieve_linked_stove_infos.assert_not_awaited()
    controller.get_stove_model_for_stove.assert_not_awaited()
    controller.get_stove_state_for_stove.assert_not_awaited()


async def test_water_target_uncertain_command_is_not_replayed(
    hass,
    controller,
    model_payload,
    configuration,
    pilot,
):
    """A lost water-target acknowledgement must discard the session without retrying the command."""
    settings, live = set_water_target_model(controller, model_payload, configuration, 4)
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY, settings_words=settings, live_words=live)
    water = next(
        item.operation
        for item in coordinator.stoves[CODE].features.water_heaters
        if item.operation.definition.key == "domestic_hot_water_setpoint"
    )
    assert water.definition.key not in coordinator.stoves[CODE].features.deferred
    clients[0].write_register.side_effect = TimeoutError("Uncertain acknowledgement")
    with pytest.raises(TimeoutError):
        await water.set_target(65)
    clients[0].write_register.assert_awaited_once_with(1031, 650)
    clients[0].disconnect.assert_awaited_once()
    assert not water.write_available
    assert coordinator.transports[CODE].last_failure.stage == "command"


@pytest.mark.parametrize(
    "invalid",
    [
        "limit_missing",
        "limit_unknown",
        "limit_sentinel",
        "limit_below_minimum",
        "target_unknown",
        "probe_unknown",
        "cap_stale",
        "installation_stale",
        "disabled",
        "missing_bounds",
    ],
)
async def test_heating_water_target_denies_incomplete_or_revoked_inputs(
    hass,
    controller,
    model_payload,
    configuration,
    pilot,
    invalid,
):
    """A model range alone must never permit a target without current equipment, cap and command evidence."""
    # 1. Start with a genuinely usable heating-water target and independent live flow cap.
    settings, live = set_water_target_model(controller, model_payload, configuration, 1)
    limit = [750]
    start, clients, _, _ = pilot
    coordinator = await start(
        Mode.BLE_ONLY, settings_words=settings, live_words=live, water_limit_words=limit
    )
    water = next(
        item.operation
        for item in coordinator.stoves[CODE].features.water_heaters
        if item.operation.definition.key == "heating_water_setpoint"
    )
    assert water.write_available

    # 2. Remove exactly one required source of permission, without an optimistic replacement.
    if invalid == "limit_missing":
        limit.clear()
    elif invalid == "limit_unknown":
        limit[0] = 0xFFFF
    elif invalid == "limit_sentinel":
        limit[0] = 2550
    elif invalid == "limit_below_minimum":
        limit[0] = 300
    elif invalid == "target_unknown":
        settings[30] = 0xFFFF
    elif invalid == "probe_unknown":
        live[3] = 0xFFFF
    elif invalid in ("disabled", "missing_bounds"):
        cloud = coordinator.cloud_stove(CODE)
        command = cloud.find_control("cmd_temp_set_caldaia", "set_cald").configuration
        if invalid == "disabled":
            command.enabled = False
        else:
            command.max = None
    if invalid in ("cap_stale", "installation_stale"):
        resource = next(
            item
            for item in coordinator.transports[CODE].features.water_heaters
            if item.operation is water
        )
        source = resource.sources["ble"]
        stale_address = 1834 if invalid == "cap_stale" else 1000
        source.data = BleData(
            tuple(
                replace(
                    capture, captured_at=capture.captured_at - timedelta(seconds=31)
                )
                if capture.address == stale_address
                else capture
                for capture in source.data.registers
            )
        )
    else:
        await coordinator.async_refresh()
        await hass.async_block_till_done(wait_background_tasks=True)

    # 3. No command is sent; losing a required read also invalidates the complete update.
    assert not water.write_available
    with pytest.raises((WaterHeaterTargetError, FeatureUnavailable)):
        await water.set_target(65)
    clients[0].write_register.assert_not_awaited()
    if invalid == "limit_missing":
        assert not water.reading_available
        assert not coordinator.transports[CODE].source.controller.is_connected


async def test_water_target_rechecks_permissions_after_waiting_for_command_lock(
    hass,
    controller,
    model_payload,
    configuration,
    pilot,
):
    """A queued target must not use a model range that changed while another command held the lock."""
    settings, live = set_water_target_model(controller, model_payload, configuration, 4)
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY, settings_words=settings, live_words=live)
    water = next(
        item.operation
        for item in coordinator.stoves[CODE].features.water_heaters
        if item.operation.definition.key == "domestic_hot_water_setpoint"
    )
    async with coordinator._transport_lock:
        pending = asyncio.create_task(water.set_target(65))
        await asyncio.sleep(0)
        command = (
            coordinator.cloud_stove(CODE)
            .find_control("RA_Boiler", "set_boiler")
            .configuration
        )
        command.max = 60
        updated = coordinator.stoves[CODE]
        assert any(item.operation is water for item in updated.features.water_heaters)
    with pytest.raises(WaterHeaterTargetError):
        await pending
    clients[0].write_register.assert_not_awaited()


async def test_air_model_cannot_gain_ble_water_heaters_from_plausible_words(
    hass,
    controller,
    model_payload,
    configuration,
    pilot,
):
    """Valid target, installation and probe words do not turn an AIR model into a HYDRO installation."""
    settings, live = set_water_target_model(controller, model_payload, configuration, 4)
    controller.get_stove_model_for_stove.return_value.model_name = "Synthetic Air Stove"
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY, settings_words=settings, live_words=live)
    assert coordinator.stoves[CODE].features.water_heaters == []
    assert call(1834, 1) not in clients[0].read_registers.await_args_list
    clients[0].write_register.assert_not_awaited()


def set_hydro_configuration_model(
    controller, model_payload, configuration, family, installation, kind="double"
):
    """Declare one real HYDRO family, never incompatible buffer and hot-water installations."""
    payload = deepcopy(model_payload)
    payload["ModelName"] = "Synthetic Hydro Stove"
    suffix, group_name = {
        "heating_water": ("cald", "Set isteresi caldaia"),
        "domestic_hot_water": ("boiler", "RA_Boiler"),
        "buffer": ("puffer", "RA_puffer"),
        "pump": ("circ_on", "temp_avanzate"),
    }[family]
    fields = (
        ("temp_min_circ_on",)
        if family == "pump"
        else (f"ist_neg_{suffix}", f"ist_pos_{suffix}")
    )
    payload["ModelConfigurations"].append(
        {
            "ConfigurationName": group_name,
            "ConfigurationId": "configuration-water",
            "Timed": False,
            "Limitations": None,
            "Configurations": [
                configuration(field, kind, Min=0, Max=80) for field in fields
            ],
        }
    )
    controller.get_stove_model_for_stove.return_value = Model(payload)
    state = controller.get_stove_state_for_stove.return_value
    state.conf_imp = installation
    status = controller.get_stove_status_for_stove.return_value
    for field in fields:
        setattr(status, field, 6)
        setattr(state, field, 77)
    words = [0] * 48
    words[3] = 3
    words[27:34] = [60] * 7
    words[40:42] = [60, 60]
    words[43] = installation
    return words


def set_complete_hydro_model(controller, model_payload, configuration):
    """Declare HYDRO controls independently of any successful Cloud equipment sample."""
    settings, live = set_water_target_model(
        controller, model_payload, configuration, 255
    )
    model = controller.get_stove_model_for_stove.return_value
    fields = {
        "set_cald",
        "set_boiler",
        "set_puffer",
        "temp_caldaia",
        "temp_bollitore",
        "temp_puffer",
        "conf_imp",
        "pompa",
    }
    for suffix, name, addresses in (
        ("cald", "Set isteresi caldaia", (1028, 1029)),
        ("boiler", "RA_Boiler", (1032, 1033)),
        ("puffer", "RA_puffer", (1040, 1041)),
    ):
        group = next(
            (
                item
                for item in model.model_configurations
                if item.configuration_name == name
            ),
            None,
        )
        if group is None:
            group = ModelConfiguration(
                {
                    "ConfigurationName": name,
                    "ConfigurationId": f"group-{suffix}",
                    "Timed": False,
                    "Limitations": None,
                    "Configurations": [],
                }
            )
            model.model_configurations.append(group)
        for direction, address in zip(("neg", "pos"), addresses, strict=True):
            field = f"ist_{direction}_{suffix}"
            group.configurations.append(
                Configuration(configuration(field, "double", Min=0, Max=20))
            )
            fields.add(field)
            settings[address - 1000] = 60
    for response in (
        controller.get_stove_state_for_stove.return_value,
        controller.get_stove_status_for_stove.return_value,
    ):
        for field in fields:
            setattr(response, field, None)
    return settings, live


@pytest.mark.parametrize(
    "installation,temperatures,margins,targets",
    [
        (1, {"temp_caldaia"}, {"cald"}, {"set_cald"}),
        (3, {"temp_caldaia"}, {"cald", "boiler"}, {"set_cald", "set_boiler"}),
        (
            4,
            {"temp_caldaia", "temp_bollitore"},
            {"cald", "boiler"},
            {"set_cald", "set_boiler"},
        ),
        (5, {"temp_caldaia"}, {"cald", "puffer"}, {"set_cald", "set_puffer"}),
        (
            6,
            {"temp_caldaia", "temp_puffer"},
            {"cald", "puffer"},
            {"set_cald", "set_puffer"},
        ),
        (255, set(), set(), set()),
    ],
)
async def test_saved_ble_hydro_uses_current_facts_for_all_existing_families(
    hass,
    entry,
    controller,
    model_payload,
    configuration,
    pilot,
    entity_registry,
    installation,
    temperatures,
    margins,
    targets,
):
    """A BLE-only cold start must resolve model declarations with fresh native facts, not old Cloud discovery."""
    # 1. Save only the model; Cloud has never reported HYDRO equipment or values.
    settings, live = set_complete_hydro_model(controller, model_payload, configuration)
    live[28] = 1
    start, clients, _, _ = pilot
    await start(Mode.BLE_ONLY, settings_words=settings, live_words=live)
    controller.reset_mock()
    controller.retrieve_linked_stove_infos.side_effect = AssertionError(
        "Unexpected Cloud discovery"
    )
    settings[43] = installation

    # 2. A real reload has no Cloud implementation and must discover through ordinary platforms.
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    coordinator = entry.runtime_data.coordinator
    assert entry.runtime_data.account is None
    assert not coordinator.has_cloud_stove(CODE)
    stove = coordinator.stoves[CODE]
    water_fields = {"temp_caldaia", "temp_bollitore", "temp_puffer"}
    sensor_suffixes = {
        entity_registry.async_get(entity_id).unique_id.removeprefix(f"{CODE}-")
        for entity_id in hass.states.async_entity_ids("sensor")
        if entity_registry.async_get(entity_id) is not None
    }
    assert sensor_suffixes & water_fields == temperatures
    number_fields = {
        f"ist_{direction}_{suffix}"
        for suffix in margins
        for direction in ("neg", "pos")
    }
    number_entities = [
        entity
        for entity in hass.data["entity_components"]["number"].entities
        if entity.unique_id.startswith(f"{CODE}-ist_")
    ]
    assert {entity._prop for entity in number_entities} == number_fields
    water_entities = list(hass.data["entity_components"]["water_heater"].entities)
    assert {
        entity.unique_id.removeprefix(f"{CODE}-") for entity in water_entities
    } == targets
    pump_id = entity_registry.async_get_entity_id(
        "binary_sensor", DOMAIN, f"{CODE}-pompa"
    )
    assert hass.states.get(pump_id).state == "on"
    for entity in number_entities:
        assert entity.available
        assert entity.native_value == 6
        assert entity.native_step == 0.1
    for field in temperatures:
        sensor_id = entity_registry.async_get_entity_id(
            "sensor", DOMAIN, f"{CODE}-{field}"
        )
        assert hass.states.get(sensor_id).state == "55.0"
    for entity in water_entities:
        assert entity.available
        assert entity.target_temperature == 60
    controller.get_stove_state_for_stove.assert_not_awaited()
    controller.get_stove_status_for_stove.assert_not_awaited()
    controller.get_stove_model_for_stove.assert_not_awaited()
    controller.retrieve_linked_stove_infos.assert_not_awaited()

    # 3. Revocation removes permission, not registry identity; fresh evidence restores the same operations.
    operations = {entity.unique_id: entity._feature for entity in number_entities}
    settings[43] = 255
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    for entity in number_entities:
        assert not entity.available
        with pytest.raises(FeatureUnavailable):
            await entity._feature.set_value(7)
    assert hass.states.get(pump_id).state == "on"
    settings[43] = installation
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    for entity in number_entities:
        assert entity._feature is operations[entity.unique_id]
        assert entity.available
    assert coordinator.stoves[CODE] is stove
    clients[-1].write_register.assert_not_awaited()


async def test_saved_hydro_native_publication_discovers_late_features_without_reload(
    hass,
    entry,
    controller,
    model_payload,
    configuration,
    pilot,
    entity_registry,
):
    """A later valid native batch must add ordinary sensors, binary sensors, numbers and targets exactly once."""
    # 1. A saved-model restart starts with no eligible installation or valid water/pump observations.
    settings, live = set_complete_hydro_model(controller, model_payload, configuration)
    for index in (3, 4, 6):
        live[index] = 0xFFFF
    live[28] = 2
    start, _, _, _ = pilot
    await start(
        Mode.BLE_ONLY,
        settings_words=settings,
        live_words=live,
        status_words=[2, 0, 0] + [0] * 64,
    )
    controller.reset_mock()
    controller.retrieve_linked_stove_infos.side_effect = AssertionError(
        "Unexpected Cloud discovery"
    )
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    coordinator = entry.runtime_data.coordinator
    assert not coordinator.stoves[CODE].features.water_heaters
    assert not [
        entry
        for entry in coordinator.stoves[CODE].features.binary_readings
        if entry.operation.definition.key == "pump_running"
    ]

    # 2. Native publication, without an entry edit or reload, makes the supported families eligible.
    settings[43] = 4
    live[3], live[6], live[28] = 615, 523, 1
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    identities = {}
    for platform, field, expected in (
        ("sensor", "temp_caldaia", "61.5"),
        ("sensor", "temp_bollitore", "52.3"),
        ("binary_sensor", "pompa", "on"),
        ("number", "ist_neg_cald", "6"),
        ("number", "ist_neg_boiler", "6"),
        ("water_heater", "set_cald", "on"),
        ("water_heater", "set_boiler", "on"),
    ):
        entity_id = entity_registry.async_get_entity_id(
            platform, DOMAIN, f"{CODE}-{field}"
        )
        assert entity_id is not None
        state = hass.states.get(entity_id)
        assert state is not None
        assert state.state == expected
        identities[entity_id] = entity_registry.async_get(entity_id).id

    # 3. Repeated publication keeps identities and custom names; invalid samples revoke availability.
    custom_id = entity_registry.async_get_entity_id(
        "number", DOMAIN, f"{CODE}-ist_neg_boiler"
    )
    entity_registry.async_update_entity(custom_id, name="Sample water margin")
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entity_registry.async_get(custom_id).name == "Sample water margin"
    for entity_id, registry_id in identities.items():
        assert entity_registry.async_get(entity_id).id == registry_id
    live[3], live[6], live[28] = 0xFFFF, 0xFFFF, 0xFFFF
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    for platform, field in (
        ("sensor", "temp_caldaia"),
        ("sensor", "temp_bollitore"),
        ("binary_sensor", "pompa"),
    ):
        entity_id = entity_registry.async_get_entity_id(
            platform, DOMAIN, f"{CODE}-{field}"
        )
        assert hass.states.get(entity_id).state == "unavailable"
    controller.get_stove_state_for_stove.assert_not_awaited()


@pytest.mark.parametrize(
    "family,key,field,address,installation",
    [
        ("heating_water", "heating_water_negative_hysteresis", "ist_neg_cald", 1028, 1),
        ("heating_water", "heating_water_positive_hysteresis", "ist_pos_cald", 1029, 2),
        (
            "domestic_hot_water",
            "domestic_hot_water_negative_hysteresis",
            "ist_neg_boiler",
            1032,
            3,
        ),
        (
            "domestic_hot_water",
            "domestic_hot_water_positive_hysteresis",
            "ist_pos_boiler",
            1033,
            4,
        ),
        ("buffer", "buffer_negative_hysteresis", "ist_neg_puffer", 1040, 5),
        ("buffer", "buffer_positive_hysteresis", "ist_pos_puffer", 1041, 6),
        ("pump", "circulation_pump_minimum_temperature", "temp_min_circ_on", 1027, 1),
    ],
)
@pytest.mark.parametrize("kind,value", [("int", 7), ("double", 6.5)])
async def test_hydro_configuration_entities_keep_cloud_and_ble_contracts(
    hass,
    entry,
    controller,
    model_payload,
    configuration,
    pilot,
    entity_registry,
    family,
    key,
    field,
    address,
    installation,
    kind,
    value,
):
    """Eligible M2 water settings must retain their canonical values, model limits and entity identity."""
    # 1. Only a genuinely compatible installation exposes this existing Cloud setting.
    words = set_hydro_configuration_model(
        controller, model_payload, configuration, family, installation, kind
    )
    start, clients, _, _ = pilot
    coordinator = await start(Mode.CLOUD_WITH_BLE_FAILOVER, settings_words=words)
    cloud = coordinator.cloud_stove(CODE)
    entity_id = entity_registry.async_get_entity_id("number", DOMAIN, f"{CODE}-{field}")
    original = entity_registry.async_get(entity_id)
    before = hass.states.get(entity_id)
    assert before.state == "6"
    assert before.attributes["step"] == (1 if family == "pump" else 0.1)
    assert before.attributes["unit_of_measurement"] == UnitOfTemperature.CELSIUS
    operation = next(
        item.operation
        for item in coordinator.stoves[CODE].features.numbers
        if item.operation.definition.key == key
    )
    await operation.set_value(value)
    request = controller.activate_program_with_commands_for_stove.await_args.args
    assert request[2] == "configuration-water"
    assert request[4][0].SensorId == f"id-{field}"
    assert request[4][0].Value == value

    # 2. BLE uses the same declaration and one selected word, not a water-target command.
    cloud.Status.is_connected = False
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    observed = hass.states.get(entity_id)
    assert observed.state == before.state
    assert observed.attributes == before.attributes
    with patch.object(coordinator, "update_data_after_set", new_callable=AsyncMock):
        await hass.services.async_call(
            "number",
            "set_value",
            {"entity_id": entity_id, "value": value},
            blocking=True,
        )
    clients[0].write_register.assert_awaited_once_with(address, round(value * 10))
    assert operation.value == 6
    words[address - 1000] = round(value * 10)
    clients[0].read_registers.reset_mock()
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert float(hass.states.get(entity_id).state) == value
    assert clients[0].read_registers.await_args_list == [
        call(800, 67),
        call(700, 30),
        call(1000, 48),
        call(1789, 2),
        call(900, 11),
    ]
    if family != "pump":
        sibling = (
            field.replace("_neg_", "_pos_")
            if "_neg_" in field
            else field.replace("_pos_", "_neg_")
        )
        sibling_id = entity_registry.async_get_entity_id(
            "number", DOMAIN, f"{CODE}-{sibling}"
        )
        assert hass.states.get(sibling_id).state == "6"
    clients[0].write_register.reset_mock()
    for invalid in (True, float("nan"), float("inf"), -1, 81, 6.55):
        with pytest.raises(FeatureUnavailable):
            await operation.set_value(invalid)
    clients[0].write_register.assert_not_awaited()

    # 3. Changed metadata withdraws support and restores the same instance and registry entry.
    model = deepcopy(cloud.Model)
    if family == "pump":
        cloud.Model.model_configurations = [
            group
            for group in cloud.Model.model_configurations
            if group.configuration_name != "temp_avanzate"
        ]
    else:
        words[43] = 255
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert not operation.available
    with pytest.raises(FeatureUnavailable):
        await operation.set_value(value)
    cloud._model = model
    words[43] = installation
    for group in model.model_configurations:
        for control in group.configurations:
            if control.sensor_name == field:
                control.min, control.max = 2, 9
    await coordinator.async_refresh()
    coordinator.async_update_listeners()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert operation.available
    assert hass.states.get(entity_id).attributes["min"] == 2
    assert hass.states.get(entity_id).attributes["max"] == 9
    assert entity_registry.async_get(entity_id).id == original.id
    assert (
        next(
            item.operation
            for item in coordinator.stoves[CODE].features.numbers
            if item.operation.definition.key == key
        )
        is operation
    )


@pytest.mark.parametrize("change", ["installation", "stale", "disabled", "bounds"])
async def test_hydro_number_rechecks_permission_after_command_admission(
    controller, model_payload, configuration, pilot, change
):
    """A queued margin change must reject revoked evidence or metadata before sending a word."""
    # 1. Another lifecycle operation holds a valid HYDRO margin command in the queue.
    words = set_hydro_configuration_model(
        controller, model_payload, configuration, "heating_water", 1
    )
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY, settings_words=words)
    resource = next(
        item
        for item in coordinator.transports[CODE].features.numbers
        if item.operation.definition.key == "heating_water_negative_hysteresis"
    )
    source = resource.sources["ble"]
    async with coordinator._transport_lock:
        pending = asyncio.create_task(resource.operation.set_value(7))
        await asyncio.sleep(0)
        assert not pending.done()

        # 2. Current installation, freshness or model permission changes before admission.
        if change == "installation":
            source.data = BleData(
                tuple(
                    replace(
                        capture,
                        values=(*capture.values[:43], 255, *capture.values[44:]),
                    )
                    if capture.address == 1000
                    else capture
                    for capture in source.data.registers
                )
            )
        elif change == "stale":
            source.invalidate()
        else:
            command = (
                coordinator.cloud_stove(CODE)
                .find_control("Set isteresi caldaia", "ist_neg_cald")
                .configuration
            )
            if change == "disabled":
                command.enabled = False
            else:
                command.max = 6

    # 3. No stale command is dispatched, retried or optimistically published.
    with pytest.raises(FeatureUnavailable):
        await pending
    clients[0].write_register.assert_not_awaited()


@pytest.mark.parametrize(
    "family,installation,addresses",
    [
        ("heating_water", 1, (1028, 1029)),
        ("domestic_hot_water", 3, (1032, 1033)),
        ("buffer", 5, (1040, 1041)),
        ("pump", 1, (1027,)),
    ],
)
async def test_hydro_configuration_needs_no_cloud_implementation(
    hass,
    controller,
    model_payload,
    configuration,
    pilot,
    family,
    installation,
    addresses,
):
    """Confirmed declarations must supply BLE limits without keeping an executable Cloud setting."""
    # 1. This one compatible family has current readback and independent normalized limits.
    words = set_hydro_configuration_model(
        controller, model_payload, configuration, family, installation
    )
    start, clients, _, _ = pilot
    coordinator = await start(Mode.CLOUD_WITH_BLE_FAILOVER, settings_words=words)
    coordinator.cloud_stove(CODE).Status.is_connected = False
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    state = coordinator.transports[CODE]
    resources = [
        item
        for item in state.features.numbers
        if item.sources.get("ble") is not None
        and item.sources["ble"].binding.address in addresses
    ]
    assert len(resources) == len(addresses)
    with patch(
        "custom_components.maestro_mcz.runtime.cloud.prepared_sources",
        return_value=StoveFeatures(),
    ):
        coordinator._wire_readings(CODE, coordinator.stoves[CODE], state)
    for resource in resources:
        assert "cloud" not in resource.sources
    controller.reset_mock()

    # 2. Selecting either margin writes its distinct selected word, never its sibling.
    for resource in resources:
        await resource.operation.set_value(6.5)
    assert clients[0].write_register.await_args_list == [
        call(address, 65) for address in addresses
    ]
    controller.activate_program_with_commands_for_stove.assert_not_awaited()
    controller.get_stove_state_for_stove.assert_not_awaited()


@pytest.mark.parametrize(
    "family,installation",
    [("heating_water", 1), ("domestic_hot_water", 4), ("buffer", 6), ("pump", 1)],
)
async def test_hydro_configuration_saved_reload_keeps_unknown_installation_unknown(
    hass, entry, controller, model_payload, configuration, pilot, family, installation
):
    """Saved models must not turn a previous installation observation into persisted HYDRO support."""
    # 1. The ordinary setup saves model capabilities, not installation facts or live values.
    words = set_hydro_configuration_model(
        controller, model_payload, configuration, family, installation
    )
    start, clients, _, _ = pilot
    await start(Mode.BLE_ONLY, settings_words=words)
    controller.reset_mock()
    controller.retrieve_linked_stove_infos.side_effect = AssertionError(
        "Unexpected Cloud request"
    )

    # 2. An unknown current selector cannot restore the previously observed installation.
    words[43] = 0xFFFF
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    stove = entry.runtime_data.coordinator.stoves[CODE]
    numbers = {
        item.operation.definition.key: item.operation for item in stove.features.numbers
    }
    if family == "pump":
        operation = numbers["circulation_pump_minimum_temperature"]
        assert operation.available
        await operation.set_value(55)
        clients[-1].write_register.assert_awaited_once_with(1027, 550)
    else:
        assert f"{family}_negative_hysteresis" not in numbers
        assert f"{family}_positive_hysteresis" not in numbers
        assert (
            "HYDRO installation"
            in stove.features.deferred[f"{family}_positive_hysteresis"]
        )
        clients[-1].write_register.assert_not_awaited()
    controller.retrieve_linked_stove_infos.assert_not_awaited()
    controller.get_stove_model_for_stove.assert_not_awaited()


@pytest.mark.parametrize(
    "family,installation",
    [("heating_water", 1), ("domestic_hot_water", 4), ("buffer", 6)],
)
async def test_air_model_cannot_gain_hydro_hysteresis_from_registers(
    hass, controller, model_payload, configuration, pilot, family, installation
):
    """Captured water words and matching command names must not override HYDRO model eligibility."""
    # 1. Even this AIR model advertises similarly named fields and a plausible installation.
    words = set_hydro_configuration_model(
        controller, model_payload, configuration, family, installation
    )
    controller.get_stove_model_for_stove.return_value.model_name = "Synthetic Air Stove"
    start, clients, _, _ = pilot
    coordinator = await start(Mode.CLOUD_WITH_BLE_FAILOVER, settings_words=words)
    cloud = coordinator.cloud_stove(CODE)
    assert cloud.State.conf_imp == installation
    cloud.Status.is_connected = False
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)

    # 2. Existing eligibility omits the controls rather than treating raw evidence as support.
    keys = [
        item.operation.definition.key
        for item in coordinator.stoves[CODE].features.numbers
    ]
    assert f"{family}_negative_hysteresis" not in keys
    assert f"{family}_positive_hysteresis" not in keys
    clients[0].write_register.assert_not_awaited()


def set_configuration_model(controller, model_payload, configuration):
    """Declare existing tone and room/eco controls with independent delay limits."""
    payload = deepcopy(model_payload)
    for group in payload["ModelConfigurations"]:
        if group["ConfigurationName"] == "Toni":
            group["Configurations"][0]["Min"] = 0
        if group["ConfigurationName"] == "Start&Stop":
            group["Configurations"].extend(
                configuration(name, "double", Min=0, Max=4)
                for name in ("ist_eco_neg_amb", "ist_eco_pos_amb")
            )
            group["Configurations"].append(
                configuration("rit_ing_standby", Min=0, Max=600)
            )
    payload["ModelConfigurations"].append(
        {
            "ConfigurationName": "Ambiente",
            "ConfigurationId": "configuration-ambient",
            "Timed": False,
            "Limitations": None,
            "Configurations": [
                configuration(name, "double", Min=0, Max=4)
                for name in ("ist_neg_amb", "ist_pos_amb")
            ],
        }
    )
    controller.get_stove_model_for_stove.return_value = Model(payload)
    status = controller.get_stove_status_for_stove.return_value
    for field in ("ist_neg_amb", "ist_pos_amb", "ist_eco_neg_amb", "ist_eco_pos_amb"):
        setattr(status, field, 1.0)
    words = [0] * 48
    words[3] = 3
    words[10:15] = [1, 10, 10, 10, 10]
    return words


@pytest.mark.parametrize(
    "key,field,address",
    [
        ("ambient_negative_hysteresis", "ist_neg_amb", 1011),
        ("ambient_positive_hysteresis", "ist_pos_amb", 1012),
        ("start_stop_negative_hysteresis", "ist_eco_neg_amb", 1013),
        ("start_stop_positive_hysteresis", "ist_eco_pos_amb", 1014),
    ],
)
@pytest.mark.parametrize(
    "kind,reading,expected_state,expected_native_type",
    [
        ("int", 6, "6", int),
        ("double", 6, "6", int),
        ("double", 6.0, "6", int),
        ("double", 6.5, "6.5", float),
    ],
)
async def test_numeric_state_representation_survives_cloud_ble_switch(
    hass,
    controller,
    model_payload,
    configuration,
    pilot,
    entity_registry,
    key,
    field,
    address,
    kind,
    reading,
    expected_state,
    expected_native_type,
):
    """Source changes must not turn a whole-number state into a decimal string or hide a real fraction."""
    # 1. Cloud may report an integer even when the model allows decimal settings.
    words = set_configuration_model(controller, model_payload, configuration)
    model = controller.get_stove_model_for_stove.return_value
    for group in model.model_configurations:
        for control in group.configurations:
            if control.sensor_name == field:
                control.type, control.max = kind, 10
    setattr(controller.get_stove_status_for_stove.return_value, field, reading)
    words[address - 1000] = round(reading * 10)
    start, clients, _, _ = pilot
    coordinator = await start(Mode.CLOUD_WITH_BLE_FAILOVER, settings_words=words)
    cloud = coordinator.cloud_stove(CODE)
    entity_id = entity_registry.async_get_entity_id("number", DOMAIN, f"{CODE}-{field}")
    original = entity_registry.async_get(entity_id)
    entity = hass.data["entity_components"]["number"].get_entity(entity_id)
    operation = next(
        entry.operation
        for entry in coordinator.stoves[CODE].features.numbers
        if entry.operation.definition.key == key
    )
    before = hass.states.get(entity_id)
    assert before.state == expected_state
    assert operation.bounds.integer is (kind == "int")
    assert entity.native_value == reading
    assert type(entity.native_value) is expected_native_type

    # 2. BLE decodes the same value from tenths; only genuine unavailability may interrupt it.
    published_states = []

    @callback
    def record_state(event):
        state = event.data.get("new_state")
        if event.data["entity_id"] == entity_id and state is not None:
            published_states.append(state.state)

    unsubscribe = hass.bus.async_listen(EVENT_STATE_CHANGED, record_state)
    cloud.Status.is_connected = False
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    unsubscribe()

    # 3. HA publishes the same canonical value and metadata without rewriting the physical reading.
    observed = hass.states.get(entity_id)
    assert observed.state == before.state
    assert observed.attributes == before.attributes
    assert observed.attributes["step"] == 1
    assert observed.attributes["min"] == 0
    assert observed.attributes["max"] == 10
    assert observed.attributes["unit_of_measurement"] == UnitOfTemperature.CELSIUS
    assert set(published_states) <= {expected_state, "unavailable"}
    assert entity.native_value == reading
    assert type(entity.native_value) is expected_native_type
    assert operation.value == reading
    assert type(operation.value) is float
    assert entity_registry.async_get(entity_id).id == original.id
    clients[0].write_register.assert_not_awaited()


@pytest.mark.parametrize(
    "key,field,address,value,word",
    [
        ("tones", "toni_buzz", 1010, "high", 2),
        ("ambient_negative_hysteresis", "ist_neg_amb", 1011, 0.0, 0),
        ("ambient_positive_hysteresis", "ist_pos_amb", 1012, 2.3, 23),
        ("start_stop_negative_hysteresis", "ist_eco_neg_amb", 1013, 1.2, 12),
        ("start_stop_positive_hysteresis", "ist_eco_pos_amb", 1014, 0.7, 7),
        ("ignition_delay", "rit_usc_standby", 1789, 61, 61),
        ("shutdown_delay", "rit_ing_standby", 1790, 7, 7),
    ],
)
async def test_existing_configuration_entities_keep_cloud_and_ble_contracts(
    hass,
    entry,
    controller,
    model_payload,
    configuration,
    pilot,
    entity_registry,
    key,
    field,
    address,
    value,
    word,
):
    """Existing configuration entities must keep identity, presentation and canonical values through source changes."""
    # 1. Cloud exposes the normal entity using only its model's options and limits.
    words = set_configuration_model(controller, model_payload, configuration)
    delays = [15, 15]
    controller.get_stove_status_for_stove.return_value.rit_ing_standby = 15
    start, clients, _, _ = pilot
    coordinator = await start(
        Mode.CLOUD_WITH_BLE_FAILOVER, settings_words=words, delay_words=delays
    )
    cloud = coordinator.cloud_stove(CODE)
    platform = "select" if key == "tones" else "number"
    entity_id = entity_registry.async_get_entity_id(platform, DOMAIN, f"{CODE}-{field}")
    original = entity_registry.async_get(entity_id)
    before = hass.states.get(entity_id)
    entries = (
        coordinator.stoves[CODE].features.choices
        if key == "tones"
        else coordinator.stoves[CODE].features.numbers
    )
    operation = next(
        item.operation for item in entries if item.operation.definition.key == key
    )
    await operation.set_value(value)
    request = controller.activate_program_with_commands_for_stove.await_args.args
    assert request[4][0].Value == (2 if key == "tones" else value)

    # 2. Failover reuses the same entity and sends exactly one acknowledged word, without optimistic state.
    cloud.Status.is_connected = False
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    observed = hass.states.get(entity_id)
    assert observed.state == before.state
    if address >= 1789:
        assert observed.state == "15"
        assert observed.attributes["unit_of_measurement"] == UnitOfTime.SECONDS
        assert observed.attributes["step"] == 1
    for attribute in ("options", "min", "max", "step", "unit_of_measurement"):
        assert observed.attributes.get(attribute) == before.attributes.get(attribute)
    with patch.object(coordinator, "update_data_after_set", new_callable=AsyncMock):
        await hass.services.async_call(
            platform,
            "select_option" if key == "tones" else "set_value",
            {"entity_id": entity_id, "option" if key == "tones" else "value": value},
            blocking=True,
        )
    clients[0].write_register.assert_awaited_once_with(address, word)
    assert operation.value == (
        15 if address >= 1789 else "normal" if key == "tones" else 1.0
    )

    # 3. Only a fresh complete settings batch changes state; returning to Cloud preserves identity.
    if address >= 1789:
        delays[address - 1789] = word
    else:
        words[address - 1000] = word
    clients[0].read_registers.reset_mock()
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    updated = hass.states.get(entity_id)
    if key == "tones":
        assert updated.state == value
    else:
        assert float(updated.state) == value
    assert clients[0].read_registers.await_args_list == [
        call(800, 67),
        call(700, 30),
        call(1000, 48),
        call(1789, 2),
        call(900, 11),
    ]
    cloud.Status.is_connected = True
    association = dict(entry.data[CONF_BLE_ASSOCIATIONS][CODE])
    association[CONF_CONNECTION_PREFERENCE] = Mode.CLOUD_ONLY.value
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, CONF_BLE_ASSOCIATIONS: {CODE: association}}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(entity_id).state == before.state
    assert entity_registry.async_get(entity_id).id == original.id
    assert (
        next(item.operation for item in entries if item.operation.definition.key == key)
        is operation
    )
    assert not clients[0].is_connected


async def test_configuration_saved_model_keeps_existing_entities(
    hass, entry, controller, model_payload, configuration, pilot, entity_registry
):
    """Account-free BLE must use saved declarations without an executable Cloud source or new entity identities."""
    # 1. An ordinary setup saves the confirmed model and creates the existing controls.
    words = set_configuration_model(controller, model_payload, configuration)
    start, clients, _, _ = pilot
    await start(Mode.BLE_ONLY, settings_words=words)
    entity_id = entity_registry.async_get_entity_id(
        "number", DOMAIN, f"{CODE}-ist_neg_amb"
    )
    original = entity_registry.async_get(entity_id)
    controller.reset_mock()
    controller.retrieve_linked_stove_infos.side_effect = AssertionError(
        "Unexpected Cloud request"
    )
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    coordinator = entry.runtime_data.coordinator
    state = coordinator.transports[CODE]
    resources = [
        item
        for item in [*state.features.choices, *state.features.numbers]
        if item.operation.definition.key
        in {
            "tones",
            "ambient_negative_hysteresis",
            "ambient_positive_hysteresis",
            "start_stop_negative_hysteresis",
            "start_stop_positive_hysteresis",
            "ignition_delay",
            "shutdown_delay",
        }
    ]
    assert len(resources) == 7
    for resource in resources:
        assert "cloud" not in resource.sources
    coordinator._wire_readings(CODE, coordinator.stoves[CODE], state)
    for resource in resources:
        assert resource.operation.available
        await resource.operation.set_value(
            "silent"
            if resource.operation.definition.key == "tones"
            else 61
            if resource.operation.definition.key in ("ignition_delay", "shutdown_delay")
            else 0.7
        )
    assert clients[-1].write_register.await_args_list == [
        call(1010, 0),
        call(1011, 7),
        call(1012, 7),
        call(1013, 7),
        call(1014, 7),
        call(1789, 61),
        call(1790, 61),
    ]
    controller.retrieve_linked_stove_infos.assert_not_awaited()
    controller.get_stove_model_for_stove.assert_not_awaited()
    assert entity_registry.async_get(entity_id).id == original.id

    # 2. Disabling Labs revokes the old BLE source and attempts an ordinary Cloud reload.
    controller.retrieve_linked_stove_infos.side_effect = MaestroConnectionException(
        "Sample Cloud outage"
    )
    number = next(
        item.operation
        for item in resources
        if item.operation.definition.key == "ambient_negative_hysteresis"
    )
    await async_update_preview_feature(hass, DOMAIN, PREVIEW_BLE_PAIRING, False)
    await hass.async_block_till_done(wait_background_tasks=True)
    controller.retrieve_linked_stove_infos.assert_awaited_once()
    with pytest.raises(FeatureUnavailable):
        await number.set_value(1)
    assert not number.writable
    assert clients[-1].write_register.await_count == 7


@pytest.mark.parametrize(
    "key,field,group_name,minimum,maximum",
    [
        ("ambient_negative_hysteresis", "ist_neg_amb", "Ambiente", 0.5, 2.5),
        ("ignition_delay", "rit_usc_standby", "Start&Stop", 3, 90),
        ("shutdown_delay", "rit_ing_standby", "Start&Stop", 3, 90),
    ],
)
async def test_configuration_model_changes_refresh_retained_entities(
    hass,
    controller,
    model_payload,
    configuration,
    pilot,
    entity_registry,
    key,
    field,
    group_name,
    minimum,
    maximum,
):
    """Real model changes must update retained number bounds and tone options and revoke removed support."""
    # 1. Existing BLE entities use the same normalized model declarations as Cloud.
    words = set_configuration_model(controller, model_payload, configuration)
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY, settings_words=words)
    entity_id = entity_registry.async_get_entity_id("number", DOMAIN, f"{CODE}-{field}")
    original = entity_registry.async_get(entity_id)
    state = coordinator.transports[CODE]
    resources = [*state.features.choices, *state.features.numbers]
    cloud = coordinator.cloud_stove(CODE)
    original_model = deepcopy(cloud.Model)
    changed = deepcopy(original_model)

    # 2. Fresh metadata changes limits/options without replacing the registry entry.
    for group in changed.model_configurations:
        for control in group.configurations:
            if control.sensor_name == field:
                control.min, control.max = str(minimum), str(maximum)
        if group.configuration_name == "Toni":
            group.configurations[0].min = 1
    cloud._model = changed
    await coordinator.async_reconcile_transports()
    coordinator.async_update_listeners()
    await hass.async_block_till_done()
    published = hass.states.get(entity_id)
    assert published.attributes["min"] == minimum
    assert published.attributes["max"] == maximum
    assert published.attributes["step"] == 1
    tones = next(
        item.operation for item in resources if item.operation.definition.key == "tones"
    )
    number = next(
        item.operation for item in resources if item.operation.definition.key == key
    )
    assert tones.options == ("normal", "high")
    with pytest.raises(FeatureUnavailable):
        await number.set_value(0)
    with pytest.raises(FeatureUnavailable):
        await tones.set_value("silent")

    # 3. Removed support revokes writes; restored support keeps the same operation and identity.
    removed = deepcopy(changed)
    removed.model_configurations = [
        group
        for group in removed.model_configurations
        if group.configuration_name != group_name
    ]
    cloud._model = removed
    await coordinator.async_reconcile_transports()
    assert not number.available
    with pytest.raises(FeatureUnavailable):
        await number.set_value(1)
    cloud._model = original_model
    await coordinator.async_reconcile_transports()
    coordinator.async_update_listeners()
    await hass.async_block_till_done()
    assert number.available
    assert (
        next(
            item.operation
            for item in coordinator.stoves[CODE].features.numbers
            if item.operation.definition.key == key
        )
        is number
    )
    assert entity_registry.async_get(entity_id).id == original.id
    clients[-1].write_register.assert_not_awaited()


async def test_saved_manual_power_retains_choices_and_rejects_unknown_readback(
    hass, entry, controller, pilot, entity_registry
):
    """An offline BLE restart uses confirmed model choices, not unavailable Cloud implementation support."""
    # 1. Save a model with a non-default range and the existing select registry entry.
    control = next(
        group.configurations[0]
        for group in controller.get_stove_model_for_stove.return_value.model_configurations
        if group.configuration_name == "Set_pot"
    )
    control.min, control.max = "2", "4"
    start, clients, _, _ = pilot
    await start(Mode.BLE_ONLY)
    entity_id = entity_registry.async_get_entity_id(
        "select", DOMAIN, f"{CODE}-set_pot_man"
    )
    original_entity = entity_registry.async_get(entity_id)
    controller.reset_mock()
    controller.retrieve_linked_stove_infos.side_effect = AssertionError(
        "Unexpected Cloud request"
    )

    # 2. Reload account-free metadata and use BLE's current level with the saved options.
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    coordinator = entry.runtime_data.coordinator
    resource = coordinator.transports[CODE].features.choices[0]
    assert "cloud" not in resource.sources
    coordinator._wire_readings(
        CODE, coordinator.stoves[CODE], coordinator.transports[CODE]
    )
    assert "cloud" not in resource.sources
    assert resource.operation.available
    assert resource.operation.options == ("2", "3", "4")
    assert hass.states.get(entity_id).state == "3"
    assert hass.states.get(entity_id).attributes["options"] == ["2", "3", "4"]
    assert entity_registry.async_get(entity_id).id == original_entity.id
    with pytest.raises(FeatureUnavailable, match="declare this option"):
        await resource.operation.set_value("1")
    await resource.operation.set_value("4")
    clients[-1].write_register.assert_awaited_once_with(1003, 4)
    controller.retrieve_linked_stove_infos.assert_not_awaited()
    controller.get_stove_model_for_stove.assert_not_awaited()

    # 3. A complete but unsupported observation is unknown; disabling BLE also rejects commands.
    original_read = clients[-1].read_registers.side_effect

    async def unknown(address, count):
        words = list(await original_read(address, count))
        if address == 1000:
            words[3] = 0xFFFF
        return words

    clients[-1].read_registers.side_effect = unknown
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert resource.operation.value is None
    assert hass.states.get(entity_id).state == "unavailable"
    with pytest.raises(FeatureUnavailable):
        await resource.operation.set_value("3")
    controller.retrieve_linked_stove_infos.side_effect = MaestroConnectionException(
        "Sample Cloud outage"
    )
    await async_update_preview_feature(hass, DOMAIN, PREVIEW_BLE_PAIRING, False)
    await hass.async_block_till_done(wait_background_tasks=True)
    controller.retrieve_linked_stove_infos.assert_awaited_once()
    assert not resource.operation.writable
    assert clients[-1].write_register.await_count == 1


async def test_manual_power_model_change_updates_options_without_replacing_entity(
    hass, pilot, entity_registry
):
    """Changed model options and true support loss must update retained controls instead of leaving stale permissions."""
    # 1. The existing BLE dropdown starts with five model-declared choices.
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY)
    cloud = coordinator.cloud_stove(CODE)
    model = deepcopy(cloud.Model)
    operation = coordinator.transports[CODE].features.choices[0].operation
    entity_id = "select.living_room_manual_power"
    original_entity = entity_registry.async_get(entity_id)

    # 2. Fresh model bounds narrow the choices, then the declaration disappears entirely.
    narrowed = deepcopy(model)
    control = next(
        group.configurations[0]
        for group in narrowed.model_configurations
        if group.configuration_name == "Set_pot"
    )
    control.min, control.max = "2", "4"
    cloud._model = narrowed
    await coordinator.async_reconcile_transports()
    coordinator.async_update_listeners()
    await hass.async_block_till_done()
    assert operation.options == ("2", "3", "4")
    assert hass.states.get(entity_id).attributes["options"] == ["2", "3", "4"]
    with pytest.raises(FeatureUnavailable):
        await operation.set_value("5")
    removed = deepcopy(narrowed)
    removed.model_configurations = [
        group
        for group in removed.model_configurations
        if group.configuration_name != "Set_pot"
    ]
    cloud._model = removed
    await coordinator.async_reconcile_transports()
    coordinator.async_update_listeners()
    assert not operation.available
    with pytest.raises(FeatureUnavailable):
        await operation.set_value("3")

    # 3. Restoration reuses the same operation and registry identity with fresh model options.
    cloud._model = model
    await coordinator.async_reconcile_transports()
    coordinator.async_update_listeners()
    await hass.async_block_till_done()
    assert coordinator.stoves[CODE].features.choices[0].operation is operation
    assert operation.options == ("1", "2", "3", "4", "5")
    assert operation.available
    assert entity_registry.async_get(entity_id).id == original_entity.id
    clients[0].write_register.assert_not_called()


@pytest.mark.parametrize("minimum,maximum", [(None, "5"), ("5", "1"), ("invalid", "5")])
async def test_manual_power_without_usable_model_choices_is_not_invented(
    hass, controller, pilot, entity_registry, minimum, maximum
):
    """A captured power word cannot manufacture a dropdown when the model has no usable discrete choices."""
    # 1. The model advertises an incomplete, reversed or unusable range.
    control = next(
        group.configurations[0]
        for group in controller.get_stove_model_for_stove.return_value.model_configurations
        if group.configuration_name == "Set_pot"
    )
    control.min, control.max = minimum, maximum
    start, clients, _, _ = pilot

    # 2. BLE still acquires its existing complete operational batch.
    coordinator = await start(Mode.BLE_ONLY)
    assert coordinator.transports[CODE].source.controller.is_connected

    # 3. No model-supported select or command source appears just because register 1003 was captured.
    assert (
        entity_registry.async_get_entity_id("select", DOMAIN, f"{CODE}-set_pot_man")
        is None
    )
    assert not any(
        item.operation.definition.key == "manual_power"
        for item in coordinator.transports[CODE].features.choices
    )
    clients[0].write_register.assert_not_called()


async def test_manual_power_missing_ble_observation_never_uses_cached_cloud_value(
    hass, pilot
):
    """An unavailable selected BLE source must not borrow Cloud's old level to authorize a command."""
    # 1. A live BLE dropdown has a different source from its retained Cloud observation.
    start, clients, _, _ = pilot
    coordinator = await start(Mode.CLOUD_WITH_BLE_FAILOVER)
    resource = coordinator.transports[CODE].features.choices[0]
    assert resource.sources["cloud"].value == "3"
    coordinator.cloud_stove(CODE).Status.is_connected = False
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)

    # 2. Losing the selected complete capture makes the retained operation unavailable.
    resource.sources["ble"].invalidate()
    coordinator.async_update_listeners()
    await hass.async_block_till_done()
    assert resource.operation.value is None
    assert not resource.operation.available
    with pytest.raises(FeatureUnavailable):
        await resource.operation.set_value("4")

    # 3. The same select stays unavailable, with no fallback write or optimistic state.
    assert hass.states.get("select.living_room_manual_power").state == "unavailable"
    clients[0].write_register.assert_not_called()


@pytest.mark.parametrize(
    "failure", [TimeoutError, MczBleProtocolError, asyncio.CancelledError]
)
@pytest.mark.parametrize(
    "platform,service,entity_id,selection,address,word",
    [
        pytest.param(
            "select",
            "select_option",
            "select.living_room_manual_power",
            {"option": "4"},
            1003,
            4,
            id="choice",
        ),
        pytest.param(
            "number",
            "set_value",
            "number.living_room_ambient_negative_hysteresis",
            {"value": 2.3},
            1011,
            23,
            id="number",
        ),
    ],
)
async def test_uncertain_ble_configuration_command_never_replays_on_cloud(
    hass,
    controller,
    model_payload,
    configuration,
    pilot,
    failure,
    platform,
    service,
    entity_id,
    selection,
    address,
    word,
):
    """Choice and number service boundaries must preserve each acknowledgement failure without replay."""
    # 1. The ordinary entity has a live BLE readback on a Cloud-capable mode.
    words = (
        set_configuration_model(controller, model_payload, configuration)
        if address == 1011
        else None
    )
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_WITH_CLOUD_FAILOVER, settings_words=words)
    clients[0].write_register.side_effect = failure("Uncertain command outcome")
    error_type = (
        asyncio.CancelledError
        if failure is asyncio.CancelledError
        else HomeAssistantError
    )

    # 2. The selected command fails through the existing HA error boundary.
    with patch.object(
        coordinator.cloud_stove(CODE), "activateProgram", new_callable=AsyncMock
    ) as cloud_write:
        with pytest.raises(error_type):
            await hass.services.async_call(
                platform,
                service,
                {"entity_id": entity_id, **selection},
                blocking=True,
            )

        # 3. There is one attempt, no replay and no claimed successful state.
        clients[0].write_register.assert_awaited_once_with(address, word)
        cloud_write.assert_not_called()
    assert not clients[0].is_connected
    assert hass.states.get(entity_id).state == "unavailable"


@pytest.mark.parametrize(
    "failure", [TimeoutError, MczBleProtocolError, asyncio.CancelledError]
)
async def test_uncertain_ble_switch_write_disconnects_without_cloud_replay(
    hass, controller, pilot, failure
):
    """A potentially executed write must fail visibly, close BLE and never be resent on Cloud."""
    # 1. A verified BLE switch has a live disabled observation.
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_WITH_CLOUD_FAILOVER)
    clients[0].write_register.side_effect = failure("Uncertain command outcome")
    cloud = coordinator.cloud_stove(CODE)
    error_type = (
        asyncio.CancelledError
        if failure is asyncio.CancelledError
        else HomeAssistantError
    )

    # 2. The existing HA service encounters an acknowledgment/session failure.
    with patch.object(cloud, "activateProgram", new_callable=AsyncMock) as cloud_write:
        with pytest.raises(error_type):
            await hass.services.async_call(
                "switch",
                "turn_on",
                {"entity_id": "switch.living_room_start_stop"},
                blocking=True,
            )

        # 3. Cleanup is joined and no fallback writes or post-command refresh claim success.
        clients[0].write_register.assert_awaited_once_with(1022, 1)
        cloud_write.assert_not_called()
    assert not clients[0].is_connected
    assert not coordinator.transports[CODE].source.reserved
    assert hass.states.get("switch.living_room_start_stop").state == "unavailable"


@pytest.mark.parametrize(
    "platform,service,payload,address,value",
    [
        ("switch", "turn_on", {"entity_id": "switch.living_room_start_stop"}, 1022, 1),
        (
            "select",
            "select_option",
            {"entity_id": "select.living_room_manual_power", "option": "4"},
            1003,
            4,
        ),
        (
            "climate",
            "set_hvac_mode",
            {"entity_id": "climate.living_room", "hvac_mode": "heat"},
            906,
            1,
        ),
        (
            "climate",
            "set_temperature",
            {"entity_id": "climate.living_room", "temperature": 21.5},
            1015,
            215,
        ),
        (
            "climate",
            "set_preset_mode",
            {"entity_id": "climate.living_room", "preset_mode": "comfort"},
            1001,
            3,
        ),
        (
            "select",
            "select_option",
            {"entity_id": "select.living_room_tones", "option": "high"},
            1010,
            2,
        ),
        (
            "number",
            "set_value",
            {
                "entity_id": "number.living_room_ambient_negative_hysteresis",
                "value": 2.3,
            },
            1011,
            23,
        ),
        (
            "number",
            "set_value",
            {
                "entity_id": "number.living_room_start_stop_delay_in_ignition",
                "value": 61,
            },
            1789,
            61,
        ),
        (
            "number",
            "set_value",
            {
                "entity_id": "number.living_room_start_stop_delay_in_shutdown",
                "value": 61,
            },
            1790,
            61,
        ),
        (
            "number",
            "set_value",
            {
                "entity_id": "number.living_room_circulation_pump_on_minimum_temperature",
                "value": 55,
            },
            1027,
            550,
        ),
    ],
)
async def test_ble_setting_write_is_joined_before_unload(
    hass,
    entry,
    controller,
    model_payload,
    configuration,
    pilot,
    platform,
    service,
    payload,
    address,
    value,
):
    """Unload must not release or replace the shared connection while a command is awaiting acknowledgment."""
    # 1. A command is held at the physical boundary, without blocking the Home Assistant event loop.
    words = (
        set_hydro_configuration_model(
            controller, model_payload, configuration, "pump", 1
        )
        if address == 1027
        else set_configuration_model(controller, model_payload, configuration)
        if address in (1010, 1011, 1789, 1790)
        else None
    )
    start, clients, _, _ = pilot
    coordinator = await start(
        Mode.BLE_ONLY, powered_off=platform == "climate", settings_words=words
    )
    assert hass.states.get(payload["entity_id"]) is not None
    submitted = asyncio.Event()
    acknowledged = asyncio.Event()

    async def write(address, value):
        submitted.set()
        await acknowledged.wait()

    clients[0].write_register.side_effect = write
    with patch.object(coordinator, "update_data_after_set", new_callable=AsyncMock):
        command = asyncio.create_task(
            hass.services.async_call(
                platform,
                service,
                payload,
                blocking=True,
            )
        )
        await submitted.wait()

        # 2. Unload starts while the same controller still owns the pending command.
        unload = asyncio.create_task(hass.config_entries.async_unload(entry.entry_id))
        await asyncio.sleep(0)
        assert not unload.done()
        assert clients[0].is_connected
        acknowledged.set()
        await command

        # 3. Only after command completion is the actual connection released, with no extra command.
        assert await unload
    assert not clients[0].is_connected
    clients[0].write_register.assert_awaited_once_with(address, value)


async def test_ble_does_not_invent_switch_support_and_requires_current_readback(
    hass, controller, pilot, entity_registry
):
    """A captured flag is not a new model-supported control, and stale switch observations cannot authorize writes."""
    # 1. The model declares eco enable, but no Timer command, despite a complete flags capture.
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY)
    state = coordinator.transports[CODE]
    assert (
        entity_registry.async_get_entity_id("switch", DOMAIN, f"{CODE}-crono_enabled")
        is None
    )
    setting = next(
        item
        for item in state.features.settings
        if item.operation.definition.key == "start_stop"
    )

    # 2. The selected setting loses its current complete readback while Cloud retains an old true value.
    setting.sources["ble"].invalidate()
    coordinator.async_update_listeners()
    with pytest.raises(FeatureUnavailable):
        await setting.operation.set_value(True)

    # 3. No stale Cloud fallback or physical command can turn an unknown BLE state into a reported success.
    assert not setting.operation.available
    assert not setting.operation.writable
    assert setting.operation.value is None
    clients[0].write_register.assert_not_called()


async def test_ble_switch_model_removal_drops_source_and_restoration_keeps_identity(
    hass, pilot, entity_registry
):
    """A genuinely removed control cannot retain BLE command permission, and restored support reuses its entity."""
    # 1. One supported eco switch is already using a verified BLE connection.
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY)
    cloud = coordinator.cloud_stove(CODE)
    original_model = deepcopy(cloud.Model)
    original_setting = coordinator.transports[CODE].features.settings[0].operation
    entity_id = "switch.living_room_start_stop"
    original_entity = entity_registry.async_get(entity_id)

    # 2. New model metadata removes this feature; cached words cannot grant it back.
    removed_model = deepcopy(original_model)
    removed_model.model_configurations = [
        group
        for group in removed_model.model_configurations
        if group.configuration_name != "Start&Stop"
    ]
    cloud._model = removed_model
    await coordinator.async_reconcile_transports()
    coordinator.async_update_listeners()
    assert not original_setting.available
    assert not original_setting.writable
    with pytest.raises(FeatureUnavailable):
        await original_setting.set_value(True)
    clients[0].write_register.assert_not_called()

    # 3. Restored support attaches a current source without replacing the original switch identity.
    cloud._model = original_model
    await coordinator.async_reconcile_transports()
    coordinator.async_update_listeners()
    restored = next(
        item.operation
        for item in coordinator.stoves[CODE].features.switches
        if item.operation.definition.key == "start_stop"
    )
    assert restored is original_setting
    assert restored.available
    assert entity_registry.async_get(entity_id).id == original_entity.id


@pytest.mark.parametrize(
    "initial_mode", [Mode.CLOUD_ONLY, Mode.CLOUD_WITH_BLE_FAILOVER]
)
async def test_counter_failover_preserves_entities_units_and_independent_values(
    hass, entry, pilot, controller, entity_registry, initial_mode
):
    """Lifetime counters and maintenance must change sources without duplicate entities, units or requests."""
    # 1. Cloud has already published all seven lifetime totals and the maintenance countdown.
    controller.get_counters_for_stove.return_value = Counters(
        {
            "num_acc": 100,
            "cont_tot_h_lavoro": 10,
            **{f"cont_tot_t_lav{power}": power for power in range(1, 6)},
        }
    )
    controller.get_stove_status_for_stove.return_value.ore_prox_manut = -5
    start, clients, _, _ = pilot
    coordinator = await start(initial_mode)
    stove = coordinator.stoves[CODE]
    expected = {
        "ignition_count": ("num_acc", 100, 65538),
        "total_operating_time": ("total_operating_hours", 10, 9),
        **{
            f"operating_time_power_{power}": (
                f"cont_tot_t_lav{power}",
                power,
                power - 1,
            )
            for power in range(1, 6)
        },
        "next_maintenance": ("ore_prox_manut", -5, -3),
    }
    original_entities = {}
    original_operations = {
        entry.operation.definition.key: entry.operation
        for entry in stove.features.readings
        if entry.operation.definition.key in expected
    }
    for key, (suffix, cloud_value, _) in expected.items():
        entity_id = entity_registry.async_get_entity_id(
            "sensor", DOMAIN, f"{CODE}-{suffix}"
        )
        original_entities[key] = entity_registry.async_get(entity_id)
        assert float(hass.states.get(entity_id).state) == cloud_value
    cloud_requests = controller.get_counters_for_stove.await_count

    # 2. The existing state batch supplies distinct lifetime values, not resettable service totals.
    if initial_mode is Mode.CLOUD_ONLY:
        association = dict(entry.data[CONF_BLE_ASSOCIATIONS][CODE])
        association[CONF_CONNECTION_PREFERENCE] = Mode.BLE_ONLY.value
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_BLE_ASSOCIATIONS: {CODE: association}}
        )
    else:
        coordinator.cloud_stove(CODE).Status.is_connected = False
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    words = [0] * 67
    words[20:22] = [2, 1]
    for power, minutes in enumerate((0, 61, 121, 181, 241)):
        offset = 22 + power * 2
        words[offset : offset + 2] = [minutes, 0]
    words[32:34] = [541, 0]
    words[34:46] = [0xFFFF] * 12
    words[46:48] = [0xFF4B, 0xFFFF]
    clients[0].read_registers.reset_mock()
    set_status_words(clients[0], words)
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    state = coordinator.transports[CODE]
    captured = state.source.controller.data.registers[0].captured_at.isoformat()
    report = await async_get_config_entry_diagnostics(hass, entry)
    snapshot = report["devices"]["Living Room"]["ble"]["snapshot"]

    # 3. The same operations and HA identities now show correctly scaled independent BLE values.
    retained_operations = {
        entry.operation.definition.key: entry.operation
        for entry in stove.features.readings
        if entry.operation.definition.key in expected
    }
    for key, (_, _, ble_value) in expected.items():
        original = original_entities[key]
        retained = entity_registry.async_get(original.entity_id)
        observed = hass.states.get(original.entity_id)
        assert retained.id == original.id
        assert retained.unique_id == original.unique_id
        assert retained.device_id == original.device_id
        assert retained_operations[key] is original_operations[key]
        assert float(observed.state) == ble_value
        if key != "ignition_count":
            assert observed.attributes["unit_of_measurement"] == "h"
            assert observed.attributes["device_class"] == "duration"
        expected_class = (
            "measurement" if key == "next_maintenance" else "total_increasing"
        )
        assert observed.attributes["state_class"] == expected_class
        assert snapshot["state"][key]["value"] == ble_value
        assert snapshot["state"][key]["captured_at"] == captured
        assert retained_operations[key].available
    assert clients[0].read_registers.await_args_list == [
        call(800, 67),
        call(700, 30),
        call(1000, 48),
        call(1789, 2),
        call(900, 11),
    ]
    assert controller.get_counters_for_stove.await_count == cloud_requests
    assert all(
        item.data is state.source.controller.data
        for item in state.source.operations.iter_measurements()
    )
    assert all(
        item.data is state.source.controller.information
        for item in state.source.operations.iter_information()
    )

    # 4. Failed Cloud schedules cannot disable a healthy cached BLE counter.
    coordinator.cloud_stove(CODE)._cloud_provider.counters_update_success = False
    coordinator.async_update_listeners()
    await hass.async_block_till_done()
    for key, (_, _, ble_value) in expected.items():
        observed = hass.states.get(original_entities[key].entity_id)
        assert float(observed.state) == ble_value
    assert clients[0].read_registers.await_count == 5


async def test_installation_refresh_retains_independent_counter_operations(
    hass, pilot, controller
):
    """Updating installation facts must keep lifetime sources and entities without another request."""
    # 1. Cloud counters are already attached to stable failover operations.
    start, _, _, _ = pilot
    coordinator = await start(Mode.CLOUD_WITH_BLE_FAILOVER)
    stove = coordinator.stoves[CODE]
    original_features = stove.features
    resources = [
        item
        for item in coordinator.transports[CODE].features.readings
        if isinstance(item.sources.get("cloud"), CloudReading)
        and item.sources["cloud"]._binding.value_response_source
        is CloudResponseSource.COUNTERS
    ]
    original_operations = [item.operation for item in resources]
    original_cloud = [item.sources.get("cloud") for item in resources]
    original_values = [item.value for item in original_operations]
    requests = controller.get_counters_for_stove.await_count
    assert all(item is not None for item in original_cloud)

    # 2. A confirmed installation update rebuilds model-derived features.
    cloud_stove = coordinator.cloud_stove(CODE)
    cloud_stove.State.conf_imp = 1 if cloud_stove.State.conf_imp != 1 else 0
    coordinator.reconcile_features()
    refreshed = coordinator.stoves[CODE]

    # 3. Independent counters retain their original Cloud sources and cached operations.
    assert refreshed is stove
    assert refreshed.features is not original_features
    retained = [
        entry.operation
        for entry in refreshed.features.readings
        if entry.operation.definition.key
        in {item.definition.key for item in original_operations}
    ]
    for item, original in zip(retained, original_operations, strict=True):
        assert item is original
    for resource, original in zip(resources, original_cloud, strict=True):
        assert resource.sources.get("cloud") is original
    assert [item.value for item in retained] == original_values
    assert controller.get_counters_for_stove.await_count == requests


async def test_ble_takeover_cancels_inflight_counters_without_waiting_for_the_reply(
    hass, pilot, controller
):
    """A slow optional Cloud counter read must finish cleanup before the direct BLE path starts."""
    # 1. Cloud works, then a manually requested counter update starts waiting indefinitely.
    start, clients, _, _ = pilot
    coordinator = await start(Mode.CLOUD_WITH_BLE_FAILOVER)
    started = asyncio.Event()
    cancelled = asyncio.Event()
    cache = coordinator.cloud_stove(CODE)._cloud_provider
    captured = cache.counters_updated_at
    original_values = cache.counters

    async def waiting_counters(_device_id, _name):
        """Record cancellation without network or hardware access."""
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    controller.get_counters_for_stove.side_effect = waiting_counters
    coordinator.cloud_sources[CODE].counters._debounced_refresh.async_cancel()
    await coordinator.async_request_refresh()
    await asyncio.wait_for(started.wait(), timeout=1)

    # 2. Losing the stove-to-Cloud link starts ordinary BLE failover.
    coordinator.cloud_stove(CODE).Status.is_connected = False
    await asyncio.wait_for(coordinator.async_refresh(), timeout=1)
    await hass.async_block_till_done(wait_background_tasks=True)

    # 3. The independent request is joined before normal BLE live and information acquisition.
    assert cancelled.is_set()
    assert not cache.counters_update_success
    assert cache.counters_updated_at == captured
    assert cache.counters is original_values
    assert all(
        item._fetch_task is None
        for item in (
            source.counters
            for source in coordinator.cloud_sources.values()
            if source.counters is not None
        )
    )
    assert coordinator.transports[CODE].phase == "ble"
    assert clients[0].read_registers.await_args_list == [
        call(2780, 8),
        call(800, 67),
        call(700, 30),
        call(1000, 48),
        call(1789, 2),
        call(900, 11),
        call(108, 92),
        call(1991, 8),
        call(2026, 1),
    ]
    requests = controller.get_counters_for_stove.await_count
    clients[0].read_registers.reset_mock()
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert clients[0].read_registers.await_args_list == [
        call(800, 67),
        call(700, 30),
        call(1000, 48),
        call(1789, 2),
        call(900, 11),
    ]
    assert controller.get_counters_for_stove.await_count == requests


async def test_late_cloud_counters_attach_before_cached_operations_publish(
    hass, pilot, controller
):
    """First counter replies must update existing failover sensors before listeners read them."""
    # 1. BLE-capable sensor entries exist while the first Cloud counter reply is still pending.
    ready = asyncio.Event()
    started = asyncio.Event()

    async def waiting_counters(_device_id, _name):
        """Hold the first reply until platform setup has finished."""
        started.set()
        await ready.wait()
        return Counters({"num_acc": 100})

    controller.get_counters_for_stove.side_effect = waiting_counters
    start, _, _, _ = pilot
    coordinator = await start(Mode.CLOUD_WITH_BLE_FAILOVER, wait=False)
    await started.wait()
    operation = next(
        item.operation
        for item in coordinator.stoves[CODE].features.readings
        if item.operation.definition.key == "ignition_count"
    )
    assert operation.value is None
    published = coordinator.async_update_listeners
    observed = []

    def observe():
        """Read the retained operation before ordinary platform discovery can refresh it."""
        observed.append(operation.value)
        published()

    # 2. The background response finishes without another live polling update.
    with patch.object(coordinator, "async_update_listeners", side_effect=observe):
        ready.set()
        await hass.async_block_till_done(wait_background_tasks=True)

    # 3. Even the first listener sees the genuine source, using the unchanged operation.
    assert observed == [100]
    assert (
        next(
            item.operation
            for item in coordinator.stoves[CODE].features.readings
            if item.operation.definition.key == "ignition_count"
        )
        is operation
    )


def sample_live_values():
    """Keep measured diagnostics distinct from nearby settings and outputs."""
    words = list(range(30))
    words[5] = 380
    words[9] = 1823
    words[19] = 2
    words[22] = 1800
    return words


def sample_clock_values():
    """Keep the complete status-exchange capture distinct from its writable calendar."""
    return [30 | 10 << 8, 2026, 14 | 20 << 8, 10 | 4 << 8, 1, 25, 0, 0, 0, 0, 0]


def set_stored_alarm(client, header, record):
    """Supply mutable synthetic ring data without changing unrelated physical replies."""
    original_reply = client.read_registers.side_effect

    async def read(address, count):
        if address == 2026:
            assert count == 1
            return header
        if 2028 <= address <= 2424:
            assert count == 4
            return record
        return await original_reply(address, count)

    client.read_registers.side_effect = read


@pytest.mark.parametrize("initial_history", [False, True])
@pytest.mark.parametrize("stored_code", [2, 100])
async def test_stored_alarm_discovers_on_saved_ble_restart_and_retains_identity(
    hass,
    entry,
    pilot,
    controller,
    entity_registry,
    freezer,
    monkeypatch,
    initial_history,
    stored_code,
):
    """Native history must discover the ordinary sensor without Cloud samples and survive unrelated live faults."""
    # 1. Save a confirmed model, then restart without account access or a prior Last alarm sample.
    controller.get_stove_state_for_stove.return_value.last_alarm = None
    start, clients, _, _ = pilot
    await start(Mode.BLE_ONLY)
    controller.reset_mock()
    controller.retrieve_linked_stove_infos.side_effect = AssertionError(
        "Unexpected Cloud request"
    )
    if initial_history:
        original_factory = ble_controller.MczBleClient

        def create_client(*args):
            client = original_factory(*args)
            set_stored_alarm(client, [0x0101], [10, 0, stored_code, 0])
            return client

        monkeypatch.setattr(ble_controller, "MczBleClient", create_client)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    coordinator = entry.runtime_data.coordinator
    state = coordinator.transports[CODE]
    assert not coordinator.has_cloud_stove(CODE)
    initially_discovered = entity_registry.async_get_entity_id(
        "sensor", DOMAIN, f"{CODE}-last_alarm"
    )
    assert (initially_discovered is not None) is initial_history
    header, record = [0x0202], [10, 0, stored_code, 0]
    live = [0] * 67
    live[2], live[3], live[6], live[14] = 4, 3, 210, 1
    set_status_words(clients[-1], live)
    set_stored_alarm(clients[-1], header, record)
    clients[-1].read_registers.reset_mock()

    # 2. A complete independent publication supplies the newest stored event, not the current fault.
    await state.source.information.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    entity_id = entity_registry.async_get_entity_id(
        "sensor", DOMAIN, f"{CODE}-last_alarm"
    )
    original = entity_registry.async_get(entity_id)
    entity_registry.async_update_entity(entity_id, name="Stored fault")
    operation = next(
        entry.operation
        for entry in coordinator.stoves[CODE].features.readings
        if entry.operation.definition.key == "last_alarm"
    )
    expected_code = f"A{stored_code:02d}"
    assert hass.states.get(entity_id).state == expected_code
    assert clients[-1].read_registers.await_args_list == [
        call(108, 92),
        call(1991, 8),
        call(2026, 1),
        call(2032, 4),
        call(2026, 1),
    ]
    report = await async_get_config_entry_diagnostics(hass, entry)
    observed = report["devices"]["Living Room"]["ble"]["snapshot"]["state"][
        "last_alarm"
    ]
    assert observed["value"] == expected_code
    assert observed["captured_at"] == (
        state.source.controller.information.block_for(2032, 4).captured_at.isoformat()
    )

    # 3. Live expiry, current-alarm changes and empty history do not replace the retained entity.
    freezer.tick(timedelta(seconds=40))
    live[2], live[3] = 0, 0
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(entity_id).state == expected_code
    assert operation.value == expected_code
    header[0] = 0
    await state.source.information.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(entity_id).state == "unavailable"
    header[0], record[2] = 100, 99
    await state.source.information.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(entity_id).state == "A99"
    assert entity_registry.async_get(entity_id).id == original.id
    assert entity_registry.async_get(entity_id).name == "Stored fault"
    retained = next(
        entry.operation
        for entry in coordinator.stoves[CODE].features.readings
        if entry.operation.definition.key == "last_alarm"
    )
    assert retained is operation
    controller.get_stove_state_for_stove.assert_not_awaited()
    controller.get_stove_status_for_stove.assert_not_awaited()


async def test_stored_alarm_preserves_cloud_raw_text_on_source_changes(
    hass, entry, pilot, controller, entity_registry, immediate_command_refreshes
):
    """Source-specific history interpretation must not normalize Cloud text or change the existing registry identity."""
    # 1. Cloud supplies an arbitrary original string through its unchanged State source.
    controller.get_stove_state_for_stove.return_value.last_alarm = "Stored sample"
    start, clients, _, _ = pilot
    coordinator = await start(Mode.CLOUD_WITH_BLE_FAILOVER)
    entity_id = entity_registry.async_get_entity_id(
        "sensor", DOMAIN, f"{CODE}-last_alarm"
    )
    original = entity_registry.async_get(entity_id)
    assert hass.states.get(entity_id).state == "Stored sample"

    # 2. Switch acquisition and publish the independently formatted stored BLE code.
    coordinator.cloud_stove(CODE).Status.is_connected = False
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    state = coordinator.transports[CODE]
    set_stored_alarm(clients[0], [0x0101], [10, 0, 1, 0])
    await state.source.information.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(entity_id).state == "A01"
    await hass.services.async_call(
        "button",
        "press",
        {"entity_id": "button.living_room_alarm_reset"},
        blocking=True,
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(entity_id).state == "A01"

    # 3. Returning to Cloud restores its raw string, not a BLE alias or copied history.
    coordinator.cloud_stove(CODE).Status.is_connected = True
    association = dict(entry.data[CONF_BLE_ASSOCIATIONS][CODE])
    association[CONF_CONNECTION_PREFERENCE] = Mode.CLOUD_ONLY.value
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, CONF_BLE_ASSOCIATIONS: {CODE: association}}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(entity_id).state == "Stored sample"
    assert entity_registry.async_get(entity_id).id == original.id


@pytest.mark.parametrize("failure", ["partial", "timeout", "cancel", "advance"])
async def test_stored_alarm_failed_or_cancelled_record_never_publishes_partial_history(
    hass, pilot, failure
):
    """Failed exchanges must invalidate history and join cancellation before releasing the existing BLE owner."""
    # 1. One healthy owned session has a previously published historical event.
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY)
    state = coordinator.transports[CODE]
    header = [0x0101]
    set_stored_alarm(clients[0], header, [10, 0, 2, 0])
    await state.source.information.async_refresh()
    source = next(
        source
        for source in state.source.operations.iter_information()
        if source.definition.key == "last_alarm"
    )
    assert source.value == "A02"
    original_reply = clients[0].read_registers.side_effect
    entered, cancelled = asyncio.Event(), asyncio.Event()

    async def failed_record(address, count):
        if address != 2028:
            return await original_reply(address, count)
        if failure == "partial":
            return [10, 0, 1]
        if failure == "timeout":
            raise TimeoutError
        if failure == "advance":
            header[0] = 0x0202
            return [10, 0, 1, 0]
        entered.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cancelled.set()
            raise

    clients[0].read_registers.side_effect = failed_record
    clients[0].read_registers.reset_mock()
    # 2. Interrupt precisely the record exchange, never replaying it on another path.
    if failure == "cancel":
        refresh = hass.async_create_task(state.source.information.async_refresh())
        await entered.wait()
        assert await coordinator.async_stop_transports()
        with pytest.raises(asyncio.CancelledError):
            await refresh
        assert cancelled.is_set()
    else:
        await state.source.information.async_refresh()
    # 3. The old value and partial reply cannot survive as an available sensor.
    assert source.value is None
    assert not source.available
    assert state.source.reserved is (failure == "advance")
    if failure == "advance":
        assert state.phase == "ble"
        assert state.source.information.last_update_success
    assert clients[0].read_registers.await_args_list.count(call(2028, 4)) == 1


def information_words(text):
    """Encode neutral text with low-byte-first character pairs, including full-width versions."""
    raw = text.encode("ascii").ljust(16, b"\0")
    assert len(raw) == 16
    return [
        int.from_bytes(raw[offset : offset + 2], "little") for offset in range(0, 16, 2)
    ]


@pytest.mark.parametrize("invalid_version", [False, True])
@pytest.mark.parametrize("module_version", ["02.03.004-rc1", " 02.03.004 ", ""])
async def test_ble_information_is_session_cached_with_existing_entity_identities(
    hass,
    entry,
    pilot,
    controller,
    entity_registry,
    device_registry,
    freezer,
    invalid_version,
    module_version,
):
    """Firmware and database use the same entities while static captures survive normal live polls."""
    # 1. Cloud creates the existing system-information entities before a BLE transition.
    cloud_module_version = module_version or "KNOWN-CLOUD"
    controller.get_stove_status_for_stove.return_value.mc_vs_app = cloud_module_version
    start, clients, _, _ = pilot
    coordinator = await start(Mode.CLOUD_WITH_BLE_FAILOVER)
    keys = {
        "motherboard_firmware": "sm_vs_app",
        "active_database": "nome_banca_dati_sel",
        "panel_firmware": "mc_vs_app",
    }
    original = {
        key: entity_registry.async_get(
            entity_registry.async_get_entity_id("sensor", DOMAIN, f"{CODE}-{suffix}")
        )
        for key, suffix in keys.items()
    }
    expected_panel = module_version if module_version else "unavailable"
    assert (
        hass.states.get(original["panel_firmware"].entity_id).state
        == cloud_module_version
    )
    coordinator.cloud_stove(CODE).Status.is_connected = False
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    state = coordinator.transports[CODE]
    retained = [item.operation for item in state.features.system_info]
    component = [0] * 92
    component[24:32] = information_words("DM2.AIR")
    component[32:40] = information_words("01.02.003-rc1")
    component[42:50] = information_words("SAMPLE-SERIAL")
    component[82:90] = information_words(module_version)
    if invalid_version:
        component[32] = 0x0180

    async def replies(address, count):
        """Return whole captures with private words and live temperatures deliberately distinct."""
        if (address, count) == (900, 11):
            return sample_clock_values()
        if (address, count) == (1789, 2):
            return [15, 15]
        if (address, count) == (2780, 8):
            return information_words(CODE)
        if (address, count) == (108, 92):
            return component
        if (address, count) == (1991, 8):
            return information_words("TA08-TEST")
        if (address, count) == (2026, 1):
            return [0]
        if (address, count) == (700, 30):
            return sample_live_values()
        if (address, count) == (1000, 48):
            return [0] * 48
        assert (address, count) == (800, 67)
        return [0] * 6 + [215] + [0] * 60

    # 2. Reconnect the same verified owner; information is read once alongside the live update.
    clients[0].read_registers.side_effect = replies
    await state.source.controller.async_stop()
    clients[0].read_registers.reset_mock()
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert clients[0].read_registers.await_args_list == [
        call(2780, 8),
        call(800, 67),
        call(700, 30),
        call(1000, 48),
        call(1789, 2),
        call(900, 11),
        call(108, 92),
        call(1991, 8),
        call(2026, 1),
    ]
    captured = state.source.controller.information.registers[0].captured_at
    expected_firmware = "unavailable" if invalid_version else "DM2.AIR.01.02.003-rc1"
    assert (
        hass.states.get(original["motherboard_firmware"].entity_id).state
        == expected_firmware
    )
    assert hass.states.get(original["active_database"].entity_id).state == "TA08-TEST"
    assert [item.operation for item in state.features.system_info] == retained
    for record in original.values():
        assert entity_registry.async_get(record.entity_id).id == record.id
        assert entity_registry.async_get(record.entity_id).device_id == record.device_id
    if not invalid_version:
        assert (
            device_registry.async_get(
                original["motherboard_firmware"].device_id
            ).sw_version
            == expected_firmware
        )
    assert hass.states.get("sensor.living_room_ambient_temperature").state == "21.5"
    assert hass.states.get(original["panel_firmware"].entity_id).state == expected_panel

    # 3. After live-reading expiry, a normal refresh reads only live batches; information stays usable.
    clients[0].read_registers.reset_mock()
    freezer.tick(timedelta(seconds=40))
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    report = await async_get_config_entry_diagnostics(hass, entry)
    snapshot = report["devices"]["Living Room"]["ble"]["snapshot"]
    assert clients[0].read_registers.await_args_list == [
        call(800, 67),
        call(700, 30),
        call(1000, 48),
        call(1789, 2),
        call(900, 11),
    ]
    assert (
        hass.states.get(original["motherboard_firmware"].entity_id).state
        == expected_firmware
    )
    assert hass.states.get(original["active_database"].entity_id).state == "TA08-TEST"
    assert (
        snapshot["state"]["motherboard_firmware"]["captured_at"] == captured.isoformat()
    )
    assert snapshot["state"]["active_database"]["value"] == "TA08-TEST"
    assert snapshot["state"]["panel_firmware"]["value"] == (module_version or None)
    assert snapshot["state"]["panel_firmware"]["captured_at"] == captured.isoformat()
    assert hass.states.get(original["panel_firmware"].entity_id).state == expected_panel
    component_export = next(
        block for block in snapshot["registers"] if block["address"] == 108
    )
    assert component_export["values"] == "**REDACTED**"
    assert "SAMPLE-SERIAL" not in str(report)
    assert state.source.controller.information.registers[0].values[42:50] == tuple(
        information_words("SAMPLE-SERIAL")
    )

    # 4. Disconnecting invalidates metadata availability without labelling old captures as live.
    await state.source.controller.async_stop()
    coordinator.async_update_listeners()
    await hass.async_block_till_done()
    assert hass.states.get(original["active_database"].entity_id).state == "unavailable"
    assert hass.states.get(original["panel_firmware"].entity_id).state == "unavailable"


@pytest.mark.parametrize(
    ("name", "version", "expected"),
    [
        ("DM2.AIR", "01.02.003-rc1", "DM2.AIR.01.02.003-rc1"),
        ("", "1234567890abcdef", "1234567890abcdef"),
        ("DM2.AIR", "", None),
        ("DM2.AIR", " 01.02.003 ", "DM2.AIR. 01.02.003 "),
    ],
)
def test_ble_firmware_preserves_reported_version_characters(name, version, expected):
    """Firmware formatting must preserve the whole version rather than trim or guess numeric parts."""
    # 1. Names and versions have their own complete sixteen-byte register fields.
    words = tuple(information_words(name) + information_words(version))
    # 2. Decode the same span used by the real firmware binding.
    value = ble_bindings.MOTHERBOARD_FIRMWARE.decode(words)
    # 3. Missing versions are unknown; nonempty versions keep significant characters.
    assert value == expected


async def test_information_refreshes_hourly_without_live_polling_or_another_connection(
    hass, entry, pilot, freezer
):
    """A long-lived BLE session must refresh changed firmware and database even when live polling is off."""
    # 1. Native information scheduling starts from the first successful connection capture.
    hass.config_entries.async_update_entry(entry, pref_disable_polling=True)
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY)
    state = coordinator.transports[CODE]
    previous_capture = state.source.controller.information.registers[0].captured_at
    original_reply = clients[0].read_registers.side_effect

    async def changed_information(address, count):
        """Change only information on the same physical connection."""
        if (address, count) == (108, 92):
            words = [0] * 92
            words[24:32] = information_words("DM2.AIR")
            words[32:40] = information_words("02.00")
            words[82:90] = information_words("03.00")
            return words
        if (address, count) == (1991, 8):
            return information_words("UPDATED-TEST")
        return await original_reply(address, count)

    clients[0].read_registers.side_effect = changed_information
    clients[0].read_registers.reset_mock()
    # 2. Native HA scheduling waits the full hour, independently of the disabled live schedule.
    freezer.tick(timedelta(minutes=59))
    async_fire_time_changed(hass, datetime.now(UTC))
    await hass.async_block_till_done(wait_background_tasks=True)
    clients[0].read_registers.assert_not_awaited()
    freezer.tick(timedelta(minutes=2))
    async_fire_time_changed(hass, datetime.now(UTC))
    await hass.async_block_till_done(wait_background_tasks=True)
    # 3. Information and the empty history header refresh without live measurements.
    assert clients[0].read_registers.await_args_list == [
        call(108, 92),
        call(1991, 8),
        call(2026, 1),
    ]
    assert clients[0].connect.await_count == 1
    assert (
        state.source.controller.information.registers[0].captured_at > previous_capture
    )
    assert hass.states.get("sensor.living_room_board_firmware").state == "DM2.AIR.02.00"
    assert hass.states.get("sensor.living_room_active_database").state == "UPDATED-TEST"
    assert hass.states.get("sensor.living_room_panel_firmware").state == "03.00"
    assert state.source.information.last_update_success


@pytest.mark.parametrize("failed_information", [False, True])
async def test_system_information_recovers_original_cloud_sources_after_ble(
    hass, entry, pilot, controller, entity_registry, failed_information
):
    """Temporary BLE or missing information must not erase the existing Cloud sensor sources."""
    # 1. Cloud supplies all three diagnostics and their original registry identities.
    start, clients, _, _ = pilot
    coordinator = await start(Mode.CLOUD_WITH_BLE_FAILOVER)
    keys = ("motherboard_firmware", "active_database", "panel_firmware")
    ids = {
        key: entity_registry.async_get_entity_id("sensor", DOMAIN, f"{CODE}-{suffix}")
        for key, suffix in zip(
            keys, ("sm_vs_app", "nome_banca_dati_sel", "mc_vs_app"), strict=True
        )
    }
    registry_ids = {
        key: entity_registry.async_get(entity_id).id for key, entity_id in ids.items()
    }
    cloud = coordinator.cloud_stove(CODE)
    cloud.Status.is_connected = False
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    state = coordinator.transports[CODE]
    retained = {
        item.operation.definition.key: item.operation
        for item in state.features.system_info
    }
    if failed_information:

        async def failed_read(address, count):
            raise MczBleProtocolError("Information unavailable")

        clients[0].read_registers.side_effect = failed_read
        await state.source.information.async_refresh()
        await hass.async_block_till_done(wait_background_tasks=True)
    # 2. Explicit Cloud-only selection restores healthy, newly reported metadata.
    status = controller.get_stove_status_for_stove.return_value
    status.is_connected = True
    status.sm_nome_app = "UPDATED-BOARD"
    status.sm_vs_app = "03.04"
    status.nome_banca_dati_sel = "UPDATED-DB"
    status.mc_vs_app = "05.06"
    association = dict(entry.data[CONF_BLE_ASSOCIATIONS][CODE])
    association[CONF_CONNECTION_PREFERENCE] = Mode.CLOUD_ONLY.value
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, CONF_BLE_ASSOCIATIONS: {CODE: association}}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    # 3. The same ordinary operations and entities display fresh Cloud data, without a recovery patch.
    expected = ("UPDATED-BOARD.03.04", "UPDATED-DB", "05.06")
    for key, value in zip(keys, expected, strict=True):
        assert hass.states.get(ids[key]).state == value
        assert entity_registry.async_get(ids[key]).id == registry_ids[key]
        assert (
            next(
                item.operation
                for item in coordinator.stoves[CODE].features.system_info
                if item.operation.definition.key == key
            )
            is retained[key]
        )
    assert all(
        item.sources.get("cloud") is not None for item in state.features.system_info
    )

    # 4. Temporary empty Cloud data retains source ownership; a rebuilt model attaches fresh sources.
    sources = [item.sources.get("cloud") for item in state.features.system_info]
    status.nome_banca_dati_sel = None
    status.mc_vs_app = None
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert [item.sources.get("cloud") for item in state.features.system_info] == sources
    assert hass.states.get(ids["active_database"]).state in {"unknown", "unavailable"}
    assert hass.states.get(ids["panel_firmware"]).state in {"unknown", "unavailable"}
    status.nome_banca_dati_sel = "REBUILT-DB"
    status.mc_vs_app = "07.08"
    cloud._model_features = None
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(ids["active_database"]).state == "REBUILT-DB"
    assert hass.states.get(ids["panel_firmware"]).state == "07.08"
    for key in keys:
        assert entity_registry.async_get(ids[key]).id == registry_ids[key]


async def test_live_mode_change_publishes_information_to_existing_cloud_entities(
    hass, entry, pilot, entity_registry
):
    """Independent BLE information must reach already-created firmware and database sensors."""
    # 1. Cloud-only has populated the ordinary diagnostic entities.
    start, clients, _, _ = pilot
    coordinator = await start(Mode.CLOUD_ONLY)
    expected = {
        "sm_vs_app": "M2S.AIR.01.02",
        "nome_banca_dati_sel": "SAMPLE-DB",
        "mc_vs_app": "03.00",
    }
    entities = {}
    identities = {}
    for suffix in expected:
        entity_id = entity_registry.async_get_entity_id(
            "sensor", DOMAIN, f"{CODE}-{suffix}"
        )
        entities[suffix] = hass.data["entity_components"]["sensor"].get_entity(
            entity_id
        )
        identities[suffix] = (entity_id, entity_registry.async_get(entity_id).id)
    operations = {suffix: entity._feature for suffix, entity in entities.items()}

    # 2. Change the live preference, then publish a complete independent information batch.
    association = dict(entry.data[CONF_BLE_ASSOCIATIONS][CODE])
    association[CONF_CONNECTION_PREFERENCE] = Mode.BLE_ONLY.value
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, CONF_BLE_ASSOCIATIONS: {CODE: association}}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    original_read = clients[0].read_registers.side_effect

    async def information_reply(address, count):
        if (address, count) == (108, 92):
            component = [0] * 92
            component[24:32] = information_words("M2S.AIR")
            component[32:40] = information_words("01.02")
            component[82:90] = information_words("03.00")
            return component
        if (address, count) == (1991, 8):
            return information_words("SAMPLE-DB")
        return await original_read(address, count)

    clients[0].read_registers.side_effect = information_reply
    state = coordinator.transports[CODE]
    await state.source.information.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)

    # 3. The native publication bridge updates the same entities without a reload.
    for suffix, value in expected.items():
        entity_id, registry_id = identities[suffix]
        assert hass.states.get(entity_id).state == value
        assert entities[suffix]._feature is operations[suffix]
        assert entity_registry.async_get(entity_id).id == registry_id
    assert coordinator is entry.runtime_data.coordinator


async def test_ble_information_updates_saved_only_device_metadata_without_cloud(
    hass, entry, pilot, controller, entity_registry, device_registry
):
    """An offline BLE restart must update the same firmware sensor and device details without Cloud data."""
    # 1. A confirmed saved model and the original entity identities survive the account outage.
    start, clients, _, _ = pilot
    await start(Mode.CLOUD_WITH_BLE_FAILOVER)
    entity_id = entity_registry.async_get_entity_id(
        "sensor", DOMAIN, f"{CODE}-sm_vs_app"
    )
    original_entity = entity_registry.async_get(entity_id)
    association = {
        **entry.data[CONF_BLE_ASSOCIATIONS][CODE],
        CONF_CONNECTION_PREFERENCE: Mode.BLE_ONLY.value,
    }
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, CONF_BLE_ASSOCIATIONS: {CODE: association}}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    controller.reset_mock()
    controller.retrieve_linked_stove_infos.side_effect = AssertionError(
        "Unexpected Cloud request"
    )
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    coordinator = entry.runtime_data.coordinator
    state = coordinator.transports[CODE]
    assert not state.features.system_info
    original_reply = clients[-1].read_registers.side_effect

    async def information_reply(address, count):
        """Refresh actual full information blocks after the offline-only setup."""
        if (address, count) == (108, 92):
            words = [0] * 92
            words[24:32] = information_words("DM2.AIR")
            words[32:40] = information_words("OFFLINE-TEST")
            return words
        if (address, count) == (1991, 8):
            return information_words("SAVED-TEST")
        return await original_reply(address, count)

    # 2. The same auxiliary acquisition publishes cached information into ordinary saved-model entities.
    clients[-1].read_registers.side_effect = information_reply
    await state.source.information.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    # 3. Metadata, registry identity and prepared operations agree, with no account or model HTTP.
    assert hass.states.get(entity_id).state == "DM2.AIR.OFFLINE-TEST"
    assert hass.states.get("sensor.living_room_active_database").state == "SAVED-TEST"
    assert entity_registry.async_get(entity_id).id == original_entity.id
    assert (
        device_registry.async_get(original_entity.device_id).sw_version
        == "DM2.AIR.OFFLINE-TEST"
    )
    retained = [item.operation for item in state.features.system_info]
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert [item.operation for item in state.features.system_info] == retained
    assert not coordinator.has_cloud_stove(CODE)
    controller.retrieve_linked_stove_infos.assert_not_awaited()
    controller.get_stove_model_for_stove.assert_not_awaited()
    controller.get_stove_state_for_stove.assert_not_awaited()
    controller.get_stove_status_for_stove.assert_not_awaited()
    controller.get_counters_for_stove.assert_not_awaited()


async def test_information_fetch_is_joined_before_transport_shutdown(hass, pilot):
    """An hourly exchange must finish cancellation before its physical BLE owner can be released."""
    # 1. A background information exchange is pending on the existing verified connection.
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY)
    state = coordinator.transports[CODE]
    entered = asyncio.Event()
    cancelled = asyncio.Event()

    async def blocked_information(address, count):
        assert (address, count) == (108, 92)
        entered.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cancelled.set()
            raise

    async def disconnected():
        assert cancelled.is_set()
        clients[0].is_connected = False
        clients[0].owns_connection = False

    clients[0].read_registers.side_effect = blocked_information
    clients[0].disconnect.side_effect = disconnected
    refresh = hass.async_create_task(state.source.information.async_refresh())
    await entered.wait()
    # 2. Native timers stop and the main owner joins the actual acquisition before disconnect.
    assert await coordinator.async_stop_transports()
    with pytest.raises(asyncio.CancelledError):
        await refresh
    # 3. No active acquisition or stale static reading remains available after shutdown.
    assert state.source.information._fetch_task is None
    assert state.source.information.update_interval is None
    assert not state.source.reserved
    assert all(not item.operation.available for item in state.features.system_info)


async def test_failed_hourly_information_discards_the_session_without_partial_publication(
    hass, entry, pilot, controller
):
    """A failed information exchange must close BLE, retaining evidence but never publishing half a refresh."""
    # 1. A verified BLE session already holds complete information and healthy live readings.
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY)
    state = coordinator.transports[CODE]
    retained_database = state.source.controller.information.registers[1]
    cloud_requests = controller.do_ping_for_stove.await_count
    original_reply = clients[0].read_registers.side_effect

    async def incomplete_information(address, count):
        """Capture a new component block, then fail the independent database exchange."""
        if (address, count) == (108, 92):
            words = [0] * 92
            words[24:32] = information_words("DM2.AIR")
            words[32:40] = information_words("PARTIAL")
            return words
        if (address, count) == (1991, 8):
            raise MczBleProtocolError("Invalid information response")
        return await original_reply(address, count)

    clients[0].read_registers.side_effect = incomplete_information
    # 2. The native auxiliary coordinator reports failure and releases the actual session.
    await state.source.information.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    # 3. No partial firmware becomes available, no BLE-only Cloud fallback occurs, and evidence stays cached.
    assert not state.source.information.last_update_success
    assert state.source.information.update_interval is None
    assert not state.source.reserved
    assert not clients[0].is_connected
    assert not state.blocked
    assert state.reason == "ble_protocol_retry_backoff"
    assert all(not item.operation.available for item in state.features.system_info)
    assert (
        hass.states.get("sensor.living_room_ambient_temperature").state == "unavailable"
    )
    assert hass.states.get("sensor.living_room_board_firmware") is None
    assert state.source.controller.information.registers[1] is retained_database
    assert controller.do_ping_for_stove.await_count == cloud_requests
    report = await async_get_config_entry_diagnostics(hass, entry)
    assert not report["devices"]["Living Room"]["ble"]["snapshot"]["available"]


@pytest.mark.parametrize("text", ["", "   ", "123", " 123 "])
def test_ble_database_requires_a_meaningful_name(text):
    """Blank text and untranslated numeric identifiers must not masquerade as database names."""
    # 1. The complete name span contains either empty text or only a numeric identifier.
    words = tuple(information_words(text))
    # 2. Decode it through the actual ordinary system-information binding.
    value = ble_bindings.ACTIVE_DATABASE.decode(words)
    # 3. There is no invented lookup name or fallback value.
    assert value is None


def set_status_words(client, words):
    """Supply mutable status words while keeping the independent exhaust reply."""

    async def read(address, count):
        if (address, count) == (900, 11):
            return sample_clock_values()
        if (address, count) == (1789, 2):
            return [15, 15]
        if (address, count) == (1000, 48):
            return [0] * 48
        if (address, count) == (700, 30):
            return sample_live_values()
        if address == 108:
            assert count == 92
            return [0] * 92
        if address == 1991:
            assert count == 8
            return [0] * 8
        if address == 2026:
            assert count == 1
            return [0]
        assert (address, count) == (800, 67)
        return words

    client.read_registers.side_effect = read


@pytest.fixture
def immediate_command_refreshes(monkeypatch):
    """Skip settling waits, not the shared command task or its actual observations."""

    async def refresh(coordinator):
        try:
            await coordinator.async_refresh()
            await coordinator.async_refresh()
        finally:
            coordinator._command_refresh_task = None

    monkeypatch.setattr(MczAccountCoordinator, "_async_refresh_after_set", refresh)


def cached_bluetooth_path(*, ready=True):
    """Expose HA's cached, non-reserving path facts without a physical scanner."""
    scanner = Mock(spec=BaseHaScanner)
    scanner.connector = Mock(spec=HaBluetoothConnector)
    scanner.connector.can_connect.return_value = ready
    scanner.get_allocations.return_value = None
    return Mock(spec=BluetoothScannerDevice, scanner=scanner)


@pytest.fixture
async def pilot(hass, entry, controller):
    """Fake physical boundaries only; real HA, serial decoding and switching remain in use."""
    clients = []
    blocked, entered = asyncio.Event(), asyncio.Event()
    initial_category = 0
    initial_words = None
    initial_settings = None
    initial_delays = None
    initial_clock = None
    initial_live = None
    initial_water_limit = None

    async def disconnect_client(client):
        client.is_connected = False
        client.owns_connection = False

    def create_client(*args):
        client = Mock(spec=MczBleClient)
        client.is_connected = False
        client.owns_connection = False

        async def connect(device):
            client.is_connected = True
            client.owns_connection = True

        async def read(address, count):
            if address == 1834:
                assert count == 1
                return initial_water_limit if initial_water_limit is not None else [750]
            if address == 900:
                assert count == 11
                return (
                    initial_clock
                    if initial_clock is not None
                    else sample_clock_values()
                )
            if address == 1789:
                assert count == 2
                return initial_delays if initial_delays is not None else [15, 15]
            if address == 0x0ADC:
                entered.set()
                if blocked.is_set():
                    await asyncio.Event().wait()
                raw = b"SERIAL-001".ljust(16, b"\0")
                return [
                    int.from_bytes(raw[i : i + 2], "little") for i in range(0, 16, 2)
                ]
            if address == 700:
                assert count == 30
                return (
                    initial_live if initial_live is not None else sample_live_values()
                )
            if address == 1000:
                assert count == 48
                return (
                    initial_settings
                    if initial_settings is not None
                    else [0] * 3 + [3] + [0] * 44
                )
            if address == 108:
                assert count == 92
                return [0] * 92
            if address == 1991:
                assert count == 8
                return [0] * 8
            if address == 2026:
                assert count == 1
                return [0]
            assert address == 800
            assert count == 67
            if initial_words is not None:
                return initial_words
            return [0, 0, initial_category, 0, 0, 0, 0xFFE0] + [0] * 60

        client.connect = AsyncMock(side_effect=connect)
        client.disconnect = AsyncMock(side_effect=partial(disconnect_client, client))
        client.read_registers = AsyncMock(side_effect=read)
        clients.append(client)
        return client

    assert await async_setup_component(hass, "labs", {})
    await async_update_preview_feature(hass, DOMAIN, PREVIEW_BLE_PAIRING, True)

    async def start(
        mode,
        *,
        wait=True,
        powered_off=False,
        status_words=None,
        settings_words=None,
        delay_words=None,
        clock_words=None,
        live_words=None,
        water_limit_words=None,
    ):
        nonlocal \
            initial_category, \
            initial_words, \
            initial_settings, \
            initial_delays, \
            initial_clock, \
            initial_live, \
            initial_water_limit
        initial_category = 1 if powered_off else 0
        initial_words = status_words
        initial_settings = settings_words
        initial_delays = delay_words
        initial_clock = clock_words
        initial_live = live_words
        initial_water_limit = water_limit_words
        association = {
            "address": "AA:BB:CC:DD:EE:FF",
            "serial_number": CODE,
            "model_id": "model-1",
            "sensor_set_type_id": "sensors-1",
        }
        if mode is not None:
            association[CONF_CONNECTION_PREFERENCE] = mode.value
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_BLE_ASSOCIATIONS: {CODE: association}}
        )
        assert await hass.config_entries.async_setup(entry.entry_id)
        if wait:
            await hass.async_block_till_done(wait_background_tasks=True)
        return entry.runtime_data.coordinator

    with (
        patch(
            "custom_components.maestro_mcz.MaestroController", return_value=controller
        ),
        patch("custom_components.maestro_mcz._has_mocked_folder", return_value=None),
        patch(
            "custom_components.maestro_mcz.coordinator.async_setup_component",
            AsyncMock(return_value=True),
        ),
        patch(
            "homeassistant.components.bluetooth.async_ble_device_from_address",
            return_value=BLEDevice("AA:BB:CC:DD:EE:FF", "Example", {}),
        ),
        patch(
            "homeassistant.components.bluetooth.async_scanner_devices_by_address",
            return_value=[cached_bluetooth_path()],
        ),
        patch(
            "custom_components.maestro_mcz.maestro.ble.controller.controller.MczBleClient",
            side_effect=create_client,
        ),
    ):
        yield start, clients, blocked, entered
        for client in clients:
            client.disconnect.side_effect = partial(disconnect_client, client)
        if hasattr(entry, "runtime_data"):
            await hass.config_entries.async_unload(entry.entry_id)


async def test_separate_status_sensors_follow_complete_handover(
    hass, entry, pilot, entity_registry
):
    """Show initial acquisition progress without changing the existing physical-link indicator."""
    # 1. Cloud serves the existing entities; BLE will pause at its initial information read.
    start, clients, _, _ = pilot
    coordinator = await start(Mode.CLOUD_ONLY)
    binary_id = entity_registry.async_get_entity_id(
        "binary_sensor", DOMAIN, f"{CODE}-BLE_Connection_Status"
    )
    original_binary = entity_registry.async_get(binary_id)
    ble_id = entity_registry.async_get_entity_id("sensor", DOMAIN, f"{CODE}-ble_status")
    cloud_id = entity_registry.async_get_entity_id(
        "sensor", DOMAIN, f"{CODE}-cloud_status"
    )
    assert hass.states.get(ble_id).state == "inactive"
    assert hass.states.get(cloud_id).state == "connected"
    entered, finish = asyncio.Event(), asyncio.Event()
    factory = ble_controller.MczBleClient

    def create_client(*args):
        client = factory(*args)
        read = client.read_registers.side_effect

        async def hold_information(address, count):
            if address == 108:
                entered.set()
                await finish.wait()
            return await read(address, count)

        client.read_registers.side_effect = hold_information
        return client

    # 2. Save BLE only through the real options flow and wait for verified identity.
    with patch.object(ble_controller, "MczBleClient", side_effect=create_client):
        form = await hass.config_entries.options.async_init(entry.entry_id)
        choice = await hass.config_entries.options.async_configure(
            form["flow_id"], {"stove": CODE}
        )
        await hass.config_entries.options.async_configure(
            choice["flow_id"], {CONF_CONNECTION_PREFERENCE: "ble_only"}
        )
        await coordinator.async_refresh()
        await asyncio.wait_for(entered.wait(), 5)
        await hass.async_block_till_done()
        assert hass.states.get(ble_id).state == "connecting"
        assert hass.states.get(cloud_id).state == "paused"
        assert (
            hass.states.get("sensor.living_room_ambient_temperature").state
            == "unavailable"
        )
        assert coordinator.stoves[CODE].ble.connected
        assert hass.states.get(binary_id).state == "off"

        # 3. Only a complete initial capture reports Connected on the new status sensor.
        finish.set()
        await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(ble_id).state == "connected"
    assert hass.states.get(binary_id).state == "on"
    assert entity_registry.async_get(binary_id).id == original_binary.id
    assert (
        entity_registry.async_get(binary_id).original_name
        == original_binary.original_name
    )
    assert hass.states.get("sensor.living_room_ambient_temperature").state == "-3.2"
    assert "retry_in_seconds" not in hass.states.get(ble_id).attributes
    clients[0].write_register.assert_not_awaited()


@pytest.mark.parametrize("terminal", [False, True])
async def test_status_sensor_distinguishes_retry_wait_from_blocked(
    hass, pilot, entity_registry, terminal
):
    """A disconnected diagnostic must show bounded retry evidence or an explicit blocked outcome."""
    # 1. A verified connection exists before a native read fails.
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_WITH_CLOUD_FAILOVER)
    entity_id = entity_registry.async_get_entity_id(
        "sensor", DOMAIN, f"{CODE}-ble_status"
    )
    error = (
        MczBleConfigurationError("private sample")
        if terminal
        else TimeoutError("private sample")
    )
    clients[0].read_registers.side_effect = error

    # 2. The normal acquisition and release decide the existing policy outcome.
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    state = hass.states.get(entity_id)

    # 3. The new entity stays available, reveals no backend text and never invents readback.
    assert state.state == ("blocked" if terminal else "retry_wait")
    assert state.attributes["last_failure_stage"] == "live_readings"
    assert state.attributes["last_failure_category"] == (
        "configuration" if terminal else "timeout"
    )
    if terminal:
        assert "retry_in_seconds" not in state.attributes
    else:
        assert 0 < state.attributes["retry_in_seconds"] <= 30
    assert "private sample" not in str(state.attributes)


async def test_status_sensor_uses_owned_queue_and_clears_cancelled_progress(
    hass, pilot
):
    """Queued work and cancelled acquisition must not leave a fabricated Connecting state."""
    # 1. Release the active source and hold the same admission used by real commands.
    start, _, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY)
    state = coordinator.transports[CODE]
    async with coordinator._transport_lock:
        assert await coordinator._release_ble(state)
        state.configure(
            Mode.BLE_ONLY, eligible=True, enabled=True, now=hass.loop.time()
        )
        coordinator._schedule_connection_update(CODE, state)
        await asyncio.sleep(0)

        # 2. A queued task has not acquired physical resources and remains cancellable.
        assert coordinator.ble_status(CODE) == "queued"
        await state.source.async_cancel_acquisition()

    # 3. Task ownership, not a second progress flag, determines that nothing is connecting.
    assert state.source.task is None
    assert coordinator.ble_status(CODE) == "inactive"
    assert not state.source.reserved


@pytest.mark.parametrize(
    "mode,error,category",
    [
        pytest.param(
            Mode.BLE_WITH_CLOUD_FAILOVER, TimeoutError(), "timeout", id="empty-timeout"
        ),
        pytest.param(Mode.BLE_ONLY, BleakError(), "connection", id="empty-connection"),
        pytest.param(
            Mode.BLE_WITH_CLOUD_FAILOVER,
            BleakError("private backend detail"),
            "connection",
            id="sanitized-backend",
        ),
        pytest.param(
            Mode.BLE_WITH_CLOUD_FAILOVER,
            MczBleProtocolError("private backend detail"),
            "protocol",
            id="sanitized-protocol",
        ),
        pytest.param(
            Mode.BLE_WITH_CLOUD_FAILOVER,
            MczBleProtocolError(
                "Invalid encrypted BLE response frame", safe_to_log=True
            ),
            "protocol",
            id="safe-protocol-reason",
        ),
    ],
)
async def test_failover_logs_safe_cause_and_observed_recovery_once(
    hass, pilot, freezer, caplog, mode, error, category
):
    """Empty errors need useful cause/outcome logs, and actual recovery must not log every poll."""
    # 1. One owned BLE source fails after an otherwise healthy initial acquisition.
    caplog.set_level(logging.INFO, logger="custom_components.maestro_mcz.coordinator")
    start, clients, _, _ = pilot
    coordinator = await start(mode)
    assert "recovered after Cloud fallback" not in caplog.text
    original_read = clients[0].read_registers.side_effect
    caplog.clear()
    clients[0].read_registers.side_effect = error
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    failures = [
        record.message
        for record in caplog.records
        if record.message.startswith("BLE update for ")
    ]
    expected_failures = 2 if mode is Mode.BLE_ONLY else 1
    assert len(failures) == expected_failures
    assert "live readings" in failures[0]
    assert category in failures[0]
    assert type(error).__name__ in failures[0]
    assert "private backend detail" not in caplog.text
    if isinstance(error, MczBleProtocolError) and error.diagnostic_reason is not None:
        assert f"reason: {error.diagnostic_reason}" in failures[0]
    assert "BLE retry scheduled" in failures[0]
    assert (
        "no active source"
        if mode is Mode.BLE_ONLY
        else "Cloud fallback enabled; waiting for a successful update"
    ) in failures[0]
    # 2. A successful Cloud update, not merely selecting fallback, reports recovery once.
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    cloud_recoveries = [
        record
        for record in caplog.records
        if record.message.startswith("Cloud updates ")
    ]
    assert len(cloud_recoveries) == (0 if mode is Mode.BLE_ONLY else 1)
    # 3. Preferred BLE recovery is logged after full acquisition, not again on ordinary polls.
    clients[0].read_registers.side_effect = original_read
    freezer.tick(timedelta(seconds=31))
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    ble_recoveries = [
        record
        for record in caplog.records
        if record.message.startswith("BLE connection for ")
    ]
    assert len(ble_recoveries) == 1
    assert ("recovered after Cloud fallback" in ble_recoveries[0].message) is (
        mode is Mode.BLE_WITH_CLOUD_FAILOVER
    )
    assert coordinator.transports[CODE].phase == "ble"
    repeated_failures = [
        record
        for record in caplog.records
        if record.message.startswith("BLE update for ")
    ]
    assert len(repeated_failures) == expected_failures


async def test_failover_log_keeps_root_cause_when_cleanup_blocks_fallback(
    hass, pilot, caplog
):
    """A failed cleanup must report the original empty error without promising Cloud fallback."""
    # 1. Both the reading and the physical cleanup fail, leaving real ownership unresolved.
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_WITH_CLOUD_FAILOVER)
    caplog.clear()
    clients[0].read_registers.side_effect = TimeoutError()
    clients[0].disconnect.side_effect = BleakError("private cleanup detail")
    # 2. The normal update closes admission but cannot release the old owner.
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    # 3. The warning retains the timeout and states the actual blocked outcome.
    failures = [
        record.message
        for record in caplog.records
        if record.message.startswith("BLE update for ")
    ]
    assert len(failures) == 1
    assert "timeout, TimeoutError" in failures[0]
    assert "both transports remain unavailable" in failures[0]
    assert "Cloud fallback enabled" not in failures[0]
    assert "private cleanup detail" not in caplog.text
    assert coordinator.transports[CODE].source.reserved
    assert not coordinator.cloud_stove(CODE).cloud_enabled


@pytest.mark.parametrize("acquisition", ["live", "information"])
async def test_healthy_ble_only_reconnects_once_without_waiting_for_a_poll(
    hass, pilot, freezer, acquisition
):
    """A single failed established session deserves one fresh attempt, not a thirty-second outage."""
    # 1. A previously published session loses one acquisition, never a user command.
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY)
    state = coordinator.transports[CODE]
    client = clients[0]
    original_read = client.read_registers.side_effect
    original_disconnect = client.disconnect.side_effect
    released = asyncio.Event()
    timeline = []

    async def disconnect():
        await original_disconnect()
        released.set()
        timeline.append("released")

    async def fail_once(address, count):
        client.read_registers.side_effect = original_read
        raise MczBleProtocolError("Synthetic acquisition failure")

    async def reconnect(device):
        assert released.is_set()
        assert not client.owns_connection
        timeline.append("reconnected")
        client.is_connected = True
        client.owns_connection = True

    client.disconnect.side_effect = disconnect
    client.connect.side_effect = reconnect
    client.read_registers.side_effect = fail_once
    before = hass.loop.time()
    # 2. Drain the actual queued recovery without moving time or manually polling again.
    if acquisition == "information":
        await state.source.information.async_refresh()
    else:
        await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    # 3. Release preceded one newly identified complete session, with the same entity/source.
    assert hass.loop.time() == before
    assert timeline == ["released", "reconnected"]
    assert client.connect.await_count == 2
    assert state.phase == "ble"
    assert state.failures == 0
    assert not state.prompt_reconnect_used
    assert state.source.controller.is_connected
    assert (
        hass.states.get("sensor.living_room_ambient_temperature").state != "unavailable"
    )
    client.write_register.assert_not_awaited()


@pytest.mark.parametrize("failure", ["connect", "missing_route", "initial_information"])
async def test_prompt_reconnect_failure_returns_to_nonzero_backoff(
    hass, pilot, freezer, failure
):
    """The one prompt attempt must not turn absent resources or incomplete setup into a retry loop."""
    # 1. A healthy BLE-only session fails, and its prospective replacement cannot complete.
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY)
    state = coordinator.transports[CODE]
    client = clients[0]
    original_read = client.read_registers.side_effect
    paths = bluetooth.async_scanner_devices_by_address
    original_paths = paths.return_value

    async def fail_information(address, count):
        if address == 108:
            raise MczBleProtocolError("Synthetic initial information failure")
        return await original_read(address, count)

    async def fail_then_prepare(address, count):
        client.read_registers.side_effect = original_read
        if failure == "connect":
            client.connect.side_effect = BleakError()
        elif failure == "missing_route":
            paths.return_value = []
        else:
            client.read_registers.side_effect = fail_information
        raise MczBleProtocolError("Synthetic established-session failure")

    client.read_registers.side_effect = fail_then_prepare
    try:
        # 2. Exactly one immediate candidate is considered; its failure retains the budget.
        await coordinator.async_refresh()
        await hass.async_block_till_done(wait_background_tasks=True)
        assert state.phase == "unavailable"
        assert state.failures == 2
        assert state.prompt_reconnect_used
        assert state.retry_at - hass.loop.time() == 30
        attempts = client.connect.await_count
        assert attempts == (1 if failure == "missing_route" else 2)
        # 3. The spent prompt is followed by the whole timed ladder, never another prompt.
        for count, wait in enumerate((30, 60, 120, 240, 300, 300), start=2):
            assert state.retry_at - hass.loop.time() == wait
            freezer.tick(timedelta(seconds=wait - 1))
            await coordinator.async_refresh()
            await hass.async_block_till_done(wait_background_tasks=True)
            assert client.connect.await_count == attempts
            assert state.failures == count
            freezer.tick(timedelta(seconds=1))
            await coordinator.async_refresh()
            await hass.async_block_till_done(wait_background_tasks=True)
            if failure != "missing_route":
                attempts += 1
            assert client.connect.await_count == attempts
            assert state.failures == count + 1
            assert state.prompt_reconnect_used
        assert not state.source.reserved
        assert hass.states.get("switch.living_room_start_stop").state == "unavailable"
    finally:
        paths.return_value = original_paths


@pytest.mark.parametrize("stage", ["live", "information"])
async def test_never_published_startup_failure_keeps_normal_backoff(
    hass, pilot, freezer, stage
):
    """Initial partial acquisition must not replenish or qualify for a healthy-session recovery."""
    # 1. Identity succeeds, but startup never supplies a complete live/information acquisition.
    start, clients, _, _ = pilot
    method = {
        "live": "read_registers",
        "information": "async_refresh_information",
    }[stage]
    with patch.object(
        ble_controller.MaestroBleController,
        method,
        AsyncMock(side_effect=MczBleProtocolError("Synthetic initial failure")),
    ):
        coordinator = await start(Mode.BLE_ONLY)
        # 2. Draining all background work cannot create an initial prompt reconnect.
        state = coordinator.transports[CODE]
        assert clients[0].connect.await_count == 1
        assert state.phase == "unavailable"
        assert state.failures == 1
        assert state.retry_at - hass.loop.time() == 30
        assert not state.source.reserved


@pytest.mark.parametrize(
    "mode", [Mode.BLE_WITH_CLOUD_FAILOVER, Mode.CLOUD_WITH_BLE_FAILOVER]
)
async def test_healthy_ble_failure_preserves_cloud_fallback_priority(
    hass, controller, pilot, freezer, mode
):
    """A permitted Cloud fallback must not wait behind new prompt Bluetooth attempts."""
    # 1. A previously active BLE path exists in each failover preference.
    controller.get_stove_status_for_stove.return_value.is_connected = False
    start, clients, _, _ = pilot
    coordinator = await start(mode)
    state = coordinator.transports[CODE]
    assert state.phase == "ble"
    controller.get_stove_status_for_stove.return_value.is_connected = True
    clients[0].read_registers.side_effect = MczBleProtocolError("Synthetic failure")
    # 2. Failure drains BLE and admits Cloud without an immediate extra BLE connection.
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert state.phase == "cloud"
    assert state.failures == 1
    assert state.retry_at - hass.loop.time() == 30
    assert clients[0].connect.await_count == 1
    # 3. Cloud recovers first using an actual successful observation.
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert coordinator.cloud_stove(CODE).is_connected
    assert clients[0].connect.await_count == 1


@pytest.mark.parametrize(
    "stop",
    [
        "labs_off",
        "cloud_only",
        "unload",
        "cancel",
        "queued_labs_off",
        "queued_cloud_only",
    ],
)
async def test_stopping_a_prompt_reconnect_joins_its_only_client(
    hass, entry, pilot, monkeypatch, stop
):
    """Queued recovery remains owned and cancellable through the normal entry and policy lifecycle."""
    # 1. A failed healthy session starts one replacement whose identification has not finished.
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY)
    state = coordinator.transports[CODE]
    client = clients[0]
    original_read = client.read_registers.side_effect
    entered = asyncio.Event()

    async def fail_once(address, count):
        client.read_registers.side_effect = original_read
        raise MczBleProtocolError("Synthetic failure")

    async def reconnect(device):
        client.owns_connection = True
        entered.set()
        await asyncio.Event().wait()

    queued = stop.startswith("queued_")
    if queued:
        original_update = coordinator._async_update_connection

        async def hold_candidate(*args, **kwargs):
            if state.failures == 1:
                entered.set()
                await asyncio.Event().wait()
            await original_update(*args, **kwargs)

        monkeypatch.setattr(coordinator, "_async_update_connection", hold_candidate)
        stop = stop.removeprefix("queued_")
    client.connect.side_effect = reconnect
    client.read_registers.side_effect = fail_once
    await coordinator.async_refresh()
    await entered.wait()
    # 2. Stop using real lifecycle controls while the same queued task owns the new client.
    if stop == "unload":
        assert await hass.config_entries.async_unload(entry.entry_id)
    elif stop == "labs_off":
        await async_update_preview_feature(hass, DOMAIN, PREVIEW_BLE_PAIRING, False)
    elif stop == "cloud_only":
        data = deepcopy(dict(entry.data))
        data[CONF_BLE_ASSOCIATIONS][CODE][CONF_CONNECTION_PREFERENCE] = (
            Mode.CLOUD_ONLY.value
        )
        hass.config_entries.async_update_entry(entry, data=data)
    else:
        task = state.source.task
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    await hass.async_block_till_done(wait_background_tasks=True)
    # 3. No replacement survives or recursively restarts after cancellation.
    assert client.connect.await_count == (1 if queued else 2)
    assert not client.owns_connection
    assert not state.source.reserved
    assert state.source.task is None
    assert coordinator.ble_status(CODE) not in {"queued", "connecting"}


@pytest.mark.parametrize(
    "missing_resource,recovered_backend",
    [("device", "remote"), ("route", "remote"), ("backend", "local")],
)
async def test_absent_ble_candidate_keeps_cloud_live_across_retries(
    hass,
    entry,
    pilot,
    freezer,
    caplog,
    immediate_command_refreshes,
    missing_resource,
    recovered_backend,
):
    """Missing cached resources must not interrupt healthy fallback or replace retained entities."""
    # 1. A lost BLE source has already released ownership and recovered healthy Cloud.
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_WITH_CLOUD_FAILOVER)
    state = coordinator.transports[CODE]
    source = state.source
    cloud_source = coordinator.cloud_sources[CODE]
    cloud = coordinator.cloud_stove(CODE)
    stove = coordinator.stoves[CODE]
    reading = next(
        item.operation
        for item in stove.features.readings
        if item.operation.definition.key == "room_temperature"
    )
    original_read = clients[0].read_registers.side_effect
    clients[0].read_registers.side_effect = TimeoutError()
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    clients[0].read_registers.side_effect = original_read
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert cloud.is_connected
    caplog.clear()
    # 2. Three retry rungs lack usable cached resources, without draining Cloud.
    resolve_device = bluetooth.async_ble_device_from_address
    scanner_paths = bluetooth.async_scanner_devices_by_address
    path = scanner_paths.return_value[0]
    missing_boundary, unavailable = {
        "device": (resolve_device, None),
        "route": (scanner_paths, []),
        "backend": (path.scanner.connector.can_connect, False),
    }[missing_resource]
    original_resource = missing_boundary.return_value
    missing_boundary.return_value = unavailable
    original_connect = clients[0].connect.side_effect
    clients[0].connect.side_effect = BleakOutOfConnectionSlotsError()
    entity_ids = [
        item.entity_id
        for item in er.async_entries_for_config_entry(
            er.async_get(hass), entry.entry_id
        )
        if (entity_state := hass.states.get(item.entity_id)) is not None
        and entity_state.state not in ("unknown", "unavailable")
    ]
    assert "sensor.living_room_ambient_temperature" in entity_ids
    assert "switch.living_room_start_stop" in entity_ids
    unavailable_events = []

    @callback
    def observe_availability(event):
        new_state = event.data.get("new_state")
        if (
            event.data["entity_id"] in entity_ids
            and new_state is not None
            and new_state.state == "unavailable"
        ):
            unavailable_events.append(event.data["entity_id"])

    unsubscribe = hass.bus.async_listen(EVENT_STATE_CHANGED, observe_availability)
    with (
        patch.object(
            cloud_source, "async_release", wraps=cloud_source.async_release
        ) as release,
        patch.object(
            cloud, "set_cloud_enabled", wraps=cloud.set_cloud_enabled
        ) as permission,
    ):
        try:
            for seconds in (31, 61, 121):
                freezer.tick(timedelta(seconds=seconds))
                await coordinator.async_refresh()
                await hass.async_block_till_done(wait_background_tasks=True)
                assert cloud.is_connected
                assert cloud.cloud_enabled
                assert coordinator.stoves[CODE] is stove
                assert any(
                    item.operation is reading for item in stove.features.readings
                )
                assert state.source is source
                assert state.last_failure.stage == "preflight"
                assert not state.source.reserved
                assert coordinator.last_update_success
                for entity_id in entity_ids:
                    assert hass.states.get(entity_id).state != "unavailable"
            release.assert_not_awaited()
            assert all(call.args[0] for call in permission.call_args_list)
            assert clients[0].connect.await_count == 1
            await hass.services.async_call(
                "switch",
                "turn_on",
                {"entity_id": "switch.living_room_start_stop"},
                blocking=True,
            )
            await hass.async_block_till_done(wait_background_tasks=True)
            assert cloud.is_connected
            assert unavailable_events == []
        finally:
            missing_boundary.return_value = original_resource
            clients[0].connect.side_effect = original_connect
            unsubscribe()
    skipped = [
        record.message
        for record in caplog.records
        if record.message.startswith("BLE attempt for ")
    ]
    assert len(skipped) == 1
    assert all(
        "staying on Cloud; BLE retry scheduled" in message for message in skipped
    )
    expected_cause = {
        "device": "no connectable device is currently known",
        "route": "no current connectable path is known",
        "backend": "known Bluetooth paths are not ready to connect",
    }[missing_resource]
    assert expected_cause in skipped[0]
    # 3. A ready alternative, including untracked local capacity, allows safe handover.
    connector = path.scanner.connector
    path.scanner.connector = {"remote": connector, "local": None}[recovered_backend]
    scanner_paths.return_value = [cached_bluetooth_path(ready=False), path]
    freezer.tick(timedelta(seconds=241))
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert state.phase == "ble"
    assert clients[0].connect.await_count == 2
    assert not cloud.cloud_enabled
    assert coordinator.stoves[CODE] is stove
    assert any(item.operation is reading for item in stove.features.readings)


@pytest.mark.parametrize("lost_resource", ["device", "backend"])
async def test_ble_candidate_vanishing_after_preflight_still_drains_cloud(
    hass, pilot, freezer, lost_resource
):
    """Cached readiness is advisory: actual start must resolve again after exclusive handover."""
    # 1. A prior BLE failure has recovered Cloud; the next candidate disappears at start.
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_WITH_CLOUD_FAILOVER)
    original_read = clients[0].read_registers.side_effect
    clients[0].read_registers.side_effect = TimeoutError()
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    clients[0].read_registers.side_effect = original_read
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    cloud = coordinator.cloud_stove(CODE)
    candidate = BLEDevice("AA:BB:CC:DD:EE:FF", "Example", {})
    observations = []

    def resolve(*args, **kwargs):
        observations.append(cloud.cloud_enabled)
        return (
            candidate if lost_resource == "backend" or len(observations) == 1 else None
        )

    # 2. Preflight sees active Cloud; the start resolver must see closed Cloud admission.
    resolve_device = bluetooth.async_ble_device_from_address
    original_resolve = resolve_device.side_effect
    resolve_device.side_effect = resolve
    scanner = bluetooth.async_scanner_devices_by_address.return_value[0].scanner
    scanner.connector.can_connect.side_effect = {
        "device": None,
        "backend": [True, False],
    }[lost_resource]
    try:
        freezer.tick(timedelta(seconds=31))
        await coordinator.async_refresh()
        await hass.async_block_till_done(wait_background_tasks=True)
    finally:
        resolve_device.side_effect = original_resolve
        scanner.connector.can_connect.side_effect = None
    # 3. No physical connect occurred; ordinary connection failure/backoff restores fallback.
    assert observations == [True, False]
    assert clients[0].connect.await_count == 1
    state = coordinator.transports[CODE]
    assert state.last_failure.stage == "connection_and_identity"
    assert state.phase == "cloud"
    assert cloud.cloud_enabled
    assert not state.source.reserved
    assert coordinator.last_update_success
    assert not cloud.is_connected
    assert (
        hass.states.get("sensor.living_room_ambient_temperature").state == "unavailable"
    )
    assert hass.states.get("switch.living_room_start_stop").state == "unavailable"
    # 4. Only a successful subsequent Cloud observation restores ordinary entities.
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert cloud.is_connected
    assert (
        hass.states.get("sensor.living_room_ambient_temperature").state != "unavailable"
    )
    assert hass.states.get("switch.living_room_start_stop").state != "unavailable"


async def test_ble_only_without_cached_candidate_stays_unavailable(hass, pilot):
    """A missing device cannot fabricate a BLE link or enable forbidden Cloud fallback."""
    # 1. Initial setup has confirmed metadata but no known connectable device.
    start, clients, _, _ = pilot
    resolve_device = bluetooth.async_ble_device_from_address
    candidate = resolve_device.return_value
    resolve_device.return_value = None
    try:
        coordinator = await start(Mode.BLE_ONLY)
        # 2. Repeated polls retain normal backoff without a physical connect or Cloud request.
        await coordinator.async_refresh()
        await hass.async_block_till_done(wait_background_tasks=True)
    finally:
        resolve_device.return_value = candidate
    # 3. Discovery remains configured, but neither transport claims an active link.
    state = coordinator.transports[CODE]
    assert state.last_failure.stage == "preflight"
    assert state.phase == "unavailable"
    assert not state.blocked
    assert not state.source.reserved
    clients[0].connect.assert_not_awaited()
    assert not coordinator.cloud_stove(CODE).cloud_enabled


@pytest.mark.parametrize(
    "mode",
    [Mode.BLE_ONLY, Mode.BLE_WITH_CLOUD_FAILOVER],
    ids=["ble-only", "ble-first"],
)
async def test_ble_startup_does_not_report_inactive_history_as_a_fetch_failure(
    hass, pilot, controller, caplog, mode
):
    """Intentional BLE ownership must not queue a misleading Cloud-history setup error."""
    # 1. Load a BLE-preferred account using the actual platform and source setup order.
    start, _, _, _ = pilot
    coordinator = await start(mode)
    history = coordinator.consumption_coordinators[CODE]
    # 2. A queued native refresh also remains dormant while its source is inactive.
    await history._handle_refresh_interval()
    await hass.async_block_till_done(wait_background_tasks=True)
    # 3. No history reply, request, or failed HTTP observation has been fabricated.
    assert coordinator.transports[CODE].phase == "ble"
    assert history.data is None
    assert history.last_exception is None
    controller.get_consumption_for_stove.assert_not_awaited()
    assert not any(
        record.levelno >= logging.ERROR and "consumption" in record.message
        for record in caplog.records
    )


@pytest.mark.parametrize("queued_refresh", ["manual", "scheduled"])
async def test_dated_history_survives_inactive_work_and_resumes_native_schedule(
    hass, entry, pilot, controller, freezer, caplog, queued_refresh
):
    """Pause preserves dated evidence, resumes native polling, and still exposes real HTTP failures."""
    # 1. Cloud initially supplies a genuine dated reading and an ordinary history entity.
    freezer.move_to("2026-11-13T12:00:00+00:00")
    controller.get_consumption_for_stove.return_value = (
        ConsumptionHistory.from_response(
            {"Data": [{"Date": "20261112", "Consumption": 7}], "Total": 7}
        )
    )
    start, _, _, _ = pilot
    coordinator = await start(Mode.CLOUD_WITH_BLE_FAILOVER)
    history = coordinator.consumption_coordinators[CODE]
    captured = history.data
    registry = er.async_get(hass)
    entity_id = registry.async_get_entity_id(
        "sensor", DOMAIN, f"{CODE}-consumption_yesterday"
    )
    assert hass.states.get(entity_id).state == "7.0"
    requests = controller.get_consumption_for_stove.await_count
    # 2. BLE takeover leaves any already-queued native/manual refresh without work.
    coordinator.cloud_stove(CODE).Status.is_connected = False
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert coordinator.transports[CODE].phase == "ble"
    caplog.clear()
    if queued_refresh == "scheduled":
        await history._handle_refresh_interval()
    else:
        await history.async_refresh()
    assert history.data is captured
    assert history.last_update_success
    assert history.last_exception is None
    assert hass.states.get(entity_id).state == "unavailable"
    assert controller.get_consumption_for_stove.await_count == requests
    assert not any(
        record.levelno >= logging.ERROR and "consumption" in record.message
        for record in caplog.records
    )
    # 3. Cloud return restores only the valid cache, then the native hourly acquisition.
    coordinator.cloud_stove(CODE).Status.is_connected = True
    association = dict(entry.data[CONF_BLE_ASSOCIATIONS][CODE])
    association[CONF_CONNECTION_PREFERENCE] = Mode.CLOUD_ONLY.value
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, CONF_BLE_ASSOCIATIONS: {CODE: association}}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert history.data is captured
    assert hass.states.get(entity_id).state == "7.0"
    assert controller.get_consumption_for_stove.await_count == requests
    freezer.tick(timedelta(hours=1, seconds=1))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done(wait_background_tasks=True)
    assert controller.get_consumption_for_stove.await_count == requests + 1
    # 4. A real failure remains an error; inactivity has not become a broad suppression.
    controller.get_consumption_for_stove.side_effect = MaestroConnectionException(
        "History endpoint unavailable"
    )
    await history.async_refresh()
    assert not history.last_update_success
    assert isinstance(history.last_exception, UpdateFailed)
    assert any(
        record.levelno >= logging.ERROR and "consumption" in record.message
        for record in caplog.records
    )


@pytest.mark.parametrize("release", ["ble", "unload"])
async def test_initial_history_request_is_joined_before_source_release(
    hass, entry, pilot, controller, release
):
    """The source must own a pending initial history request before draining its admission."""
    # 1. Initial history is still waiting while ordinary Cloud controls finish setup.
    entered, cancelled = asyncio.Event(), asyncio.Event()

    async def fetch(*args):
        entered.set()
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    controller.get_consumption_for_stove.side_effect = fetch
    start, clients, _, _ = pilot
    coordinator = await start(Mode.CLOUD_WITH_BLE_FAILOVER, wait=False)
    await asyncio.wait_for(entered.wait(), timeout=2)
    # 2. Both unload and a real handover must cancel and join that actual admitted GET.
    if release == "ble":
        association = dict(entry.data[CONF_BLE_ASSOCIATIONS][CODE])
        association[CONF_CONNECTION_PREFERENCE] = Mode.BLE_ONLY.value
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_BLE_ASSOCIATIONS: {CODE: association}}
        )
        await asyncio.wait_for(
            hass.async_block_till_done(wait_background_tasks=True), timeout=2
        )
        assert coordinator.transports[CODE].phase == "ble"
        assert clients[0].is_connected
    else:
        assert await asyncio.wait_for(
            hass.config_entries.async_unload(entry.entry_id), timeout=2
        )
        assert clients == []
    # 3. No pending optional request can retain Cloud admission after release.
    assert cancelled.is_set()
    assert coordinator.consumption_coordinators[CODE]._fetch_task is None


@pytest.mark.parametrize("mode", [None, Mode.CLOUD_ONLY])
async def test_cloud_only_never_opens_ble(hass, entry, controller, pilot, mode):
    """Both the missing preference and Cloud-only preserve normal Cloud polling without BLE."""
    # 1. Labs is on and the association is valid, but no BLE operation was requested.
    start, clients, _, _ = pilot
    coordinator = await start(mode)
    # 2. Repeated polls keep using the original Cloud path.
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    # 3. No physical client or inferred preference appears.
    assert clients == []
    assert coordinator.transports == {}
    assert controller.do_ping_for_stove.await_count >= 2
    snapshot = await async_get_config_entry_diagnostics(hass, entry)
    transport = snapshot["devices"]["Living Room"]["connection"]
    assert transport["selected_preference"] == "cloud_only"
    assert transport["active_transport"] == "cloud"
    assert transport["preference_source"] == ("default" if mode is None else "saved")
    assert transport["last_ble_failure"] is None


@pytest.mark.parametrize("mode", [Mode.BLE_ONLY, Mode.BLE_WITH_CLOUD_FAILOVER])
async def test_live_cloud_only_to_ble_only_updates_existing_entities(
    hass, entry, controller, pilot, entity_registry, mode
):
    """A live mode change must update existing entities without reloading their Cloud readers."""
    # 1. Cloud-only creates the normal sensor and its user-owned registry identity.
    start, clients, _, _ = pilot
    coordinator = await start(Mode.CLOUD_ONLY)
    entity_id = "sensor.living_room_ambient_temperature"
    entity = hass.data["entity_components"]["sensor"].get_entity(entity_id)
    operation = entity._feature
    before = hass.states.get(entity_id).state
    original = entity_registry.async_get(entity_id)
    entity_registry.async_update_entity(entity_id, name="Sample room")
    cloud_requests = controller.get_stove_state_for_stove.await_count
    assert hass.states.get(entity_id).state != "unavailable"

    # 2. The real entry listener changes mode and publishes a complete BLE acquisition.
    association = dict(entry.data[CONF_BLE_ASSOCIATIONS][CODE])
    association[CONF_CONNECTION_PREFERENCE] = mode.value
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, CONF_BLE_ASSOCIATIONS: {CODE: association}}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)

    # 3. The same entity consumes BLE, with no reload or Cloud fallback.
    assert coordinator is entry.runtime_data.coordinator
    assert clients[0].is_connected
    assert hass.states.get(entity_id).state == "-3.2"
    assert entity._feature is operation
    assert entity_registry.async_get(entity_id).id == original.id
    assert entity_registry.async_get(entity_id).name == "Sample room"
    assert controller.get_stove_state_for_stove.await_count == cloud_requests

    # 4. Switching back restores Cloud through the same operation and closes BLE first.
    association[CONF_CONNECTION_PREFERENCE] = Mode.CLOUD_ONLY.value
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, CONF_BLE_ASSOCIATIONS: {CODE: association}}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(entity_id).state == before
    assert entity._feature is operation
    assert not clients[0].is_connected
    assert coordinator is entry.runtime_data.coordinator
    assert entity_registry.async_get(entity_id).id == original.id
    assert entity_registry.async_get(entity_id).name == "Sample room"


@pytest.mark.parametrize("failure", [None, "connect", "identity"])
async def test_live_failover_preference_change_attempts_ble_and_reports_fallback(
    hass, entry, controller, pilot, entity_registry, failure
):
    """A BLE-preferred change must attempt BLE, while a real failure still permits Cloud fallback."""
    # 1. A configured Cloud-preferred policy has a healthy Cloud link and no BLE session.
    start, clients, _, _ = pilot
    coordinator = await start(Mode.CLOUD_WITH_BLE_FAILOVER)
    state = coordinator.transports[CODE]
    assert state.phase == "cloud"
    assert clients == []
    original_factory = ble_controller.MczBleClient

    def create_client(*args):
        client = original_factory(*args)
        if failure == "connect":
            client.connect = AsyncMock(side_effect=BleakError("Sample connect failure"))
        elif failure == "identity":
            original_read = client.read_registers.side_effect

            async def wrong_identity(address, count):
                if (address, count) == (2780, 8):
                    return information_words("OTHER-DEVICE")
                return await original_read(address, count)

            client.read_registers.side_effect = wrong_identity
        return client

    # 2. The options listener, not a reload or explicit refresh, must schedule the new preference.
    association = dict(entry.data[CONF_BLE_ASSOCIATIONS][CODE])
    association[CONF_CONNECTION_PREFERENCE] = Mode.BLE_WITH_CLOUD_FAILOVER.value
    with patch.object(ble_controller, "MczBleClient", side_effect=create_client):
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_BLE_ASSOCIATIONS: {CODE: association}}
        )
        await hass.async_block_till_done(wait_background_tasks=True)

    # 3. Actual outcomes determine both the active source and the connection diagnostics.
    assert coordinator is entry.runtime_data.coordinator
    assert coordinator.transports[CODE] is state
    assert state.mode is Mode.BLE_WITH_CLOUD_FAILOVER
    assert state.effective is Mode.BLE_WITH_CLOUD_FAILOVER
    assert len(clients) == 1
    clients[0].connect.assert_awaited_once()
    report = await async_get_config_entry_diagnostics(hass, entry)
    connection = report["devices"]["Living Room"]["connection"]
    assert connection["selected_preference"] == Mode.BLE_WITH_CLOUD_FAILOVER.value
    cloud_id = entity_registry.async_get_entity_id(
        "binary_sensor", DOMAIN, f"{CODE}-Cloud_Connection_Status"
    )
    ble_id = entity_registry.async_get_entity_id(
        "binary_sensor", DOMAIN, f"{CODE}-BLE_Connection_Status"
    )
    if failure:
        assert connection["last_ble_failure"]["category"] == (
            "identity" if failure == "identity" else "connection"
        )
        assert connection["last_ble_failure"]["stage"] == "connection_and_identity"
        assert state.phase == "cloud"
        assert state.reason == (
            "ble_identity_rejected" if failure == "identity" else "ble_retry_backoff"
        )
        assert state.blocked is (failure == "identity")
        assert state.retry_at > hass.loop.time()
        assert hass.states.get(ble_id).state == "off"
        assert not clients[0].is_connected
        assert coordinator.cloud_stove(CODE).cloud_enabled
        # 4. The next ordinary poll establishes Cloud fallback without replaying BLE.
        await coordinator.async_refresh()
        await hass.async_block_till_done(wait_background_tasks=True)
        report = await async_get_config_entry_diagnostics(hass, entry)
        assert (
            report["devices"]["Living Room"]["connection"]["active_transport"]
            == "cloud"
        )
        assert hass.states.get(cloud_id).state == "on"
        assert len(clients) == 1
        clients[0].connect.assert_awaited_once()
        if failure == "identity":
            assert (
                state.next_action(
                    now=state.retry_at + 1,
                    eligible=True,
                    enabled=True,
                    cloud_connected=True,
                    cloud_observed_connected=True,
                    marker=None,
                    cloud_admitted=True,
                )
                is None
            )
    else:
        assert state.phase == "ble"
        assert state.reason == "ble_preferred"
        assert connection["active_transport"] == "ble"
        assert hass.states.get("sensor.living_room_ambient_temperature").state == "-3.2"
        assert clients[0].is_connected
        assert hass.states.get(cloud_id).state == "off"
        assert hass.states.get(ble_id).state == "on"
        assert not coordinator.cloud_stove(CODE).cloud_enabled


async def test_cloud_first_rejects_cached_recovery_and_isolates_other_stoves(
    hass, controller, pilot, stove_info_payload
):
    """Disconnect BLE before checking Cloud; unchanged cache cannot recover the retained operation."""
    # 1. Two stoves share an account, but only one has a BLE association.
    other = deepcopy(stove_info_payload)
    other["Node"].update(Id="device-2", Name="Bedroom", UniqueCode="SERIAL-002")
    controller.retrieve_linked_stove_infos.return_value.append(StoveInfo(other))
    start, clients, _, _ = pilot
    coordinator = await start(Mode.CLOUD_WITH_BLE_FAILOVER)
    cloud = coordinator.cloud_stove(CODE)
    cloud.Status.last_stdt = 100
    operation = next(
        f.operation
        for f in coordinator.stoves[CODE].features.readings
        if f.operation.definition.key == "room_temperature"
    )
    # 2. The affected stove switches to verified BLE without leaking writes to Cloud.
    cloud.Status.is_connected = False
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    state = coordinator.transports[CODE]
    assert state.phase == "ble"
    assert operation.value == -3.2
    assert not cloud.cloud_enabled
    assert coordinator.cloud_stove("SERIAL-002").cloud_enabled
    calls = controller.get_stove_state_for_stove.await_count
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert controller.get_stove_state_for_stove.await_count == calls + 1
    await coordinator.stoves[CODE].features.actions[0].operation.invoke()
    clients[0].write_register.assert_awaited_once_with(907, 1)
    controller.activate_program_with_commands_for_stove.assert_not_awaited()
    # 3. Checking Cloud disconnects BLE first and requires two candidate advances.
    cloud.Status.is_connected = True
    state.cloud_check_at = 0
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert state.phase == "checking_cloud"
    checking = await async_get_config_entry_diagnostics(hass, coordinator.config_entry)
    checking_transport = checking["devices"]["Living Room"]["connection"]
    assert checking_transport["connection_phase"] == "checking_cloud"
    assert checking_transport["active_transport"] is None
    clients[0].disconnect.assert_awaited_once()
    for _ in range(3):
        await coordinator.async_refresh()
    assert state.phase == "checking_cloud"
    assert not operation.available
    assert not cloud.cloud_enabled
    for regressed_marker in (90, 91, 92):
        cloud.Status.last_stdt = regressed_marker
        await coordinator.async_refresh()
        assert state.phase == "checking_cloud"
    cloud.Status.last_stdt = 101
    await coordinator.async_refresh()
    assert state.phase == "checking_cloud"
    cloud.Status.last_stdt = 102
    await coordinator.async_refresh()
    assert state.phase == "cloud"
    assert cloud.cloud_enabled
    assert (
        next(
            f.operation
            for f in coordinator.stoves[CODE].features.readings
            if f.operation.definition.key == "room_temperature"
        )
        is operation
    )


@pytest.mark.parametrize("mode", [Mode.BLE_WITH_CLOUD_FAILOVER, Mode.BLE_ONLY])
async def test_ble_failure_uses_only_selected_fallback(hass, controller, pilot, mode):
    """Read failure releases BLE before permitted Cloud fallback; BLE-only never makes Cloud requests."""
    # 1. BLE-first starts without per-stove Cloud/live/history calls.
    start, clients, _, _ = pilot
    coordinator = await start(mode)
    state = coordinator.transports[CODE]
    assert state.phase == "ble"
    controller.get_stove_state_for_stove.assert_not_awaited()
    controller.get_counters_for_stove.assert_not_awaited()
    controller.get_consumption_for_stove.assert_not_awaited()
    # 2. The next physical reading fails.
    normal_read = clients[0].read_registers.side_effect
    clients[0].read_registers.side_effect = BleakError("Lost link")
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    # 3. Cleanup precedes either bounded retry or permitted Cloud fallback.
    assert not state.source.reserved
    assert state.retry_at > hass.loop.time()
    assert state.phase == (
        "cloud" if mode is Mode.BLE_WITH_CLOUD_FAILOVER else "unavailable"
    )
    await coordinator.async_refresh()
    assert coordinator.cloud_stove(CODE).cloud_enabled == (
        mode is Mode.BLE_WITH_CLOUD_FAILOVER
    )
    if mode is Mode.BLE_ONLY:
        controller.get_stove_state_for_stove.assert_not_awaited()
    else:
        controller.get_stove_state_for_stove.assert_awaited_once()
        assert state.features.readings[0].operation.value == 20.5
    clients[0].write_register.assert_not_called()
    controller.activate_program_with_commands_for_stove.assert_not_awaited()
    # 4. A later bounded retry can restore BLE, without a write or an overlapping client.
    clients[0].read_registers.side_effect = normal_read
    state.retry_at = 0
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert state.phase == "ble"
    assert len(clients) == 1
    assert clients[0].connect.await_count == (3 if mode is Mode.BLE_ONLY else 2)


@pytest.mark.parametrize("mode", [Mode.BLE_WITH_CLOUD_FAILOVER, Mode.BLE_ONLY])
@pytest.mark.parametrize(
    "failure", ["framing", "length", "information", "busy", "token"]
)
async def test_initial_malformed_acquisition_retries_automatically(
    hass, entry, controller, pilot, freezer, mode, failure
):
    """Invalid initial evidence must stay unavailable but recover on a fresh scheduled session."""
    # 1. The first session verifies identity but cannot complete a valid acquisition.
    start, clients, _, _ = pilot
    original_read = ble_controller.MaestroBleController._read_register_values

    async def malformed_read(self, address, count):
        registers = await original_read(self, address, count)
        if address == (1991 if failure == "information" else 800):
            if failure == "length":
                return replace(registers, values=registers.values[:-1])
            if failure == "busy":
                raise MczBleModbusError(3, 6)
            if failure == "token":
                parser = MczBleClient()
                parser._parse_frame(parser._encrypt(bytes(32)))
            raise MczBleProtocolError("Sample malformed reply")
        return registers

    with patch.object(
        ble_controller.MaestroBleController, "_read_register_values", malformed_read
    ):
        coordinator = await start(mode)
    state = coordinator.transports[CODE]
    assert not state.blocked
    assert state.reason == "ble_protocol_retry_backoff"
    assert not state.source.reserved
    assert not clients[0].is_connected
    assert all(
        not reading.available for reading in state.source.operations.iter_measurements()
    )
    assert coordinator.cloud_stove(CODE).cloud_enabled is (
        mode is Mode.BLE_WITH_CLOUD_FAILOVER
    )
    report = await async_get_config_entry_diagnostics(hass, entry)
    assert report["devices"]["Living Room"]["connection"]["retry_in_seconds"] > 0
    assert report["devices"]["Living Room"]["connection"]["ble_retry_blocked"] is False
    retained_failure = report["devices"]["Living Room"]["connection"][
        "last_ble_failure"
    ]
    assert retained_failure == {
        "category": "protocol",
        "stage": "information" if failure == "information" else "live_readings",
        "captured_at": datetime.now(UTC).isoformat(),
    }

    # 2. Native polling, not a reload/manual refresh or retry-deadline reset, reconnects after backoff.
    freezer.tick(timedelta(seconds=31))
    async_fire_time_changed(hass, datetime.now(UTC))
    await hass.async_block_till_done(wait_background_tasks=True)

    # 3. Only the new complete acquisition is live; no command or forbidden fallback ran.
    assert coordinator is entry.runtime_data.coordinator
    assert state.phase == "ble"
    assert state.failures == 0
    assert clients[0].connect.await_count == 2
    assert len(clients) == 1
    assert hass.states.get("sensor.living_room_ambient_temperature").state == "-3.2"
    report = await async_get_config_entry_diagnostics(hass, entry)
    connection = report["devices"]["Living Room"]["connection"]
    assert connection["last_ble_failure"] == retained_failure
    assert connection["active_transport"] == "ble"
    assert connection["ble_retry_blocked"] is False
    clients[0].write_register.assert_not_awaited()
    if mode is Mode.BLE_ONLY:
        controller.get_stove_state_for_stove.assert_not_awaited()


async def test_live_response_token_failure_returns_from_cloud_on_scheduled_retry(
    hass, entry, controller, pilot, freezer
):
    """A malformed reply after successful BLE use must not permanently strand BLE-first on Cloud."""
    # 1. A verified, fully acquired session subsequently receives a mismatching response token.
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_WITH_CLOUD_FAILOVER)
    state = coordinator.transports[CODE]
    client = clients[0]
    normal_read = client.read_registers.side_effect
    parser = MczBleClient()
    invalid_frame = parser._encrypt(bytes(32))

    async def invalid_read(address, count):
        if address == 800:
            parser._parse_frame(invalid_frame)
        return await normal_read(address, count)

    client.read_registers.side_effect = invalid_read
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)

    # 2. Confirmed release permits Cloud fallback and timed recovery, not a permanent block.
    assert state.phase == "cloud"
    assert state.reason == "ble_protocol_retry_backoff"
    assert not state.blocked
    assert not state.source.reserved
    assert not client.is_connected
    assert not client.owns_connection
    assert state.retry_at - hass.loop.time() == 30
    assert state.last_failure.category == "protocol"
    assert state.last_failure.stage == "live_readings"
    assert coordinator.cloud_stove(CODE).cloud_enabled
    assert all(
        not reading.available for reading in state.source.operations.iter_measurements()
    )
    client.disconnect.assert_awaited_once()
    client.connect.assert_awaited_once()

    # 3. Native polling opens a new connection and verifies identity before publishing readings.
    client.read_registers.side_effect = normal_read
    freezer.tick(timedelta(seconds=31))
    async_fire_time_changed(hass, datetime.now(UTC))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert coordinator is entry.runtime_data.coordinator
    assert state.phase == "ble"
    assert state.failures == 0
    assert not state.blocked
    assert client.connect.await_count == 2
    assert client.read_registers.await_args_list.count(call(2780, 8)) == 2
    assert not coordinator.cloud_stove(CODE).cloud_enabled
    assert hass.states.get("sensor.living_room_ambient_temperature").state == "-3.2"
    client.write_register.assert_not_awaited()
    controller.activate_program_with_commands_for_stove.assert_not_awaited()


async def test_last_ble_failure_is_bounded_private_and_isolated(
    hass, entry, pilot, controller, stove_info_payload, freezer
):
    """Recovery keeps safe evidence; the next failure replaces only that stove's record."""
    # 1. Two physical stoves share the account; only one owns a BLE policy.
    other = deepcopy(stove_info_payload)
    other["Node"].update(Id="device-2", Name="Bedroom", UniqueCode="SERIAL-002")
    controller.retrieve_linked_stove_infos.return_value.append(StoveInfo(other))
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_WITH_CLOUD_FAILOVER)
    state = coordinator.transports[CODE]
    initial = await async_get_config_entry_diagnostics(hass, entry)
    assert initial["devices"]["Living Room"]["connection"]["last_ble_failure"] is None
    original_read = clients[0].read_registers.side_effect
    clients[0].read_registers.side_effect = MczBleProtocolError(
        "PRIVATE sample payload and identifier must not be exported"
    )

    # 2. A failed acquisition followed by healthy Cloud fallback retains only bounded metadata.
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    await coordinator.async_refresh()
    report = await async_get_config_entry_diagnostics(hass, entry)
    failure = report["devices"]["Living Room"]["connection"]["last_ble_failure"]
    assert failure["category"] == "protocol"
    assert failure["stage"] == "live_readings"
    assert set(failure) == {"category", "stage", "captured_at"}
    assert "PRIVATE" not in str(report)
    assert report["devices"]["Bedroom"]["connection"]["last_ble_failure"] is None

    # 3. After recovery, a later information failure replaces rather than appends evidence.
    clients[0].read_registers.side_effect = original_read
    freezer.tick(timedelta(seconds=31))
    async_fire_time_changed(hass, datetime.now(UTC))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert state.phase == "ble"
    clients[0].read_registers.side_effect = TimeoutError("PRIVATE timeout detail")
    await state.source.information.async_refresh()
    report = await async_get_config_entry_diagnostics(hass, entry)
    latest = report["devices"]["Living Room"]["connection"]["last_ble_failure"]
    assert latest == {
        "category": "timeout",
        "stage": "information",
        "captured_at": datetime.now(UTC).isoformat(),
    }
    assert latest["captured_at"] != failure["captured_at"]
    assert report["devices"]["Bedroom"]["connection"]["last_ble_failure"] is None
    assert "PRIVATE" not in str(report)


@pytest.mark.parametrize("originating_failure", [False, True])
async def test_cleanup_failure_does_not_obscure_originating_ble_evidence(
    hass, entry, pilot, originating_failure
):
    """A failed disconnect preserves the original read error, or records cleanup when it is the cause."""
    # 1. The owned BLE client cannot confirm physical disconnection.
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY)
    state = coordinator.transports[CODE]
    clients[0].disconnect.side_effect = BleakError("PRIVATE cleanup detail")
    if originating_failure:
        clients[0].read_registers.side_effect = MczBleProtocolError(
            "PRIVATE read detail"
        )
        # 2. The read failure must be captured before cleanup changes the current policy.
        await coordinator.async_refresh()
        await hass.async_block_till_done(wait_background_tasks=True)
    else:
        assert not await coordinator._release_ble(state)
    # 3. Current cleanup status and retained origin remain separate, without unsafe text.
    report = await async_get_config_entry_diagnostics(hass, entry)
    connection = report["devices"]["Living Room"]["connection"]
    assert connection["transition_reason"] == "ble_cleanup_failed"
    assert connection["last_ble_failure"]["category"] == (
        "protocol" if originating_failure else "cleanup"
    )
    assert connection["last_ble_failure"]["stage"] == (
        "live_readings" if originating_failure else "cleanup"
    )
    assert state.source.reserved
    assert "PRIVATE" not in str(report)


@pytest.mark.parametrize(
    "mode",
    [Mode.BLE_WITH_CLOUD_FAILOVER, Mode.BLE_ONLY, Mode.CLOUD_WITH_BLE_FAILOVER],
)
@pytest.mark.parametrize(
    "confirmation", ["callback", "backend", "late", "late_backend", "uncertain"]
)
async def test_proxy_loss_resumes_policy_only_after_confirmed_release(
    hass, controller, pilot, ble_gatt, mode, confirmation
):
    """Proxy loss may release BLE despite a failed remote disconnect; uncertain ownership must still block Cloud."""
    # 1. Retain the real protocol cleanup inside the normal verified controller.
    if mode is Mode.CLOUD_WITH_BLE_FAILOVER:
        controller.get_stove_status_for_stove.return_value.is_connected = False
    start, clients, _, _ = pilot
    coordinator = await start(mode)
    state = coordinator.transports[CODE]
    assert state.phase == "ble"
    original_client = state.source.controller._lifecycle.client
    client = MczBleClient()
    session = object()
    client._client = ble_gatt
    client._session = session
    client._notifying_client = ble_gatt
    state.source.controller._lifecycle.client = client
    controller.get_stove_status_for_stove.return_value.is_connected = True
    controller.reset_mock()

    def disconnected():
        client._on_disconnected(session, ble_gatt)

    async def disconnect():
        try:
            raise BleakError("Proxy no longer reachable")
        finally:
            if confirmation in ("callback", "backend"):
                ble_gatt.is_connected = False
            if confirmation == "callback":
                disconnected()

    ble_gatt.disconnect.side_effect = disconnect
    try:
        # 2. One real exchange fails; cleanup must distinguish failed request from live ownership.
        with (
            patch.object(client, "_exchange", AsyncMock(side_effect=TimeoutError)),
            patch.object(client, "connect", AsyncMock(side_effect=TimeoutError)),
        ):
            await coordinator.async_refresh()
            await hass.async_block_till_done(wait_background_tasks=True)
        assert state.last_failure.category == "timeout"
        assert state.last_failure.stage == (
            "connection_and_identity"
            if mode is Mode.BLE_ONLY and confirmation in ("callback", "backend")
            else "live_readings"
        )
        if confirmation in ("late", "late_backend", "uncertain"):
            assert state.reason == "ble_cleanup_failed"
            assert state.blocked
            assert state.source.reserved
            assert not coordinator.cloud_stove(CODE).cloud_enabled
            controller.get_stove_state_for_stove.assert_not_awaited()
            if confirmation in ("late", "late_backend"):
                ble_gatt.is_connected = False
                if confirmation == "late":
                    disconnected()

        # 3. Ordinary polling settles late release and resumes the existing mode/backoff policy.
        await coordinator.async_refresh()
        await hass.async_block_till_done(wait_background_tasks=True)
        if confirmation == "uncertain":
            assert state.reason == "ble_cleanup_failed"
            assert state.source.reserved
            assert state.blocked
            assert not coordinator.cloud_stove(CODE).cloud_enabled
            controller.get_stove_state_for_stove.assert_not_awaited()
        else:
            assert not state.source.reserved
            assert not client.owns_connection
            assert not state.blocked
            assert state.retry_at > hass.loop.time()
            assert state.phase == ("unavailable" if mode is Mode.BLE_ONLY else "cloud")
            assert coordinator.cloud_stove(CODE).cloud_enabled is (
                mode is not Mode.BLE_ONLY
            )
            if mode is Mode.BLE_ONLY:
                controller.get_stove_state_for_stove.assert_not_awaited()
            else:
                controller.get_stove_state_for_stove.assert_awaited()
            assert state.last_failure.category == "timeout"

            # 4. A later preferred-source attempt verifies identity again, without replaying the failed read.
            if mode is not Mode.CLOUD_WITH_BLE_FAILOVER:
                state.source.controller._lifecycle.client = original_client
                state.retry_at = hass.loop.time() - 1
                await coordinator.async_refresh()
                await hass.async_block_till_done(wait_background_tasks=True)
                assert state.phase == "ble"
                assert state.source.controller.is_connected
                assert clients[0].connect.await_count == 2
    finally:
        ble_gatt.disconnect.side_effect = None
        state.source.controller._lifecycle.client = original_client


async def test_cloud_handover_joins_native_acquisition_and_admitted_command(
    hass, controller, pilot
):
    """The shared release guarantee closes per-stove admission, joins native GETs and lets admitted commands finish."""
    # 1. Cloud owns a pending native acquisition and a separately admitted command.
    start, clients, _, _ = pilot
    coordinator = await start(Mode.CLOUD_WITH_BLE_FAILOVER)
    cloud = coordinator.cloud_stove(CODE)
    acquisition = coordinator.cloud_sources[CODE].counters
    reading, cancelled, finish_read = asyncio.Event(), asyncio.Event(), asyncio.Event()
    lifecycle = cloud.controller.lifecycle_for(cloud.identity)
    admitted, finish_command = asyncio.Event(), asyncio.Event()

    async def read(now):
        reading.set()
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()
            await finish_read.wait()

    async def command():
        async with cloud.cloud_operation():
            admitted.set()
            await finish_command.wait()

    acquisition._refresh = read
    fetch = asyncio.create_task(acquisition.async_refresh())
    sending = asyncio.create_task(command())
    await reading.wait()
    await admitted.wait()
    controller.reset_mock()
    releasing = asyncio.create_task(coordinator._release_cloud(CODE))
    try:
        # 2. Source release must join cancellation and keep the admitted command intact.
        await cancelled.wait()
        assert not cloud.cloud_polling_enabled
        assert not lifecycle.release_complete
        assert not releasing.done()
        assert not sending.cancelled()
        finish_read.set()
        await asyncio.sleep(0)
        assert not releasing.done()
    finally:
        finish_read.set()
        finish_command.set()
        await asyncio.gather(fetch, sending, releasing, return_exceptions=True)

    # 3. No new request or BLE connection can bypass the completed source release.
    await releasing
    assert lifecycle.release_complete
    assert acquisition._fetch_task is None
    with pytest.raises(FeatureUnavailable):
        async with cloud.cloud_operation():
            pytest.fail("Released Cloud source admitted new work")
    assert clients == []
    controller.activate_program_with_commands_for_stove.assert_not_awaited()


async def test_handover_rejects_stop_returning_with_resources_still_owned(hass, pilot):
    """Returning from stop is insufficient when the source still reports unresolved resources."""
    # 1. A source fails to release its resource but returns without an exception.
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_WITH_CLOUD_FAILOVER)
    state = coordinator.transports[CODE]
    with patch.object(
        state.source.controller.lifecycle_for(state.source.controller.identity),
        "async_stop",
        AsyncMock(),
    ):
        # 2. The common handover contract detects that incomplete release.
        released = await coordinator._release_ble(state)
    # 3. Policy must retain the reservation and keep the other source closed.
    assert not released
    assert state.source.reserved
    assert state.reason == "ble_cleanup_failed"
    assert not coordinator.cloud_stove(CODE).cloud_enabled
    assert clients[0].is_connected


@pytest.mark.parametrize(
    "error",
    [
        MczBleAuthError("Sample authentication rejection"),
        MczBleConfigurationError("Sample unsupported connection"),
        MczBleModbusError(3, 1),
        MczBleModbusError(3, 2),
        MczBleModbusError(3, 3),
    ],
)
async def test_permanent_ble_connection_rejection_does_not_retry(
    hass, pilot, freezer, error
):
    """Authentication and unsupported connection capabilities need explicit reconsideration."""
    # 1. A verified association encounters a permanent connection violation.
    start, _, _, _ = pilot
    with patch.object(
        ble_controller.MaestroBleController,
        "async_start",
        AsyncMock(side_effect=error),
    ) as connect:
        coordinator = await start(Mode.BLE_WITH_CLOUD_FAILOVER)
        state = coordinator.transports[CODE]
        assert state.blocked
        assert state.reason == (
            "ble_authentication_rejected"
            if isinstance(error, MczBleAuthError)
            else "ble_configuration_rejected"
        )
        # 2. Even past the backoff deadline, scheduled updates must not reconnect.
        freezer.tick(timedelta(seconds=61))
        async_fire_time_changed(hass, datetime.now(UTC))
        await hass.async_block_till_done(wait_background_tasks=True)
        # 3. Cloud remains the permitted fallback without another BLE attempt.
        connect.assert_awaited_once()
        assert state.phase == "cloud"
        assert coordinator.cloud_stove(CODE).cloud_enabled


@pytest.mark.parametrize(
    "mode,saved_only",
    [
        (Mode.BLE_ONLY, False),
        (Mode.BLE_WITH_CLOUD_FAILOVER, False),
        (Mode.BLE_ONLY, True),
    ],
)
async def test_labs_off_persists_cloud_only_after_confirmed_release(
    hass, entry, controller, pilot, mode, saved_only
):
    """Every selected BLE mode resets, but Cloud must wait for confirmed physical release."""
    # 1. A verified BLE session serves the standalone reading.
    start, clients, _, _ = pilot
    coordinator = await start(mode)
    if saved_only:
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
        coordinator = entry.runtime_data.coordinator
        assert coordinator._account is None
        # A real Cloud reload constructs a fresh controller and its admission scopes.
        controller.lifecycle_for.side_effect = MockedController(None).lifecycle_for
    disconnect_started, finish_disconnect = asyncio.Event(), asyncio.Event()
    client = clients[-1]
    client_count = len(clients)
    disconnect = client.disconnect.side_effect

    async def delayed_disconnect():
        disconnect_started.set()
        await finish_disconnect.wait()
        await disconnect()

    client.disconnect.side_effect = delayed_disconnect
    controller.reset_mock()
    # 2. The native Labs switch is turned off live.
    await async_update_preview_feature(hass, DOMAIN, PREVIEW_BLE_PAIRING, False)
    await disconnect_started.wait()
    assert (
        entry.data[CONF_BLE_ASSOCIATIONS][CODE][CONF_CONNECTION_PREFERENCE]
        == "cloud_only"
    )
    if not saved_only:
        assert not coordinator.cloud_stove(CODE).cloud_enabled
    assert not coordinator.stoves[CODE].cloud.connected
    controller.retrieve_linked_stove_infos.assert_not_awaited()
    controller.get_stove_state_for_stove.assert_not_awaited()
    finish_disconnect.set()
    await hass.async_block_till_done(wait_background_tasks=True)
    coordinator = entry.runtime_data.coordinator
    await coordinator.async_refresh()
    # 3. All previous modes resume Cloud only after the single owned client disconnects.
    assert not coordinator._ble_connected(CODE)
    client.disconnect.assert_awaited()
    assert not client.owns_connection
    assert coordinator.cloud_stove(CODE).is_connected
    controller.get_stove_state_for_stove.assert_awaited()
    await async_update_preview_feature(hass, DOMAIN, PREVIEW_BLE_PAIRING, True)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(clients) == client_count
    assert coordinator.selected_mode(CODE) is Mode.CLOUD_ONLY


async def test_queued_ble_preference_cannot_reactivate_with_labs_off(
    hass, entry, pilot
):
    """An entry update queued before disable must be normalized without connecting again."""
    # 1. Disable an active session and retain a copy of the old preference.
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY)
    old_associations = deepcopy(entry.data[CONF_BLE_ASSOCIATIONS])
    await async_update_preview_feature(hass, DOMAIN, PREVIEW_BLE_PAIRING, False)
    await hass.async_block_till_done(wait_background_tasks=True)

    # 2. A late config-entry update submits the obsolete mode with newer unrelated data.
    hass.config_entries.async_update_entry(
        entry,
        data={
            **entry.data,
            "unrelated": "new value",
            CONF_BLE_ASSOCIATIONS: old_associations,
        },
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    await coordinator.async_refresh()

    # 3. The listener settles at Cloud only without an update loop or a second client.
    assert coordinator.selected_mode(CODE) is Mode.CLOUD_ONLY
    assert entry.data["unrelated"] == "new value"
    assert len(clients) == 1
    assert coordinator.cloud_stove(CODE).is_connected


async def test_labs_reset_with_uncertain_cleanup_keeps_cloud_blocked(
    hass, entry, controller, pilot
):
    """Persisting Cloud only never bypasses a failed BLE cleanup or claims a working Cloud link."""
    # 1. A BLE-only client keeps physical ownership when disconnect reports a failure.
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY)
    clients[-1].disconnect.side_effect = BleakError("Sample cleanup failure")
    controller.reset_mock()

    # 2. Disabling the preview saves the new default, even though handover cannot finish.
    await async_update_preview_feature(hass, DOMAIN, PREVIEW_BLE_PAIRING, False)
    await hass.async_block_till_done(wait_background_tasks=True)
    await coordinator.async_refresh()

    # 3. Both normal Cloud requests and a misleading connected state remain blocked.
    assert coordinator.selected_mode(CODE) is Mode.CLOUD_ONLY
    assert coordinator.transports[CODE].reason == "ble_cleanup_failed"
    assert not coordinator.cloud_stove(CODE).cloud_enabled
    assert not coordinator.stoves[CODE].cloud.connected
    assert coordinator.ble_status(CODE) == "blocked"
    assert coordinator.cloud_status(CODE) == "blocked"
    controller.retrieve_linked_stove_infos.assert_not_awaited()
    controller.get_stove_state_for_stove.assert_not_awaited()
    assert not await async_unload_entry(hass, entry)


@pytest.mark.parametrize(
    "bounds",
    [
        pytest.param(("", "35"), id="empty-minimum"),
        ("0", ""),
        (" ", "35"),
        ("0", "\t"),
        (None, "35"),
        ("0", None),
        (None, None),
        ("unavailable", "35"),
        ("nan", "35"),
        ("35", "0"),
        ("0", "35"),
        (0, 35),
        (0.0, 35.5),
    ],
)
async def test_ble_only_offline_restart(hass, entry, controller, pilot, bounds):
    """Text and numeric model limits survive BLE-only reload without any Cloud request."""
    # 1. The first live setup saves the original Cloud limits, including valid zero.
    model = controller.get_stove_model_for_stove.return_value
    room_limits = model.model_configurations[1].configurations[0]
    room_limits.min = bounds[0]
    room_limits.max = bounds[1]
    start, _, _, _ = pilot
    await start(Mode.BLE_ONLY)
    controller.reset_mock()
    controller.retrieve_linked_stove_infos.side_effect = AssertionError(
        "Unexpected account HTTP"
    )
    # 2. Reload the real config entry from its existing association and saved model.
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    coordinator = entry.runtime_data.coordinator
    held_temperature = coordinator.transports[CODE].features.readings[0].operation
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    # 3. The read-only BLE value is live without discovery or model HTTP.
    controller.retrieve_linked_stove_infos.assert_not_awaited()
    controller.get_stove_model_for_stove.assert_not_awaited()
    controller.get_stove_state_for_stove.assert_not_awaited()
    controller.get_stove_status_for_stove.assert_not_awaited()
    controller.do_ping_for_stove.assert_not_awaited()
    controller.get_consumption_for_stove.assert_not_awaited()
    controller.get_counters_for_stove.assert_not_awaited()
    assert all(source.counters is None for source in coordinator.cloud_sources.values())
    assert len(coordinator.stoves[CODE].features.readings) == 20
    assert hass.states.get("sensor.living_room_power_level").state == "0"
    assert hass.states.get("sensor.living_room_ignition_count").state == "0"
    assert (
        coordinator.transports[CODE].features.readings[0].sources["ble"].value == -3.2
    )
    assert (
        coordinator.transports[CODE].features.readings[0].operation is held_temperature
    )
    climates = hass.states.async_all("climate")
    assert len(climates) == 1
    expected_target = (
        coordinator.stoves[CODE]
        .features.climates[0]
        .operation.capabilities.target_temperature_range
    )
    has_target = bool(
        climates[0].attributes["supported_features"]
        & ClimateEntityFeature.TARGET_TEMPERATURE
    )
    assert has_target is (expected_target is not None)
    snapshot = await async_get_config_entry_diagnostics(hass, entry)
    assert snapshot["devices"]["Living Room"]["connection"]["active_transport"] == "ble"


@pytest.mark.parametrize(
    "key,suffix",
    [
        ("start_stop", "att_eco"),
        ("timer", "crono_enabled"),
    ],
)
async def test_saved_model_ble_switches_are_available_before_any_command(
    hass, entry, controller, pilot, entity_registry, key, suffix
):
    """Confirmed model controls must use healthy BLE readback even when no Cloud implementation can be attached."""
    # 1. A live setup saves both declared switches and their existing entity identities.
    add_timer_model(controller)
    start, clients, _, _ = pilot
    await start(Mode.BLE_ONLY)
    entity_id = entity_registry.async_get_entity_id(
        "switch", DOMAIN, f"{CODE}-{suffix}"
    )
    original_entity = entity_registry.async_get(entity_id)
    controller.reset_mock()
    controller.retrieve_linked_stove_infos.side_effect = AssertionError(
        "Unexpected Cloud request"
    )

    # 2. The same entry restarts from validated metadata during an account outage.
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    coordinator = entry.runtime_data.coordinator
    state = coordinator.transports[CODE]
    setting = next(
        item for item in state.features.settings if item.operation.definition.key == key
    )
    assert state.source.controller.is_connected
    assert setting.sources["ble"].available
    assert "cloud" not in setting.sources

    # 3. Before any command, the actual existing switch has a current disabled state and is clickable.
    assert hass.states.get(entity_id).state == "off"
    assert setting.operation.available
    assert setting.operation.writable
    assert entity_registry.async_get(entity_id).id == original_entity.id
    clients[-1].write_register.assert_not_called()
    controller.retrieve_linked_stove_infos.assert_not_awaited()
    controller.get_stove_model_for_stove.assert_not_awaited()

    # 4. Disabling the allowed transport makes both the observation and command unavailable again.
    await async_update_preview_feature(hass, DOMAIN, PREVIEW_BLE_PAIRING, False)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(entity_id).state == "unavailable"
    assert not setting.operation.available
    assert not setting.operation.writable
    with pytest.raises(FeatureUnavailable):
        await setting.operation.set_value(True)
    clients[-1].write_register.assert_not_called()


async def test_mode_edit_cancels_setup_and_failed_cleanup_retains_ownership(
    hass, entry, pilot
):
    """Mode edits cancel pending identity work; failed cleanup cannot admit a second physical client."""
    # 1. Connecting works, but serial identification is still pending.
    start, clients, blocked, entered = pilot
    blocked.set()
    coordinator = await start(Mode.BLE_ONLY, wait=False)
    await entered.wait()
    # 2. Cloud-only cancels the pending task and releases its client.
    association = dict(entry.data[CONF_BLE_ASSOCIATIONS][CODE])
    association[CONF_CONNECTION_PREFERENCE] = Mode.CLOUD_ONLY.value
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, CONF_BLE_ASSOCIATIONS: {CODE: association}}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    assert not coordinator._ble_connected(CODE)
    assert len(clients) == 1
    # 3. A new BLE attempt whose disconnect fails remains owned and blocks unloading.
    blocked.clear()
    association = {**association, CONF_CONNECTION_PREFERENCE: Mode.BLE_ONLY.value}
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, CONF_BLE_ASSOCIATIONS: {CODE: dict(association)}}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    clients[-1].disconnect.side_effect = BleakError("Adapter cleanup failed")
    assert not await async_unload_entry(hass, entry)
    assert coordinator.transports[CODE].source.reserved
    assert not coordinator.cloud_stove(CODE).cloud_enabled
    assert len(clients) == 2


@pytest.mark.parametrize("other_model_cached", [True, False])
@pytest.mark.parametrize(
    "mode", [Mode.BLE_ONLY, Mode.BLE_WITH_CLOUD_FAILOVER, Mode.CLOUD_WITH_BLE_FAILOVER]
)
async def test_mixed_account_offline_restart_keeps_ble_independent(
    hass, entry, controller, pilot, stove_info_payload, other_model_cached, mode
):
    """Cloud account failure must not block a saved BLE-only stove or prevent another stove recovering."""
    # 1. Both stoves have confirmed metadata, but only one uses BLE.
    other = deepcopy(stove_info_payload)
    other["Node"].update(Id="device-2", Name="Bedroom", UniqueCode="SERIAL-002")
    controller.retrieve_linked_stove_infos.return_value.append(StoveInfo(other))
    start, clients, _, _ = pilot
    await start(mode)
    initial_clients = len(clients)
    assert await hass.config_entries.async_unload(entry.entry_id)
    # A real restart constructs a fresh account controller, including its admission owners.
    controller.lifecycle_for.side_effect = MockedController(None).lifecycle_for
    controller.reset_mock()
    controller.retrieve_linked_stove_infos.side_effect = MaestroConnectionException(
        "Offline"
    )
    controller.do_ping_for_stove.side_effect = MaestroConnectionException("Offline")
    controller.get_stove_model_for_stove.side_effect = MaestroConnectionException(
        "Offline"
    )
    controller.get_stove_status_for_stove.return_value.is_connected = False
    original_load = ModelCache.async_load_model

    async def load_cached_model(cache, request):
        if not other_model_cached and request.identity.unique_code == "SERIAL-002":
            raise SavedModelError("The other stove's optional cache is absent")
        return await original_load(cache, request)

    # 2. Restart from validated metadata while account discovery and Cloud requests fail.
    with patch.object(ModelCache, "async_load_model", load_cached_model):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
    coordinator = entry.runtime_data.coordinator
    assert (
        coordinator.transports[CODE].features.readings[0].sources["ble"].value == -3.2
    )
    held_operation = coordinator.transports[CODE].features.readings[0].operation
    assert not coordinator.cloud_stove("SERIAL-002").is_connected
    if other_model_cached:
        controller.get_stove_model_for_stove.assert_not_awaited()
    else:
        assert controller.get_stove_model_for_stove.await_count > 0
    own_calls = [
        call
        for call in controller.do_ping_for_stove.await_args_list
        if call.args[0] == "device-1"
    ]
    assert len(own_calls) == (1 if mode is Mode.CLOUD_WITH_BLE_FAILOVER else 0)
    # 3. Fresh Cloud readings add the other stove's ordinary entities without disturbing BLE.
    controller.do_ping_for_stove.side_effect = None
    controller.get_stove_model_for_stove.side_effect = None
    controller.retrieve_linked_stove_infos.side_effect = None
    controller.get_stove_status_for_stove.return_value.is_connected = True
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    coordinator = entry.runtime_data.coordinator
    assert coordinator.cloud_stove("SERIAL-002").is_connected
    assert (
        coordinator.transports[CODE].features.readings[0].sources["ble"].value == -3.2
    )
    assert len(clients) == initial_clients + 1
    assert coordinator.transports[CODE].features.readings[0].operation is held_operation
    assert hass.states.get("sensor.bedroom_ambient_temperature").state == "20.5"


@pytest.mark.parametrize("failure", ["authentication", "server_backoff"])
async def test_account_failures_preserve_ble_without_repeated_cloud_requests(
    hass, entry, controller, pilot, failure, stove_info_payload
):
    """Independent BLE remains live while account reauthentication or server-requested waiting is respected."""
    # 1. Start on healthy Cloud, with a verified BLE fallback.
    other = deepcopy(stove_info_payload)
    other["Node"].update(Id="device-2", Name="Bedroom", UniqueCode="SERIAL-002")
    controller.retrieve_linked_stove_infos.return_value.append(StoveInfo(other))
    start, _, _, _ = pilot
    coordinator = await start(Mode.CLOUD_WITH_BLE_FAILOVER)
    error = (
        MaestroAuthenticationException("Sign in again")
        if failure == "authentication"
        else MaestroConnectionException("Wait", retry_after=120)
    )
    controller.do_ping_for_stove.side_effect = error
    # 2. The account failure starts BLE and records the account-wide blocker.
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert coordinator.transports[CODE].phase == "ble"
    calls = controller.do_ping_for_stove.await_count
    counters = controller.get_counters_for_stove.await_count
    history = controller.get_consumption_for_stove.await_count
    for _ in range(2):
        await coordinator.async_refresh()
        await hass.async_block_till_done(wait_background_tasks=True)
    # 3. Further BLE polls do not defeat backoff or repeatedly request authentication.
    assert controller.do_ping_for_stove.await_count == calls
    await coordinator.async_request_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    await coordinator.consumption_coordinators["SERIAL-002"].async_refresh()
    assert controller.get_counters_for_stove.await_count == counters
    assert controller.get_consumption_for_stove.await_count == history
    assert (
        coordinator.transports[CODE].features.readings[0].sources["ble"].value == -3.2
    )
    snapshot = await async_get_config_entry_diagnostics(hass, entry)
    transport = snapshot["devices"]["Living Room"]["connection"]
    assert transport["active_transport"] == "ble"
    assert transport["cloud_reauthentication_pending"] == (failure == "authentication")
    if failure == "server_backoff":
        assert transport["cloud_retry_in_seconds"] > 0
        # 4. Expired server backoff restores the unrelated Cloud stove, not a second BLE client.
        controller.do_ping_for_stove.side_effect = None
        coordinator.cloud_retry_at = hass.loop.time() - 1
        await coordinator.async_refresh()
        await hass.async_block_till_done(wait_background_tasks=True)
        assert coordinator.cloud_stove("SERIAL-002").is_connected
        assert coordinator.transports[CODE].phase == "ble"


async def test_serial_rejection_blocks_automatic_retries(hass, entry, pilot, freezer):
    """A definitive physical mismatch must not be retried like an intermittent connection failure."""
    # 1. The saved association names one stove, but the live serial names another.
    start, clients, _, _ = pilot
    with patch(
        "custom_components.maestro_mcz.maestro.ble.controller.controller.async_read_serial_number",
        AsyncMock(return_value="OTHER-STOVE"),
    ):
        coordinator = await start(Mode.BLE_ONLY)
        # 2. Polling continues, but the rejected identity never becomes a source.
        await coordinator.async_refresh()
        await hass.async_block_till_done(wait_background_tasks=True)
        freezer.tick(timedelta(seconds=301))
        async_fire_time_changed(hass, datetime.now(UTC))
        await hass.async_block_till_done(wait_background_tasks=True)
        # 3. There is no automatic new connection or guessed temperature.
        state = coordinator.transports[CODE]
        assert state.blocked
        assert state.reason == "ble_identity_rejected"
        report = await async_get_config_entry_diagnostics(hass, entry)
        assert (
            report["devices"]["Living Room"]["connection"]["ble_retry_blocked"] is True
        )
        assert not state.source.reserved
        assert state.features.readings[0].operation.value is None
        clients[0].connect.assert_awaited_once()


async def test_stalled_cloud_and_expired_recovery_check_keep_one_ble_owner(
    hass, entry, pilot
):
    """Unchanged successful Cloud replies can trigger the experimental fallback but cannot recover it."""
    # 1. Cloud initially works, but its candidate observation stops advancing.
    start, clients, _, _ = pilot
    coordinator = await start(Mode.CLOUD_WITH_BLE_FAILOVER)
    state = coordinator.transports[CODE]
    coordinator.cloud_stove(CODE).Status.last_stdt = 100
    await coordinator.async_refresh()
    state.marker_seen_at = hass.loop.time() - 61
    # 2. Staleness starts BLE; an expired Cloud check restores that same owner.
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert state.reason == "cloud_timestamp_stalled"
    state.cloud_check_at = 0
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert state.phase == "checking_cloud"
    state.cloud_check_deadline = hass.loop.time() - 1
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    # 3. Diagnostics report actual owned data, not a successful HTTP response as recovery.
    assert state.phase == "ble"
    assert state.reason == "cloud_recovery_check_expired"
    assert len(clients) == 1
    assert clients[0].connect.await_count == 2
    before = clients[0].read_registers.await_count
    snapshot = await async_get_config_entry_diagnostics(hass, entry)
    device = snapshot["devices"]["Living Room"]
    ble = device["ble"]
    assert device["connection"]["active_transport"] == "ble"
    assert ble["connection"]["client_owned"]
    assert ble["snapshot"]["state"]["room_temperature"]["value"] == -3.2
    assert ble["snapshot"]["registers"][0]["address"] == 800
    assert ble["snapshot"]["registers"][0]["values"] == [0] * 6 + [0xFFE0] + [0] * 60
    assert ble["snapshot"]["registers"][0]["origin"] == "live"
    assert clients[0].read_registers.await_count == before


async def test_ble_diagnostics_separates_cached_measurements_from_policy_and_cloud(
    hass, entry, pilot, controller
):
    """A read-only report explains retained BLE evidence without rewriting Cloud's older flags."""
    # 1. BLE is active while a retained Cloud reply describes a different connection.
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY)
    state = coordinator.transports[CODE]
    cloud = coordinator.cloud_stove(CODE)
    cloud._cloud_provider._status = deepcopy(
        controller.get_stove_status_for_stove.return_value
    )
    cloud.Status.is_connected = False
    cloud.Status.is_ble_connected = False
    before_ble = clients[0].read_registers.await_count
    original_words = state.source.controller.data.registers
    state.source.operations.invalidate()

    # 2. Download after invalidation, keeping the previous successful capture as evidence.
    report = await async_get_config_entry_diagnostics(hass, entry)
    device = report["devices"]["Living Room"]
    snapshot = device["ble"]["snapshot"]

    # 3. Cached values keep their capture times, but do not claim live availability.
    assert device["connection"]["active_transport"] == "ble"
    assert device["cloud"]["Status"]["is_connected"] is False
    assert device["cloud"]["Status"]["is_ble_connected"] is False
    assert device["ble"]["connection"]["connected"]
    assert snapshot["state"]["room_temperature"]["value"] == -3.2
    assert snapshot["available"] is False
    assert len(snapshot["registers"]) == 8
    assert snapshot["registers"][-1]["address"] == 2026
    assert snapshot["registers"][-1]["values"] == [0]
    assert snapshot["registers"][0]["address"] == 800
    assert (
        snapshot["registers"][0]["captured_at"]
        == original_words[0].captured_at.isoformat()
    )
    assert (
        snapshot["age_seconds"]
        == (
            datetime.fromisoformat(report["captured_at"])
            - max(block.captured_at for block in original_words)
        ).total_seconds()
    )
    assert clients[0].read_registers.await_count == before_ble
    assert state.source.controller.data.registers == original_words
    assert "ble_room_temperature" not in device["connection"]


async def test_ble_diagnostics_redacts_identity_words_in_a_saved_raw_block(
    hass, entry, pilot
):
    """Even a wider future capture cannot bypass serial-number redaction through raw registers."""
    # 1. An owned controller holds an explicit synthetic serial-register capture.
    start, _, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY)
    controller = coordinator.transports[CODE].source.controller
    controller.data = BleData(
        (BleRegisterValues(0x0ADC, (0x4553, 0x4952), datetime.now(UTC), "live"),)
    )

    # 2. Export actual cached data without another BLE read.
    report = await async_get_config_entry_diagnostics(hass, entry)
    snapshot = report["devices"]["Living Room"]["ble"]["snapshot"]

    # 3. Hide the whole identity-bearing block instead of inventing replayable zeros.
    assert snapshot["registers"][0]["values"] == "**REDACTED**"
    assert snapshot["state"]["room_temperature"] is None
    assert snapshot["available"] is False
    assert controller.data.registers[0].values == (0x4553, 0x4952)


async def test_ble_diagnostics_does_not_invent_data_during_identification(
    hass, entry, pilot
):
    """Owning a client during startup must not imply a verified link or a collected temperature."""
    # 1. Startup is still waiting for its temporary physical identity exchange.
    start, _, blocked, entered = pilot
    blocked.set()
    coordinator = await start(Mode.BLE_ONLY, wait=False)
    await entered.wait()

    # 2. Download while the client exists but has not supplied a measurement.
    report = await async_get_config_entry_diagnostics(hass, entry)
    device = report["devices"]["Living Room"]

    # 3. Ownership is visible without fabricating a connection or reading.
    assert coordinator.transports[CODE].source.controller is not None
    assert device["ble"]["connection"]["client_owned"]
    assert not device["ble"]["connection"]["connected"]
    assert device["ble"]["snapshot"] is None
    assert device["connection"]["active_transport"] is None


@pytest.mark.parametrize("temperature_word", [0, 0xFFE0, 321])
async def test_ble_update_reads_shared_blocks_and_keeps_the_temperature_operation(
    hass, entry, pilot, temperature_word
):
    """One update retains every collected word without duplicating reads or replacing the sensor."""
    # 1. A paired stove already has its normal temperature operation.
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY)
    state = coordinator.transports[CODE]
    operation = next(
        feature.operation
        for feature in coordinator.stoves[CODE].features.readings
        if feature.operation.definition.key == "room_temperature"
    )
    words = list(range(67))
    words[6] = temperature_word
    clients[0].read_registers.reset_mock()
    set_status_words(clients[0], words)

    # 2. The next coordinator update collects status once and the separate exhaust span.
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    report = await async_get_config_entry_diagnostics(hass, entry)
    snapshot = report["devices"]["Living Room"]["ble"]["snapshot"]

    # 3. Temperature remains usable even with an unknown mode; the full capture survives.
    assert clients[0].read_registers.await_args_list == [
        call(800, 67),
        call(700, 30),
        call(1000, 48),
        call(1789, 2),
        call(900, 11),
    ]
    block = state.source.controller.data.registers[0]
    expected_temperature = (
        temperature_word - 65536 if temperature_word & 0x8000 else temperature_word
    ) / 10
    assert operation.value == expected_temperature
    assert block.values == tuple(words)
    assert snapshot["registers"][0]["values"] == words
    assert snapshot["registers"][0]["captured_at"] == block.captured_at.isoformat()
    assert set(snapshot["state"]) == {
        "panel_firmware",
        "motherboard_firmware",
        "active_database",
        "room_temperature",
        "current_mode",
        "power_level",
        "current_state",
        "exhaust_temperature",
        "board_temperature",
        "exhaust_fan_speed",
        "transport_screw_speed",
        "exhaust_fan_speed_target",
        "transport_screw_speed_target",
        "active_actual",
        "active_setpoint",
        "next_maintenance",
        "ignition_count",
        "total_operating_time",
        *(f"operating_time_power_{power}" for power in range(1, 6)),
        "alarm",
    }
    assert snapshot["state"]["current_mode"]["value"] is None
    assert snapshot["state"]["power_level"]["value"] == 0
    assert (
        snapshot["state"]["power_level"]["captured_at"] == block.captured_at.isoformat()
    )
    retained_operation = next(
        feature.operation
        for feature in coordinator.stoves[CODE].features.readings
        if feature.operation.definition.key == "room_temperature"
    )
    assert retained_operation is operation


async def test_declared_readings_share_acquisition_and_export_without_special_cases(
    hass, entry, pilot, monkeypatch
):
    """An extra test mapping follows the real declarations without special consumer logic."""
    # 1. Supply another typed declaration only for this synthetic hardware scenario.
    definition = FeatureDefinition("synthetic_reading", ValueKind.NUMBER)
    second = BleReadingBinding(
        feature=definition,
        address=808,
        word_count=2,
        decode=lambda words: (words[0] << 16) | words[1],
        presentation_key="room_temperature",
        identity_suffix="synthetic-reading",
    )
    monkeypatch.setattr(
        ble_bindings,
        "SENSOR_READINGS",
        (*ble_bindings.SENSOR_READINGS, second),
    )
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY)
    state = coordinator.transports[CODE]
    retained_operations = [
        configured.operation for configured in state.features.readings
    ]
    words = list(range(67))
    words[6] = 0xFFE0
    clients[0].read_registers.reset_mock()
    set_status_words(clients[0], words)

    # 2. One normal runtime update supplies every configured reader and the exporter.
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    before_export = clients[0].read_registers.await_count
    report = await async_get_config_entry_diagnostics(hass, entry)
    snapshot = report["devices"]["Living Room"]["ble"]["snapshot"]

    # 3. All readers share the capture, including the two-word synthetic reading.
    assert clients[0].read_registers.await_args_list == [
        call(800, 67),
        call(700, 30),
        call(1000, 48),
        call(1789, 2),
        call(900, 11),
    ]
    assert clients[0].read_registers.await_count == before_export
    assert len(state.features.readings) == 21
    assert [item.operation for item in state.features.readings] == retained_operations
    assert [item.operation.value for item in state.features.readings] == [
        -3.2,
        None,
        0,
        "standby",
        182.3,
        38.0,
        1800,
        2,
        21,
        18,
        13,
        14,
        51337,
        1376276,
        36045,
        25122,
        27307,
        29491,
        31676,
        33860,
        524297,
    ]
    assert all(
        item.sources["ble"].data is state.source.controller.data
        for item in state.features.readings
    )
    assert set(snapshot["state"]) == {
        "panel_firmware",
        "motherboard_firmware",
        "active_database",
        "room_temperature",
        "current_mode",
        "power_level",
        "current_state",
        "exhaust_temperature",
        "board_temperature",
        "exhaust_fan_speed",
        "transport_screw_speed",
        "exhaust_fan_speed_target",
        "transport_screw_speed_target",
        "active_actual",
        "active_setpoint",
        "next_maintenance",
        "ignition_count",
        "total_operating_time",
        *(f"operating_time_power_{power}" for power in range(1, 6)),
        "synthetic_reading",
        "alarm",
    }
    assert snapshot["state"]["synthetic_reading"]["value"] == 524297
    assert snapshot["state"]["room_temperature"]["value"] == -3.2
    captured = state.source.controller.data.registers[0].captured_at.isoformat()
    assert snapshot["state"]["synthetic_reading"]["captured_at"] == captured
    assert snapshot["state"]["power_level"]["value"] == 0
    assert snapshot["state"]["power_level"]["captured_at"] == captured
    assert snapshot["registers"][0]["values"] == words


async def test_overlapping_readings_share_full_live_values_block(
    hass, entry, pilot, monkeypatch
):
    """Overlapping declarations must use the shared Live values block without adding sensor requests."""
    # 1. Two test-only declarations surround the real exhaust word and overlap each other.
    surrounding = BleReadingBinding(
        feature=FeatureDefinition("surrounding_reading", ValueKind.NUMBER),
        address=708,
        word_count=3,
        decode=lambda words: sum(words),
        presentation_key="room_temperature",
        identity_suffix="surrounding-reading",
    )
    adjacent = BleReadingBinding(
        feature=FeatureDefinition("adjacent_reading", ValueKind.NUMBER),
        address=710,
        word_count=2,
        decode=lambda words: sum(words),
        presentation_key="room_temperature",
        identity_suffix="adjacent-reading",
    )
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY)
    monkeypatch.setattr(
        ble_bindings,
        "SENSOR_READINGS",
        (*ble_bindings.SENSOR_READINGS, surrounding, adjacent),
    )
    await coordinator.async_reconcile_transports()
    state = coordinator.transports[CODE]
    client = clients[0]
    client.read_registers.reset_mock()

    async def read(address, count):
        if (address, count) == (900, 11):
            return sample_clock_values()
        if (address, count) == (800, 67):
            return [0] * 67
        if (address, count) == (1789, 2):
            return [15, 15]
        if (address, count) == (1000, 48):
            return [0] * 48
        assert (address, count) == (700, 30)
        return list(range(8)) + [5, 1823, 7, 9] + list(range(12, 30))

    client.read_registers.side_effect = read
    # 2. Acquire the named Live values and Status blocks through the actual scheduler.
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    report = await async_get_config_entry_diagnostics(hass, entry)
    snapshot = report["devices"]["Living Room"]["ble"]["snapshot"]

    # 3. Every declaration decodes its exact slice from the shared second capture.
    assert client.read_registers.await_args_list == [
        call(800, 67),
        call(700, 30),
        call(1000, 48),
        call(1789, 2),
        call(900, 11),
    ]
    assert snapshot["state"]["exhaust_temperature"]["value"] == 182.3
    assert snapshot["state"]["surrounding_reading"]["value"] == 1835
    assert snapshot["state"]["adjacent_reading"]["value"] == 16
    assert [
        (block.address, len(block.values))
        for block in state.source.controller.data.registers
    ] == [(800, 67), (700, 30), (1000, 48), (1789, 2), (900, 11)]


@pytest.mark.parametrize(
    ("word", "expected"),
    [
        (0, 0.0),
        (1823, 182.3),
        (0x1234, 466.0),
        (0x7FFF, 3276.7),
        (0x8000, -3276.8),
        (0xFFFF, -0.1),
    ],
)
async def test_exhaust_uses_existing_entity_and_its_own_capture(
    hass, entry, pilot, word, expected
):
    """The existing exhaust sensor uses signed tenths from its exact block, without changing identity."""
    # 1. A verified stove already has its retained exhaust operation and HA entity.
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY)
    state = coordinator.transports[CODE]
    retained = next(
        item.operation
        for item in state.features.readings
        if item.operation.definition.key == "exhaust_temperature"
    )
    sensor_before = hass.states.get("sensor.living_room_exhaust_temperature")
    captured = datetime.now(UTC)
    status_time = captured - timedelta(seconds=2)
    status = BleRegisterValues(800, (0,) * 67, status_time, "live")
    exhaust = BleRegisterValues(
        700, tuple(range(9)) + (word,) + tuple(range(10, 30)), captured, "live"
    )

    async def read(address, count):
        if (address, count) == (900, 11):
            return BleRegisterValues(
                900, tuple(sample_clock_values()), captured, "live"
            )
        if (address, count) == (1000, 48):
            return BleRegisterValues(1000, (0,) * 48, captured, "live")
        if (address, count) == (1789, 2):
            return BleRegisterValues(1789, (15, 15), captured, "live")
        assert (address, count) in ((800, 67), (700, 30))
        return status if address == 800 else exhaust

    # 2. One complete update publishes both blocks, preserving their different times.
    with patch.object(
        state.source.controller, "read_registers", side_effect=read
    ) as acquire:
        await coordinator.async_refresh()
        await hass.async_block_till_done(wait_background_tasks=True)
    before_export = clients[0].read_registers.await_count
    report = await async_get_config_entry_diagnostics(hass, entry)
    snapshot = report["devices"]["Living Room"]["ble"]["snapshot"]

    # 3. The same entity and operation report the declared units, value and original capture.
    assert acquire.await_args_list == [
        call(800, 67),
        call(700, 30),
        call(1000, 48),
        call(1789, 2),
        call(900, 11),
    ]
    assert retained.value == expected
    assert (
        next(
            item.operation
            for item in state.features.readings
            if item.operation.definition.key == "exhaust_temperature"
        )
        is retained
    )
    sensor = hass.states.get("sensor.living_room_exhaust_temperature")
    assert float(sensor.state) == expected
    assert sensor.attributes["unit_of_measurement"] == "°C"
    assert sensor.attributes["device_class"] == "temperature"
    assert (
        sensor.attributes["friendly_name"] == sensor_before.attributes["friendly_name"]
    )
    assert snapshot["state"]["exhaust_temperature"] == {
        "value": expected,
        "captured_at": captured.isoformat(),
        "origin": "live",
    }
    assert (
        snapshot["state"]["room_temperature"]["captured_at"] == status_time.isoformat()
    )
    assert snapshot["registers"][1]["values"] == list(exhaust.values)
    assert snapshot["registers"][1]["address"] == 700
    assert snapshot["registers"][1]["captured_at"] == captured.isoformat()
    assert state.source.controller.data.block_for(709) is exhaust
    assert all(
        item.data is state.source.controller.data
        for item in state.source.operations.iter_measurements()
    )
    assert clients[0].read_registers.await_count == before_export


@pytest.mark.parametrize(
    "key,source,entity_name,cloud_value,ble_value",
    [
        ("power_level", "potenza_att", "power_level", 4, "0"),
        ("exhaust_temperature", "temp_fumi", "exhaust_temperature", 145, "182.3"),
        ("board_temperature", "temp_scheda", "board_temperature", 27, "38.0"),
        (
            "exhaust_fan_speed",
            "vel_real_ventola_fumi",
            "exhaust_fan_speed",
            1500,
            "1800",
        ),
        ("transport_screw_speed", "vel_real_coclea", "auger_screw_speed", 4, "2"),
        (
            "exhaust_fan_speed_target",
            "vel_imp_ventola_fumi",
            "exhaust_fan_speed_target",
            2800,
            "21",
        ),
        (
            "transport_screw_speed_target",
            "vel_imp_coclea",
            "auger_screw_speed_target",
            1500,
            "18",
        ),
        ("active_actual", "pressione", "combustion_air", 324, "13"),
        ("active_setpoint", "pressione_imp", "combustion_air_target", 365, "14"),
    ],
)
async def test_live_values_failover_keeps_cloud_entity_and_registry_identity(
    hass,
    pilot,
    controller,
    entity_registry,
    key,
    source,
    entity_name,
    cloud_value,
    ble_value,
):
    """Switching to BLE must update the existing sensor, not replace its identity or operation."""
    # 1. Ordinary Cloud operation has already discovered this sensor.
    setattr(controller.get_stove_state_for_stove.return_value, source, cloud_value)
    start, _, _, _ = pilot
    coordinator = await start(Mode.CLOUD_WITH_BLE_FAILOVER)
    entity_id = f"sensor.living_room_{entity_name}"
    original = entity_registry.async_get(entity_id)
    original_operation = next(
        entry.operation
        for entry in coordinator.stoves[CODE].features.readings
        if entry.operation.definition.key == key
    )
    assert float(hass.states.get(entity_id).state) == cloud_value

    # 2. A reported Cloud outage starts the verified BLE acquisition.
    coordinator.cloud_stove(CODE).Status.is_connected = False
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)

    # 3. The same registry identity and operation now show the independent BLE reading.
    retained = entity_registry.async_get(entity_id)
    assert retained.id == original.id
    assert retained.unique_id == original.unique_id
    assert hass.states.get(entity_id).state == ble_value
    assert (
        next(
            entry.operation
            for entry in coordinator.stoves[CODE].features.readings
            if entry.operation.definition.key == key
        )
        is original_operation
    )
    assert (
        len(
            [
                entry
                for entry in entity_registry.entities.values()
                if entry.unique_id == original.unique_id
            ]
        )
        == 1
    )


@pytest.mark.parametrize(
    "words,expected",
    [
        ((0, 0, 0, 0, 0, 0, 0), (0.0, 0, 0, 0, 0, 0, 0)),
        (
            (0x1234, 0x1234, 0xABCD, 324, 365, 2800, 1500),
            (466.0, 4660, 43981, 324, 365, 2800, 1500),
        ),
        (
            (0x7FFF, 0x8000, 0xFFFF, 0x7FFF, 0x8000, 0x8000, 0xFFFF),
            (3276.7, 32768, 65535, 32767, -32768, 32768, 65535),
        ),
        (
            (0x8000, 0xFFFF, 0x8000, 0x8000, 0x7FFF, 0xFFFF, 0x8000),
            (-3276.8, 65535, 32768, -32768, 32767, 65535, 32768),
        ),
        (
            (0xFFFF, 2, 1800, 0xFFFF, 0x8001, 0xFFFF, 0x8001),
            (-0.1, 2, 1800, -1, -32767, 65535, 32769),
        ),
    ],
)
async def test_diagnostic_readings_share_live_values_offsets_and_capture(
    hass, entry, pilot, entity_registry, words, expected
):
    """Each diagnostic must read its own actual or target value, not adjacent outputs, from one capture."""
    # 1. A paired stove has seven diagnostics; surrounding words contain different values.
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY)
    state = coordinator.transports[CODE]
    retained = [item.operation for item in state.features.readings]
    live_words = list(range(30))
    for offset, value in zip((5, 19, 22, 13, 14, 21, 18), words, strict=True):
        live_words[offset] = value
    original_read = clients[0].read_registers.side_effect

    async def read(address, count):
        return (
            live_words
            if (address, count) == (700, 30)
            else await original_read(address, count)
        )

    clients[0].read_registers.reset_mock()
    clients[0].read_registers.side_effect = read
    # 2. One ordinary update acquires both blocks; entity access and export do not fetch.
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    report = await async_get_config_entry_diagnostics(hass, entry)
    snapshot = report["devices"]["Living Room"]["ble"]["snapshot"]
    live = state.source.controller.data.block_for(705)

    # 3. All seven retain their diagnostic identity, units, operation and Live values time.
    for binding, entity_name, value, unit in zip(
        (
            ble_bindings.BOARD_TEMPERATURE,
            ble_bindings.TRANSPORT_SCREW_SPEED,
            ble_bindings.EXHAUST_FAN_SPEED,
            ble_bindings.COMBUSTION_AIR,
            ble_bindings.COMBUSTION_AIR_TARGET,
            ble_bindings.EXHAUST_FAN_SPEED_TARGET,
            ble_bindings.TRANSPORT_SCREW_SPEED_TARGET,
        ),
        (
            "board_temperature",
            "auger_screw_speed",
            "exhaust_fan_speed",
            "combustion_air",
            "combustion_air_target",
            "exhaust_fan_speed_target",
            "auger_screw_speed_target",
        ),
        expected,
        ("°C", "rpm", "rpm", None, None, "rpm", "rpm"),
        strict=True,
    ):
        sensor = hass.states.get(f"sensor.living_room_{entity_name}")
        assert float(sensor.state) == value
        assert sensor.attributes.get("unit_of_measurement") == unit
        registry_entry = entity_registry.async_get(sensor.entity_id)
        assert registry_entry.entity_category.value == "diagnostic"
        assert state.source.controller.data.block_for(binding.address) is live
        assert snapshot["state"][binding.feature.key] == {
            "value": value,
            "captured_at": live.captured_at.isoformat(),
            "origin": "live",
        }
    assert snapshot["registers"][1]["values"] == live_words
    assert [item.operation for item in state.features.readings] == retained
    assert clients[0].read_registers.await_args_list == [
        call(800, 67),
        call(700, 30),
        call(1000, 48),
        call(1789, 2),
        call(900, 11),
    ]


@pytest.mark.parametrize(
    "failure", ["error", "address", "short", "long", "invalid_word", "cancelled"]
)
@pytest.mark.parametrize("block_address,block_count", [(700, 30), (1789, 2), (900, 11)])
async def test_extra_block_failure_invalidates_the_whole_update(
    hass, entry, pilot, failure, block_address, block_count
):
    """A failed additional live block must invalidate the whole update, including previously captured readings."""
    # 1. A complete previous update contains every block and valid live readings.
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY)
    state = coordinator.transports[CODE]
    previous = state.source.controller.data
    original_read = clients[0].read_registers.side_effect

    async def read(address, count):
        if address == block_address:
            if failure == "error":
                raise BleakError("Live block read failed")
            if failure == "cancelled":
                raise asyncio.CancelledError
            if failure == "invalid_word":
                return [65536] + [0] * (block_count - 1)
            return [1] * (block_count - 1 if failure == "short" else block_count + 1)
        return await original_read(address, count)

    clients[0].read_registers.reset_mock()
    clients[0].read_registers.side_effect = read
    # 2. Status succeeds, but the additional reply fails or has the wrong exact span.
    if failure == "address":
        original_controller_read = state.source.controller.read_registers

        async def wrong_address(address, count):
            if address == block_address:
                return BleRegisterValues(
                    block_address + 1, (0,) * block_count, datetime.now(UTC), "live"
                )
            return await original_controller_read(address, count)

        with patch.object(
            state.source.controller, "read_registers", side_effect=wrong_address
        ):
            await coordinator.async_refresh()
            await hass.async_block_till_done(wait_background_tasks=True)
    else:
        await coordinator.async_refresh()
        await hass.async_block_till_done(wait_background_tasks=True)
    report = await async_get_config_entry_diagnostics(hass, entry)
    snapshot = report["devices"]["Living Room"]["ble"]["snapshot"]

    # 3. No partial batch is live; retained blocks keep their actual individual capture times.
    assert not state.source.controller.is_connected
    assert all(not item.available for item in state.source.operations.iter_readings())
    assert not snapshot["available"]
    assert all(item.value is None for item in state.source.operations.iter_readings())
    old_block = previous.block_for(block_address)
    assert state.source.controller.data.block_for(block_address) is old_block
    if block_address == 700:
        assert (
            snapshot["state"]["exhaust_temperature"]["captured_at"]
            == old_block.captured_at.isoformat()
        )
    assert state.source.controller.data.block_for(800) is not previous.block_for(800)
    assert (
        state.source.controller.data.block_for(800).captured_at
        >= previous.block_for(800).captured_at
    )
    clients[0].disconnect.assert_awaited()


@pytest.mark.parametrize(
    ("mode_word", "expected_mode"),
    [
        (0, "manual"),
        (1, "auto"),
        (2, "overnight"),
        (3, "comfort"),
        (4, "turbo"),
        (5, None),
        (0xFFFF, None),
    ],
)
async def test_real_ble_readings_share_one_batch_and_existing_ha_sensors(
    hass, entry, pilot, monkeypatch, caplog, mode_word, expected_mode
):
    """Mode and power share one batch; an unknown mode must not hide the independent power reading."""
    # 1. A paired stove has the ordinary sensors, with different words beside the mode.
    monkeypatch.setattr(binding_types, "_WARNED_MODE_CODES", set())
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY)
    state = coordinator.transports[CODE]
    retained_operations = [item.operation for item in state.features.readings]
    words = [0] * 67
    words[3] = 0x0301
    words[6] = 0xFFE0
    words[13:16] = [4, mode_word, 2]
    clients[0].read_registers.reset_mock()
    set_status_words(clients[0], words)

    # 2. Poll once and export the same cached capture repeatedly, without new requests.
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    report = await async_get_config_entry_diagnostics(hass, entry)
    await async_get_config_entry_diagnostics(hass, entry)
    snapshot = report["devices"]["Living Room"]["ble"]["snapshot"]

    # 3. Mode uses offset fourteen, not its neighbors, with unchanged entity identities.
    assert clients[0].read_registers.await_args_list == [
        call(800, 67),
        call(700, 30),
        call(1000, 48),
        call(1789, 2),
        call(900, 11),
    ]
    assert len(state.features.readings) == 20
    assert [item.operation for item in state.features.readings] == retained_operations
    assert all(
        item.sources["ble"].data is state.source.controller.data
        for item in state.features.readings
    )
    assert [item.operation.value for item in state.features.readings] == [
        -3.2,
        expected_mode,
        3,
        "power-on",
        182.3,
        38.0,
        1800,
        2,
        21,
        18,
        13,
        14,
        0,
        *([0] * 7),
    ]
    assert state.features.readings[0].operation.available
    assert state.features.readings[1].operation.available is (expected_mode is not None)
    assert state.features.binary_readings[0].operation.available
    assert state.features.binary_readings[0].operation.value is False
    assert hass.states.get("sensor.living_room_ambient_temperature").state == "-3.2"
    mode_sensor = hass.states.get("sensor.living_room_current_mode")
    assert mode_sensor.state == (expected_mode or "unavailable")
    assert mode_sensor.attributes["friendly_name"] == "Living Room Current mode"
    power_sensor = hass.states.get("sensor.living_room_power_level")
    assert power_sensor.state == "3"
    assert power_sensor.attributes["friendly_name"] == "Living Room Power level"
    assert "unit_of_measurement" not in power_sensor.attributes
    assert set(snapshot["state"]) == {
        "panel_firmware",
        "motherboard_firmware",
        "active_database",
        "room_temperature",
        "current_mode",
        "power_level",
        "current_state",
        "exhaust_temperature",
        "board_temperature",
        "exhaust_fan_speed",
        "transport_screw_speed",
        "exhaust_fan_speed_target",
        "transport_screw_speed_target",
        "active_actual",
        "active_setpoint",
        "next_maintenance",
        "ignition_count",
        "total_operating_time",
        *(f"operating_time_power_{power}" for power in range(1, 6)),
        "alarm",
    }
    assert snapshot["state"]["current_mode"]["value"] == expected_mode
    assert snapshot["state"]["power_level"]["value"] == 3
    assert snapshot["state"]["room_temperature"]["value"] == -3.2
    captured_at = state.source.controller.data.registers[0].captured_at.isoformat()
    assert snapshot["state"]["current_mode"]["captured_at"] == captured_at
    assert snapshot["state"]["power_level"]["captured_at"] == captured_at
    assert snapshot["state"]["room_temperature"]["captured_at"] == captured_at
    assert snapshot["registers"][0]["values"] == words
    assert snapshot["available"]
    warnings = [
        record
        for record in caplog.records
        if record.name == binding_types.__name__ and record.levelname == "WARNING"
    ]
    assert len(warnings) == (0 if expected_mode is not None else 1)
    if expected_mode is None:
        assert "current mode is unavailable" in warnings[0].message
        assert str(mode_word) in warnings[0].message

    # 4. Another update does not spam warnings or replace operations; a known mode recovers.
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert [item.operation for item in state.features.readings] == retained_operations
    repeated_warnings = [
        record
        for record in caplog.records
        if record.name == binding_types.__name__ and record.levelname == "WARNING"
    ]
    assert repeated_warnings == warnings
    if expected_mode is None:
        words[14] = 1
        await coordinator.async_refresh()
        await hass.async_block_till_done(wait_background_tasks=True)
        assert state.features.readings[1].operation is retained_operations[1]
        assert state.features.readings[1].operation.available
        assert hass.states.get("sensor.living_room_current_mode").state == "auto"


@pytest.mark.parametrize(
    "reported,phase_word,category,alarm,expected",
    [
        ("spegnimento", 3, 1, 0, "turning-off"),
        ("turning-off", 0x0103, 1, 0, "turning-off"),
        ("turning-off", 0x0203, 1, 0, "turning-off"),
        ("spegnimento", 0xFF03, 1, 0, "turning-off"),
        ("raffreddamento", 4, 4, 1, "cooling-down"),
        ("A01 - Sample alarm", 3, 4, 1, "alarm-a01"),
        ("check", 1, 3, 0, "check"),
        ("cleaning", 0x0101, 3, 0, "cleaning"),
        ("loading", 0x0201, 3, 0, "loading"),
        ("start-1", 0x0301, 0, 0, "start-1"),
        ("start-2", 0x0401, 3, 0, "start-2"),
        ("stabilizzazione", 0x0501, 3, 0, "stabilization"),
        ("anti-condensation", 0x0601, 3, 0, "anti-condensation"),
        ("on", 2, 3, 0, "on"),
        ("stufa spenta", 0, 1, 0, "off"),
    ],
)
async def test_m2_current_state_keeps_canonical_ha_value_on_source_change(
    hass,
    controller,
    pilot,
    entity_registry,
    reported,
    phase_word,
    category,
    alarm,
    expected,
):
    """Proven equivalent observations must preserve automation-facing state and registry identity, not merely display text."""
    # 1. One M2 sensor observes Cloud text while its future BLE owner has the corresponding captured words.
    words = [0] * 67
    words[0], words[2], words[3], words[6] = phase_word, category, alarm, 210
    controller.get_stove_state_for_stove.return_value.state = reported
    start, _, _, _ = pilot
    coordinator = await start(Mode.CLOUD_WITH_BLE_FAILOVER, status_words=words)
    cloud = coordinator.cloud_stove(CODE)
    entity_id = "sensor.living_room_current_state"
    original = entity_registry.async_get(entity_id)
    assert hass.states.get(entity_id).state == expected
    observed_states = []

    @callback
    def observe(event):
        if event.data["entity_id"] == entity_id and event.data["new_state"] is not None:
            observed_states.append(event.data["new_state"].state)

    unsubscribe = hass.bus.async_listen(EVENT_STATE_CHANGED, observe)
    try:
        # 2. A normal failover replaces acquisition, not the entity or the canonical state vocabulary.
        cloud.Status.is_connected = False
        await coordinator.async_refresh()
        await hass.async_block_till_done(wait_background_tasks=True)
    finally:
        unsubscribe()

    # 3. Connection unavailability is allowed, but a transport-only alias or intermediate coarse state is not.
    assert hass.states.get(entity_id).state == expected
    assert entity_registry.async_get(entity_id).id == original.id
    assert all(value in (expected, "unavailable") for value in observed_states)


@pytest.mark.parametrize(
    "ble_current_state_case",
    [
        "off",
        "anti_condensation",
        "unknown_startup_detail",
        "unknown_working_phase",
        "cooling_with_alarm",
        "alarm_over_startup",
        "unknown_category",
        "alarm_without_code",
    ],
    indirect=True,
)
async def test_ble_current_state_reuses_existing_entity_and_detail_priority(
    hass,
    entry,
    pilot,
    monkeypatch,
    caplog,
    ble_current_state_case,
):
    """The existing sensor keeps proven phase detail and Standby without hiding independent alarms."""
    # 1. One paired stove already has its normal state identity and other BLE observations.
    phase_word, alarm_word, alarm_code_word, expected = ble_current_state_case
    monkeypatch.setattr(binding_types, "_WARNED_STATE_CODES", set())
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY)
    state = coordinator.transports[CODE]
    retained = next(
        item.operation
        for item in state.features.readings
        if item.operation.definition.key == "current_state"
    )
    words = [0] * 67
    words[:4] = [phase_word, 0xFFFF, alarm_word, alarm_code_word]
    words[6] = 210
    words[14] = 1
    clients[0].read_registers.reset_mock()
    set_status_words(clients[0], words)

    # 2. One update and repeated exports all use the same captured status block.
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    report = await async_get_config_entry_diagnostics(hass, entry)
    await async_get_config_entry_diagnostics(hass, entry)
    snapshot = report["devices"]["Living Room"]["ble"]["snapshot"]

    # 3. Proven detail selects the status; Alarm remains independent, even during cooling.
    assert clients[0].read_registers.await_args_list == [
        call(800, 67),
        call(700, 30),
        call(1000, 48),
        call(1789, 2),
        call(900, 11),
    ]
    sensor = hass.states.get("sensor.living_room_current_state")
    assert sensor.state == (expected or "unavailable")
    assert sensor.attributes["friendly_name"] == "Living Room Current state"
    assert retained.value == expected
    assert retained.available is (expected is not None)
    assert hass.states.get("sensor.living_room_current_mode").state == "auto"
    assert hass.states.get("sensor.living_room_ambient_temperature").state == "21.0"
    assert hass.states.get("binary_sensor.living_room_alarm").state == (
        "on" if alarm_word & 0xFF == 4 else "off"
    )
    assert snapshot["state"]["current_state"]["value"] == expected
    assert (
        snapshot["state"]["current_state"]["captured_at"]
        == (snapshot["state"]["current_mode"]["captured_at"])
    )
    assert snapshot["registers"][0]["values"] == words
    warnings = [
        record
        for record in caplog.records
        if record.name == binding_types.__name__
        and "current state is unavailable" in record.message
    ]
    assert len(warnings) == (0 if expected is not None else 1)

    # 4. Repeated values do not spam warnings; a known value recovers without replacing the entity.
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert [
        record
        for record in caplog.records
        if record.name == binding_types.__name__
        and "current state is unavailable" in record.message
    ] == warnings
    words[0] = 2
    words[2] = 3
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    current = next(
        item.operation
        for item in state.features.readings
        if item.operation.definition.key == "current_state"
    )
    assert current is retained
    assert current.available
    assert hass.states.get("sensor.living_room_current_state").state == "on"


async def test_ble_current_state_tracks_startup_and_shutdown_without_guessing_variants(
    hass, entry, pilot
):
    """Startup detail survives transitions without inventing hot/cold or power labels from unrelated evidence."""
    # 1. A paired stove has one retained status sensor and other healthy readings.
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY)
    state = coordinator.transports[CODE]
    retained = next(
        configured.operation
        for configured in state.features.readings
        if configured.operation.definition.key == "current_state"
    )
    words = [0] * 67
    words[6] = 210
    words[14] = 1
    set_status_words(clients[0], words)
    transitions = [
        (0x0001, 3, 0, 0, "check"),
        (0x0101, 3, 0, 0, "cleaning"),
        (0x0101, 3, 0, 0x20, "cleaning"),
        (0x0201, 3, 0, 0x20, "loading"),
        (0x0301, 3, 0, 0x20, "start-1"),
        (0x0401, 3, 0, 0x20, "start-2"),
        (0x0501, 3, 0, 0x20, "stabilization"),
        (0x0601, 3, 0, 0x20, "anti-condensation"),
        (0x0002, 3, 0x0100, 0, "on"),
        (0x0002, 3, 0x0500, 0x500, "on"),
        (0x0003, 1, 0, 0, "turning-off"),
        (0x0103, 1, 0, 0, "turning-off"),
        (0x0004, 4, 1, 0, "cooling-down"),
        (0x0000, 1, 0, 0, "off"),
        (0x0000, 2, 0, 0, "standby"),
    ]

    # 2. Every transition is observed once through the same complete cached block.
    for phase, coarse_state, alarm_and_power, flags, expected in transitions:
        words[:4] = [phase, 0xFFFF, coarse_state, alarm_and_power]
        words[19] = flags
        words[63] = 8
        clients[0].read_registers.reset_mock()
        await coordinator.async_refresh()
        await hass.async_block_till_done(wait_background_tasks=True)
        report = await async_get_config_entry_diagnostics(hass, entry)
        snapshot = report["devices"]["Living Room"]["ble"]["snapshot"]

        # 3. The same entity reports detail, while unproven flag/power refinements stay raw.
        assert clients[0].read_registers.await_args_list == [
            call(800, 67),
            call(700, 30),
            call(1000, 48),
            call(1789, 2),
            call(900, 11),
        ]
        assert hass.states.get("sensor.living_room_current_state").state == expected
        assert retained.value == expected
        assert snapshot["state"]["current_state"]["value"] == expected
        assert snapshot["registers"][0]["values"] == words
        assert hass.states.get("sensor.living_room_current_mode").state == "auto"
        assert hass.states.get("sensor.living_room_ambient_temperature").state == "21.0"
        assert hass.states.get("binary_sensor.living_room_alarm").state == (
            "on" if coarse_state == 4 else "off"
        )
        current = next(
            configured.operation
            for configured in state.features.readings
            if configured.operation.definition.key == "current_state"
        )
        assert current is retained


@pytest.mark.parametrize(
    ("alarm_code", "expected"),
    [
        (1, "alarm-a01"),
        (2, "alarm-a02"),
        (3, "alarm-a03"),
        (4, "alarm-a04"),
        (5, "alarm-a05"),
        (7, "alarm-a07"),
        (8, "alarm-a08"),
        (9, "alarm-a09"),
        (11, "alarm-a11"),
        (12, "alarm-a12"),
        (13, "alarm-a13"),
        (14, "alarm-a14"),
        (17, "alarm-a17"),
        (18, "alarm-a18"),
        (19, "alarm-a19"),
        (20, "alarm-a20"),
        (21, "alarm-a21"),
        (22, "alarm-a22"),
        (23, "alarm-a23"),
        (24, "alarm-a24"),
        (99, "alarm-a99"),
        (100, None),
        (0, None),
        (6, None),
        (25, None),
        (255, None),
    ],
)
def test_ble_current_state_uses_active_alarm_number_not_power_byte(
    alarm_code, expected
):
    """The active A-number is literal, while the neighboring power byte never changes it."""
    # 1. A coherent live block contains an alarm and a separate high-byte power value.
    reading = BleReading(ble_bindings.CURRENT_STATE, lambda: True)
    words = (0, 0xFFFF, 4, 0x0500 | alarm_code)
    data = BleData((BleRegisterValues(800, words, datetime.now(UTC), "live"),))
    reading.data = data

    # 2. Decode through the same generic binding used by runtime and diagnostics.
    value = reading.value

    # 3. Only supported literal A-numbers become existing labels; unknowns remain unavailable.
    assert value == expected
    assert reading.available is (expected is not None)
    assert data.read(ble_bindings.CURRENT_STATE) == expected
    assert data.registers[0].values == words


@pytest.mark.parametrize(
    ("alarm_word", "expected"),
    [(0, False), (4, True), (0xAB04, True), (0x0400, False), (0xFFFF, False)],
)
async def test_ble_alarm_uses_low_byte_and_existing_binary_entity(
    hass, entry, pilot, alarm_word, expected
):
    """The existing Alarm warning follows the captured low byte, without enabling any control."""
    # 1. One paired stove already has its Cloud alarm identity and BLE readings.
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY)
    state = coordinator.transports[CODE]
    retained = state.features.binary_readings[0].operation
    words = [0] * 67
    words[2] = alarm_word
    words[6] = 210
    words[14] = 1
    clients[0].read_registers.reset_mock()
    set_status_words(clients[0], words)

    # 2. One update serves both sensors and the diagnostic warning.
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    report = await async_get_config_entry_diagnostics(hass, entry)
    snapshot = report["devices"]["Living Room"]["ble"]["snapshot"]

    # 3. Only the low byte selects the alarm, sharing the same original capture.
    assert clients[0].read_registers.await_args_list == [
        call(800, 67),
        call(700, 30),
        call(1000, 48),
        call(1789, 2),
        call(900, 11),
    ]
    assert len(state.features.binary_readings) == 1
    assert state.features.binary_readings[0].operation is retained
    assert retained.available
    assert retained.value is expected
    assert hass.states.get("binary_sensor.living_room_alarm").state == (
        "on" if expected else "off"
    )
    assert snapshot["state"]["alarm"]["value"] is expected
    assert (
        snapshot["state"]["alarm"]["captured_at"]
        == snapshot["state"]["current_mode"]["captured_at"]
    )
    assert snapshot["state"]["room_temperature"]["value"] == 21
    assert snapshot["registers"][0]["values"] == words


@pytest.mark.parametrize(
    "binding",
    [
        ble_bindings.ROOM_TEMPERATURE,
        ble_bindings.CURRENT_MODE,
        ble_bindings.CURRENT_STATE,
        ble_bindings.ALARM,
    ],
)
@pytest.mark.parametrize(
    "unusable",
    ["expired", "future", "recorded", "missing", "disconnected", "invalidated"],
)
async def test_ble_temperature_invalidates_unusable_cached_evidence(unusable, binding):
    """Neither reading may present old, future, recorded or missing evidence as live data."""
    # 1. A verified controller has supplied one successful cached batch.
    controller = Mock()
    controller.is_connected = True
    captured = datetime.now(UTC)
    feature = BleReading(binding, lambda: controller.is_connected)
    feature.data = BleData(
        (BleRegisterValues(800, (0,) * 6 + (0xFFE0,) + (0,) * 60, captured, "live"),)
    )
    expected = (
        -3.2
        if binding is ble_bindings.ROOM_TEMPERATURE
        else "manual"
        if binding is ble_bindings.CURRENT_MODE
        else "power-on"
        if binding is ble_bindings.CURRENT_STATE
        else False
    )
    assert feature.value == expected
    # 2. The next update contains unusable evidence rather than a replacement live value.
    when = captured + timedelta(
        seconds=1 if unusable == "future" else -31 if unusable == "expired" else 0
    )
    feature.data = BleData(
        (
            BleRegisterValues(
                815 if unusable == "missing" else 800,
                (0,) * 6 + (0xFFE0,) + (0,) * 60,
                when,
                "mocked_diagnostics" if unusable == "recorded" else "live",
            ),
        )
    )
    if unusable == "disconnected":
        controller.is_connected = False
    elif unusable == "invalidated":
        feature.invalidate()
    # 3. The old value is unavailable rather than retained or guessed.
    assert not feature.available
    assert feature.value is None


@pytest.mark.parametrize("failure", ["address", "short", "long", "error"])
async def test_ble_acquisition_rejects_invalid_batches(hass, pilot, failure):
    """A failed update invalidates live readings without discarding the previous diagnostic capture."""
    # 1. The runtime has already collected a valid block.
    start, _, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY)
    state = coordinator.transports[CODE]
    capture = state.source.controller.data
    reading = state.features.readings[0].sources["ble"]
    assert reading.value == -3.2
    result = BleRegisterValues(
        799 if failure == "address" else 800,
        (0,) * (66 if failure == "short" else 68 if failure == "long" else 67),
        datetime.now(UTC),
        "live",
    )

    # 2. Exercise the actual scheduler's acquisition boundary with a bad reply.
    with patch.object(
        state.source.controller,
        "read_registers",
        AsyncMock(
            return_value=result,
            side_effect=BleakError("Read failed") if failure == "error" else None,
        ),
    ) as read:
        await coordinator.async_refresh()
        await hass.async_block_till_done(wait_background_tasks=True)

    # 3. Each newly verified session attempts the failed block once, never a hidden exchange retry.
    assert read.await_args_list == [call(800, 67), call(800, 67)]
    assert not reading.available
    assert reading.value is None
    assert state.source.controller.data is capture


@pytest.mark.parametrize("resolved_address", ["aa:bb:cc:dd:ee:ff", None])
async def test_existing_account_ownership_prevents_a_second_ble_client(
    hass, pilot, resolved_address
):
    """Another account's retained ownership must prevent overlapping physical clients, regardless of address case."""
    # 1. Another entry still owns the same physical address.
    other = MockConfigEntry(
        domain=DOMAIN,
        unique_id="another-account",
        data={CONF_BLE_ASSOCIATIONS: {"other": {"address": "AA:BB:CC:DD:EE:FF"}}},
    )
    other.add_to_hass(hass)
    source = BleSourceRuntime(StoveIdentity("OTHER", "Other stove", None))
    source.controller = Mock(address=resolved_address)
    source.reserved = True
    retained = StoveTransportState(source=source)
    other.runtime_data = MczRuntimeData(
        account=None,
        coordinator=Mock(transports={"other": retained}, config_entry=other),
    )
    # 2. A second account tries its explicit BLE-only mode.
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY)
    # 3. It waits with an explicit failure instead of constructing a competing client.
    assert clients == []
    assert not coordinator.transports[CODE].source.reserved
    assert coordinator.transports[CODE].reason == "ble_retry_backoff"
    assert not coordinator.cloud_stove(CODE).cloud_enabled


@pytest.mark.parametrize("failure", ["authentication", "server_backoff"])
@pytest.mark.parametrize("origin", ["account", "model"])
async def test_other_stove_model_failure_cannot_block_verified_ble(
    hass, entry, controller, pilot, stove_info_payload, failure, origin
):
    """An unavailable optional model must respect account failure policy without preventing verified BLE startup."""
    # 1. Only the BLE stove retains a usable saved model after an offline restart.
    other = deepcopy(stove_info_payload)
    other["Node"].update(Id="device-2", Name="Bedroom", UniqueCode="SERIAL-002")
    controller.retrieve_linked_stove_infos.return_value.append(StoveInfo(other))
    start, clients, _, _ = pilot
    await start(Mode.BLE_ONLY)
    assert await hass.config_entries.async_unload(entry.entry_id)
    controller.reset_mock()
    error = (
        MaestroAuthenticationException("Sign in again")
        if failure == "authentication"
        else MaestroConnectionException("Wait", retry_after=120)
    )
    controller.retrieve_linked_stove_infos.side_effect = (
        error if origin == "account" else MaestroConnectionException("Offline")
    )
    controller.get_stove_model_for_stove.side_effect = error
    original_load = ModelCache.async_load_model

    async def load_cached_model(cache, request):
        if request.identity.unique_code == "SERIAL-002":
            raise SavedModelError("Optional other-stove model is absent")
        return await original_load(cache, request)

    # 2. Loading that optional model encounters an account-wide authentication or delay response.
    with patch.object(ModelCache, "async_load_model", load_cached_model):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
    coordinator = entry.runtime_data.coordinator
    # 3. BLE remains usable, with no Cloud live/history requests defeating the blocker.
    assert (
        coordinator.transports[CODE].features.readings[0].sources["ble"].value == -3.2
    )
    assert len(clients) == 2
    assert coordinator.cloud_auth_failed == (failure == "authentication")
    if failure == "server_backoff":
        assert coordinator.cloud_retry_at > hass.loop.time()
    controller.get_stove_state_for_stove.assert_not_awaited()
    controller.get_counters_for_stove.assert_not_awaited()
    if origin == "account":
        controller.get_stove_model_for_stove.assert_not_awaited()


@pytest.mark.parametrize("invalid", ["serial", "model_cache", "membership"])
async def test_ble_only_offline_restart_rejects_invalid_confirmation(
    hass, entry, controller, pilot, invalid
):
    """Offline startup cannot replace missing model evidence or a changed physical association with guesses."""
    # 1. A previously verified BLE-only stove was stopped normally.
    start, clients, _, _ = pilot
    await start(Mode.BLE_ONLY)
    assert await hass.config_entries.async_unload(entry.entry_id)
    controller.reset_mock()
    saved_data = deepcopy(dict(entry.data))
    if invalid == "serial":
        saved_data[CONF_BLE_ASSOCIATIONS][CODE]["serial_number"] = "DIFFERENT"
    elif invalid == "membership":
        saved_data[CONF_STOVE_METADATA][CODE]["name"] = None
    hass.config_entries.async_update_entry(entry, data=saved_data)
    # 2. A restart must reject the damaged confirmation without connecting or fetching replacements.
    with patch.object(
        ModelCache,
        "async_load_model",
        AsyncMock(side_effect=SavedModelError("Missing complete model")),
    ):
        assert not await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    # 3. Neither an unverified physical session nor an ongoing Cloud fallback was created.
    assert len(clients) == 1
    assert not clients[0].is_connected
    controller.retrieve_linked_stove_infos.assert_not_awaited()
    controller.get_stove_model_for_stove.assert_not_awaited()


@pytest.mark.parametrize("invalid", ["membership", "model_cache"])
async def test_cloud_first_offline_bootstrap_rejects_missing_confirmed_metadata(
    hass, entry, controller, pilot, invalid
):
    """Cloud-first cannot bootstrap a BLE fallback from malformed membership or an unvalidated model."""
    # 1. Cloud-first has confirmed metadata but has never opened BLE.
    start, clients, _, _ = pilot
    await start(Mode.CLOUD_WITH_BLE_FAILOVER)
    assert await hass.config_entries.async_unload(entry.entry_id)
    controller.retrieve_linked_stove_infos.side_effect = MaestroConnectionException(
        "Offline"
    )
    if invalid == "membership":
        data = deepcopy(dict(entry.data))
        data[CONF_STOVE_METADATA][CODE]["device_id"] = ""
        hass.config_entries.async_update_entry(entry, data=data)
    # 2. The offline fallback cannot validate enough metadata to connect safely.
    with patch.object(
        ModelCache,
        "async_load_model",
        AsyncMock(side_effect=SavedModelError("Missing complete model")),
    ):
        assert not await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    # 3. Failure is explicit and no physical client is constructed.
    assert clients == []


@pytest.mark.parametrize("unavailable", ["device", "adapter"])
async def test_unavailable_bluetooth_uses_backoff_and_permitted_cloud(
    hass, controller, pilot, unavailable
):
    """Missing Bluetooth hardware is retryable and must not block an explicitly permitted Cloud fallback."""
    # 1. The user chose BLE-first, but the adapter or fresh connectable device is absent.
    start, clients, _, _ = pilot
    boundary = (
        "homeassistant.components.bluetooth.async_ble_device_from_address"
        if unavailable == "device"
        else "custom_components.maestro_mcz.coordinator.async_setup_component"
    )
    replacement = (
        Mock(return_value=None)
        if unavailable == "device"
        else AsyncMock(return_value=False)
    )
    with patch(boundary, replacement):
        coordinator = await start(Mode.BLE_WITH_CLOUD_FAILOVER)
    # 2. A normal later poll can use Cloud after the failed BLE attempt was cleaned up.
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    state = coordinator.transports[CODE]
    # 3. No physical connect was attempted and bounded retry remains possible.
    assert not state.blocked
    assert not state.source.reserved
    assert state.retry_at > hass.loop.time()
    assert coordinator.cloud_stove(CODE).is_connected
    assert state.features.readings[0].operation.value == 20.5
    for client in clients:
        client.connect.assert_not_awaited()


@pytest.mark.parametrize("stop", ["labs_off", "unload"])
async def test_stopping_during_identification_releases_the_only_client(
    hass, entry, controller, pilot, stop
):
    """Disabling Labs or unloading during identification must await cleanup rather than leave a competing client."""
    # 1. A physical connection exists, but serial confirmation has not completed.
    start, clients, blocked, entered = pilot
    blocked.set()
    coordinator = await start(Mode.BLE_WITH_CLOUD_FAILOVER, wait=False)
    await entered.wait()
    assert not coordinator._ble_connected(CODE)
    # 2. Stop through the real native lifecycle while that task is awaiting its reply.
    if stop == "unload":
        assert await hass.config_entries.async_unload(entry.entry_id)
    else:
        await async_update_preview_feature(hass, DOMAIN, PREVIEW_BLE_PAIRING, False)
        await hass.async_block_till_done(wait_background_tasks=True)
        await coordinator.async_refresh()
    # 3. No task, physical link or second client survives; only allowed Cloud may resume.
    state = coordinator.transports[CODE]
    assert state.source.task is None
    assert not state.source.reserved
    assert not clients[0].is_connected
    assert len(clients) == 1
    if stop == "unload":
        controller.get_stove_state_for_stove.assert_not_awaited()
    else:
        assert coordinator.cloud_stove(CODE).is_connected


def test_standalone_policy_bounds_retries_and_requires_explicit_reconsideration():
    """The optional policy decides retry limits without HA scheduling or a physical transport."""
    # 1. BLE-first permits a Cloud fallback while physical reads are failing.
    policy = TransportFailover()
    policy.configure(Mode.BLE_WITH_CLOUD_FAILOVER, eligible=True, enabled=True, now=0)
    evidence = {
        "eligible": True,
        "enabled": True,
        "cloud_connected": True,
        "cloud_observed_connected": True,
        "marker": 100,
        "cloud_admitted": True,
    }
    # 2. Repeated transient failures back off, but never beyond the documented bound.
    for delay in (30, 60, 120, 240, 300, 300):
        assert policy.secondary_failed(now=0, terminal=False)
        assert policy.retry_at == delay
        assert policy.next_action(now=delay - 1, **evidence) is None
        assert policy.next_action(now=delay, **evidence) == "ble"
    # 3. Definitive rejection waits for a new explicit policy decision, not elapsed time.
    policy.secondary_failed(now=0, terminal=True)
    assert policy.next_action(now=10000, **evidence) is None
    policy.configure(
        Mode.BLE_WITH_CLOUD_FAILOVER, eligible=True, enabled=True, now=10000
    )
    assert policy.next_action(now=10000, **evidence) == "ble"


@pytest.mark.parametrize("eligible", [False, True])
def test_standalone_ble_only_policy_never_invents_cloud_fallback(eligible):
    """Missing eligibility or disabled Labs must keep BLE-only unavailable, not silently choose Cloud."""
    # 1. One required runtime permission is absent.
    policy = TransportFailover()
    enabled = not eligible
    assert not policy.configure(
        Mode.BLE_ONLY, eligible=eligible, enabled=enabled, now=0
    )
    # 2. Even a healthy Cloud observation cannot override that explicit choice.
    action = policy.next_action(
        now=100,
        eligible=eligible,
        enabled=enabled,
        cloud_connected=True,
        cloud_observed_connected=True,
        marker=100,
        cloud_admitted=True,
    )
    # 3. The policy records the real limitation and requests no connection.
    assert action is None
    assert policy.phase == "unavailable"
    assert policy.reason == (
        "labs_disabled" if eligible else "association_not_eligible"
    )
