"""Exercise provisional transport policy through real HA lifecycle and ownership."""

import asyncio
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, Mock, patch

import pytest
from bleak.backends.device import BLEDevice
from bleak.exc import BleakError
from homeassistant.components.climate import ClimateEntityFeature
from homeassistant.components.labs import async_update_preview_feature
from homeassistant.setup import async_setup_component
from pytest_homeassistant.common import MockConfigEntry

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
    MczRuntimeData,
    StoveTransportState,
)
from custom_components.maestro_mcz.diagnostics import async_get_config_entry_diagnostics
from custom_components.maestro_mcz.maestro.ble import binding_types
from custom_components.maestro_mcz.maestro.ble import feature_bindings as ble_bindings
from custom_components.maestro_mcz.maestro.ble.binding_types import BleReadingBinding
from custom_components.maestro_mcz.maestro.ble.ble_client import MczBleClient
from custom_components.maestro_mcz.maestro.ble.controller.controller_interface import (
    BleRegisterValues,
)
from custom_components.maestro_mcz.maestro.ble.data import BleData
from custom_components.maestro_mcz.maestro.ble.readings import BleReading
from custom_components.maestro_mcz.maestro.cloud.controller.controller import (
    MaestroAuthenticationException,
    MaestroConnectionException,
)
from custom_components.maestro_mcz.maestro.cloud.model_metadata import SavedModelError
from custom_components.maestro_mcz.maestro.cloud.responses.stove_info import StoveInfo
from custom_components.maestro_mcz.maestro.feature_mappings import (
    ALARM_BLE,
    CURRENT_MODE_BLE,
    CURRENT_STATE_BLE,
    ROOM_TEMPERATURE_BLE,
)
from custom_components.maestro_mcz.maestro.features.errors import FeatureUnavailable
from custom_components.maestro_mcz.maestro.features.types import (
    FeatureDefinition,
    ValueKind,
)
from custom_components.maestro_mcz.model_cache import ModelCache
from custom_components.maestro_mcz.transport_failover import TransportFailover

CODE = "SERIAL-001"


@pytest.fixture
async def pilot(hass, entry, controller):
    """Fake physical boundaries only; real HA, serial decoding and switching remain in use."""
    clients = []
    blocked, entered = asyncio.Event(), asyncio.Event()

    def create_client(*args):
        client = Mock(spec=MczBleClient)
        client.is_connected = False

        async def connect(device):
            client.is_connected = True

        async def disconnect():
            client.is_connected = False

        async def read(address, count):
            if address == 0x0ADC:
                entered.set()
                if blocked.is_set():
                    await asyncio.Event().wait()
                raw = b"SERIAL-001".ljust(16, b"\0")
                return [
                    int.from_bytes(raw[i : i + 2], "little") for i in range(0, 16, 2)
                ]
            assert address == 800
            assert count == 67
            return [0] * 6 + [0xFFE0] + [0] * 60

        client.connect = AsyncMock(side_effect=connect)
        client.disconnect = AsyncMock(side_effect=disconnect)
        client.read_registers = AsyncMock(side_effect=read)
        clients.append(client)
        return client

    assert await async_setup_component(hass, "labs", {})
    await async_update_preview_feature(hass, DOMAIN, PREVIEW_BLE_PAIRING, True)

    async def start(mode, *, wait=True):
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
            "custom_components.maestro_mcz.maestro.ble.controller.controller.MczBleClient",
            side_effect=create_client,
        ),
    ):
        yield start, clients, blocked, entered
        for client in clients:
            client.disconnect.side_effect = None
        if hasattr(entry, "runtime_data"):
            await hass.config_entries.async_unload(entry.entry_id)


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
    with pytest.raises(FeatureUnavailable):
        await coordinator.stoves[CODE].features.numbers[0].operation.set_value(2)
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
    assert not state.owns_ble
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
        assert state.readings[0].operation.value == 20.5
    clients[0].write_register.assert_not_called()
    controller.activate_program_with_commands_for_stove.assert_not_awaited()
    # 4. A later bounded retry can restore BLE, without a write or an overlapping client.
    clients[0].read_registers.side_effect = normal_read
    state.retry_at = 0
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert state.phase == "ble"
    assert len(clients) == 1
    assert clients[0].connect.await_count == 2


