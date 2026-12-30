"""Change one stove's saved mode through Home Assistant's native options flow."""

from copy import deepcopy
from unittest.mock import patch

import pytest
from homeassistant.components.labs import (
    async_is_preview_feature_enabled,
    async_update_preview_feature,
)
from homeassistant.config_entries import SOURCE_IMPORT
from homeassistant.const import EVENT_LABS_UPDATED
from homeassistant.data_entry_flow import FlowResultType, InvalidData
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.discovery_flow import DiscoveryKey
from homeassistant.setup import async_setup_component
from pytest_homeassistant.common import MockConfigEntry

from custom_components.maestro_mcz.const import (
    CONF_BLE_ASSOCIATIONS,
    CONF_CONNECTION_PREFERENCE,
    DOMAIN,
    PREVIEW_BLE_PAIRING,
)

SERIAL = "SERIAL-001"
OTHER_SERIAL = "SERIAL-002"
MODES = [
    "cloud_only",
    "cloud_with_ble_failover",
    "ble_with_cloud_failover",
    "ble_only",
]


@pytest.fixture(autouse=True)
async def enabled_preview(hass):
    """Offer the existing mode choices only after the user enables Bluetooth in Labs."""
    assert await async_setup_component(hass, "labs", {})
    await async_update_preview_feature(hass, DOMAIN, PREVIEW_BLE_PAIRING, True)


def saved_association(serial=SERIAL):
    """Supply the identity fields written only after a successful pairing check."""
    return {
        "address": "AA:BB:CC:DD:EE:FF",
        "serial_number": serial,
        "model_id": "model-1",
        "sensor_set_type_id": "sensors-1",
    }


@pytest.fixture
def paired_entry(hass, entry):
    """Keep two stoves and unrelated settings on one ordinary Cloud account."""
    first = saved_association()
    second = {
        **saved_association(OTHER_SERIAL),
        "address": "AA:BB:CC:DD:EE:02",
        CONF_CONNECTION_PREFERENCE: "ble_with_cloud_failover",
    }
    discovery_key = DiscoveryKey(domain="bluetooth", key=first["address"], version=1)
    hass.config_entries.async_update_entry(
        entry,
        data={
            **entry.data,
            "unrelated_account_data": "keep",
            "stove_metadata": {SERIAL: {"name": "Living room"}},
            CONF_BLE_ASSOCIATIONS: {SERIAL: first, OTHER_SERIAL: second},
        },
        options={"existing_setting": "keep"},
        discovery_keys={"bluetooth": (discovery_key,)},
    )
    registry = dr.async_get(hass)
    device = registry.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, SERIAL)},
        name="Living room",
    )
    registry.async_update_device(device.id, name_by_user="My stove")
    return entry


async def choose_stove(hass, entry):
    """Open actual Home Assistant options and select the first verified stove."""
    selection = await hass.config_entries.options.async_init(entry.entry_id)
    assert selection["step_id"] == "init"
    return await hass.config_entries.options.async_configure(
        selection["flow_id"], {"stove": SERIAL}
    )


@pytest.mark.parametrize("mode", MODES)
async def test_options_change_one_stove_with_labs_on(hass, paired_entry, mode):
    """All four enabled-preview modes must preserve the rest of the account."""
    # 1. The Labs preview is on; the paired account has two stoves and saved settings.
    before_data = deepcopy(dict(paired_entry.data))
    before_options = dict(paired_entry.options)
    before_keys = paired_entry.discovery_keys
    with (
        patch("custom_components.maestro_mcz.config_flow.MaestroController") as cloud,
        patch("custom_components.maestro_mcz.config_flow.async_identify_stove") as ble,
    ):
        selection = await hass.config_entries.options.async_init(paired_entry.entry_id)
        stove_selector = next(iter(selection["data_schema"].schema.values()))
        assert stove_selector.config["mode"] == "list"
        assert stove_selector.config["options"] == [
            {"value": SERIAL, "label": f"My stove ({SERIAL})"},
            {"value": OTHER_SERIAL, "label": OTHER_SERIAL},
        ]

        # 2. Choose one stove; its missing preference defaults to Cloud only.
        choice = await hass.config_entries.options.async_configure(
            selection["flow_id"], {"stove": SERIAL}
        )
        schema = choice["data_schema"]
        assert schema({})[CONF_CONNECTION_PREFERENCE] == "cloud_only"
        mode_selector = next(iter(schema.schema.values()))
        assert mode_selector.config["options"] == MODES
        assert mode_selector.config["mode"] == "list"
        assert not mode_selector.config["multiple"]
        assert dict(paired_entry.data) == before_data
        result = await hass.config_entries.options.async_configure(
            choice["flow_id"], {CONF_CONNECTION_PREFERENCE: mode}
        )

        # 3. Only this stove's mode changes, with no network or Bluetooth activity.
        expected = deepcopy(before_data)
        expected[CONF_BLE_ASSOCIATIONS][SERIAL][CONF_CONNECTION_PREFERENCE] = mode
        assert result["type"] is FlowResultType.CREATE_ENTRY
        assert dict(paired_entry.data) == expected
        assert dict(paired_entry.options) == before_options
        assert paired_entry.discovery_keys == before_keys
        assert paired_entry.unique_id == "test-user"
        cloud.assert_not_called()
        ble.assert_not_called()
    assert async_is_preview_feature_enabled(hass, DOMAIN, PREVIEW_BLE_PAIRING)
    assert "bluetooth_adapters" not in hass.config.components


