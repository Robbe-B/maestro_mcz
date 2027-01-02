"""Configure verified Bluetooth associations without connecting before confirmation."""

import asyncio
from copy import deepcopy
from types import MappingProxyType, SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest
from bleak.exc import BleakError
from homeassistant.components.bluetooth import BluetoothServiceInfoBleak
from homeassistant.components.bluetooth.manager import HomeAssistantBluetoothManager
from homeassistant.components.bluetooth.match import IntegrationMatcher
from homeassistant.components.labs import (
    async_is_preview_feature_enabled,
    async_update_preview_feature,
)
from homeassistant.config_entries import signal_discovered_config_entry_removed
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import CoreState
from homeassistant.data_entry_flow import FlowResultType, InvalidData
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.discovery_flow import DiscoveryKey
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.setup import async_setup_component
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.components.bluetooth import generate_advertisement_data

from custom_components.maestro_mcz.const import (
    CONF_BLE_ASSOCIATIONS,
    CONF_CONNECTION_PREFERENCE,
    DOMAIN,
    M1_BOARD_TYPES,
    PREVIEW_BLE_PAIRING,
    BleConnectionPreference,
)
from custom_components.maestro_mcz.coordinator import (
    MczRuntimeData,
    ble_address_owned,
)
from custom_components.maestro_mcz.maestro.ble.ble_client import MczBleClient
from custom_components.maestro_mcz.maestro.ble.controller.controller import (
    async_identify_stove,
)
from custom_components.maestro_mcz.maestro.cloud.account import MaestroAccount
from custom_components.maestro_mcz.maestro.cloud.controller.controller import (
    MaestroAuthenticationException,
    MaestroConnectionException,
)
from custom_components.maestro_mcz.maestro.cloud.responses.model import Model
from custom_components.maestro_mcz.maestro.cloud.stove import CloudStove

FLOW = "custom_components.maestro_mcz.config_flow"
ADDRESS = "AA:BB:CC:DD:EE:FF"
SERIAL = "SERIAL-001"


@pytest.fixture
def discovery():
    """Supply HA's discovered address and connection eligibility, never a private scan."""
    return SimpleNamespace(name="MCZ_EP_sample", address=ADDRESS, connectable=True)


@pytest.fixture
async def enabled_ble_preview(hass, hass_storage):
    """Load an opted-in setting through HA's real Labs storage and registration."""
    hass_storage["core.labs"] = {
        "version": 1,
        "data": {
            "preview_feature_status": [
                {"domain": DOMAIN, "preview_feature": PREVIEW_BLE_PAIRING}
            ]
        },
    }
    assert await async_setup_component(hass, "labs", {})


@pytest.fixture
async def ble_flow(hass, controller, ble_device, enabled_ble_preview):
    """Enable native Labs pairing and substitute only network/hardware boundaries."""
    with (
        patch(f"{FLOW}.MaestroController", return_value=controller),
        patch(
            f"{FLOW}.async_setup_component", new_callable=AsyncMock, return_value=True
        ),
        patch(
            "homeassistant.components.bluetooth.async_ble_device_from_address",
            return_value=ble_device,
        ) as lookup,
        patch(
            f"{FLOW}.async_identify_stove", new_callable=AsyncMock, return_value=SERIAL
        ) as identify,
        patch("custom_components.maestro_mcz.async_setup_entry", return_value=True),
    ):
        yield SimpleNamespace(lookup=lookup, identify=identify, controller=controller)


async def start_account_selection(hass, discovery):
    """Accept discovery and reach account choice, or login when no account is saved."""
    discovered = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "bluetooth"}, data=discovery
    )
    assert discovered["step_id"] == "bluetooth_confirm"
    return await hass.config_entries.flow.async_configure(discovered["flow_id"], {})


async def start_account_form(hass, discovery, step="ble_cloud"):
    """Choose a saved/new account when needed, without inventing a one-option menu."""
    result = await start_account_selection(hass, discovery)
    if result["type"] is FlowResultType.MENU:
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"next_step_id": step}
        )
    assert result["step_id"] == step
    return result


async def prepare_pairing(hass, discovery, *, entry=None):
    """Use normal flow forms until the user can prepare their chosen stove for pairing."""
    step = "ble_existing_account" if entry else "ble_cloud"
    form = await start_account_form(hass, discovery, step)
    credentials = {"username": "new-user", "password": "new-password"}
    account_input = {"account": entry.entry_id} if entry else credentials
    stoves = await hass.config_entries.flow.async_configure(
        form["flow_id"], account_input
    )
    assert stoves["step_id"] == "ble_stove"
    return await hass.config_entries.flow.async_configure(
        stoves["flow_id"], {"stove": SERIAL}
    )


async def identify_and_continue(
    hass, prepare, *, preference=BleConnectionPreference.CLOUD_ONLY
):
    """Finish identification and choose Cloud only, or stop at the choice when None."""
    progress = await hass.config_entries.flow.async_configure(prepare["flow_id"], {})
    assert progress["type"] is FlowResultType.SHOW_PROGRESS
    await hass.async_block_till_done()
    result = await hass.config_entries.flow.async_configure(progress["flow_id"])
    if result.get("step_id") == "ble_connection_preference" and preference is not None:
        return await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_CONNECTION_PREFERENCE: preference}
        )
    return result


@pytest.fixture
def failed_pairing_disconnect(ble_flow, monkeypatch):
    """Keep actual client cleanup while a synthetic backend initially refuses to disconnect."""
    raw = Mock()
    raw.is_connected = True
    raw.stop_notify = AsyncMock()
    raw.disconnect = AsyncMock(side_effect=BleakError("Connection still owned"))
    opened = []

    async def connect(client, device):
        opened.append(client)
        client._client = raw
        client._notifying_client = raw

    raw_serial = SERIAL.encode().ljust(16, b"\0")
    words = [
        int.from_bytes(raw_serial[index : index + 2], "little")
        for index in range(0, 16, 2)
    ]
    monkeypatch.setattr(MczBleClient, "connect", connect)
    monkeypatch.setattr(MczBleClient, "read_registers", AsyncMock(return_value=words))
    ble_flow.identify.side_effect = async_identify_stove
    return raw, opened


@pytest.mark.parametrize("remove", [False, True])
async def test_failed_pairing_disconnect_retains_owner_until_cleanup(
    hass, discovery, failed_pairing_disconnect, remove
):
    """A failed temporary disconnect must block another client even after the setup flow disappears."""
    # 1. Failed cleanup remains owned before any account entry has been created.
    raw, opened = failed_pairing_disconnect
    prepare = await prepare_pairing(hass, discovery)
    result = await identify_and_continue(hass, prepare)
    assert result["errors"]["base"] == "ble_pairing_failed"
    assert len(opened) == 1
    assert ble_address_owned(hass, ADDRESS)

    # 2. A retry or a replacement flow cannot abandon the retained physical connection.
    if remove:
        hass.config_entries.flow.async_abort(result["flow_id"])
        await hass.async_block_till_done(wait_background_tasks=True)
        result = await prepare_pairing(hass, discovery)
    retry = await identify_and_continue(hass, result)
    assert retry["errors"]["base"] == "ble_pairing_failed"
    assert len(opened) == 1

    # 3. Explicit retry releases the same raw client before a fresh identification succeeds.
    raw.disconnect.side_effect = None
    result = await identify_and_continue(hass, retry)
    assert result["step_id"] == "ble_review"
    assert len(opened) == 2
    assert raw.disconnect.await_count >= 3
    assert not ble_address_owned(hass, ADDRESS)


async def test_cancelled_pairing_retains_failed_cleanup_after_flow_removal(
    hass, discovery, failed_pairing_disconnect, monkeypatch
):
    """Closing a running identity check must not orphan its client when cancellation cleanup fails."""
    # 1. The real temporary helper is blocked while reading the physical serial.
    raw, opened = failed_pairing_disconnect
    reading = asyncio.Event()

    async def read(*args):
        reading.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(MczBleClient, "read_registers", read)
    prepared = await prepare_pairing(hass, discovery)
    await hass.config_entries.flow.async_configure(prepared["flow_id"], {})
    await reading.wait()

    # 2. Native removal cancels the progress task, but physical cleanup still fails.
    hass.config_entries.flow.async_abort(prepared["flow_id"])
    await hass.async_block_till_done(wait_background_tasks=True)
    assert ble_address_owned(hass, ADDRESS)
    assert hass.config_entries.async_entries(DOMAIN) == []
    assert hass.config_entries.flow.async_progress() == []
    replacement = await prepare_pairing(hass, discovery)
    result = await identify_and_continue(hass, replacement)
    assert result["errors"]["base"] == "ble_pairing_failed"
    assert len(opened) == 1

    # 3. Shutdown retries the retained cleanup once closing becomes possible.
    raw.disconnect.side_effect = None
    hass.config_entries.flow.async_abort(result["flow_id"])
    await hass.async_block_till_done(wait_background_tasks=True)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert not ble_address_owned(hass, ADDRESS)