@pytest.mark.parametrize("mode", [Mode.BLE_ONLY, Mode.BLE_WITH_CLOUD_FAILOVER])
async def test_labs_off_never_overrides_ble_only(hass, controller, pilot, mode):
    """Labs-off releases the owned client, but cannot silently enable BLE-only Cloud traffic."""
    # 1. A verified BLE session serves the standalone reading.
    start, clients, _, _ = pilot
    coordinator = await start(mode)
    # 2. The native Labs switch is turned off live.
    await async_update_preview_feature(hass, DOMAIN, PREVIEW_BLE_PAIRING, False)
    await hass.async_block_till_done(wait_background_tasks=True)
    await coordinator.async_refresh()
    # 3. Only a mode explicitly allowing Cloud resumes it.
    assert not coordinator._ble_connected(CODE)
    clients[0].disconnect.assert_awaited_once()
    assert coordinator.cloud_stove(CODE).cloud_enabled == (
        mode is Mode.BLE_WITH_CLOUD_FAILOVER
    )
    if mode is Mode.BLE_ONLY:
        controller.get_stove_state_for_stove.assert_not_awaited()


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
    held_temperature = coordinator.transports[CODE].readings[0].operation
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
    assert coordinator.transports[CODE].readings[0].ble.value == -3.2
    assert coordinator.transports[CODE].readings[0].operation is held_temperature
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
    assert coordinator.transports[CODE].owns_ble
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
    assert coordinator.transports[CODE].readings[0].ble.value == -3.2
    held_operation = coordinator.transports[CODE].readings[0].operation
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
    assert coordinator.transports[CODE].readings[0].ble.value == -3.2
    assert len(clients) == initial_clients + 1
    assert coordinator.transports[CODE].readings[0].operation is held_operation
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
    await coordinator.counters_coordinators["SERIAL-002"].async_refresh()
    await coordinator.consumption_coordinators["SERIAL-002"].async_refresh()
    assert controller.get_counters_for_stove.await_count == counters
    assert controller.get_consumption_for_stove.await_count == history
    assert coordinator.transports[CODE].readings[0].ble.value == -3.2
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


async def test_serial_rejection_blocks_automatic_retries(hass, pilot):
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
        # 3. There is no automatic new connection or guessed temperature.
        state = coordinator.transports[CODE]
        assert state.blocked
        assert state.reason == "ble_protocol_or_identity_rejected"
        assert not state.owns_ble
        assert state.readings[0].operation.value is None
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
    original_words = state.controller.data.registers
    for reading in state.iter_readings():
        reading.ble.invalidate()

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
    assert len(snapshot["registers"]) == 1
    assert snapshot["registers"][0]["address"] == 800
    assert (
        snapshot["registers"][0]["captured_at"]
        == original_words[0].captured_at.isoformat()
    )
    assert (
        snapshot["age_seconds"]
        == (
            datetime.fromisoformat(report["captured_at"])
            - original_words[0].captured_at
        ).total_seconds()
    )
    assert clients[0].read_registers.await_count == before_ble
    assert state.controller.data.registers == original_words
    assert "ble_room_temperature" not in device["connection"]


async def test_ble_diagnostics_redacts_identity_words_in_a_saved_raw_block(
    hass, entry, pilot
):
    """Even a wider future capture cannot bypass serial-number redaction through raw registers."""
    # 1. An owned controller holds an explicit synthetic serial-register capture.
    start, _, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY)
    controller = coordinator.transports[CODE].controller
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
    assert coordinator.transports[CODE].controller is not None
    assert device["ble"]["connection"]["client_owned"]
    assert not device["ble"]["connection"]["connected"]
    assert device["ble"]["snapshot"] is None
    assert device["connection"]["active_transport"] is None


