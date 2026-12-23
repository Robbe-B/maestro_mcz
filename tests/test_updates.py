"""Firmware information stays read-only, component-specific and independently fresh."""

import asyncio
import json
import logging
from datetime import UTC, datetime
from unittest.mock import Mock, patch

import pytest
from homeassistant.components.update import UpdateEntityFeature
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.entity_component import EntityComponent
from homeassistant.helpers.update_coordinator import UpdateFailed

from custom_components.maestro_mcz.coordinator import MczFirmwareAcquisitionCoordinator
from custom_components.maestro_mcz.diagnostics import async_get_config_entry_diagnostics
from custom_components.maestro_mcz.entity_descriptions import ENTITY_DESCRIPTIONS
from custom_components.maestro_mcz.maestro.cloud.controller.controller import (
    MaestroAuthenticationException,
    MaestroConnectionException,
)
from custom_components.maestro_mcz.maestro.cloud.feature_bindings import BOARD_FIRMWARE
from custom_components.maestro_mcz.maestro.cloud.features import prepare_features
from custom_components.maestro_mcz.maestro.cloud.operations.updates import (
    CloudFirmwareReading,
    supports_firmware_updates,
)
from custom_components.maestro_mcz.maestro.cloud.responses.firmware import (
    FirmwareDetail,
    parse_firmware_labels,
    parse_firmware_versions,
)
from custom_components.maestro_mcz.maestro.features.errors import FeatureUnavailable
from custom_components.maestro_mcz.update import (
    MczFirmwareUpdateEntity,
    async_setup_entry,
)

CAPTURED_AT = datetime(2020, 1, 2, 12, tzinfo=UTC)


@pytest.mark.parametrize(
    ("latest", "no_update"),
    [
        ([], True),
        ([{"Group": "panel", "Version": "3.0"}], True),
        ([{"Group": "panel", "Version": None}], False),
        ([{"Group": "Board", "Version": "3.0"}], False),
        ([{"Group": None, "Version": "3.0"}], False),
        ([{"Group": "board", "Version": ""}], False),
    ],
)
async def test_complete_candidate_discovery_normalizes_only_confirmed_no_update(
    hass, entry, coordinator, stove, controller, latest, no_update
):
    """Known installed firmware remains visible without treating ambiguous candidates as current."""
    # 1. A successful Current reply establishes the installed Board version.
    controller.supports_firmware_metadata = True
    controller.make_request.side_effect = [
        [{"Group": "board", "Version": "2.0"}],
        latest,
    ]
    provider = stove._cloud_provider
    await provider.async_refresh_firmware(lambda: CAPTURED_AT)
    reading = CloudFirmwareReading(stove, BOARD_FIRMWARE)
    entity = MczFirmwareUpdateEntity(
        coordinator, stove.UniqueCode, reading, ENTITY_DESCRIPTIONS["board_update"]
    )

    # 2. Native HA gets a derived equality only for complete, unambiguous omission.
    entity.entity_id = "update.synthetic_board_firmware"
    component = EntityComponent(logging.getLogger(__name__), "update", hass)
    await component.async_add_entities([entity])
    state = hass.states.get(entity.entity_id)
    assert state.state == ("off" if no_update else "unknown")
    assert state.attributes["installed_version"] == "2.0"
    assert state.attributes["latest_version"] == ("2.0" if no_update else None)
    assert provider.firmware["board"].latest_version is None
    assert provider.firmware["board"].no_applicable_update is no_update
    assert not entity.supported_features & UpdateEntityFeature.INSTALL

    # 3. Failed acquisition and inactive Cloud never retain a fresh no-update claim.
    controller.make_request.side_effect = MaestroConnectionException("Offline")
    with pytest.raises(MaestroConnectionException):
        await provider.async_refresh_firmware(lambda: CAPTURED_AT)
    assert not entity.available
    provider.set_enabled(False)
    assert not entity.available


