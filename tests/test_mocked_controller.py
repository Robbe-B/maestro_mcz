"""Check mocked Cloud responses loaded from saved diagnostics."""

import json
import os
from contextlib import contextmanager
from dataclasses import asdict
from datetime import date
from pathlib import Path
from threading import get_ident
from unittest.mock import Mock, patch

import pytest
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from custom_components.maestro_mcz.const import DOMAIN
from custom_components.maestro_mcz.maestro import MaestroStove
from custom_components.maestro_mcz.maestro.cloud.controller.controller import (
    MaestroConnectionException,
)
from custom_components.maestro_mcz.maestro.cloud.controller.mocked_controller import (
    MockedController,
    _load_mocked_file,
)
from custom_components.maestro_mcz.maestro.diagnostics_formats import (
    parse_diagnostics_file,
)


@pytest.fixture
def mocked(tmp_path):
    """Start a mocked controller with an empty folder, not a real cloud account."""
    mocked_controller = MockedController(str(tmp_path))
    return mocked_controller


@pytest.fixture
def versioned_report(stove):
    """Keep raw Cloud replies separate from shared identity and saved model details."""
    return {
        "schema_version": 1,
        "captured_at": "2026-12-04T12:00:00+00:00",
        "configuration": {"entry": {}, "options": {}},
        "devices": {
            "Living Room": {
                "identity": {
                    "name": stove.Name,
                    "unique_code": "**REDACTED**",
                    "serial_number": "**REDACTED**",
                    "model_name": stove.Model.model_name,
                },
                "model": {
                    "model_id": stove.ModelId,
                    "sensor_set_type_id": stove.SensorSetTypeId,
                    "source": "cloud",
                    "fetched_at": None,
                    "definition": asdict(stove.Model),
                    "deferred_features": {},
                },
                "connection": {"active_transport": "cloud"},
                "cloud": {
                    "device_id": stove.Id,
                    "connection": {"configured": True, "connected": False},
                    "State": asdict(stove.State),
                    "Status": asdict(stove.Status),
                    "consumption": None,
                    "counters": None,
                },
                "ble": {"connection": {}, "snapshot": {}},
            }
        },
    }


async def test_mocked_does_not_claim_current_cloud_membership(mocked):
    """Reject authoritative cloud checks instead of treating saved reports as a current account list."""
    # 1. Saved reports are local snapshots, not proof that a stove was unlinked.
    with (
        patch.object(mocked, "get_mocked_files") as read_reports,
        pytest.raises(MaestroConnectionException, match="current cloud"),
    ):
        # 2. A destructive decision asks for a complete current account list.
        await mocked.retrieve_linked_stove_infos(require_unique_codes=True)

    # 3. Refuse the check before reading or changing the cached mocked stoves.
    read_reports.assert_not_called()