@pytest.mark.parametrize("cleanup_succeeds", [False, True])
async def test_shutdown_joins_retained_temporary_cleanup(
    hass, discovery, failed_pairing_disconnect, caplog, cleanup_succeeds
):
    """HA shutdown must attempt retained cleanup and report failure without claiming ownership was released."""
    # 1. An unconfigured account has a retained temporary client after disconnect failure.
    raw, opened = failed_pairing_disconnect
    prepared = await prepare_pairing(hass, discovery)
    result = await identify_and_continue(hass, prepared)
    assert ble_address_owned(hass, ADDRESS)
    if cleanup_succeeds:
        raw.disconnect.side_effect = None

    # 2. The component's native shutdown listener makes one bounded cleanup attempt.
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(opened) == 1
    assert raw.disconnect.await_count == 2
    assert ble_address_owned(hass, ADDRESS) is not cleanup_succeeds
    if not cleanup_succeeds:
        assert "connection remains reserved" in caplog.text

    # 3. Explicit flow removal can still release a previously unsuccessful cleanup.
    raw.disconnect.side_effect = None
    hass.config_entries.flow.async_abort(result["flow_id"])
    await hass.async_block_till_done(wait_background_tasks=True)
    assert not ble_address_owned(hass, ADDRESS)


@pytest.fixture
def bluetooth_discovery(hass, ble_device):
    """Keep HA's real address history and discovery-key listener, replacing only the physical scanner."""
    matcher = IntegrationMatcher(
        [{"domain": DOMAIN, "local_name": "MCZ_EP*", "connectable": True}]
    )
    matcher.async_setup()
    manager = HomeAssistantBluetoothManager(hass, matcher, Mock(), Mock(), Mock())
    service_info = BluetoothServiceInfoBleak(
        name="MCZ_EP_sample",
        address=ADDRESS,
        rssi=-60,
        manufacturer_data={},
        service_data={},
        service_uuids=[],
        source="test",
        device=ble_device,
        advertisement=generate_advertisement_data(local_name="MCZ_EP_sample"),
        connectable=True,
        time=0,
        tx_power=-60,
    )
    manager._connectable_history[ADDRESS] = service_info
    manager._all_history[ADDRESS] = service_info
    unsubscribe = async_dispatcher_connect(
        hass,
        signal_discovered_config_entry_removed("bluetooth"),
        manager._handle_config_entry_removed,
    )
    previous_state = hass.state
    hass.state = CoreState.running
    hass.config.components.add("bluetooth")
    with patch(
        "homeassistant.components.bluetooth.api._get_manager", return_value=manager
    ):
        yield manager, service_info
    unsubscribe()
    hass.state = previous_state
    if "bluetooth" in hass.config.components:
        hass.config.components.remove("bluetooth")


@pytest.mark.parametrize("recorded_key", [False, True])
async def test_removing_account_releases_its_seen_bluetooth_advertisement(
    hass, entry, bluetooth_discovery, ble_flow, recorded_key
):
    """Deleting the account must rediscover a remembered advertisement, including links saved before discovery-key tracking."""
    # 1. This configured address has already been seen, so unchanged advertisements no longer create flows.
    manager, service_info = bluetooth_discovery
    key = DiscoveryKey(domain="bluetooth", key=ADDRESS, version=1)
    hass.config_entries.async_update_entry(
        entry,
        data={**entry.data, CONF_BLE_ASSOCIATIONS: {SERIAL: {"address": ADDRESS}}},
        discovery_keys=MappingProxyType({"bluetooth": (key,)} if recorded_key else {}),
    )
    manager._async_trigger_matching_discovery(service_info)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.config_entries.flow.async_progress() == []
    manager._async_trigger_matching_discovery(service_info)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.config_entries.flow.async_progress() == []
    # 2. Remove the actual account through HA, not just its saved data.
    removed = await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    # 3. HA replays this address and presents setup without a new advertisement or hardware connection.
    assert removed["require_restart"] is False
    found = hass.config_entries.flow.async_progress()
    assert len(found) == 1
    assert found[0]["step_id"] == "bluetooth_confirm"
    ble_flow.identify.assert_not_awaited()
    hass.config_entries.flow.async_abort(found[0]["flow_id"])


@pytest.mark.parametrize("already_recorded", [False, True])
async def test_existing_account_records_discovery_key_when_saving_ble(
    hass,
    entry,
    coordinator,
    controller,
    bluetooth_discovery,
    ble_flow,
    already_recorded,
):
    """A username-based account must retain its address discovery key so HA can rediscover after account deletion."""
    # 1. HA discovers a cached Cloud match, using its real Bluetooth discovery context.
    controller.retrieve_linked_stove_infos.return_value[
        0
    ].node.mac_address_ble = ADDRESS
    key = DiscoveryKey(domain="bluetooth", key=ADDRESS, version=1)
    other_key = DiscoveryKey(domain="other", key="keep", version=1)
    hass.config_entries.async_update_entry(
        entry,
        discovery_keys=MappingProxyType(
            {
                "bluetooth": (key,) if already_recorded else (),
                "other": (other_key,),
            }
        ),
    )
    manager, service_info = bluetooth_discovery
    manager._async_trigger_matching_discovery(service_info)
    await hass.async_block_till_done(wait_background_tasks=True)
    found = hass.config_entries.flow.async_progress()[0]
    assert found["step_id"] == "bluetooth_existing_confirm"
    prepare = await hass.config_entries.flow.async_configure(found["flow_id"], {})
    # 2. Complete identity verification and explicitly save the existing account's BLE details.
    review = await identify_and_continue(hass, prepare)
    saved = await hass.config_entries.flow.async_configure(review["flow_id"], {})
    # 3. The account keeps its username identity and HA's independent address discovery key.
    assert saved["reason"] == "ble_associated"
    assert entry.unique_id == "test-user"
    assert entry.discovery_keys["bluetooth"] == (key,)
    assert entry.discovery_keys["other"] == (other_key,)
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    rediscovered = hass.config_entries.flow.async_progress()
    assert len(rediscovered) == 1
    assert rediscovered[0]["step_id"] == "bluetooth_confirm"
    hass.config_entries.flow.async_abort(rediscovered[0]["flow_id"])