@pytest.mark.parametrize("temperature_word", [0, 0xFFE0, 321])
async def test_ble_update_reads_one_block_and_keeps_the_temperature_operation(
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
    clients[0].read_registers.side_effect = None
    clients[0].read_registers.return_value = words

    # 2. The next coordinator update collects one whole block.
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    report = await async_get_config_entry_diagnostics(hass, entry)
    snapshot = report["devices"]["Living Room"]["ble"]["snapshot"]

    # 3. Temperature remains usable even with an unknown mode; the full capture survives.
    clients[0].read_registers.assert_awaited_once_with(800, 67)
    block = state.controller.data.registers[0]
    expected_temperature = (
        temperature_word - 65536 if temperature_word & 0x8000 else temperature_word
    ) / 10
    assert operation.value == expected_temperature
    assert block.values == tuple(words)
    assert snapshot["registers"][0]["values"] == words
    assert snapshot["registers"][0]["captured_at"] == block.captured_at.isoformat()
    assert set(snapshot["state"]) == {
        "room_temperature",
        "current_mode",
        "current_state",
        "alarm",
    }
    assert snapshot["state"]["current_mode"]["value"] is None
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
        definition,
        808,
        2,
        lambda words: (words[0] << 16) | words[1],
        "room_temperature",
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
    retained_operations = [configured.operation for configured in state.readings]
    words = list(range(67))
    words[6] = 0xFFE0
    clients[0].read_registers.reset_mock()
    clients[0].read_registers.side_effect = None
    clients[0].read_registers.return_value = words

    # 2. One normal runtime update supplies every configured reader and the exporter.
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    before_export = clients[0].read_registers.await_count
    report = await async_get_config_entry_diagnostics(hass, entry)
    snapshot = report["devices"]["Living Room"]["ble"]["snapshot"]

    # 3. All readers share the capture, including the two-word synthetic reading.
    clients[0].read_registers.assert_awaited_once_with(800, 67)
    assert clients[0].read_registers.await_count == before_export
    assert len(state.readings) == 4
    assert [item.operation for item in state.readings] == retained_operations
    assert [item.operation.value for item in state.readings] == [
        -3.2,
        None,
        "standby",
        524297,
    ]
    assert all(item.ble.data is state.controller.data for item in state.readings)
    assert set(snapshot["state"]) == {
        "room_temperature",
        "current_mode",
        "current_state",
        "synthetic_reading",
        "alarm",
    }
    assert snapshot["state"]["synthetic_reading"]["value"] == 524297
    assert snapshot["state"]["room_temperature"]["value"] == -3.2
    captured = state.controller.data.registers[0].captured_at.isoformat()
    assert snapshot["state"]["synthetic_reading"]["captured_at"] == captured
    assert snapshot["registers"][0]["values"] == words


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
    """All real readings share one request; unknown modes affect only the mode sensor."""
    # 1. A paired stove has the ordinary sensors, with different words beside the mode.
    monkeypatch.setattr(binding_types, "_WARNED_MODE_CODES", set())
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY)
    state = coordinator.transports[CODE]
    retained_operations = [item.operation for item in state.readings]
    words = [0] * 67
    words[6] = 0xFFE0
    words[13:16] = [4, mode_word, 2]
    clients[0].read_registers.reset_mock()
    clients[0].read_registers.side_effect = None
    clients[0].read_registers.return_value = words

    # 2. Poll once and export the same cached capture repeatedly, without new requests.
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    report = await async_get_config_entry_diagnostics(hass, entry)
    await async_get_config_entry_diagnostics(hass, entry)
    snapshot = report["devices"]["Living Room"]["ble"]["snapshot"]

    # 3. Mode uses offset fourteen, not its neighbors, with unchanged entity identities.
    clients[0].read_registers.assert_awaited_once_with(800, 67)
    assert len(state.readings) == 3
    assert [item.operation for item in state.readings] == retained_operations
    assert all(item.ble.data is state.controller.data for item in state.readings)
    assert [item.operation.value for item in state.readings] == [
        -3.2,
        expected_mode,
        "power-on",
    ]
    assert state.readings[0].operation.available
    assert state.readings[1].operation.available is (expected_mode is not None)
    assert state.binary_readings[0].operation.available
    assert state.binary_readings[0].operation.value is False
    assert hass.states.get("sensor.living_room_ambient_temperature").state == "-3.2"
    mode_sensor = hass.states.get("sensor.living_room_current_mode")
    assert mode_sensor.state == (expected_mode or "unavailable")
    assert mode_sensor.attributes["friendly_name"] == "Living Room Current mode"
    assert set(snapshot["state"]) == {
        "room_temperature",
        "current_mode",
        "current_state",
        "alarm",
    }
    assert snapshot["state"]["current_mode"]["value"] == expected_mode
    assert snapshot["state"]["room_temperature"]["value"] == -3.2
    captured_at = state.controller.data.registers[0].captured_at.isoformat()
    assert snapshot["state"]["current_mode"]["captured_at"] == captured_at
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
    assert [item.operation for item in state.readings] == retained_operations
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
        assert state.readings[1].operation is retained_operations[1]
        assert state.readings[1].operation.available
        assert hass.states.get("sensor.living_room_current_mode").state == "auto"