@pytest.mark.parametrize("report_format", ["legacy", "versioned", "versioned-wrapped"])
@pytest.mark.parametrize(
    "consumption,expected_value,firmware,expected_firmware",
    [
        ({"value": 12.5}, 12.5, 2, "2"),
        ({"value": 0}, 0, 0, "0"),
        ({"value": None}, None, "01.02.003", "01.02.003"),
        (None, None, None, None),
    ],
    ids=["recorded", "zero", "no-reading", "older-report"],
)
async def test_diagnostics_mocked_round_trip(
    hass,
    entry,
    mocked,
    tmp_path,
    stove,
    consumption,
    expected_value,
    firmware,
    expected_firmware,
    report_format,
    versioned_report,
):
    """Read old and new diagnostics formats without needing the owner's physical stove."""
    # 1. Save an example stove report and a directory that should be ignored.
    saved_consumption = (
        consumption
        | {
            "last_update_success": True,
            "consumption_date": "2026-11-12",
            "last_successful_update": "2026-11-13T00:00:00+00:00",
        }
        if consumption is not None
        else None
    )
    payload = {
        "data": {
            "config_entry_data": {},
            "options": {},
            "devices": {
                "Living Room": {
                    "coordinator.stove_data": {
                        "Id": stove.Id,
                        "Name": stove.Name,
                        "ModelId": stove.ModelId,
                        "SensorSetTypeId": stove.SensorSetTypeId,
                        "UniqueCode": "**REDACTED**",
                        "Model": asdict(stove.Model),
                        "State": asdict(stove.State),
                        "Status": asdict(stove.Status) | {"sm_vs_app": firmware},
                    },
                }
            },
        }
    }
    if saved_consumption is not None:
        payload["data"]["devices"]["Living Room"]["consumption"] = saved_consumption
    saved_counters = {
        "values": {"num_acc": 0, "cont_tot_t_lavoro": 1234, "ore_prox_manut": None},
        "last_update_success": True,
        "last_successful_update": "2026-11-13T00:00:00+00:00",
    }
    payload["data"]["devices"]["Living Room"]["counters"] = saved_counters
    if report_format != "legacy":
        saved_cloud = versioned_report["devices"]["Living Room"]["cloud"]
        saved_cloud["Status"]["sm_vs_app"] = firmware
        saved_cloud["consumption"] = saved_consumption
        saved_cloud["counters"] = saved_counters
        payload = (
            {"data": versioned_report}
            if report_format == "versioned-wrapped"
            else versioned_report
        )
    report_file = tmp_path / "synthetic.json"
    report_file.write_text(json.dumps(payload), encoding="utf-8")
    (tmp_path / "ignored_directory").mkdir()
    # 2. Mocked finds one report and reconstructs the stove it describes.
    report_files = await mocked.get_mocked_files()
    assert len(report_files) == 1
    discovered_stoves = await mocked.retrieve_linked_stove_infos()
    assert len(discovered_stoves) == 1
    mocked_stove = discovered_stoves[0]
    assert mocked_stove.node.unique_code == "Living Room_device-1_model-1"
    assert mocked.is_authenticated
    imported_report = _load_mocked_file(str(report_file))
    imported_device = imported_report["data"]["devices"]["Living Room"]
    assert imported_device.get("consumption") == saved_consumption
    assert imported_device["counters"] == saved_counters
    # 3. Mockeded readings match the report; an unknown stove has no readings.
    mocked_model = await mocked.get_stove_model_for_stove("model-1", "Living Room")
    mocked_state = await mocked.get_stove_state_for_stove("device-1", "Living Room")
    mocked_status = await mocked.get_stove_status_for_stove("device-1", "Living Room")
    assert asdict(mocked_model) == asdict(stove.Model)
    assert asdict(mocked_state) == asdict(stove.State)
    assert mocked_status.sm_sn == mocked_stove.node.unique_code
    assert mocked_status.sm_vs_app == expected_firmware
    assert asdict(mocked_status) == asdict(stove.Status) | {
        "sm_sn": mocked_stove.node.unique_code,
        "sm_vs_app": expected_firmware,
    }
    missing_model = await mocked.get_stove_model_for_stove("missing", "unknown")
    missing_state = await mocked.get_stove_state_for_stove("missing", "unknown")
    missing_status = await mocked.get_stove_status_for_stove("missing", "unknown")
    assert missing_model is None
    assert missing_state is None
    assert missing_status is None
    requested_day = date(2026, 11, 12)
    mocked_consumption = await mocked.get_consumption_for_stove(
        mocked_stove.node.unique_code, requested_day
    )
    unknown_consumption = await mocked.get_consumption_for_stove(
        "missing", requested_day
    )
    assert mocked_consumption.consumption_for_date(requested_day) == expected_value
    assert unknown_consumption.days == ()
    mocked_counters = await mocked.get_counters_for_stove("device-1", "Living Room")
    assert mocked_counters.num_acc == 0
    assert mocked_counters.cont_tot_t_lavoro == 1234
    assert mocked_counters.ore_prox_manut is None

    # 4. Commands can exercise callbacks, but the mocked controller sends no requests.
    callback = Mock()
    await mocked.activate_program_with_commands_for_stove(
        "device", "model", "config", "sensors", [], callback
    )
    callback.assert_called_once_with()
    await mocked.activate_program_with_commands_for_stove(
        "device", "model", "config", "sensors", []
    )
    request_result = await mocked.make_request("GET", "https://example.test")
    ping_result = await mocked.do_ping_for_stove("device", "Living Room")
    assert request_result is None
    assert ping_result is None

    # 5. Real platform setup shows the saved value without creating a cloud client.
    hass.config_entries.async_update_entry(
        entry, data=dict(entry.data) | {"MOCKED_FOLDER": str(tmp_path)}
    )
    with (
        patch(
            "custom_components.maestro_mcz.MaestroController",
            side_effect=AssertionError("Mocked must not create a cloud client"),
        ) as live_controller,
        patch("custom_components.maestro_mcz._has_mocked_folder", return_value=None),
    ):
        setup_succeeded = await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
    assert setup_succeeded
    device = dr.async_get(hass).async_get_device_by_identifier(
        (DOMAIN, mocked_stove.node.unique_code), entry.entry_id
    )
    assert device is not None
    expected_display = (
        f"DM2.AIR.{expected_firmware}" if expected_firmware is not None else None
    )
    assert device.sw_version == expected_display
    registry = er.async_get(hass)
    entity_id = registry.async_get_entity_id(
        "sensor", DOMAIN, f"{mocked_stove.node.unique_code}-consumption_yesterday"
    )
    if expected_value is None:
        assert entity_id is None
    else:
        assert hass.states.get(entity_id).state == str(float(expected_value))
    live_controller.assert_not_called()
    await hass.config_entries.async_unload(entry.entry_id)

    # 6. Another mocked controller cannot borrow reports it has not loaded itself.
    separate_mocked = MockedController(str(tmp_path))
    unloaded_state = await separate_mocked.get_stove_state_for_stove(
        "device-1", "Living Room"
    )
    assert unloaded_state is None