async def test_new_account_retains_native_bluetooth_rediscovery(
    hass, bluetooth_discovery, ble_flow
):
    """A newly created account must use HA's normal rediscovery mechanism, without changing its account identity."""
    # 1. Discover a new stove through HA and sign in before choosing it.
    manager, service_info = bluetooth_discovery
    manager._async_trigger_matching_discovery(service_info)
    await hass.async_block_till_done(wait_background_tasks=True)
    found = hass.config_entries.flow.async_progress()[0]
    login = await hass.config_entries.flow.async_configure(found["flow_id"], {})
    assert login["step_id"] == "ble_cloud"
    stoves = await hass.config_entries.flow.async_configure(
        login["flow_id"], {"username": "new-user", "password": "new-password"}
    )
    prepare = await hass.config_entries.flow.async_configure(
        stoves["flow_id"], {"stove": SERIAL}
    )
    # 2. Verify its physical identity and explicitly save the new account.
    review = await identify_and_continue(hass, prepare)
    saved = await hass.config_entries.flow.async_configure(review["flow_id"], {})
    await hass.async_block_till_done()
    account = saved["result"]
    assert account.unique_id == "new-user"
    assert account.discovery_keys["bluetooth"] == (
        DiscoveryKey(domain="bluetooth", key=ADDRESS, version=1),
    )
    # 3. Removing the account releases the same cached advertisement for setup again.
    await hass.config_entries.async_remove(account.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    rediscovered = hass.config_entries.flow.async_progress()
    assert len(rediscovered) == 1
    assert rediscovered[0]["step_id"] == "bluetooth_confirm"
    hass.config_entries.flow.async_abort(rediscovered[0]["flow_id"])


@pytest.mark.parametrize("linked", [False, True])
async def test_device_removal_releases_only_its_unlinked_ble_stove(
    hass,
    hass_ws_client,
    entry,
    controller,
    bluetooth_discovery,
    linked,
    enabled_ble_preview,
):
    """Permitted device deletion must remove its BLE link and rediscover it, while linked stoves and other saved devices remain protected."""
    # 1. One account has two remembered BLE stoves and a seen advertisement for the first.
    manager, service_info = bluetooth_discovery
    associations = {
        SERIAL: {"address": ADDRESS},
        "OTHER": {"address": "11:22:33:44:55:66"},
    }
    key = DiscoveryKey(domain="bluetooth", key=ADDRESS, version=1)
    other_key = DiscoveryKey(domain="bluetooth", key="11:22:33:44:55:66", version=1)
    hass.config_entries.async_update_entry(
        entry,
        data={**entry.data, CONF_BLE_ASSOCIATIONS: associations, "unrelated": "keep"},
        discovery_keys=MappingProxyType({"bluetooth": (key, other_key)}),
    )
    with (
        patch(
            "custom_components.maestro_mcz.MaestroController", return_value=controller
        ),
        patch("custom_components.maestro_mcz._has_mocked_folder", return_value=None),
        patch.object(
            hass.config_entries, "async_forward_entry_setups", new_callable=AsyncMock
        ),
        patch(f"{FLOW}.async_identify_stove") as identify,
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        device = dr.async_get(hass).async_get_or_create(
            config_entry_id=entry.entry_id, identifiers={(DOMAIN, SERIAL)}
        )
        manager._async_trigger_matching_discovery(service_info)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert hass.config_entries.flow.async_progress() == []
        if not linked:
            controller.retrieve_linked_stove_infos.return_value = []
        assert await async_setup_component(hass, "config", {})
        client = await hass_ws_client(hass)
        # 2. Delete from HA's actual device page, retaining the account.
        with patch.object(
            hass.config_entries,
            "async_reload",
            new_callable=AsyncMock,
            return_value=True,
        ) as reload:
            await client.send_json(
                {
                    "id": 1,
                    "type": "config/device_registry/remove",
                    "device_id": device.id,
                }
            )
            result = await client.receive_json()
            await hass.async_block_till_done(wait_background_tasks=True)
        # 3. Only a confirmed unlinked stove loses its link and becomes discoverable again.
        assert result["success"] is not linked
        if linked:
            assert entry.data[CONF_BLE_ASSOCIATIONS] == associations
            assert entry.discovery_keys["bluetooth"] == (key, other_key)
            assert dr.async_get(hass).async_get(device.id) is not None
            assert hass.config_entries.flow.async_progress() == []
            reload.assert_not_awaited()
        else:
            assert entry.data[CONF_BLE_ASSOCIATIONS] == {"OTHER": associations["OTHER"]}
            assert entry.discovery_keys["bluetooth"] == (other_key,)
            assert dr.async_get(hass).async_get(device.id) is None
            found = hass.config_entries.flow.async_progress()
            assert len(found) == 1
            assert found[0]["step_id"] == "bluetooth_confirm"
            hass.config_entries.flow.async_abort(found[0]["flow_id"])
            reload.assert_awaited_once_with(entry.entry_id)
        assert entry.data["unrelated"] == "keep"
        assert entry.data["password"] == "test-password"
        identify.assert_not_called()
        assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize(
    "reason", ["disabled", "bluetooth_not_running", "retained_link"]
)
async def test_legacy_account_removal_does_not_start_or_disturb_bluetooth(
    hass, entry, bluetooth_discovery, reason
):
    """Deletion must not initialize Bluetooth, bypass Labs, or release another account's link."""
    # 1. A previously saved account has no discovery keys, and one condition forbids rediscovery.
    hass.config_entries.async_update_entry(
        entry,
        data={**entry.data, CONF_BLE_ASSOCIATIONS: {SERIAL: {"address": ADDRESS}}},
    )
    if reason == "bluetooth_not_running":
        hass.config.components.remove("bluetooth")
    if reason == "retained_link":
        other = MockConfigEntry(
            domain=DOMAIN,
            unique_id="other-user",
            data={
                "username": "other-user",
                "password": "other-password",
                CONF_BLE_ASSOCIATIONS: {SERIAL: {"address": ADDRESS}},
            },
        )
        other.add_to_hass(hass)
    assert await async_setup_component(hass, "labs", {})
    if reason != "disabled":
        await async_update_preview_feature(hass, DOMAIN, PREVIEW_BLE_PAIRING, True)
    # 2. Remove the account through HA while watching the supported rediscovery API.
    with (
        patch(
            "homeassistant.components.bluetooth.async_rediscover_address"
        ) as rediscover,
        patch(
            "homeassistant.components.bluetooth_adapters.async_setup",
            new_callable=AsyncMock,
        ) as setup_bluetooth,
    ):
        await hass.config_entries.async_remove(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
    # 3. No scan, manager setup or unrelated rediscovery was requested.
    rediscover.assert_not_called()
    setup_bluetooth.assert_not_called()
    assert hass.config_entries.flow.async_progress() == []


@pytest.mark.parametrize("debug_logging", [False, True])
async def test_default_disabled_discovery_has_no_prompt_or_activity(
    hass, discovery, debug_logging
):
    """Normal users must see no discovery prompt, even when integration debug logging is enabled."""
    # 1. Labs is off by default; logging is deliberately unrelated.
    with (
        patch(f"{FLOW}._LOGGER.isEnabledFor", return_value=debug_logging),
        patch(f"{FLOW}.MaestroController") as cloud,
        patch(f"{FLOW}.async_setup_component") as setup_bluetooth,
        patch(f"{FLOW}.MCZConfigFlow._ble_discovery_match") as display_name,
        patch(f"{FLOW}.async_identify_stove") as identify,
        patch(
            "homeassistant.components.bluetooth.async_ble_device_from_address"
        ) as lookup,
    ):
        # 2. HA delivers a real discovery flow entry.
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": "bluetooth"}, data=discovery
        )
    # 3. It aborts before a visible form, device lookup, Cloud access or stored account.
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "ble_disabled"
    assert hass.config_entries.flow.async_progress() == []
    assert hass.config_entries.async_entries(DOMAIN) == []
    cloud.assert_not_called()
    identify.assert_not_called()
    lookup.assert_not_called()
    setup_bluetooth.assert_not_called()
    display_name.assert_not_called()


@pytest.mark.parametrize(
    ("registered_name", "custom_name", "expected"),
    [
        (None, None, "Living Room"),
        ("Current device name", None, "Current device name"),
        ("Current device name", "My stove", "My stove"),
    ],
)
async def test_discovery_uses_cached_address_mapping_and_current_device_name(
    hass,
    entry,
    coordinator,
    controller,
    discovery,
    ble_flow,
    registered_name,
    custom_name,
    expected,
):
    """Recognize a known address without network activity and show the name the user currently sees in HA."""
    # 1. Cloud metadata already links this stove to the advertised BLE address.
    controller.retrieve_linked_stove_infos.return_value[
        0
    ].node.mac_address_ble = ADDRESS.lower().replace(":", "")
    if registered_name is not None:
        device = dr.async_get(hass).async_get_or_create(
            config_entry_id=entry.entry_id,
            identifiers={(DOMAIN, SERIAL)},
            name=registered_name,
        )
        dr.async_get(hass).async_update_device(device.id, name_by_user=custom_name)
    controller.reset_mock()
    # 2. Confirm the recognized account/stove without choosing them again.
    found = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "bluetooth"}, data=discovery
    )
    displayed = f"{expected} ({ADDRESS})"
    assert found["step_id"] == "bluetooth_existing_confirm"
    assert found["description_placeholders"] == {
        "name": displayed,
        "account": entry.title,
    }
    progress = hass.config_entries.flow.async_progress()
    assert progress[0]["context"]["title_placeholders"]["name"] == displayed
    controller.retrieve_linked_stove_infos.assert_not_awaited()
    controller.get_stove_model_for_stove.assert_not_awaited()
    ble_flow.lookup.assert_not_called()
    ble_flow.identify.assert_not_awaited()
    prepare = await hass.config_entries.flow.async_configure(found["flow_id"], {})
    # 3. Pairing still verifies the model and physical serial, then waits for a separate save decision.
    assert prepare["step_id"] == "ble_pairing_prepare"
    assert prepare["description_placeholders"]["name"] == expected
    assert CONF_BLE_ASSOCIATIONS not in entry.data
    ble_flow.identify.assert_not_awaited()
    review = await identify_and_continue(hass, prepare)
    assert review["step_id"] == "ble_review"
    assert CONF_BLE_ASSOCIATIONS not in entry.data
    saved = await hass.config_entries.flow.async_configure(review["flow_id"], {})
    assert saved["reason"] == "ble_associated"
    assert entry.data[CONF_BLE_ASSOCIATIONS][SERIAL]["serial_number"] == SERIAL
    assert entry.data["password"] == "test-password"
    assert hass.config_entries.async_entries(DOMAIN) == [entry]
    ble_flow.controller.get_stove_model_for_stove.assert_awaited_once()
    ble_flow.identify.assert_awaited_once()


async def test_first_account_goes_straight_to_login_after_discovery(
    hass, discovery, ble_flow
):
    """Without saved accounts, skip the redundant menu offering only the login the user needs."""
    # 1. The user has discovered a stove but has no Maestro account in Home Assistant.
    assert hass.config_entries.async_entries(DOMAIN) == []
    # 2. Accept the setup explanation.
    login = await start_account_selection(hass, discovery)
    # 3. Ask directly for the MCZ app login, without contacting Cloud or BLE yet.
    assert login["type"] is FlowResultType.FORM
    assert login["step_id"] == "ble_cloud"
    ble_flow.controller.retrieve_linked_stove_infos.assert_not_awaited()
    ble_flow.identify.assert_not_awaited()
    hass.config_entries.flow.async_abort(login["flow_id"])


@pytest.mark.parametrize("mapping", ["missing", "different", "ambiguous"])
async def test_discovery_keeps_advertised_fallback_without_unique_address_mapping(
    hass, entry, coordinator, stove, controller, discovery, ble_flow, mapping
):
    """Neither an unknown address nor two stoves claiming an address may produce a misleading friendly name."""
    # 1. Cached Cloud metadata cannot unambiguously identify one stove by this address.
    info = controller.retrieve_linked_stove_infos.return_value[0]
    info.node.mac_address_ble = None if mapping == "missing" else "11:22:33:44:55:66"
    if mapping == "ambiguous":
        info.node.mac_address_ble = ADDRESS
        other_info = deepcopy(info)
        other_info.node.unique_code = "OTHER-STOVE"
        other_info.node.name = "Other room"
        other = CloudStove(controller, other_info)
        entry.runtime_data = MczRuntimeData(
            account=MaestroAccount(controller, [stove, other]), coordinator=coordinator
        )
    controller.reset_mock()
    # 2. Deliver an advertisement without asking Cloud or BLE for more information.
    found = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "bluetooth"}, data=discovery
    )
    # 3. Fall back consistently in the discovery title and first confirmation.
    expected = f"{discovery.name} ({ADDRESS})"
    assert found["description_placeholders"]["name"] == expected
    assert (
        hass.config_entries.flow.async_progress()[0]["context"]["title_placeholders"][
            "name"
        ]
        == expected
    )
    controller.retrieve_linked_stove_infos.assert_not_awaited()
    ble_flow.identify.assert_not_awaited()
    menu = await hass.config_entries.flow.async_configure(found["flow_id"], {})
    assert menu["step_id"] == "ble_account"
    hass.config_entries.flow.async_abort(found["flow_id"])