@pytest.mark.parametrize("count", [0, 1, 40])
async def test_latest_response_diagnostics_preserves_unknown_groups_and_bounds(
    hass, entry, coordinator, stove, controller, count
):
    """Distinguish omitted Board from rejected group spelling with bounded parsed evidence."""
    # 1. A successful Last list contains only unknown groups and irrelevant private fields.
    controller.supports_firmware_metadata = True
    records = [
        {
            "Group": " Board " if index == 0 else f"other-{index}",
            "Version": "3.0",
            "FirmwareName": "candidate",
            "Token": "must-not-export",
            "DeviceId": "must-not-export",
        }
        for index in range(count)
    ]
    controller.make_request.side_effect = [
        [{"Group": "board", "Version": "2.0"}],
        records,
    ]
    provider = stove._cloud_provider
    await provider.async_refresh_firmware(lambda: CAPTURED_AT)

    # 2. Export without another GET, preserving exact group spelling and omitted-count evidence.
    requests = controller.make_request.call_count
    report = await async_get_config_entry_diagnostics(hass, entry)
    metadata = report["devices"]["Living Room"]["cloud"]["firmware"]
    latest = metadata["latest_response"]
    assert latest["record_count"] == count
    assert len(latest["records"]) == min(count, 32)
    assert latest["truncated"] is (count > 32)
    assert latest["captured_at"] == CAPTURED_AT.isoformat()
    assert not latest["stale"]
    if count:
        assert latest["records"][0] == {
            "Group": " Board ",
            "Version": "3.0",
            "FirmwareName": "candidate",
            "truncated_fields": [],
        }
    assert metadata["components"]["board"]["update_status_unknown_reason"] == (
        "missing_latest_component" if count else None
    )
    assert "must-not-export" not in json.dumps(metadata)
    assert controller.make_request.call_count == requests

    # 3. A later failure keeps the successful Last observations explicitly stale.
    controller.make_request.side_effect = MaestroConnectionException("Offline")
    with pytest.raises(MaestroConnectionException):
        await provider.async_refresh_firmware(lambda: datetime(2020, 1, 3, tzinfo=UTC))
    failed = await async_get_config_entry_diagnostics(hass, entry)
    retained = failed["devices"]["Living Room"]["cloud"]["firmware"]["latest_response"]
    assert retained["stale"]
    assert retained["records"] == latest["records"]
    assert retained["captured_at"] == CAPTURED_AT.isoformat()


async def test_latest_response_diagnostics_discloses_text_truncation(
    hass, entry, coordinator, stove, controller
):
    """Unusual metadata cannot produce unbounded diagnostic strings or hidden truncation."""
    # 1. Only a parsed, unknown component carries oversized text.
    controller.supports_firmware_metadata = True
    controller.make_request.side_effect = [
        [],
        [{"Group": "x" * 300, "Version": None, "FirmwareName": "y" * 300}],
    ]
    await stove._cloud_provider.async_refresh_firmware(lambda: CAPTURED_AT)

    # 2. Export bounded fields without changing the exact operation matching rules.
    report = await async_get_config_entry_diagnostics(hass, entry)
    latest = report["devices"]["Living Room"]["cloud"]["firmware"]["latest_response"]
    record = latest["records"][0]
    assert record["Group"] == "x" * 256
    assert record["FirmwareName"] == "y" * 256
    assert record["Version"] is None
    assert record["truncated_fields"] == ["Group", "FirmwareName"]
    assert not latest["truncated"]


def _versions(board="3.0", panel="2.0"):
    """Keep returned groups independent of order and of Status firmware diagnostics."""
    return [
        {"Group": "panel", "Version": panel, "FirmwareName": "panel/release"},
        {"Group": "board", "Version": board, "FirmwareName": "board/release"},
    ]


def _firmware_replies(controller, *, current_board="2.0", latest_board="3.0"):
    """Supply one complete GET-only acquisition with a translated description."""
    controller.supports_firmware_metadata = True
    controller.make_request.side_effect = [
        _versions(current_board),
        _versions(latest_board),
        {"Version": latest_board, "Release": 4, "UserDescription": "release.board"},
        {"Version": "2.0", "Release": 2, "UserDescription": None},
        {"release.board": "Improved temperature regulation"},
    ]