@pytest.mark.parametrize(
    ("saved_status", "expected_status"),
    [
        ({"sm_vs_app": 2}, {"sm_vs_app": "2"}),
        ({"sm_vs_app": 0}, {"sm_vs_app": "0"}),
        ({"sm_vs_app": "01.02.003"}, {"sm_vs_app": "01.02.003"}),
        ({"sm_vs_app": None}, {"sm_vs_app": None}),
        ({}, {}),
        ({"sm_vs_app": False}, {"sm_vs_app": False}),
        ({"sm_vs_app": {}}, {"sm_vs_app": {}}),
    ],
)
def test_report_import_normalizes_only_legacy_integer_firmware(
    tmp_path, saved_status, expected_status
):
    """Handle old firmware at file import without changing unrelated or invalid values."""
    # 1. Save a report containing old or current firmware and an unrelated numeric reading.
    status_payload = saved_status | {"mc_vs_app": 3}
    report = {
        "data": {
            "devices": {
                "Living Room": {"coordinator.stove_data": {"Status": status_payload}}
            }
        }
    }
    report_file = tmp_path / "firmware.json"
    saved_contents = json.dumps(report)
    report_file.write_text(saved_contents, encoding="utf-8")

    # 2. Import the file before any typed responses or device metadata are constructed.
    imported_report = _load_mocked_file(str(report_file))
    imported_status = imported_report["data"]["devices"]["Living Room"][
        "coordinator.stove_data"
    ]["Status"]

    # 3. Only exact integer firmware is normalized; the saved report remains untouched.
    assert imported_status == expected_status | {"mc_vs_app": 3}
    assert status_payload == saved_status | {"mc_vs_app": 3}
    assert report_file.read_text(encoding="utf-8") == saved_contents