async def test_same_stove_in_multiple_accounts_requires_manual_account_choice(
    hass, entry, coordinator, controller, discovery, ble_flow
):
    """A known physical stove shared by two accounts must not arbitrarily choose whose credentials to use."""
    # 1. Both saved accounts report the same stove and Bluetooth address.
    controller.retrieve_linked_stove_infos.return_value[
        0
    ].node.mac_address_ble = ADDRESS
    other = MockConfigEntry(
        domain=DOMAIN,
        unique_id="other-user",
        data={"username": "other-user", "password": "other-password"},
    )
    other.add_to_hass(hass)
    other.runtime_data = entry.runtime_data
    controller.reset_mock()
    # 2. Accept discovery with no unique account context.
    menu = await start_account_selection(hass, discovery)
    # 3. Keep the manual account path and avoid all discovery-time traffic.
    assert menu["step_id"] == "ble_account"
    controller.retrieve_linked_stove_infos.assert_not_awaited()
    ble_flow.identify.assert_not_awaited()
    hass.config_entries.flow.async_abort(menu["flow_id"])


@pytest.mark.parametrize("stage", ["confirm", "prepare", "review"])
@pytest.mark.parametrize("change", ["credentials", "mapping", "runtime"])
async def test_matched_account_context_must_remain_current_before_saving(
    hass, entry, coordinator, controller, discovery, ble_flow, stage, change
):
    """Stale cached recognition must stop safely rather than link a different account or stove."""
    # 1. A unique existing match is waiting at a user-controlled stage.
    node = controller.retrieve_linked_stove_infos.return_value[0].node
    node.mac_address_ble = ADDRESS
    form = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "bluetooth"}, data=discovery
    )
    if stage != "confirm":
        form = await hass.config_entries.flow.async_configure(form["flow_id"], {})
    if stage == "review":
        form = await identify_and_continue(hass, form)
    # 2. Its account or cached address ownership changes while the screen is open.
    if change == "credentials":
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, "password": "changed"}
        )
    elif change == "mapping":
        node.mac_address_ble = "11:22:33:44:55:66"
    else:
        del entry.runtime_data
    refused = await hass.config_entries.flow.async_configure(form["flow_id"], {})
    # 3. No account is relinked and nothing is persisted from stale context.
    assert refused["reason"] == "ble_match_changed"
    assert CONF_BLE_ASSOCIATIONS not in entry.data
    if stage != "review":
        ble_flow.identify.assert_not_awaited()


@pytest.mark.parametrize(
    "change", ["removed_stove", "changed_address", "account_removed"]
)
async def test_matched_confirmation_revalidates_current_cloud_membership(
    hass, entry, coordinator, controller, discovery, ble_flow, change
):
    """Cached recognition alone cannot authorize an association after the stove or account disappears."""
    # 1. Discovery recognizes cached Cloud metadata without making a request.
    node = controller.retrieve_linked_stove_infos.return_value[0].node
    node.mac_address_ble = ADDRESS
    form = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "bluetooth"}, data=discovery
    )
    # 2. Current account metadata no longer confirms that mapping when the user accepts.
    if change == "account_removed":
        await hass.config_entries.async_remove(entry.entry_id)
    else:
        current_infos = deepcopy(controller.retrieve_linked_stove_infos.return_value)
        if change == "removed_stove":
            current_infos[0].node.unique_code = "DIFFERENT-STOVE"
        else:
            current_infos[0].node.mac_address_ble = "11:22:33:44:55:66"
        controller.retrieve_linked_stove_infos.return_value = current_infos
    refused = await hass.config_entries.flow.async_configure(form["flow_id"], {})
    # 3. Explain that recognition expired, without connecting or storing an association.
    assert refused["reason"] == "ble_match_changed"
    assert CONF_BLE_ASSOCIATIONS not in entry.data
    ble_flow.identify.assert_not_awaited()


async def test_matched_confirmation_can_retry_cloud_validation(
    hass, entry, coordinator, controller, discovery, ble_flow
):
    """A temporary Cloud failure should not send a recognized stove back through account linking."""
    # 1. A known stove has a saved account, but its next account validation fails.
    controller.retrieve_linked_stove_infos.return_value[
        0
    ].node.mac_address_ble = ADDRESS
    form = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "bluetooth"}, data=discovery
    )
    controller.retrieve_linked_stove_infos.side_effect = MaestroConnectionException(
        "offline"
    )
    # 2. Confirm and retry after connectivity returns.
    failed = await hass.config_entries.flow.async_configure(form["flow_id"], {})
    assert failed["step_id"] == "bluetooth_existing_confirm"
    assert failed["errors"] == {"base": "ble_cannot_connect"}
    controller.retrieve_linked_stove_infos.side_effect = None
    prepare = await hass.config_entries.flow.async_configure(form["flow_id"], {})
    # 3. Continue directly to pairing, still without saving or starting BLE.
    assert prepare["step_id"] == "ble_pairing_prepare"
    assert CONF_BLE_ASSOCIATIONS not in entry.data
    ble_flow.identify.assert_not_awaited()
    hass.config_entries.flow.async_abort(form["flow_id"])


async def test_new_stove_requires_cloud_before_ble_and_final_confirmation(
    hass, discovery, ble_flow
):
    """Create one Cloud account only after model/identity validation and explicit association confirmation."""
    # 1. Discovery has no account; complete Cloud onboarding before any connection.
    prepare = await prepare_pairing(hass, discovery)
    assert prepare["step_id"] == "ble_pairing_prepare"
    assert prepare["description_placeholders"] == {
        "name": "Living Room",
        "account": "new-user",
        "address": ADDRESS,
    }
    ble_flow.controller.retrieve_linked_stove_infos.assert_awaited_once()
    ble_flow.identify.assert_not_awaited()
    assert hass.config_entries.async_entries(DOMAIN) == []
    # 2. Read identity, disconnect, then stop on the final review screen.
    review = await identify_and_continue(hass, prepare)
    assert review["step_id"] == "ble_review"
    assert hass.config_entries.async_entries(DOMAIN) == []
    ble_flow.lookup.assert_called_once_with(hass, ADDRESS, connectable=True)
    ble_flow.identify.assert_awaited_once()
    # 3. Save an ordinary account entry plus association, not a second stove entry or BLE runtime.
    created = await hass.config_entries.flow.async_configure(review["flow_id"], {})
    await hass.async_block_till_done()
    assert created["type"] is FlowResultType.CREATE_ENTRY
    assert created["title"] == "new-user"
    assert created["result"].unique_id == "new-user"
    assert created["data"] == {
        "username": "new-user",
        "password": "new-password",
        CONF_BLE_ASSOCIATIONS: {
            SERIAL: {
                "address": ADDRESS,
                "serial_number": SERIAL,
                "model_id": "model-1",
                "sensor_set_type_id": "sensors-1",
                CONF_CONNECTION_PREFERENCE: "cloud_only",
            },
        },
    }
    assert len(hass.config_entries.async_entries(DOMAIN)) == 1


async def test_existing_account_keeps_identity_credentials_options_and_other_associations(
    hass, entry, discovery, ble_flow
):
    """Pairing must preserve other account edits made while its confirmation screen was open."""
    # 1. The account already has custom settings and another stove association.
    other = {"OTHER": {"address": "11:22:33:44:55:66"}}
    hass.config_entries.async_update_entry(
        entry,
        title="Family account",
        data={**entry.data, CONF_BLE_ASSOCIATIONS: other, "unrelated": "keep"},
        options={"existing": 42},
    )
    before = deepcopy(dict(entry.data))
    with patch.object(
        hass.config_entries, "async_reload", new_callable=AsyncMock
    ) as reload:
        # 2. Select this account and inspect the final review before saving.
        prepare = await prepare_pairing(hass, discovery, entry=entry)
        review = await identify_and_continue(hass, prepare)
        assert entry.data == before
        concurrent_key = DiscoveryKey(
            domain="bluetooth", key="11:22:33:44:55:66", version=1
        )
        current_data = deepcopy(dict(entry.data))
        current_data[CONF_BLE_ASSOCIATIONS]["OTHER"][CONF_CONNECTION_PREFERENCE] = (
            "ble_only"
        )
        current_data["stove_metadata"] = {"OTHER": {"name": "New stove name"}}
        hass.config_entries.async_update_entry(
            entry,
            data=current_data,
            options={"existing": 42, "concurrent": "keep"},
            discovery_keys={"bluetooth": (concurrent_key,)},
        )
        result = await hass.config_entries.flow.async_configure(review["flow_id"], {})
        await hass.async_block_till_done()
    # 3. Only this stove's association changed; there is still one account and no runtime takeover.
    assert result["reason"] == "ble_associated"
    assert hass.config_entries.async_entries(DOMAIN) == [entry]
    assert entry.unique_id == "test-user"
    assert entry.title == "Family account"
    assert entry.options == {"existing": 42, "concurrent": "keep"}
    assert entry.data["password"] == "test-password"
    assert entry.data["unrelated"] == "keep"
    assert entry.data[CONF_BLE_ASSOCIATIONS]["OTHER"] == {
        **other["OTHER"],
        CONF_CONNECTION_PREFERENCE: "ble_only",
    }
    assert entry.data["stove_metadata"] == current_data["stove_metadata"]
    assert concurrent_key in entry.discovery_keys["bluetooth"]
    assert entry.data[CONF_BLE_ASSOCIATIONS][SERIAL]["serial_number"] == SERIAL
    assert entry.data[CONF_BLE_ASSOCIATIONS][SERIAL][CONF_CONNECTION_PREFERENCE] == (
        "cloud_only"
    )
    reload.assert_not_awaited()


