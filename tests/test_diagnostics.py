"""Diagnostics stay useful without leaking configured account credentials."""

import json
from copy import deepcopy
from dataclasses import asdict
from datetime import UTC, datetime
from unittest.mock import AsyncMock

import pytest
from homeassistant.components.diagnostics import REDACTED

from custom_components.maestro_mcz.const import (
    CONF_BLE_ASSOCIATIONS,
    CONF_STOVE_METADATA,
)
from custom_components.maestro_mcz.diagnostics import async_get_config_entry_diagnostics
from custom_components.maestro_mcz.maestro.cloud.responses.stove_info import StoveInfo
from custom_components.maestro_mcz.maestro.cloud.stove import CloudStove
from custom_components.maestro_mcz.maestro.features.updates import FirmwareInfo


@pytest.mark.parametrize("success", [True, False])
async def test_firmware_diagnostics_distinguishes_missing_versions_from_failed_checks(
    hass, entry, coordinator, stove, controller, success
):
    """Expose independent firmware evidence without borrowing Status values or fetching data."""
    # 1. One component lacks a candidate; a later failure must retain the capture time.
    captured_at = datetime(2020, 1, 2, 12, tzinfo=UTC)
    provider = stove._cloud_provider
    provider.firmware = {
        "board": FirmwareInfo("2.0", None, None, None, captured_at),
        "panel": FirmwareInfo("2.0", "3.0", None, 4, captured_at),
    }
    provider.firmware_updated_at = captured_at
    provider.firmware_update_success = success
    provider.firmware_attempted_at = captured_at
    provider.firmware_result = "success" if success else "connection_failed"
    provider.firmware_failed_request = None if success else "board_detail"
    provider.firmware_current_groups = ("board", "panel")
    provider.firmware_latest_groups = ("board", "panel")
    controller.supports_firmware_metadata = True
    requests = list(controller.mock_calls)

    # 2. Export only the cached metadata through the ordinary Cloud diagnostics.
    report = await async_get_config_entry_diagnostics(hass, entry)
    firmware = report["devices"]["Living Room"]["cloud"]["firmware"]

    # 3. Missing Board data and acquisition failure remain independently visible.
    assert firmware["last_update_success"] is success
    assert firmware["last_successful_update"] == captured_at.isoformat()
    assert firmware["values"]["board"]["installed_version"] == "2.0"
    assert firmware["values"]["board"]["latest_version"] is None
    assert firmware["values"]["panel"]["latest_version"] == "3.0"
    assert firmware["values"]["panel"]["captured_at"] == captured_at.isoformat()
    assert firmware["components"]["board"]["unavailable_reason"] == (
        None if success else "check_failed"
    )
    assert firmware["components"]["board"]["available"] is success
    assert firmware["components"]["board"]["update_status_unknown_reason"] == (
        "missing_latest_version" if success else "check_failed"
    )
    assert firmware["components"]["panel"]["available"] is success
    assert firmware["last_result"] == ("success" if success else "connection_failed")
    assert firmware["failed_request"] == (None if success else "board_detail")
    assert controller.mock_calls == requests
    json.dumps(report)


async def test_diagnostics_redaction_and_round_trip(
    hass, entry, coordinator, stove, controller
):
    """Make reports useful to helpers without exposing passwords or changing readings."""
    # 1. Give the stove private details that must not appear in a shared report.
    stove.Status.sm_sn = "synthetic-serial"
    stove.Status.ssid_wifi = "synthetic-network"
    stove.Status.pwd_wifi = "synthetic-wifi-password"
    stove.Status.mac_wifi = "AA:BB:CC:DD:EE:FF"
    original_status = asdict(stove.Status)
    original_requests = list(controller.mock_calls)

    # 2. Ask Home Assistant to produce a report suitable for sharing.
    report = await async_get_config_entry_diagnostics(hass, entry)
    device = report["devices"]["Living Room"]
    cloud = device["cloud"]

    # 3. Private details are hidden, but useful readings are still included.
    assert report["schema_version"] == 1
    assert report["configuration"]["entry"] == {
        "username": REDACTED,
        "password": REDACTED,
    }
    assert device["identity"]["unique_code"] == REDACTED
    for key in ("sm_sn", "ssid_wifi", "pwd_wifi", "mac_wifi"):
        assert cloud["Status"][key] == REDACTED
    assert cloud["State"]["temp_amb_install"] == 20.5
    assert cloud["firmware"]["last_update_success"] is False
    assert cloud["firmware"]["values"] is None
    assert cloud["firmware"]["last_successful_update"] is None
    assert cloud["firmware"]["last_attempt"] is None
    assert cloud["firmware"]["last_result"] is None
    assert device["model"]["definition"]["model_name"] == "Synthetic Air Stove"
    assert list(device) == ["identity", "model", "connection", "cloud", "ble"]
    assert "Model" not in cloud
    assert "coordinator.stove_data" not in device
    assert device["ble"]["snapshot"] is None
    assert set(device["connection"]["provisional_rules"]) == {
        "cloud_staleness",
        "cloud_recovery",
    }

    # 4. Making the report must not alter the stove or break JSON export.
    assert asdict(stove.Status) == original_status
    assert controller.mock_calls == original_requests
    json.dumps(report)