async def test_invalid_mocked_file_is_reported(mocked, tmp_path, caplog):
    """Report a broken diagnostics file instead of claiming a successful load."""
    # 1. Put unreadable contents in what should be a JSON report.
    (tmp_path / "broken.json").write_text("not json", encoding="utf-8")
    # 2. Mocked reports the problem instead of inventing a stove.
    discovered_stoves = await mocked.retrieve_linked_stove_infos()
    assert discovered_stoves == []
    assert "Mocked controller failed" in caplog.text


@pytest.mark.parametrize(
    ("field", "omit"),
    [
        ("State", False),
        ("State", True),
        ("Status", False),
        ("Status", True),
        ("Model", False),
    ],
)
async def test_versioned_missing_replies_remain_unknown(
    mocked, tmp_path, versioned_report, field, omit
):
    """Keep absent observations unknown instead of fabricating successful Cloud replies."""
    # 1. A legitimate download has not received one of its Cloud replies yet.
    device = versioned_report["devices"]["Living Room"]
    if field == "Model":
        device["model"]["definition"] = None
    elif omit:
        del device["cloud"][field]
    else:
        device["cloud"][field] = None
    report_file = tmp_path / "incomplete.json"
    report_file.write_text(json.dumps(versioned_report), encoding="utf-8")

    # 2. Load available identity, replies, and optional history independently.
    stove_infos = await mocked.retrieve_linked_stove_infos()
    restored_model = await mocked.get_stove_model_for_stove("model-1", "Living Room")
    restored_state = await mocked.get_stove_state_for_stove("device-1", "Living Room")
    restored_status = await mocked.get_stove_status_for_stove("device-1", "Living Room")

    # 3. Missing data stays None while other genuine replies remain accessible.
    assert len(stove_infos) == 1
    assert (restored_model is None) is (field == "Model")
    assert (restored_state is None) is (field == "State")
    assert (restored_status is None) is (field == "Status")


async def test_cloudless_device_is_skipped_without_losing_cloud_replay(
    mocked, tmp_path, versioned_report, caplog
):
    """Explain why a saved-only device cannot replay Cloud without hiding a valid neighbor."""
    # 1. One device has a model and Bluetooth snapshot but no Cloud observations.
    devices = versioned_report["devices"]
    devices["Saved-only device"] = devices["Living Room"] | {"cloud": None}
    report_file = tmp_path / "mixed.json"
    report_file.write_text(json.dumps(versioned_report), encoding="utf-8")

    # 2. Replay only records that actually contain a Cloud snapshot.
    stove_infos = await mocked.retrieve_linked_stove_infos()

    # 3. Keep the genuine Cloud device, never invent a serial or Cloud replies.
    assert len(stove_infos) == 1
    assert stove_infos[0].node.unique_code == "Living Room_device-1_model-1"
    assert "Saved-only device: no Cloud snapshot to replay" in caplog.text


async def test_malformed_consumption_is_rejected(mocked, tmp_path, versioned_report):
    """Reject an invalid saved history instead of inventing a consumption reading."""
    # 1. The device has genuine Cloud replies but its saved history is malformed.
    versioned_report["devices"]["Living Room"]["cloud"]["consumption"] = []
    report_file = tmp_path / "invalid-history.json"
    report_file.write_text(json.dumps(versioned_report), encoding="utf-8")
    stove_infos = await mocked.retrieve_linked_stove_infos()

    # 2. Reading history identifies the invalid type rather than returning a value.
    with pytest.raises(TypeError, match="Consumption diagnostics must be an object"):
        await mocked.get_consumption_for_stove(
            stove_infos[0].node.unique_code, date(2026, 11, 12)
        )