@pytest.mark.parametrize("stage", ["cloud", "prepare", "preference", "review"])
async def test_cancelling_a_form_never_saves_partial_accounts(
    hass, discovery, ble_flow, stage
):
    """Closing onboarding before its final confirmation must leave no partial account or association."""
    # 1. Stop at an account, pairing, connection-choice or review form.
    if stage == "cloud":
        form = await start_account_form(hass, discovery)
    else:
        form = await prepare_pairing(hass, discovery)
        if stage in ("preference", "review"):
            form = await identify_and_continue(
                hass, form, preference=None if stage == "preference" else "ble_only"
            )
    # 2. The user closes the dialog.
    hass.config_entries.flow.async_abort(form["flow_id"])
    await hass.async_block_till_done()
    # 3. No account entry or association was created.
    assert hass.config_entries.async_entries(DOMAIN) == []
    assert hass.config_entries.flow.async_progress() == []


async def test_cancelling_identification_cancels_the_progress_task(
    hass, discovery, ble_flow
):
    """Closing the connection progress screen must cancel its temporary BLE operation."""
    # 1. Identity reading is waiting on hardware.
    started = asyncio.Event()
    stopped = asyncio.Event()

    async def identify(device, *, client):
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            stopped.set()

    ble_flow.identify.side_effect = identify
    prepare = await prepare_pairing(hass, discovery)
    progress = await hass.config_entries.flow.async_configure(prepare["flow_id"], {})
    await started.wait()
    # 2. Abort through HA's real flow manager, not by cancelling a mock directly.
    hass.config_entries.flow.async_abort(progress["flow_id"])
    await hass.async_block_till_done()
    # 3. Cancellation reached the operation and no partial account survived.
    assert stopped.is_set()
    assert hass.config_entries.async_entries(DOMAIN) == []


@pytest.mark.parametrize(
    ("failure", "error"),
    [
        (BleakError("offline"), "ble_pairing_failed"),
        (TimeoutError(), "ble_pairing_failed"),
        ("WRONG", "ble_stove_mismatch"),
    ],
)
async def test_identity_failures_allow_retry_without_entry_mutation(
    hass, entry, discovery, ble_flow, failure, error
):
    """A failed or wrong-stove connection must not overwrite an account; a corrected retry can proceed."""
    # 1. The selected Cloud stove and the first BLE identity do not validate.
    if isinstance(failure, Exception):
        ble_flow.identify.side_effect = failure
    else:
        ble_flow.identify.return_value = failure
    original = deepcopy(dict(entry.data))
    prepare = await prepare_pairing(hass, discovery, entry=entry)
    # 2. Explain the problem on the preparation screen without committing anything.
    failed = await identify_and_continue(hass, prepare)
    assert failed["step_id"] == "ble_pairing_prepare"
    assert failed["errors"] == {"base": error}
    assert entry.data == original
    # 3. A separately requested retry reads identity again and reaches review.
    ble_flow.identify.side_effect = None
    ble_flow.identify.return_value = SERIAL
    review = await identify_and_continue(hass, failed)
    assert review["step_id"] == "ble_review"
    assert entry.data == original
    assert ble_flow.identify.await_count == 2
    hass.config_entries.flow.async_abort(review["flow_id"])


@pytest.mark.parametrize("kind", ["m1", "unknown", "wrong_model", "missing_ids"])
async def test_only_confirmed_m2_metadata_can_reach_bluetooth(
    hass, discovery, ble_flow, model_payload, kind
):
    """Cloud model metadata must establish M2 eligibility before the first Bluetooth connection."""
    # 1. The selected metadata is M1, unknown or associated with a different model.
    if kind == "m1":
        sensor_set = next(iter(M1_BOARD_TYPES))
        ble_flow.controller.retrieve_linked_stove_infos.return_value[
            0
        ].node.sensor_set_type_id = sensor_set
        model_payload["SensorSetTypeId"] = sensor_set
        error = "ble_m1_unsupported"
    elif kind == "unknown":
        model_payload["ModelConfigurations"] = []
        error = "ble_m2_unconfirmed"
    elif kind == "wrong_model":
        model_payload["ModelId"] = "other"
        error = "ble_invalid_metadata"
    else:
        ble_flow.controller.retrieve_linked_stove_infos.return_value[
            0
        ].node.model_id = None
        error = "ble_invalid_metadata"
    ble_flow.controller.get_stove_model_for_stove.return_value = Model(model_payload)
    # 2. Request identification through the ordinary pairing preparation step.
    prepare = await prepare_pairing(hass, discovery)
    failed = await identify_and_continue(hass, prepare)
    # 3. No BLE lookup/connection or partial entry is allowed for unconfirmed eligibility.
    assert failed["errors"] == {"base": error}
    ble_flow.lookup.assert_not_called()
    ble_flow.identify.assert_not_awaited()
    assert hass.config_entries.async_entries(DOMAIN) == []
    hass.config_entries.flow.async_abort(failed["flow_id"])


async def test_unavailable_connectable_adapter_is_a_retryable_error(
    hass, discovery, ble_flow
):
    """A stove heard only by an unavailable adapter must not trigger raw-address scanning."""
    # 1. HA cannot currently supply a connectable device.
    ble_flow.lookup.return_value = None
    prepare = await prepare_pairing(hass, discovery)
    # 2. Attempt the explicitly requested identity check.
    failed = await identify_and_continue(hass, prepare)
    # 3. Ask the user to retry; do not invoke the client with an address.
    assert failed["errors"] == {"base": "ble_not_available"}
    ble_flow.identify.assert_not_awaited()
    hass.config_entries.flow.async_abort(failed["flow_id"])


async def test_nonconnectable_discovery_is_ignored(hass, discovery, ble_flow):
    """An advertisement-only receiver cannot offer pairing that requires a GATT connection."""
    # 1. HA reports a nonconnectable advertisement.
    discovery.connectable = False
    # 2. Deliver it at the discovery entry point.
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "bluetooth"}, data=discovery
    )
    # 3. No onboarding screen, Cloud activity or hardware connection follows.
    assert result["reason"] == "ble_not_connectable"
    ble_flow.controller.assert_not_called()
    ble_flow.identify.assert_not_awaited()


async def test_duplicate_discovery_is_suppressed_during_and_after_association(
    hass, entry, discovery, ble_flow
):
    """Repeated advertisements must neither create concurrent dialogs nor duplicate saved associations."""
    # 1. Discovery is already waiting for confirmation.
    first = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "bluetooth"}, data=discovery
    )
    # 2. A second advertisement cannot start another flow for the same address.
    duplicate = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "bluetooth"}, data=discovery
    )
    assert duplicate["reason"] == "already_in_progress"
    hass.config_entries.flow.async_abort(first["flow_id"])
    # 3. A saved association suppresses future discovery before any account or BLE calls.
    hass.config_entries.async_update_entry(
        entry,
        data={
            **entry.data,
            CONF_BLE_ASSOCIATIONS: {SERIAL: {"address": ADDRESS.lower()}},
        },
    )
    saved = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "bluetooth"}, data=discovery
    )
    assert saved["reason"] == "ble_already_associated"
    ble_flow.identify.assert_not_awaited()
    ble_flow.controller.retrieve_linked_stove_infos.assert_not_awaited()


async def test_same_serial_from_different_addresses_cannot_be_claimed_twice(
    hass, entry, discovery, ble_flow
):
    """Physical identity, not just advertisement address, must prevent concurrent duplicate associations."""
    # 1. One address has already validated this serial and is awaiting final confirmation.
    first = await prepare_pairing(hass, discovery, entry=entry)
    review = await identify_and_continue(hass, first)
    # 2. A distinct address reports the same physical identity.
    second_discovery = SimpleNamespace(
        name="MCZ_EP_other", address="11:22:33:44:55:66", connectable=True
    )
    second = await prepare_pairing(hass, second_discovery, entry=entry)
    refused = await identify_and_continue(hass, second)
    # 3. Only the original flow can claim this stove, and neither has saved it yet.
    assert refused["errors"] == {"base": "ble_in_progress"}
    assert CONF_BLE_ASSOCIATIONS not in entry.data
    hass.config_entries.flow.async_abort(refused["flow_id"])
    hass.config_entries.flow.async_abort(review["flow_id"])


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (MaestroAuthenticationException("bad"), "ble_invalid_auth"),
        (MaestroConnectionException("offline"), "ble_cannot_connect"),
    ],
)
async def test_cloud_login_failure_is_recoverable_before_pairing(
    hass, discovery, ble_flow, error, expected
):
    """Cloud onboarding must explain rejected credentials or outages before Bluetooth is touched."""
    # 1. New-account validation fails without creating an entry.
    ble_flow.controller.retrieve_linked_stove_infos.side_effect = error
    form = await start_account_form(hass, discovery)
    failed = await hass.config_entries.flow.async_configure(
        form["flow_id"], {"username": "new", "password": "bad"}
    )
    assert failed["errors"] == {"base": expected}
    # 2. The user corrects the problem in the same form.
    ble_flow.controller.retrieve_linked_stove_infos.side_effect = None
    recovered = await hass.config_entries.flow.async_configure(
        failed["flow_id"], {"username": "new", "password": "corrected"}
    )
    # 3. Only the stove-selection form follows; pairing is still explicit.
    assert recovered["step_id"] == "ble_stove"
    ble_flow.identify.assert_not_awaited()
    assert hass.config_entries.async_entries(DOMAIN) == []
    hass.config_entries.flow.async_abort(recovered["flow_id"])