@pytest.mark.parametrize(
    ("missing", "reason"),
    [
        ("current_component", "missing_current_component"),
        ("latest_component", "missing_latest_component"),
        ("installed_version", "missing_installed_version"),
        ("latest_version", "missing_latest_version"),
        (None, None),
    ],
)
async def test_board_observations_explain_availability_without_changing_panel(
    hass, entry, coordinator, stove, controller, missing, reason
):
    """Missing Board evidence differs from an equal-version result and never invalidates Panel."""
    # 1. Use explicit component observations, including an already-current Board.
    _firmware_replies(controller, current_board="3.0")
    replies = list(controller.make_request.side_effect)
    if missing in ("current_component", "latest_component"):
        index = 0 if missing == "current_component" else 1
        replies[index] = [item for item in replies[index] if item["Group"] != "board"]
        if index == 1:
            del replies[2]
    elif missing in ("installed_version", "latest_version"):
        index = 0 if missing == "installed_version" else 1
        replies[index][1]["Version"] = None
    controller.make_request.side_effect = replies

    # 2. Acquire metadata and export the same cached evidence used by the operations.
    await stove._cloud_provider.async_refresh_firmware(lambda: CAPTURED_AT)
    features = prepare_features(stove, lambda: UTC)
    operations = {item.presentation_key: item.operation for item in features.updates}
    report = await async_get_config_entry_diagnostics(hass, entry)
    metadata = report["devices"]["Living Room"]["cloud"]["firmware"]

    # 3. Panel stays available; Board reports the precise missing observation, not a fake update.
    assert operations["panel_update"].available
    current_known = missing not in ("current_component", "installed_version")
    assert operations["board_update"].available is current_known
    assert metadata["components"]["board"]["unavailable_reason"] == (
        None if current_known else reason
    )
    update_reason = None if missing == "latest_component" else reason
    assert (
        metadata["components"]["board"]["update_status_unknown_reason"] == update_reason
    )
    entity = MczFirmwareUpdateEntity(
        coordinator,
        stove.UniqueCode,
        operations["board_update"],
        ENTITY_DESCRIPTIONS["board_update"],
    )
    assert entity.available is current_known
    if missing in ("latest_component", "latest_version"):
        assert entity.installed_version == "3.0"
        assert entity.latest_version == (
            "3.0" if missing == "latest_component" else None
        )
        entity.entity_id = "update.synthetic_board_firmware"
        component = EntityComponent(logging.getLogger(__name__), "update", hass)
        await component.async_add_entities([entity])
        state = hass.states.get(entity.entity_id)
        assert state.state == ("off" if missing == "latest_component" else "unknown")
        assert state.attributes["installed_version"] == "3.0"
        assert metadata["components"]["board"]["update_available"] is (
            False if missing == "latest_component" else None
        )
        assert metadata["values"]["board"]["latest_version"] is None
        assert metadata["components"]["board"]["latest_version_derivation"] == (
            "no_applicable_update" if missing == "latest_component" else None
        )
    assert metadata["components"]["panel"]["available"]
    assert metadata["last_result"] == "success"
    assert metadata["last_attempt"] == CAPTURED_AT.isoformat()


@pytest.mark.parametrize(
    ("index", "stage"),
    [
        (0, "current"),
        (1, "latest"),
        (2, "board_detail"),
        (3, "panel_detail"),
        (4, "translations"),
    ],
)
async def test_failed_firmware_request_exports_safe_stage_and_retained_capture(
    hass, entry, coordinator, stove, controller, index, stage
):
    """A failed endpoint remains distinguishable without exporting its URL or exception payload."""
    # 1. Retain a complete earlier snapshot, then fail one request in a new attempt.
    _firmware_replies(controller)
    provider = stove._cloud_provider
    await provider.async_refresh_firmware(lambda: CAPTURED_AT)
    _firmware_replies(controller)
    replies = list(controller.make_request.side_effect)
    replies[index] = MaestroConnectionException("private-response-detail")
    controller.make_request.side_effect = replies
    attempted_at = datetime(2020, 1, 3, 12, tzinfo=UTC)

    # 2. Surface the original failure and export only bounded failure metadata.
    with pytest.raises(MaestroConnectionException):
        await provider.async_refresh_firmware(lambda: attempted_at)
    report = await async_get_config_entry_diagnostics(hass, entry)
    metadata = report["devices"]["Living Room"]["cloud"]["firmware"]

    # 3. Stale values keep their age, while neither component claims a successful check.
    assert metadata["last_result"] == "connection_failed"
    assert metadata["failed_request"] == stage
    assert metadata["last_attempt"] == attempted_at.isoformat()
    assert metadata["last_successful_update"] == CAPTURED_AT.isoformat()
    assert metadata["values"]["board"]["captured_at"] == CAPTURED_AT.isoformat()
    assert not metadata["components"]["board"]["available"]
    assert not metadata["components"]["panel"]["available"]
    assert "private-response-detail" not in json.dumps(metadata)