@pytest.mark.parametrize("version", [0, 2, "1", True, None, 1.0])
def test_explicit_unsupported_diagnostics_versions_are_rejected(version):
    """Reject unknown versions rather than guessing that their fields follow an older layout."""
    # 1. An export explicitly declares an unsupported version or version type.
    payload = {"schema_version": version, "devices": {}}

    # 2. The shared input boundary rejects it before any transport reads fields.
    with pytest.raises(ValueError, match="Unsupported diagnostics schema_version"):
        parse_diagnostics_file({"data": payload})


@pytest.mark.parametrize(
    "payload",
    [
        [],
        {"data": []},
        {"devices": []},
        {"devices": {"Living Room": []}},
        {"devices": {"Living Room": {}}},
        {"schema_version": 1, "devices": []},
        {"schema_version": 1, "devices": {"Living Room": []}},
        {"format": "maestro_ble_registers", "version": 1, "devices": {}},
    ],
)
def test_unrecognized_diagnostics_structure_is_rejected(payload):
    """Keep broken downloads and standalone BLE recordings out of Cloud replay."""
    # 1. The input is malformed or belongs to the separate BLE-recording format.
    # 2. Fail at the shared boundary, not later while constructing a Cloud response.
    with pytest.raises((TypeError, ValueError)):
        parse_diagnostics_file(payload)


@pytest.mark.parametrize("field", ["identity", "model", "connection", "cloud", "ble"])
def test_versioned_device_containers_must_be_objects(versioned_report, field):
    """Reject malformed version-one sections rather than searching for legacy aliases."""
    # 1. A declared version-one device contains an invalid section.
    versioned_report["devices"]["Living Room"][field] = []

    # 2. The shared reader names the invalid section before transport replay starts.
    with pytest.raises(TypeError, match=field):
        parse_diagnostics_file(versioned_report)


@pytest.mark.parametrize("field", ["State", "Status", "Model", "Id"])
def test_versioned_cloud_replay_rejects_malformed_raw_fields(
    tmp_path, versioned_report, field
):
    """Reject corrupt raw replies and unusable IDs instead of manufacturing replay data."""
    # 1. The layout is recognized, but a Cloud-specific field cannot be replayed.
    device = versioned_report["devices"]["Living Room"]
    if field == "Model":
        device["model"]["definition"] = []
    elif field == "Id":
        device["cloud"]["device_id"] = None
    else:
        device["cloud"][field] = []
    report_file = tmp_path / "malformed.json"
    report_file.write_text(json.dumps(versioned_report), encoding="utf-8")

    # 2. Cloud's owning input boundary refuses to construct fake typed responses.
    with pytest.raises((TypeError, ValueError)):
        _load_mocked_file(str(report_file))


@pytest.mark.parametrize("valid_report", [True, False], ids=["valid", "broken"])
async def test_report_loading_runs_off_event_loop_and_closes_file(
    mocked, tmp_path, caplog, valid_report
):
    """Keep the mocked controller responsive and close files even when parsing fails."""
    # 1. Save a report and track where it is opened and parsed.
    report_file = tmp_path / "report.json"
    contents = '{"data": {"devices": {}}}' if valid_report else "not json"
    report_file.write_text(contents, encoding="utf-8")
    event_loop_thread = get_ident()
    opened_on = []
    parsed_on = []
    report_handles = []
    original_load = json.load

    @contextmanager
    def tracked_open(file_path):
        opened_on.append(get_ident())
        with open(file_path) as handle:
            report_handles.append(handle)
            yield handle

    def tracked_load(handle):
        parsed_on.append(get_ident())
        return original_load(handle)

    # 2. Mocked reads the report using the normal executor path.
    module = "custom_components.maestro_mcz.maestro.cloud.controller.mocked_controller"
    with (
        patch(f"{module}.open", side_effect=tracked_open, create=True),
        patch(f"{module}.json.load", side_effect=tracked_load),
    ):
        discovered_stoves = await mocked.retrieve_linked_stove_infos()

    # 3. Opening and parsing stay off the event loop, and the file is released.
    assert len(opened_on) == 1
    assert opened_on[0] != event_loop_thread
    assert parsed_on == opened_on
    assert len(report_handles) == 1
    assert report_handles[0].closed
    assert discovered_stoves == []
    assert ("Mocked controller failed" in caplog.text) is not valid_report