@pytest.mark.parametrize("change", ["remove", "password"])
async def test_account_changed_during_confirmation_cannot_be_overwritten(
    hass, entry, discovery, ble_flow, change
):
    """A long-running flow must not resurrect a removed account or overwrite concurrent credential changes."""
    # 1. Identity is verified, but association still awaits user confirmation.
    prepare = await prepare_pairing(hass, discovery, entry=entry)
    review = await identify_and_continue(hass, prepare)
    # 2. The account changes independently before the user saves.
    if change == "remove":
        await hass.config_entries.async_remove(entry.entry_id)
    else:
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, "password": "changed"}
        )
    result = await hass.config_entries.flow.async_configure(review["flow_id"], {})
    # 3. The stale flow cannot mutate the changed or removed account.
    assert result["reason"] == "ble_account_changed"
    if change == "password":
        assert entry.data["password"] == "changed"
        assert CONF_BLE_ASSOCIATIONS not in entry.data


@pytest.mark.parametrize("stage", ["preference", "review"])
async def test_labs_disabled_midflow_prevents_save(hass, discovery, ble_flow, stage):
    """Turning off the experiment must block an already-open flow from storing an association."""
    # 1. Discovery and verification were enabled when this flow began.
    prepare = await prepare_pairing(hass, discovery)
    review = await identify_and_continue(
        hass, prepare, preference=None if stage == "preference" else "ble_only"
    )
    # 2. Disable Labs before final confirmation, without restarting HA.
    await async_update_preview_feature(hass, DOMAIN, PREVIEW_BLE_PAIRING, False)
    await hass.async_block_till_done()
    # 3. No account or association is stored after disabling the gate.
    assert all(
        flow["flow_id"] != review["flow_id"]
        for flow in hass.config_entries.flow.async_progress()
    )
    assert hass.config_entries.async_entries(DOMAIN) == []


@pytest.mark.parametrize("kind", ["empty", "no_node", "duplicate", "parse_error"])
async def test_unusable_cloud_stove_list_never_starts_pairing(
    hass, discovery, ble_flow, kind
):
    """Cloud onboarding requires an unambiguous linked stove list before offering pairing."""
    # 1. The account response has no usable or unique physical stove identity.
    expected = "ble_invalid_metadata"
    if kind == "empty":
        ble_flow.controller.retrieve_linked_stove_infos.return_value = []
        expected = "ble_no_stoves"
    elif kind == "no_node":
        ble_flow.controller.retrieve_linked_stove_infos.return_value[0].node = None
    elif kind == "duplicate":
        infos = ble_flow.controller.retrieve_linked_stove_infos.return_value
        infos.append(deepcopy(infos[0]))
    else:
        ble_flow.controller.retrieve_linked_stove_infos.side_effect = ValueError(
            "bad response"
        )
    form = await start_account_form(hass, discovery)
    # 2. Try to onboard the account normally.
    result = await hass.config_entries.flow.async_configure(
        form["flow_id"], {"username": "new", "password": "password"}
    )
    # 3. Stay on the account form with an explanation and no partial entry.
    assert result["errors"] == {"base": expected}
    ble_flow.identify.assert_not_awaited()
    assert hass.config_entries.async_entries(DOMAIN) == []
    hass.config_entries.flow.async_abort(result["flow_id"])


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (MaestroAuthenticationException("expired"), "ble_invalid_auth"),
        (MaestroConnectionException("offline"), "ble_cannot_connect"),
        (ValueError("broken model"), "ble_invalid_metadata"),
    ],
)
async def test_model_fetch_failure_never_connects_ble(
    hass, discovery, ble_flow, error, expected
):
    """Model validation must finish before temporary BLE identification, including on account/API errors."""
    # 1. Account discovery works, but the model request fails.
    prepare = await prepare_pairing(hass, discovery)
    ble_flow.controller.get_stove_model_for_stove.side_effect = error
    # 2. Run the requested validation progress step.
    result = await identify_and_continue(hass, prepare)
    # 3. Display a retryable failure without touching hardware or storing the account.
    assert result["errors"] == {"base": expected}
    ble_flow.lookup.assert_not_called()
    ble_flow.identify.assert_not_awaited()
    assert hass.config_entries.async_entries(DOMAIN) == []
    hass.config_entries.flow.async_abort(result["flow_id"])


async def test_new_login_cannot_replace_existing_account_credentials(
    hass, entry, discovery, ble_flow
):
    """New-account onboarding must not silently overwrite an account that already owns the username."""
    # 1. A saved account already has its credentials and identity.
    original = deepcopy(dict(entry.data))
    menu = await start_account_selection(hass, discovery)
    form = await hass.config_entries.flow.async_configure(
        menu["flow_id"], {"next_step_id": "ble_cloud"}
    )
    # 2. Try that username with a different password from Bluetooth onboarding.
    failed = await hass.config_entries.flow.async_configure(
        form["flow_id"], {"username": "test-user", "password": "different"}
    )
    # 3. Direct the user to the existing account instead of changing credentials or duplicating it.
    assert failed["errors"] == {"base": "ble_account_exists"}
    assert entry.data == original
    ble_flow.controller.retrieve_linked_stove_infos.assert_not_awaited()
    hass.config_entries.flow.async_abort(failed["flow_id"])


async def test_stove_registered_to_another_account_is_not_duplicated(
    hass, entry, discovery, ble_flow
):
    """A second Cloud account sharing a physical stove must not create another stove through BLE setup."""
    # 1. The existing account already owns this physical device in HA.
    dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={(DOMAIN, SERIAL)}
    )
    menu = await start_account_selection(hass, discovery)
    form = await hass.config_entries.flow.async_configure(
        menu["flow_id"], {"next_step_id": "ble_cloud"}
    )
    stoves = await hass.config_entries.flow.async_configure(
        form["flow_id"], {"username": "another-account", "password": "different"}
    )
    # 2. The new account claims the same stove.
    refused = await hass.config_entries.flow.async_configure(
        stoves["flow_id"], {"stove": SERIAL}
    )
    # 3. Stop before identity connection or entry creation, preserving existing ownership.
    assert refused["reason"] == "ble_stove_configured"
    assert hass.config_entries.async_entries(DOMAIN) == [entry]
    ble_flow.identify.assert_not_awaited()


async def test_associated_serial_is_rejected_before_connection(
    hass, entry, discovery, ble_flow
):
    """A different advertisement address must not bypass a saved physical-serial association."""
    # 1. The stove is associated under a different address.
    hass.config_entries.async_update_entry(
        entry,
        data={
            **entry.data,
            CONF_BLE_ASSOCIATIONS: {SERIAL: {"address": "11:22:33:44:55:66"}},
        },
    )
    # 2. Select the same stove while configuring a newly discovered address.
    refused = await prepare_pairing(hass, discovery, entry=entry)
    # 3. Reject the duplicate physical stove before another BLE connection.
    assert refused["reason"] == "ble_already_associated"
    ble_flow.identify.assert_not_awaited()


async def test_concurrent_cloud_account_creation_cannot_be_overwritten(
    hass, discovery, ble_flow
):
    """A completed flow for the same account must win without a stale Bluetooth flow replacing it."""
    # 1. This new-account flow has verified BLE but has not saved anything.
    prepare = await prepare_pairing(hass, discovery)
    review = await identify_and_continue(hass, prepare)
    # 2. A normal Cloud flow creates the account before this review is submitted.
    existing = MockConfigEntry(
        domain=DOMAIN,
        unique_id="new-user",
        data={"username": "new-user", "password": "other-flow-password"},
    )
    existing.add_to_hass(hass)
    refused = await hass.config_entries.flow.async_configure(review["flow_id"], {})
    # 3. Existing credentials survive unchanged, without a partial association.
    assert refused["reason"] == "already_configured"
    assert hass.config_entries.async_entries(DOMAIN) == [existing]
    assert existing.data["password"] == "other-flow-password"
    assert CONF_BLE_ASSOCIATIONS not in existing.data


async def test_other_account_registering_stove_during_review_wins(
    hass, entry, discovery, ble_flow
):
    """Recheck physical-device ownership at save time so a concurrent account cannot be duplicated."""
    # 1. A new account has verified the serial but has not saved its association.
    prepare = await prepare_pairing(hass, discovery)
    review = await identify_and_continue(hass, prepare)
    # 2. Another account completes setup for the same stove while review is open.
    dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={(DOMAIN, SERIAL)}
    )
    refused = await hass.config_entries.flow.async_configure(review["flow_id"], {})
    # 3. Preserve the completed account and decline the stale association without creating another entry.
    assert refused["reason"] == "ble_stove_configured"
    assert hass.config_entries.async_entries(DOMAIN) == [entry]
    assert CONF_BLE_ASSOCIATIONS not in entry.data


async def test_cloud_reauthentication_preserves_ble_association(hass, entry, ble_flow):
    """Changing the Cloud password must preserve saved BLE identity without starting a BLE connection."""
    # 1. An existing account has an association whose data must survive credential recovery.
    associations = {SERIAL: {"address": ADDRESS, "serial_number": SERIAL}}
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, CONF_BLE_ASSOCIATIONS: associations}
    )
    # 2. Complete Home Assistant's ordinary Cloud reauthentication flow.
    form = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": "reauth", "entry_id": entry.entry_id},
        data=entry.data,
    )
    recovered = await hass.config_entries.flow.async_configure(
        form["flow_id"], {"password": "replacement"}
    )
    await hass.async_block_till_done()
    # 3. Only the password changes; no BLE activity or extra account accompanies the reload.
    assert recovered["reason"] == "reauth_successful"
    assert entry.data["password"] == "replacement"
    assert entry.data[CONF_BLE_ASSOCIATIONS] == associations
    assert hass.config_entries.async_entries(DOMAIN) == [entry]
    ble_flow.identify.assert_not_awaited()