@pytest.mark.parametrize(
    "payload", [None, {}, "", [1], [{"Version": 2}], [{"Group": False}]]
)
def test_malformed_firmware_lists_are_not_versions(payload):
    """Malformed metadata must fail rather than create a credible update state."""
    with pytest.raises((TypeError, ValueError)):
        parse_firmware_versions(payload)


@pytest.mark.parametrize(
    "payload", [{"Release": True}, {"Release": "4"}, {"UserDescription": []}]
)
def test_malformed_release_details_fail(payload):
    """Release identifiers and description keys retain their actual wire types."""
    with pytest.raises(TypeError):
        FirmwareDetail.parse(payload)


def test_unknown_missing_and_duplicate_components_are_distinct():
    """Missing components stay missing, while duplicate supported groups are an error."""
    # 1. Unknown groups and a component with no version are legitimate unknowns.
    result = parse_firmware_versions(
        [{"Group": "other"}, {"Group": "board", "Version": ""}]
    )
    assert result[0].group == "other"
    assert result[1].version is None
    # 2. Competing versions cannot silently overwrite the first board.
    with pytest.raises(ValueError, match="duplicated"):
        parse_firmware_versions([{"Group": "board"}, {"Group": "board"}])
    with pytest.raises(TypeError):
        parse_firmware_labels({"release": 4})


async def test_both_entities_use_api_versions_and_never_offer_installation(
    hass, entry, stove, coordinator, controller
):
    """Both update entities use their own metadata and exact version comparison, not Status aliases."""
    # 1. The board has a candidate, while the panel is already current.
    _firmware_replies(controller)
    await stove._cloud_provider.async_refresh_firmware(lambda: CAPTURED_AT)
    features = prepare_features(stove, lambda: UTC)
    operations = {item.presentation_key: item.operation for item in features.updates}
    board = MczFirmwareUpdateEntity(
        coordinator,
        stove.UniqueCode,
        operations["board_update"],
        ENTITY_DESCRIPTIONS["board_update"],
    )
    panel = MczFirmwareUpdateEntity(
        coordinator,
        stove.UniqueCode,
        operations["panel_update"],
        ENTITY_DESCRIPTIONS["panel_update"],
    )

    # 2. Preserve the two identities and reported values without an installation feature.
    assert board.unique_id == f"{stove.UniqueCode}-board_update"
    assert panel.unique_id == f"{stove.UniqueCode}-panel_update"
    assert board.installed_version == "2.0"
    assert board.latest_version == "3.0"
    assert panel.installed_version == "2.0"
    assert panel.latest_version == "2.0"
    assert board.release_summary == "Improved temperature regulation"
    assert board.extra_state_attributes["release_number"] == 4
    assert board.available
    coordinator.last_update_success = False
    assert board.available
    assert board.version_is_newer("1.0", "2.0")
    assert not panel.version_is_newer("2.0", "2.0")
    assert not board.supported_features & UpdateEntityFeature.INSTALL

    # 3. Every API call is a GET and only the named, correctly escaped endpoints are used.
    calls = controller.make_request.call_args_list
    assert [call.args[0] for call in calls] == ["GET"] * 5
    assert calls[0].args[1].endswith("/Firmware/Current/device-1")
    assert calls[1].args[1].endswith("/Firmware/Last/device-1")
    assert calls[2].args[1].endswith("/Firmware/sensors-1/board%2Frelease")
    assert calls[3].args[1].endswith("/Firmware/sensors-1/panel%2Frelease")
    assert calls[4].args[1].endswith("/M2.AppConsumer/en-us?fallbacklang=en-us")

    # 4. Ordinary publication retains operations and discovery never requests metadata.
    retained = prepare_features(stove, lambda: UTC).updates[0].operation
    assert retained is features.updates[0].operation
    coordinator._publish_cloud_readings(stove.UniqueCode)
    add_entities = Mock()
    await async_setup_entry(hass, entry, add_entities)
    assert len(add_entities.call_args.args[0]) == 2
    assert controller.make_request.call_count == 5