@pytest.mark.parametrize(
    ("phase_word", "alarm_word", "alarm_code_word", "expected"),
    [
        (0, 0, 0, "power-on"),
        (0, 1, 0, "off"),
        (0, 2, 0, "standby"),
        (2, 3, 0, "on"),
        (0, 5, 0, "cold-test"),
        (0, 6, 0, "feed-screw-loading"),
        (0xFF00, 0xAB01, 0, "off"),
        (0xFF00, 0xAB02, 0, "standby"),
        (0x0301, 0, 0, "start-1"),
        (0x0101, 3, 0, "cleaning"),
        (0x0201, 3, 0, "loading"),
        (0x0301, 3, 0, "start-1"),
        (0x0401, 3, 0, "start-2"),
        (0x0501, 3, 0, "stabilization"),
        (0x0601, 3, 0, "anti-condensation"),
        (1, 3, 0, "check"),
        (0xFF01, 3, 0, "turning-on"),
        (3, 1, 0, "turning-off-1"),
        (0x0103, 1, 0, "turning-off-2"),
        (0x0203, 1, 0, "turning-off"),
        (0xFF03, 1, 0, "turning-off"),
        (3, 3, 0, "turning-off-1"),
        (0xFFFF, 3, 0, "working"),
        (1, 2, 0, "standby"),
        (1, 5, 0, "cold-test"),
        (1, 6, 0, "feed-screw-loading"),
        (4, 0, 0, "cooling-down"),
        (4, 4, 1, "cooling-down"),
        (0xFF04, 4, 0, "cooling-down"),
        (4, 0xFFFF, 255, "cooling-down"),
        (0xFFFF, 2, 0, "standby"),
        (0, 7, 0, None),
        (0xFFFF, 0, 0, "power-on"),
        (0xFFFF, 0xFFFF, 0, None),
        (2, 4, 0, None),
        (2, 0xAB04, 0xFFFF, None),
        (2, 0x0400, 1, "on"),
        (1, 4, 1, "alarm-a01"),
        (3, 4, 1, "alarm-a01"),
        (0x0103, 4, 1, "alarm-a01"),
        (3, 4, 0x0501, "alarm-a01"),
        (3, 4, 0x0163, "alarm-a99"),
        (3, 4, 0x0100, None),
        (3, 1, 1, "turning-off-1"),
    ],
)
async def test_ble_current_state_reuses_existing_entity_and_detail_priority(
    hass,
    entry,
    pilot,
    monkeypatch,
    caplog,
    phase_word,
    alarm_word,
    alarm_code_word,
    expected,
):
    """The existing sensor keeps proven phase detail and Standby without hiding independent alarms."""
    # 1. One paired stove already has its normal state identity and other BLE observations.
    monkeypatch.setattr(binding_types, "_WARNED_STATE_CODES", set())
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY)
    state = coordinator.transports[CODE]
    retained = next(
        item.operation
        for item in state.readings
        if item.operation.definition.key == "current_state"
    )
    words = [0] * 67
    words[:4] = [phase_word, 0xFFFF, alarm_word, alarm_code_word]
    words[6] = 210
    words[14] = 1
    clients[0].read_registers.reset_mock()
    clients[0].read_registers.side_effect = None
    clients[0].read_registers.return_value = words

    # 2. One update and repeated exports all use the same captured status block.
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    report = await async_get_config_entry_diagnostics(hass, entry)
    await async_get_config_entry_diagnostics(hass, entry)
    snapshot = report["devices"]["Living Room"]["ble"]["snapshot"]

    # 3. Proven detail selects the status; Alarm remains independent, even during cooling.
    clients[0].read_registers.assert_awaited_once_with(800, 67)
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
        for item in state.readings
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
        for configured in state.readings
        if configured.operation.definition.key == "current_state"
    )
    words = [0] * 67
    words[6] = 210
    words[14] = 1
    clients[0].read_registers.side_effect = None
    clients[0].read_registers.return_value = words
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
        (0x0003, 1, 0, 0, "turning-off-1"),
        (0x0103, 1, 0, 0, "turning-off-2"),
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
        clients[0].read_registers.assert_awaited_once_with(800, 67)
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
            for configured in state.readings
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
    reading = BleReading(CURRENT_STATE_BLE, lambda: True)
    words = (0, 0xFFFF, 4, 0x0500 | alarm_code)
    data = BleData((BleRegisterValues(800, words, datetime.now(UTC), "live"),))
    reading.data = data

    # 2. Decode through the same generic binding used by runtime and diagnostics.
    value = reading.value

    # 3. Only supported literal A-numbers become existing labels; unknowns remain unavailable.
    assert value == expected
    assert reading.available is (expected is not None)
    assert data.read(CURRENT_STATE_BLE) == expected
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
    retained = state.binary_readings[0].operation
    words = [0] * 67
    words[2] = alarm_word
    words[6] = 210
    words[14] = 1
    clients[0].read_registers.reset_mock()
    clients[0].read_registers.side_effect = None
    clients[0].read_registers.return_value = words

    # 2. One update serves both sensors and the diagnostic warning.
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    report = await async_get_config_entry_diagnostics(hass, entry)
    snapshot = report["devices"]["Living Room"]["ble"]["snapshot"]

    # 3. Only the low byte selects the alarm, sharing the same original capture.
    clients[0].read_registers.assert_awaited_once_with(800, 67)
    assert len(state.binary_readings) == 1
    assert state.binary_readings[0].operation is retained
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
    "binding", [ROOM_TEMPERATURE_BLE, CURRENT_MODE_BLE, CURRENT_STATE_BLE, ALARM_BLE]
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
        if binding is ROOM_TEMPERATURE_BLE
        else "manual"
        if binding is CURRENT_MODE_BLE
        else "power-on"
        if binding is CURRENT_STATE_BLE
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
    capture = state.controller.data
    reading = state.readings[0].ble
    assert reading.value == -3.2
    result = BleRegisterValues(
        799 if failure == "address" else 800,
        (0,) * (66 if failure == "short" else 68 if failure == "long" else 67),
        datetime.now(UTC),
        "live",
    )

    # 2. Exercise the actual scheduler's acquisition boundary with a bad reply.
    with patch.object(
        state.controller,
        "read_registers",
        AsyncMock(
            return_value=result,
            side_effect=BleakError("Read failed") if failure == "error" else None,
        ),
    ) as read:
        await coordinator.async_refresh()
        await hass.async_block_till_done(wait_background_tasks=True)

    # 3. There is one request, no hidden fallback, and no old live value.
    read.assert_awaited_once_with(800, 67)
    assert not reading.available
    assert reading.value is None
    assert state.controller.data is capture


async def test_existing_account_ownership_prevents_a_second_ble_client(hass, pilot):
    """Another account's retained ownership must prevent overlapping physical clients, regardless of address case."""
    # 1. Another entry still owns the same physical address.
    other = MockConfigEntry(domain=DOMAIN, unique_id="another-account", data={})
    other.add_to_hass(hass)
    retained = StoveTransportState(
        controller=Mock(address="aa:bb:cc:dd:ee:ff"), owns_ble=True
    )
    other.runtime_data = MczRuntimeData(
        account=None, coordinator=Mock(transports={"other": retained})
    )
    # 2. A second account tries its explicit BLE-only mode.
    start, clients, _, _ = pilot
    coordinator = await start(Mode.BLE_ONLY)
    # 3. It waits with an explicit failure instead of constructing a competing client.
    assert clients == []
    assert not coordinator.transports[CODE].owns_ble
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
    assert coordinator.transports[CODE].readings[0].ble.value == -3.2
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
    assert not state.owns_ble
    assert state.retry_at > hass.loop.time()
    assert coordinator.cloud_stove(CODE).is_connected
    assert state.readings[0].operation.value == 20.5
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
    assert state.task is None
    assert not state.owns_ble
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