@pytest.mark.parametrize("preference", [None, "cloud_only"])
async def test_saved_association_does_not_start_ble_during_setup_reload_or_unload(
    hass, entry, controller, enabled_ble_preview, preference
):
    """Legacy pairings and explicit Cloud-only choices must not start experimental BLE."""
    # 1. A saved pairing either predates preferences or explicitly requests Cloud only.
    association = {
        "address": ADDRESS,
        "serial_number": SERIAL,
        "model_id": "model-1",
        "sensor_set_type_id": "sensors-1",
    }
    if preference is not None:
        association[CONF_CONNECTION_PREFERENCE] = preference
    hass.config_entries.async_update_entry(
        entry,
        data={
            **entry.data,
            CONF_BLE_ASSOCIATIONS: {SERIAL: association},
        },
    )
    with (
        patch(
            "custom_components.maestro_mcz.MaestroController", return_value=controller
        ),
        patch("custom_components.maestro_mcz._has_mocked_folder", return_value=None),
        patch(f"{FLOW}.async_identify_stove") as identify,
        patch(
            "custom_components.maestro_mcz.maestro.ble.controller.controller.MczBleClient"
        ) as client,
    ):
        # 2. Run actual Cloud setup, reload and unload, not a replaced setup function.
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
        registry = er.async_get(hass)
        diagnostic = registry.async_get_entity_id(
            "binary_sensor", DOMAIN, f"{SERIAL}-BLE_Connection_Status"
        )
        assert diagnostic is not None
        assert hass.states.get(diagnostic).state == "off"
        saved_data = dict(entry.data)
        await async_update_preview_feature(hass, DOMAIN, PREVIEW_BLE_PAIRING, False)
        await hass.async_block_till_done()
        assert dict(entry.data) == saved_data
        assert hass.states.get(diagnostic).state == "off"
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert (
            registry.async_get_entity_id(
                "binary_sensor", DOMAIN, f"{SERIAL}-BLE_Connection_Status"
            )
            == diagnostic
        )
        assert hass.states.get(diagnostic).state == "off"
        assert await hass.config_entries.async_unload(entry.entry_id)
    # 3. Cloud remains active; no temporary hardware or Bluetooth adapter setup began.
    controller.get_stove_state_for_stove.assert_awaited()
    identify.assert_not_called()
    client.assert_not_called()
    assert "bluetooth_adapters" not in hass.config.components


@pytest.mark.parametrize(
    ("use_existing", "preference"),
    [
        (False, "cloud_only"),
        (False, "cloud_with_ble_failover"),
        (True, "ble_with_cloud_failover"),
        (False, "ble_only"),
    ],
)
async def test_connection_preferences_save_only_with_final_confirmation(
    hass, entry, discovery, ble_flow, use_existing, preference
):
    """Remember every offered choice per stove, never changing an account before final confirmation."""
    # 1. Finish physical identification using a saved or newly entered account.
    before = {
        item.entry_id: deepcopy(dict(item.data))
        for item in hass.config_entries.async_entries(DOMAIN)
    }
    prepared = await prepare_pairing(
        hass, discovery, entry=entry if use_existing else None
    )
    choice = await identify_and_continue(hass, prepared, preference=None)
    assert choice["step_id"] == "ble_connection_preference"
    schema = choice["data_schema"]
    assert schema({})[CONF_CONNECTION_PREFERENCE] == "cloud_only"
    selector = next(iter(schema.schema.values()))
    assert selector.config["mode"] == "list"
    assert not selector.config["multiple"]
    assert selector.config["options"] == [
        "cloud_only",
        "cloud_with_ble_failover",
        "ble_with_cloud_failover",
        "ble_only",
    ]

    # 2. Accept the default or choose another preference, but do not save yet.
    selected = (
        {} if preference == "cloud_only" else {CONF_CONNECTION_PREFERENCE: preference}
    )
    review = await hass.config_entries.flow.async_configure(choice["flow_id"], selected)
    assert review["step_id"] == "ble_review"
    pending_data = {
        item.entry_id: dict(item.data)
        for item in hass.config_entries.async_entries(DOMAIN)
    }
    assert pending_data == before
    saved = await hass.config_entries.flow.async_configure(review["flow_id"], {})
    await hass.async_block_till_done()

    # 3. Only this verified stove gains the preference; account identity stays ordinary.
    if use_existing:
        assert saved["reason"] == "ble_associated"
        account = entry
        assert len(hass.config_entries.async_entries(DOMAIN)) == len(before)
        assert entry.unique_id == "test-user"
        assert entry.data["password"] == "test-password"
    else:
        assert saved["type"] is FlowResultType.CREATE_ENTRY
        assert saved["description"] == "ble_associated"
        account = saved["result"]
        assert account.unique_id == "new-user"
        assert len(hass.config_entries.async_entries(DOMAIN)) == len(before) + 1
        assert dict(entry.data) == before[entry.entry_id]
    assert (
        account.data[CONF_BLE_ASSOCIATIONS][SERIAL][CONF_CONNECTION_PREFERENCE]
        == preference
    )
    ble_flow.identify.assert_awaited_once()


async def test_invalid_preference_can_be_corrected_without_saving(
    hass, entry, discovery, ble_flow
):
    """Reject an unknown choice, allow a correction, and leave the existing account unchanged on cancel."""
    # 1. An existing account reaches the choice screen without changing saved data.
    before = deepcopy(dict(entry.data))
    prepared = await prepare_pairing(hass, discovery, entry=entry)
    choice = await identify_and_continue(hass, prepared, preference=None)

    # 2. HA validates the selector; the corrected choice still needs final confirmation.
    with pytest.raises(InvalidData):
        await hass.config_entries.flow.async_configure(
            choice["flow_id"], {CONF_CONNECTION_PREFERENCE: "unsupported"}
        )
    review = await hass.config_entries.flow.async_configure(
        choice["flow_id"], {CONF_CONNECTION_PREFERENCE: "ble_only"}
    )
    assert review["step_id"] == "ble_review"
    assert dict(entry.data) == before
    hass.config_entries.flow.async_abort(review["flow_id"])
    await hass.async_block_till_done()

    # 3. Cancelling discards the corrected preference and the pending association together.
    assert dict(entry.data) == before
    assert hass.config_entries.async_entries(DOMAIN) == [entry]
    assert hass.config_entries.flow.async_progress() == []


async def test_connection_choice_waits_for_identification_disconnect(
    hass, discovery, ble_flow
):
    """Do not show future connection choices while the temporary identity-check client is still open."""
    # 1. The real identification helper is closing its client after reading the serial.
    closing = asyncio.Event()
    allow_close = asyncio.Event()

    async def disconnect():
        closing.set()
        await allow_close.wait()

    client = SimpleNamespace(
        connect=AsyncMock(),
        disconnect=AsyncMock(side_effect=disconnect),
        owns_connection=False,
    )
    ble_flow.identify.side_effect = async_identify_stove
    with (
        patch(
            f"{FLOW}.MczBleClient",
            return_value=client,
        ),
        patch(
            "custom_components.maestro_mcz.maestro.ble.controller.controller.async_read_serial_number",
            new_callable=AsyncMock,
            return_value=SERIAL,
        ),
    ):
        prepared = await prepare_pairing(hass, discovery)
        progress = await hass.config_entries.flow.async_configure(
            prepared["flow_id"], {}
        )
        await closing.wait()

        # 2. Until disconnect finishes, HA must keep showing identification progress.
        pending = hass.config_entries.flow.async_progress()
        assert pending[0]["step_id"] == "ble_identify"
        allow_close.set()
        await hass.async_block_till_done()
        choice = await hass.config_entries.flow.async_configure(progress["flow_id"])

    # 3. Only after cleanup does the single-choice form appear, with nothing saved.
    assert choice["step_id"] == "ble_connection_preference"
    client.disconnect.assert_awaited_once()
    assert hass.config_entries.async_entries(DOMAIN) == []
    hass.config_entries.flow.async_abort(choice["flow_id"])


async def toggle_labs(client, enabled):
    """Use the same native WebSocket command as the Labs settings page."""
    await client.send_json_auto_id(
        {
            "type": "labs/update",
            "domain": DOMAIN,
            "preview_feature": PREVIEW_BLE_PAIRING,
            "enabled": enabled,
        }
    )
    result = await client.receive_json()
    assert result["success"]


async def test_native_labs_registration_defaults_and_saved_ui_changes(
    hass, hass_ws_client, hass_storage
):
    """Expose the real custom-integration Labs feature, off by default, using HA storage only."""
    # 1. Load the integration with no account, hardware or custom flag state.
    assert await async_setup_component(hass, DOMAIN, {})
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "labs/list"})
    response = await client.receive_json()
    feature = next(
        item
        for item in response["result"]["features"]
        if item["domain"] == DOMAIN and item["preview_feature"] == PREVIEW_BLE_PAIRING
    )
    assert not feature["enabled"]
    assert not feature["is_built_in"]

    # 2. Turn the feature on and off through the native settings command.
    await toggle_labs(client, True)
    await hass.async_block_till_done()
    assert async_is_preview_feature_enabled(hass, DOMAIN, PREVIEW_BLE_PAIRING)
    stored = hass_storage["core.labs"]["data"]["preview_feature_status"]
    assert {"domain": DOMAIN, "preview_feature": PREVIEW_BLE_PAIRING} in stored
    await toggle_labs(client, False)
    await hass.async_block_till_done()

    # 3. HA persists the choice; neither toggle initializes Bluetooth or an account.
    assert not async_is_preview_feature_enabled(hass, DOMAIN, PREVIEW_BLE_PAIRING)
    assert hass_storage["core.labs"]["data"]["preview_feature_status"] == []
    assert "bluetooth" not in hass.config.components
    assert "bluetooth_adapters" not in hass.config.components
    assert hass.config_entries.async_entries(DOMAIN) == []