async def test_file_discovery_runs_off_event_loop(mocked, tmp_path):
    """Keep the mocked controller responsive while finding and ordering saved reports."""
    # 1. Create two reports and a directory that must not be read as a file.
    older_report = tmp_path / "older.json"
    newer_report = tmp_path / "newer.json"
    older_report.write_text("{}", encoding="utf-8")
    newer_report.write_text("{}", encoding="utf-8")
    ignored_directory = tmp_path / "ignored"
    ignored_directory.mkdir()
    os.utime(older_report, (100, 100))
    os.utime(newer_report, (200, 200))

    event_loop_thread = get_ident()
    list_threads = []
    file_check_threads = []
    sort_threads = []
    original_listdir = os.listdir
    original_is_file = Path.is_file
    original_getmtime = os.path.getmtime

    def tracked_listdir(folder):
        list_threads.append(get_ident())
        return original_listdir(folder)

    def tracked_is_file(path):
        file_check_threads.append(get_ident())
        return original_is_file(path)

    def tracked_getmtime(path):
        sort_threads.append(get_ident())
        return original_getmtime(path)

    module = "custom_components.maestro_mcz.maestro.cloud.controller.mocked_controller"
    with (
        patch(f"{module}.os.listdir", side_effect=tracked_listdir),
        patch(f"{module}.Path.is_file", autospec=True, side_effect=tracked_is_file),
        patch(f"{module}.os.path.getmtime", side_effect=tracked_getmtime),
    ):
        # 2. Discover reports using the normal mocked path.
        report_files = await mocked.get_mocked_files()

    # 3. Listing, filtering, and sorting all happen off-loop and ignore directories.
    assert report_files == [str(older_report), str(newer_report)]
    assert list_threads
    assert file_check_threads
    assert sort_threads
    assert len(list_threads) == 1
    worker_thread = list_threads[0]
    assert list_threads[0] != event_loop_thread
    assert all(thread != event_loop_thread for thread in file_check_threads)
    assert all(thread != event_loop_thread for thread in sort_threads)
    assert all(thread == worker_thread for thread in file_check_threads)
    assert all(thread == worker_thread for thread in sort_threads)


async def test_missing_mocked_directory(mocked):
    """Handle a missing report folder without pretending there are available stoves."""
    # 1. Pretend the report directory cannot be opened.
    with patch(
        "custom_components.maestro_mcz.maestro.cloud.controller.mocked_controller.os.listdir",
        side_effect=OSError("missing"),
    ):
        # 2. There are no files or stoves for the mocked controller to load.
        report_files = await mocked.get_mocked_files()
        discovered_stoves = await mocked.retrieve_linked_stove_infos()
    assert report_files is None
    assert discovered_stoves == []