@pytest.mark.parametrize("missing", ["State", "Status", "Model"])
async def test_diagnostics_preserves_missing_cloud_observations(
    hass, entry, coordinator, stove, controller, missing
):
    """A startup report must describe missing data without inventing replies or making requests."""
    # 1. One response has not arrived, while the other cached replies are unchanged.
    original_state = asdict(stove.State)
    original_status = asdict(stove.Status)
    if missing == "Model":
        stove._model = None
    else:
        setattr(stove._cloud_provider, f"_{missing.lower()}", None)
    controller.do_ping_for_stove = AsyncMock(side_effect=AssertionError("No requests"))

    # 2. Export only what this startup has actually collected.
    report = await async_get_config_entry_diagnostics(hass, entry)
    device = report["devices"]["Living Room"]

    # 3. Missing observations remain null; an export never refreshes the stove.
    if missing == "Model":
        assert device["model"]["definition"] is None
        assert device["model"]["source"] is None
    else:
        assert device["cloud"][missing] is None
    if missing != "State":
        assert device["cloud"]["State"] == original_state
    if missing != "Status":
        expected_status = deepcopy(original_status)
        for field in ("sm_sn", "ssid_wifi", "pwd_wifi", "mac_wifi"):
            if expected_status[field] is not None:
                expected_status[field] = REDACTED
        assert device["cloud"]["Status"] == expected_status
    controller.do_ping_for_stove.assert_not_awaited()


async def test_diagnostics_hides_saved_pairing_identifiers(
    hass, entry, coordinator, stove
):
    """Nesting configuration must not reveal physical identities or Bluetooth addresses."""
    # 1. Saved pairing and membership contain identifiers, not public report metadata.
    hass.config_entries.async_update_entry(
        entry,
        data={
            **entry.data,
            CONF_BLE_ASSOCIATIONS: {
                stove.UniqueCode: {
                    "address": "11:22:33:44:55:66",
                    "serial_number": "private-paired-serial",
                }
            },
            CONF_STOVE_METADATA: {"private-membership": {}},
        },
    )

    # 2. Export the same entry without modifying its saved pairing.
    report = await async_get_config_entry_diagnostics(hass, entry)
    serialized = json.dumps(report)

    # 3. No new nested path leaks those identifiers.
    assert "11:22:33:44:55:66" not in serialized
    assert "private-paired-serial" not in serialized
    assert "private-membership" not in serialized
    assert report["configuration"]["entry"][CONF_BLE_ASSOCIATIONS] == REDACTED
    assert CONF_BLE_ASSOCIATIONS in entry.data


async def test_diagnostics_keeps_two_stoves_with_the_same_display_name(
    hass, entry, coordinator, stove, controller, stove_info_payload
):
    """Display names are not identities, so identical labels must not erase a stove's report."""
    # 1. Two distinct physical stoves have the same user-chosen name.
    second_info = deepcopy(stove_info_payload)
    second_info["Node"].update(Id="device-2", UniqueCode="SERIAL-002")
    second_stove = CloudStove(controller, StoveInfo(second_info))
    await second_stove.async_init()
    await second_stove.refresh()
    coordinator._account._stoves[second_stove.UniqueCode] = second_stove
    coordinator.reconcile_features()

    # 2. Download their shared account report.
    report = await async_get_config_entry_diagnostics(hass, entry)
    devices = report["devices"]

    # 3. Both original names and both Cloud reply sets survive under distinct labels.
    assert list(devices) == ["Living Room", "Living Room (2)"]
    assert devices["Living Room"]["identity"]["name"] == stove.Name
    assert devices["Living Room (2)"]["identity"]["name"] == second_stove.Name
    assert devices["Living Room"]["cloud"]["device_id"] == "device-1"
    assert devices["Living Room (2)"]["cloud"]["device_id"] == "device-2"


async def test_diagnostics_handles_unattached_optional_connection_views(
    hass, entry, coordinator
):
    """Missing local connection sources must not erase raw Cloud data or crash a report."""
    # 1. This physical stove has cached replies but no attached connection views.
    stove = coordinator.stoves["SERIAL-001"]
    stove.cloud = None
    stove.ble = None

    # 2. Export without inventing a connection assessment.
    report = await async_get_config_entry_diagnostics(hass, entry)
    device = report["devices"]["Living Room"]

    # 3. Source absence stays distinct from the original Cloud reply.
    assert device["connection"]["active_transport"] is None
    assert device["cloud"]["connection"]["configured"] is False
    assert device["cloud"]["connection"]["service_connected"] is None
    assert device["cloud"]["connection"]["stove_connected"] is None
    assert device["cloud"]["State"]["temp_amb_install"] == 20.5
    assert device["ble"]["connection"]["configured"] is False