async def test_labs_restores_opt_in_from_native_storage(hass, enabled_ble_preview):
    """An existing Labs opt-in survives a restart without code changes or a custom setting."""
    # 1. HA Labs has loaded its persisted setting before integration setup.
    assert async_is_preview_feature_enabled(hass, DOMAIN, PREVIEW_BLE_PAIRING)

    # 2. Set up ordinary component services without a Bluetooth manager.
    assert await async_setup_component(hass, DOMAIN, {})

    # 3. The setting remains enabled and does not create a connection.
    assert async_is_preview_feature_enabled(hass, DOMAIN, PREVIEW_BLE_PAIRING)
    assert "bluetooth_adapters" not in hass.config.components


@pytest.mark.parametrize("already_off", [False, True])
async def test_labs_off_resets_all_accounts_without_losing_saved_details(
    hass, entry, enabled_ble_preview, already_off
):
    """Global disable and offline startup must persist defaults even for unloaded accounts."""
    # 1. Two accounts retain pairing, model metadata, credentials and unrelated options.
    other = MockConfigEntry(
        domain=DOMAIN,
        unique_id="other-user",
        data={"username": "other-user", "password": "other-password"},
    )
    other.add_to_hass(hass)
    entries = [entry, other]
    original = []
    for account in entries:
        associations = {
            f"SAMPLE-{index}": {
                "serial_number": f"SAMPLE-{index}",
                "address": f"AA:BB:CC:DD:EE:{index:02X}",
                "model_id": "sample-model",
                "sensor_set_type_id": "sample-sensors",
                CONF_CONNECTION_PREFERENCE: mode.value,
            }
            for index, mode in enumerate(BleConnectionPreference)
        }
        associations["LEGACY"] = {"serial_number": "LEGACY", "address": ADDRESS}
        hass.config_entries.async_update_entry(
            account,
            data={
                **account.data,
                CONF_BLE_ASSOCIATIONS: associations,
                "stove_metadata": {"SAMPLE-3": {"name": "Sample stove"}},
            },
            options={"unrelated": "keep"},
        )
        original.append(deepcopy(dict(account.data)))
    if already_off:
        await async_update_preview_feature(hass, DOMAIN, PREVIEW_BLE_PAIRING, False)

    # 2. Load with Labs already off, or turn it off while the integration is running.
    assert await async_setup_component(hass, DOMAIN, {})
    if not already_off:
        await async_update_preview_feature(hass, DOMAIN, PREVIEW_BLE_PAIRING, False)
    await hass.async_block_till_done()

    # 3. Every explicit mode becomes Cloud only; re-enabling does not restore BLE modes.
    expected = deepcopy(original)
    for data in expected:
        for code, association in data[CONF_BLE_ASSOCIATIONS].items():
            if code != "LEGACY":
                association[CONF_CONNECTION_PREFERENCE] = "cloud_only"
    for account, data in zip(entries, expected, strict=True):
        assert dict(account.data) == data
        assert dict(account.options) == {"unrelated": "keep"}
    await async_update_preview_feature(hass, DOMAIN, PREVIEW_BLE_PAIRING, True)
    await hass.async_block_till_done()
    assert [dict(account.data) for account in entries] == expected
    assert "bluetooth_adapters" not in hass.config.components


async def test_enabling_labs_reconsiders_already_seen_stove_without_connecting(
    hass, hass_ws_client, bluetooth_discovery
):
    """A previously ignored advertisement should appear after opt-in, without another scan or restart."""
    # 1. HA has already seen this stove while the preview was off.
    manager, service_info = bluetooth_discovery
    assert await async_setup_component(hass, DOMAIN, {})
    manager._async_trigger_matching_discovery(service_info)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.config_entries.flow.async_progress() == []
    client = await hass_ws_client(hass)
    with (
        patch(f"{FLOW}.MaestroController") as cloud,
        patch(f"{FLOW}.async_identify_stove") as identify,
        patch(
            "homeassistant.components.bluetooth_adapters.async_setup",
            new_callable=AsyncMock,
        ) as setup_bluetooth,
    ):
        # 2. Enable in Labs; native rediscovery reuses HA's cached advertisement.
        await toggle_labs(client, True)
        await hass.async_block_till_done(wait_background_tasks=True)
        found = hass.config_entries.flow.async_progress()
        assert len(found) == 1
        assert found[0]["step_id"] == "bluetooth_confirm"
        await toggle_labs(client, False)
        await hass.async_block_till_done(wait_background_tasks=True)

    # 3. Opt-out removes the prompt without account, adapter or connection activity.
    assert hass.config_entries.flow.async_progress() == []
    cloud.assert_not_called()
    identify.assert_not_called()
    setup_bluetooth.assert_not_awaited()


@pytest.mark.parametrize("stage", ["connecting", "reading"])
async def test_disabling_labs_cleans_active_identity_check_and_preserves_cloud(
    hass, hass_ws_client, entry, coordinator, discovery, ble_flow, stage
):
    """Opt-out must close the temporary client while preserving Cloud polling and remembered links."""
    # 1. The real identification helper is waiting on a client, not a feature controller.
    started = asyncio.Event()
    associations = {"OTHER": {"address": "11:22:33:44:55:66"}}
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, CONF_BLE_ASSOCIATIONS: associations}
    )
    before_data = dict(entry.data)

    async def wait_for_hardware(*args):
        started.set()
        await asyncio.Event().wait()

    client = SimpleNamespace(
        connect=AsyncMock(
            side_effect=wait_for_hardware if stage == "connecting" else None
        ),
        read_registers=AsyncMock(side_effect=wait_for_hardware),
        disconnect=AsyncMock(),
        owns_connection=False,
    )
    ble_flow.identify.side_effect = async_identify_stove
    ws_client = await hass_ws_client(hass)
    with patch(
        f"{FLOW}.MczBleClient",
        return_value=client,
    ):
        prepared = await prepare_pairing(hass, discovery, entry=entry)
        await hass.config_entries.flow.async_configure(prepared["flow_id"], {})
        await started.wait()

        # 2. Turn the native preview off while connection or serial reading is active.
        await toggle_labs(ws_client, False)
        await hass.async_block_till_done()

    # 3. The helper disconnects, no partial link is saved, and normal Cloud polling continues.
    client.disconnect.assert_awaited_once()
    assert hass.config_entries.flow.async_progress() == []
    assert dict(entry.data) == before_data
    assert entry.data[CONF_BLE_ASSOCIATIONS] == associations
    previous_polls = ble_flow.controller.get_stove_state_for_stove.await_count
    await coordinator.async_refresh()
    assert ble_flow.controller.get_stove_state_for_stove.await_count > previous_polls


@pytest.mark.parametrize("enabled_at_end", [False, True])
async def test_rapid_labs_changes_wait_for_cleanup_before_rediscovery(
    hass, hass_ws_client, bluetooth_discovery, discovery, ble_flow, enabled_at_end
):
    """Rapid toggles must not overlap clients or lose rediscovery when opt-in resumes."""
    # 1. Identification has started, and closing its client takes time.
    reading = asyncio.Event()
    closing = asyncio.Event()
    allow_close = asyncio.Event()

    async def read_registers(*args):
        reading.set()
        await asyncio.Event().wait()

    async def disconnect():
        closing.set()
        await allow_close.wait()

    client = SimpleNamespace(
        connect=AsyncMock(),
        read_registers=AsyncMock(side_effect=read_registers),
        disconnect=AsyncMock(side_effect=disconnect),
        owns_connection=False,
    )
    ble_flow.identify.side_effect = async_identify_stove
    with patch(
        f"{FLOW}.MczBleClient",
        return_value=client,
    ):
        prepared = await prepare_pairing(hass, discovery)
        await hass.config_entries.flow.async_configure(prepared["flow_id"], {})
        await reading.wait()
        assert await async_setup_component(hass, DOMAIN, {})
        ws_client = await hass_ws_client(hass)

        # 2. Change Labs again while the first disable is still closing the client.
        await toggle_labs(ws_client, False)
        await closing.wait()
        await toggle_labs(ws_client, True)
        if not enabled_at_end:
            await toggle_labs(ws_client, False)
        pending = hass.config_entries.flow.async_progress()
        assert len(pending) == 1
        assert pending[0]["flow_id"] == prepared["flow_id"]
        client.connect.assert_awaited_once()
        allow_close.set()
        await hass.async_block_till_done(wait_background_tasks=True)

    # 3. Cleanup happens once; a fresh prompt appears only if Labs is still enabled.
    client.disconnect.assert_awaited_once()
    pending = hass.config_entries.flow.async_progress()
    if enabled_at_end:
        assert len(pending) == 1
        assert pending[0]["flow_id"] != prepared["flow_id"]
        assert pending[0]["step_id"] == "bluetooth_confirm"
        hass.config_entries.flow.async_abort(pending[0]["flow_id"])
    else:
        assert pending == []
    assert hass.config_entries.async_entries(DOMAIN) == []