async def test_labs_off_skips_options_and_persists_only_cloud_mode(hass, paired_entry):
    """A sole Cloud-only choice needs no form and must not discard pairing or account data."""
    # 1. Labs is off before an account with older saved BLE preferences opens options.
    before = deepcopy(dict(paired_entry.data))
    options = dict(paired_entry.options)
    keys = paired_entry.discovery_keys
    await async_update_preview_feature(hass, DOMAIN, PREVIEW_BLE_PAIRING, False)

    # 2. Open the native options entrypoint without offering either selection screen.
    result = await hass.config_entries.options.async_init(paired_entry.entry_id)

    # 3. Only the explicit BLE preference changes; the default and verified details survive.
    expected = deepcopy(before)
    expected[CONF_BLE_ASSOCIATIONS][OTHER_SERIAL][CONF_CONNECTION_PREFERENCE] = (
        "cloud_only"
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "ble_disabled"
    assert dict(paired_entry.data) == expected
    assert dict(paired_entry.options) == options
    assert paired_entry.discovery_keys == keys
    assert hass.config_entries.options.async_progress() == []


@pytest.mark.parametrize("stage", ["stove", "mode"])
async def test_disabling_labs_closes_open_options_and_does_not_restore_modes(
    hass, paired_entry, stage
):
    """An old screen cannot reactivate BLE after disabling and re-enabling the preview."""
    # 1. Leave either native options screen open while the integration owns Labs changes.
    assert await async_setup_component(hass, DOMAIN, {})
    listeners_before = hass.bus.async_listeners()[EVENT_LABS_UPDATED]
    form = (
        await choose_stove(hass, paired_entry)
        if stage == "mode"
        else await hass.config_entries.options.async_init(paired_entry.entry_id)
    )

    # 2. Turn the preview off, then back on without making a new mode selection.
    await async_update_preview_feature(hass, DOMAIN, PREVIEW_BLE_PAIRING, False)
    await hass.async_block_till_done()
    assert hass.config_entries.options.async_progress() == []
    await async_update_preview_feature(hass, DOMAIN, PREVIEW_BLE_PAIRING, True)
    await hass.async_block_till_done()

    # 3. The old flow stays closed; new choices start from the persisted Cloud-only mode.
    assert hass.bus.async_listeners()[EVENT_LABS_UPDATED] == listeners_before
    choice = await choose_stove(hass, paired_entry)
    assert choice["flow_id"] != form["flow_id"]
    assert choice["data_schema"]({})[CONF_CONNECTION_PREFERENCE] == "cloud_only"
    assert (
        paired_entry.data[CONF_BLE_ASSOCIATIONS][OTHER_SERIAL][
            CONF_CONNECTION_PREFERENCE
        ]
        == "cloud_only"
    )
    hass.config_entries.options.async_abort(choice["flow_id"])


@pytest.mark.parametrize("saved_mode", MODES[1:])
async def test_opening_options_preserves_existing_serialized_modes(
    hass, paired_entry, saved_mode
):
    """Existing explicit BLE choices must remain selected and never be silently migrated."""
    # 1. A pairing already has one of the three original serialized preferences.
    data = deepcopy(dict(paired_entry.data))
    data[CONF_BLE_ASSOCIATIONS][SERIAL][CONF_CONNECTION_PREFERENCE] = saved_mode
    hass.config_entries.async_update_entry(paired_entry, data=data)

    # 2. Open the settings and close them without saving.
    choice = await choose_stove(hass, paired_entry)
    assert choice["data_schema"]({})[CONF_CONNECTION_PREFERENCE] == saved_mode
    hass.config_entries.options.async_abort(choice["flow_id"])

    # 3. Neither this pairing nor any other account fields changed.
    assert dict(paired_entry.data) == data


async def test_save_preserves_concurrent_other_stove_and_account_edits(
    hass, paired_entry
):
    """Saving one stove must not undo changes made elsewhere while its form was open."""
    # 1. Open a mode form, then independently edit the other stove and account settings.
    choice = await choose_stove(hass, paired_entry)
    latest = deepcopy(dict(paired_entry.data))
    latest[CONF_BLE_ASSOCIATIONS][OTHER_SERIAL][CONF_CONNECTION_PREFERENCE] = "ble_only"
    latest["added_while_open"] = "keep this too"
    latest["stove_metadata"][SERIAL]["name"] = "Renamed during editing"
    new_key = DiscoveryKey(domain="bluetooth", key="AA:BB:CC:DD:EE:03", version=1)
    hass.config_entries.async_update_entry(
        paired_entry,
        data=latest,
        options={"concurrent_option": "keep"},
        discovery_keys={
            "bluetooth": (*paired_entry.discovery_keys["bluetooth"], new_key)
        },
    )

    # 2. Save this stove's selection using the already-open form.
    result = await hass.config_entries.options.async_configure(
        choice["flow_id"], {CONF_CONNECTION_PREFERENCE: "cloud_with_ble_failover"}
    )

    # 3. Keep all newer unrelated data, options and discovery links.
    expected = deepcopy(latest)
    expected[CONF_BLE_ASSOCIATIONS][SERIAL][CONF_CONNECTION_PREFERENCE] = (
        "cloud_with_ble_failover"
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert dict(paired_entry.data) == expected
    assert dict(paired_entry.options) == {"concurrent_option": "keep"}
    assert new_key in paired_entry.discovery_keys["bluetooth"]


@pytest.mark.parametrize(
    "change", ["remove", "identity", "mode", "credentials", "account_id"]
)
async def test_stale_selection_cannot_overwrite_changed_pairing(
    hass, paired_entry, change
):
    """Reject stale forms after a pairing or account changes instead of reviving old data."""
    # 1. A user leaves one stove's mode form open while its saved details change.
    choice = await choose_stove(hass, paired_entry)
    latest = deepcopy(dict(paired_entry.data))
    if change == "remove":
        del latest[CONF_BLE_ASSOCIATIONS][SERIAL]
    elif change == "identity":
        latest[CONF_BLE_ASSOCIATIONS][SERIAL]["address"] = "AA:BB:CC:DD:EE:99"
    elif change == "mode":
        latest[CONF_BLE_ASSOCIATIONS][SERIAL][CONF_CONNECTION_PREFERENCE] = "ble_only"
    elif change == "credentials":
        latest["password"] = "updated-password"
    updates = {"unique_id": "replacement-account"} if change == "account_id" else {}
    hass.config_entries.async_update_entry(paired_entry, data=latest, **updates)

    # 2. Try to save the obsolete selection.
    result = await hass.config_entries.options.async_configure(
        choice["flow_id"], {CONF_CONNECTION_PREFERENCE: "cloud_only"}
    )

    # 3. Explain the conflict and preserve every newer field.
    expected_reason = (
        "ble_account_changed"
        if change in ("credentials", "account_id")
        else "ble_association_changed"
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == expected_reason
    assert dict(paired_entry.data) == latest


async def test_removed_account_cannot_be_saved(hass, paired_entry):
    """An options form must not recreate an account removed while the form was open."""
    # 1. Choose a paired stove and remove its account before saving.
    choice = await choose_stove(hass, paired_entry)
    with patch("custom_components.maestro_mcz.async_remove_entry", create=True):
        assert await hass.config_entries.async_remove(paired_entry.entry_id)

    # 2. Submit the obsolete form.
    result = await hass.config_entries.options.async_configure(
        choice["flow_id"], {CONF_CONNECTION_PREFERENCE: "cloud_only"}
    )

    # 3. The old account stays removed rather than being recreated.
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "ble_account_changed"
    assert hass.config_entries.async_get_entry(paired_entry.entry_id) is None


@pytest.mark.parametrize(
    "change", ["account_removed", "stove_removed", "stove_invalid"]
)
async def test_stove_selection_rechecks_current_saved_details(
    hass, paired_entry, change
):
    """A stove shown in an old selection list must not authorize stale connection settings."""
    # 1. Leave the first stove-selection screen open while the account changes elsewhere.
    selection = await hass.config_entries.options.async_init(paired_entry.entry_id)
    latest = deepcopy(dict(paired_entry.data))
    if change == "account_removed":
        with patch("custom_components.maestro_mcz.async_remove_entry", create=True):
            assert await hass.config_entries.async_remove(paired_entry.entry_id)
    else:
        if change == "stove_removed":
            del latest[CONF_BLE_ASSOCIATIONS][SERIAL]
        else:
            latest[CONF_BLE_ASSOCIATIONS][SERIAL]["serial_number"] = "different-stove"
        hass.config_entries.async_update_entry(paired_entry, data=latest)

    # 2. Submit the stove that the obsolete screen still offers.
    result = await hass.config_entries.options.async_configure(
        selection["flow_id"], {"stove": SERIAL}
    )

    # 3. Refuse the stale selection without reviving or replacing any saved details.
    expected_reason = (
        "ble_account_changed"
        if change == "account_removed"
        else "ble_association_changed"
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == expected_reason
    assert dict(paired_entry.data) == latest
    if change == "account_removed":
        assert hass.config_entries.async_get_entry(paired_entry.entry_id) is None


@pytest.mark.parametrize("stage", ["stove", "mode"])
async def test_cancelling_options_preserves_newer_account_changes(
    hass, paired_entry, stage
):
    """Closing either options screen must preserve other edits without creating a preference."""
    # 1. Open a stove or mode screen without saving this stove's missing preference.
    if stage == "stove":
        form = await hass.config_entries.options.async_init(paired_entry.entry_id)
    else:
        form = await choose_stove(hass, paired_entry)

    # 2. Another user edits the other stove and account settings before this dialog closes.
    latest = deepcopy(dict(paired_entry.data))
    latest[CONF_BLE_ASSOCIATIONS][OTHER_SERIAL][CONF_CONNECTION_PREFERENCE] = "ble_only"
    latest["stove_metadata"][SERIAL]["name"] = "New name"
    latest_options = {"concurrent_option": "keep"}
    hass.config_entries.async_update_entry(
        paired_entry, data=latest, options=latest_options
    )
    discovery_keys = paired_entry.discovery_keys
    hass.config_entries.options.async_abort(form["flow_id"])
    await hass.async_block_till_done()

    # 3. Cancellation leaves all newer changes intact and does not invent a saved mode.
    assert dict(paired_entry.data) == latest
    assert dict(paired_entry.options) == latest_options
    assert paired_entry.discovery_keys == discovery_keys
    assert (
        CONF_CONNECTION_PREFERENCE
        not in paired_entry.data[CONF_BLE_ASSOCIATIONS][SERIAL]
    )
    assert hass.config_entries.options.async_progress() == []


@pytest.mark.parametrize("account_kind", ["imported", "mocked"])
async def test_diagnostics_accounts_cannot_enable_live_ble_modes(hass, account_kind):
    """Saved diagnostics must not become live BLE setup even when they contain pairing fields."""
    # 1. A diagnostics-backed account contains a complete-looking saved pairing.
    data = {
        "username": "diagnostics-user",
        "password": "unused",
        CONF_BLE_ASSOCIATIONS: {SERIAL: saved_association()},
    }
    if account_kind == "mocked":
        data["MOCKED_FOLDER"] = "saved-diagnostics"
    report_entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="diagnostics-user",
        source=SOURCE_IMPORT if account_kind == "imported" else "user",
        data=data,
    )
    report_entry.add_to_hass(hass)
    before = deepcopy(dict(report_entry.data))

    # 2. Open native options instead of starting real pairing or a connection.
    result = await hass.config_entries.options.async_init(report_entry.entry_id)

    # 3. Do not offer live connection modes or alter the saved diagnostics account.
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "ble_no_associations"
    assert dict(report_entry.data) == before


@pytest.mark.parametrize(
    "associations",
    [
        {},
        {"wrong-serial": saved_association()},
        {SERIAL: {"serial_number": SERIAL, "address": "AA:BB"}},
        {SERIAL: {**saved_association(), "model_id": ""}},
        {SERIAL: {**saved_association(), "sensor_set_type_id": None}},
        {SERIAL: "invalid"},
        None,
        [],
    ],
)
async def test_options_require_verified_saved_identity(hass, entry, associations):
    """Incomplete or inconsistent saved details must never become pilot configuration."""
    # 1. Supply an account without a complete, matching physical-identity record.
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, CONF_BLE_ASSOCIATIONS: associations}
    )
    before = deepcopy(dict(entry.data))

    # 2. Open the native options flow.
    result = await hass.config_entries.options.async_init(entry.entry_id)

    # 3. Explain that pairing is needed without changing any stored data.
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "ble_no_associations"
    assert dict(entry.data) == before


async def test_invalid_mode_can_be_corrected_without_saving(hass, paired_entry):
    """Reject unsupported selections before they change the account, then allow correction."""
    # 1. Open one stove's form without changing its saved data.
    choice = await choose_stove(hass, paired_entry)
    before = deepcopy(dict(paired_entry.data))

    # 2. A value outside the four native choices fails validation.
    with pytest.raises(InvalidData):
        await hass.config_entries.options.async_configure(
            choice["flow_id"], {CONF_CONNECTION_PREFERENCE: "always_connect"}
        )
    assert dict(paired_entry.data) == before

    # 3. The same form accepts a valid Cloud-only choice.
    result = await hass.config_entries.options.async_configure(
        choice["flow_id"], {CONF_CONNECTION_PREFERENCE: "cloud_only"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert paired_entry.data[CONF_BLE_ASSOCIATIONS][SERIAL][
        CONF_CONNECTION_PREFERENCE
    ] == ("cloud_only")