async def test_failure_keeps_capture_time_but_live_success_does_not_revive_firmware(
    stove, controller
):
    """A failed firmware check invalidates its cache independently of fresh live replies."""
    # 1. Retain a complete successful snapshot.
    _firmware_replies(controller)
    provider = stove._cloud_provider
    await provider.async_refresh_firmware(lambda: CAPTURED_AT)
    reading = CloudFirmwareReading(stove, BOARD_FIRMWARE)
    original = reading.value
    # 2. A later HTTP failure preserves values and their actual age, not availability.
    controller.make_request.side_effect = MaestroConnectionException("Unavailable")
    with pytest.raises(MaestroConnectionException):
        await provider.async_refresh_firmware(lambda: datetime(2020, 1, 3, tzinfo=UTC))
    assert reading.value is original
    assert provider.firmware_updated_at == CAPTURED_AT
    assert not reading.available
    provider._is_cloud_connected = True
    provider._is_stove_connected = True
    assert not reading.available
    # 3. Inactive Cloud admits no further requests and restoring it requires another check.
    calls = controller.make_request.call_count
    provider.set_enabled(False)
    with pytest.raises(FeatureUnavailable):
        await provider.async_refresh_firmware(lambda: CAPTURED_AT)
    assert provider.firmware_result == "inactive"
    assert provider.firmware_failed_request == "current"
    assert controller.make_request.call_count == calls
    provider.set_enabled(True)
    assert not reading.available


async def test_model_eligibility_and_missing_component_do_not_invent_updates(
    stove, controller
):
    """Neither the M2 generation fallback nor an absent component proves firmware support."""
    # 1. A confirmed M2 model can expose only the component actually supplied.
    controller.supports_firmware_metadata = True
    controller.make_request.side_effect = [[], [{"Group": "board", "Version": "3.0"}]]
    await stove._cloud_provider.async_refresh_firmware(lambda: CAPTURED_AT)
    features = prepare_features(stove, lambda: UTC)
    assert len(features.updates) == 1
    assert not features.updates[0].operation.available
    assert features.updates[0].operation.value.installed_version is None
    # 2. Remove affirmative M2 evidence, retaining the legacy generation fallback.
    stove.Model.model_configurations = []
    assert not supports_firmware_updates(stove)
    assert not prepare_features(stove, lambda: UTC).updates


@pytest.mark.parametrize(
    "error", [MaestroConnectionException("Offline"), ValueError("Malformed")]
)
async def test_native_acquisition_reports_errors(hass, entry, stove, controller, error):
    """Independent metadata failures are native acquisition errors, not live-update failures."""
    controller.supports_firmware_metadata = True
    controller.make_request.side_effect = error
    acquisition = MczFirmwareAcquisitionCoordinator(hass, entry, stove)
    with pytest.raises(UpdateFailed):
        await acquisition._async_update_data()
    assert not stove._cloud_provider.firmware_update_success
    await acquisition.async_shutdown()


async def test_native_auth_failure_requests_reauthentication(
    hass, entry, stove, controller
):
    """Firmware authentication errors request reauthentication without claiming a successful check."""
    controller.supports_firmware_metadata = True
    controller.make_request.side_effect = MaestroAuthenticationException("Expired")
    acquisition = MczFirmwareAcquisitionCoordinator(hass, entry, stove)
    with patch.object(entry, "async_start_reauth_if_available") as reauth:
        with pytest.raises(ConfigEntryAuthFailed):
            await acquisition._async_update_data()
        reauth.assert_called_once_with(hass)
    assert stove._cloud_provider.firmware_updated_at is None
    await acquisition.async_shutdown()