@pytest.mark.parametrize("current_first", [True, False])
async def test_renamed_reports_keep_their_own_readings(
    mocked, tmp_path, stove, current_first
):
    """Keep renamed reports separate so an older disconnected snapshot cannot disable another."""
    # 1. Two reports share physical IDs, but have different names and saved readings.
    snapshots = [
        ("Current snapshot", True, 20.5, 12.5),
        ("Earlier snapshot", False, 18.0, 0),
    ]
    report_files = []
    expected_readings = {}
    for number, (name, connected, temperature, consumption) in enumerate(snapshots):
        model = asdict(stove.Model)
        model["model_name"] = f"{name} model"
        state = asdict(stove.State)
        state["temp_amb_install"] = temperature
        status = asdict(stove.Status)
        status["is_connected"] = connected
        report = {
            "data": {
                "devices": {
                    name: {
                        "coordinator.stove_data": {
                            "Id": stove.Id,
                            "Name": name,
                            "ModelId": stove.ModelId,
                            "SensorSetTypeId": stove.SensorSetTypeId,
                            "Model": model,
                            "State": state,
                            "Status": status,
                        },
                        "consumption": {"value": consumption},
                    }
                }
            }
        }
        report_file = tmp_path / f"snapshot-{number}.json"
        report_file.write_text(json.dumps(report), encoding="utf-8")
        report_files.append(str(report_file))
        expected_readings[name] = (connected, temperature, consumption)
    if not current_first:
        report_files.reverse()

    # 2. Mocked both files in either order, then refresh each virtual stove.
    with patch.object(mocked, "get_mocked_files", return_value=report_files):
        stove_infos = await mocked.retrieve_linked_stove_infos()
    assert len(stove_infos) == 2
    for info in stove_infos:
        mocked_stove = MaestroStove(mocked, info)
        await mocked_stove.async_init()
        await mocked_stove.refresh()
        connected, temperature, consumption = expected_readings[info.node.name]
        history_day = date(2026, 11, 12)
        history = await mocked.get_consumption_for_stove(
            info.node.unique_code, history_day
        )

        # 3. Each keeps its own model, availability, temperature, and consumption.
        assert mocked_stove.Model.model_name == f"{info.node.name} model"
        assert mocked_stove.is_connected is connected
        assert mocked_stove.State.temp_amb_install == temperature
        assert history.consumption_for_date(history_day) == consumption


@pytest.mark.parametrize("newest_connected", [True, False])
@pytest.mark.parametrize("newest_first", [True, False])
async def test_duplicate_reports_use_the_newest_file(
    mocked, tmp_path, stove, newest_connected, newest_first
):
    """Use the newest snapshot so directory order cannot invent a disconnected stove."""
    # 1. Save older and newer reports with identical stove IDs and names.
    device = {
        "coordinator.stove_data": {
            "Id": stove.Id,
            "Name": stove.Name,
            "ModelId": stove.ModelId,
            "SensorSetTypeId": stove.SensorSetTypeId,
            "Model": asdict(stove.Model),
            "State": asdict(stove.State),
            "Status": asdict(stove.Status),
        },
        "consumption": {"value": 12.5},
    }
    data = device["coordinator.stove_data"]
    data["Status"]["is_connected"] = not newest_connected
    report = {"data": {"devices": {stove.Name: device}}}
    old_file = tmp_path / "z-older.json"
    old_file.write_text(json.dumps(report), encoding="utf-8")
    os.utime(old_file, (100, 100))
    data["Status"]["is_connected"] = newest_connected
    data["State"]["temp_amb_install"] = 19.0
    data["Model"]["model_name"] = "Latest snapshot model"
    device["consumption"]["value"] = 0
    new_file = tmp_path / "a-newer.json"
    new_file.write_text(json.dumps(report), encoding="utf-8")
    os.utime(new_file, (200, 200))
    directory_order = [new_file.name, old_file.name]
    if not newest_first:
        directory_order.reverse()

    # 2. Load files in either directory order and refresh the single virtual stove.
    with patch(
        "custom_components.maestro_mcz.maestro.cloud.controller.mocked_controller.os.listdir",
        return_value=directory_order,
    ):
        stove_infos = await mocked.retrieve_linked_stove_infos()
    assert len(stove_infos) == 1
    mocked_stove = MaestroStove(mocked, stove_infos[0])
    await mocked_stove.async_init()
    await mocked_stove.refresh()
    day = date(2026, 11, 12)
    history = await mocked.get_consumption_for_stove(mocked_stove.UniqueCode, day)

    # 3. Use all saved values from the newest file, even if it records disconnection.
    assert mocked_stove.is_connected is newest_connected
    assert mocked_stove.State.temp_amb_install == 19.0
    assert mocked_stove.Model.model_name == "Latest snapshot model"
    assert history.consumption_for_date(day) == 0