async def test_daily_metadata_and_manual_refresh_do_not_poll_live(
    hass, entry, stove, coordinator, controller
):
    """Native firmware acquisition survives disabled live polling and manual checks do not start it."""
    # 1. A first independent request creates both observations and one native scheduler.
    hass.config_entries.async_update_entry(entry, pref_disable_polling=True)
    _firmware_replies(controller)
    coordinator._prepare_firmware_acquisitions()
    await hass.async_block_till_done(wait_background_tasks=True)
    acquisition = coordinator.firmware_acquisitions[stove.UniqueCode]
    assert acquisition.update_interval.total_seconds() == 86400
    assert stove._cloud_provider.firmware_update_success
    additions = Mock()
    await async_setup_entry(hass, entry, additions)
    board = additions.call_args.args[0][0]

    # 2. Checking an update entity uses only the native firmware endpoint scheduler.
    _firmware_replies(controller, latest_board="4.0")
    acquisition._debounced_refresh.async_cancel()
    controller.make_request.reset_mock()
    controller.get_stove_state_for_stove.reset_mock()
    await board.async_update()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert controller.make_request.call_count == 5
    controller.get_stove_state_for_stove.assert_not_called()
    assert board.latest_version == "4.0"

    # 3. Transport pause stops metadata admission and joins the acquisition lifecycle.
    await coordinator._pause_cloud_acquisitions(stove.UniqueCode)
    stove.set_cloud_enabled(False)
    controller.make_request.reset_mock()
    await board.async_update()
    await hass.async_block_till_done(wait_background_tasks=True)
    controller.make_request.assert_not_called()
    assert not board.available


async def test_late_discovery_and_component_removal_do_not_duplicate_entities(
    hass, entry, stove, coordinator, controller
):
    """Late metadata uses ordinary discovery once, and missing components become unavailable."""
    # 1. Initial platform enumeration makes no request and adds no fabricated entity.
    additions = Mock()
    await async_setup_entry(hass, entry, additions)
    assert additions.call_args.args[0] == []
    additions.reset_mock()
    _firmware_replies(controller)
    await stove._cloud_provider.async_refresh_firmware(lambda: CAPTURED_AT)
    coordinator._publish_cloud_readings(stove.UniqueCode)
    assert len(additions.call_args.args[0]) == 2
    board, panel = additions.call_args.args[0]
    coordinator.async_update_listeners()
    assert additions.call_count == 1

    # 2. A complete later response can remove both observations without retaining support.
    controller.make_request.side_effect = [[], []]
    await stove._cloud_provider.async_refresh_firmware(lambda: CAPTURED_AT)
    coordinator._publish_cloud_readings(stove.UniqueCode)
    assert not board.available
    assert not panel.available
    assert additions.call_count == 1


async def test_disabling_cloud_between_requests_stops_the_metadata_sequence(
    stove, controller
):
    """Cloud admission applies to every GET, not only the first request in a metadata check."""
    controller.supports_firmware_metadata = True

    async def disable_before_reply(*args):
        stove.set_cloud_enabled(False)
        return _versions()

    controller.make_request.side_effect = disable_before_reply
    with pytest.raises(FeatureUnavailable):
        await stove._cloud_provider.async_refresh_firmware(lambda: CAPTURED_AT)
    assert controller.make_request.call_count == 1
    assert not stove._cloud_provider.firmware_update_success
    assert stove._cloud_provider.firmware == {}


async def test_native_acquisition_cancellation_is_joined(
    hass, entry, stove, controller
):
    """Transport release waits for an in-flight metadata GET and never starts the next endpoint."""
    # 1. The current-version endpoint remains in flight.
    started = asyncio.Event()
    cancelled = asyncio.Event()

    async def wait_for_reply(*args):
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    controller.supports_firmware_metadata = True
    controller.make_request.side_effect = wait_for_reply
    acquisition = MczFirmwareAcquisitionCoordinator(hass, entry, stove)
    task = asyncio.create_task(acquisition._async_update_data())
    await started.wait()
    # 2. Native pause explicitly cancels and joins the GET, preserving unknown data.
    await acquisition.async_pause()
    assert task.cancelled()
    assert cancelled.is_set()
    assert stove._cloud_provider.firmware_result == "cancelled"
    assert stove._cloud_provider.firmware_failed_request == "current"
    assert controller.make_request.call_count == 1
    assert stove._cloud_provider.firmware == {}
    assert acquisition.update_interval is None
    await acquisition.async_shutdown()
