"""Reusable starting points: one account, one stove, and example cloud replies.

The stove starts connected, heating normally, with a room temperature of
20.5 degrees. Tests change only the details needed for their own story.
No fixture contacts a real stove or cloud account.
"""

from copy import deepcopy
from unittest.mock import AsyncMock, patch

import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.maestro_mcz.const import DOMAIN
from custom_components.maestro_mcz.coordinator import (
    MczAccountCoordinator,
    MczRuntimeData,
)
from custom_components.maestro_mcz.maestro import MaestroStove
from custom_components.maestro_mcz.maestro.cloud.account import MaestroAccount
from custom_components.maestro_mcz.maestro.cloud.binding_types import ControlValueType
from custom_components.maestro_mcz.maestro.cloud.controller.controller import (
    MaestroController,
)
from custom_components.maestro_mcz.maestro.cloud.controller.mocked_controller import (
    MockedController,
)
from custom_components.maestro_mcz.maestro.cloud.responses.consumption import (
    ConsumptionHistory,
)
from custom_components.maestro_mcz.maestro.cloud.responses.counters import Counters
from custom_components.maestro_mcz.maestro.cloud.responses.model import Model
from custom_components.maestro_mcz.maestro.cloud.responses.state import State
from custom_components.maestro_mcz.maestro.cloud.responses.status import Status
from custom_components.maestro_mcz.maestro.cloud.responses.stove_info import (
    StoveInfo,
)

BLE_CURRENT_STATE_CASES = {
    "power_on": (0, 0, 0, "power-on"),
    "off": (0, 1, 0, "off"),
    "standby": (0, 2, 0, "standby"),
    "on": (2, 3, 0, "on"),
    "cold_test": (0, 5, 0, "cold-test"),
    "feed_screw_loading": (0, 6, 0, "feed-screw-loading"),
    "packed_off": (0xFF00, 0xAB01, 0, "off"),
    "packed_standby": (0xFF00, 0xAB02, 0, "standby"),
    "startup_before_category": (0x0301, 0, 0, "start-1"),
    "cleaning": (0x0101, 3, 0, "cleaning"),
    "loading": (0x0201, 3, 0, "loading"),
    "start_1": (0x0301, 3, 0, "start-1"),
    "start_2": (0x0401, 3, 0, "start-2"),
    "stabilization": (0x0501, 3, 0, "stabilization"),
    "anti_condensation": (0x0601, 3, 0, "anti-condensation"),
    "check": (1, 3, 0, "check"),
    "unknown_startup_detail": (0xFF01, 3, 0, "turning-on"),
    "shutdown": (3, 1, 0, "turning-off"),
    "shutdown_cleaning": (0x0103, 1, 0, "turning-off"),
    "shutdown_loading": (0x0203, 1, 0, "turning-off"),
    "unknown_shutdown_detail": (0xFF03, 1, 0, "turning-off"),
    "shutdown_with_working_category": (3, 3, 0, "turning-off"),
    "unknown_working_phase": (0xFFFF, 3, 0, "working"),
    "standby_over_startup": (1, 2, 0, "standby"),
    "cold_test_over_startup": (1, 5, 0, "cold-test"),
    "screw_loading_over_startup": (1, 6, 0, "feed-screw-loading"),
    "cooling": (4, 0, 0, "cooling-down"),
    "cooling_with_alarm": (4, 4, 1, "cooling-down"),
    "unknown_cooling_detail": (0xFF04, 4, 0, "cooling-down"),
    "cooling_with_unknown_category": (4, 0xFFFF, 255, "cooling-down"),
    "standby_unknown_phase": (0xFFFF, 2, 0, "standby"),
    "unknown_category": (0, 7, 0, None),
    "power_on_unknown_phase": (0xFFFF, 0, 0, "power-on"),
    "all_unknown": (0xFFFF, 0xFFFF, 0, None),
    "alarm_without_code": (2, 4, 0, None),
    "unknown_alarm_code": (2, 0xAB04, 0xFFFF, None),
    "packed_non_alarm_category": (2, 0x0400, 1, "on"),
    "alarm_over_startup": (1, 4, 1, "alarm-a01"),
    "alarm_over_shutdown": (3, 4, 1, "alarm-a01"),
    "alarm_over_shutdown_detail": (0x0103, 4, 1, "alarm-a01"),
    "alarm_low_byte": (3, 4, 0x0501, "alarm-a01"),
    "alarm_99_low_byte": (3, 4, 0x0163, "alarm-a99"),
    "alarm_empty_low_byte": (3, 4, 0x0100, None),
    "shutdown_over_unrelated_alarm_word": (3, 1, 1, "turning-off"),
}


@pytest.fixture(params=BLE_CURRENT_STATE_CASES)
def ble_current_state_case(request):
    """Share every confirmed decoder case while HA scenarios select meaningful boundaries."""
    return BLE_CURRENT_STATE_CASES[request.param]


@pytest.fixture
def entry(hass):
    """Register a pretend account with Home Assistant."""
    config_entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="test-user",
        data={"username": "test-user", "password": "test-password"},
    )
    config_entry.add_to_hass(hass)
    return config_entry


@pytest.fixture
def stove_info_payload():
    """Describe the living-room stove and the IDs used to address it."""
    return {
        "Node": {
            "Id": "device-1",
            "Name": "Living Room",
            "UniqueCode": "SERIAL-001",
            "ModelId": "model-1",
            "SensorSetTypeId": "sensors-1",
        },
        "AccessControl": {},
    }


@pytest.fixture
def configuration():
    """Build a sensor description, allowing a test to change specific details."""

    def build(name, kind=ControlValueType.INT.value, **overrides):
        sensor_description = {
            "SensorName": name,
            "SensorId": f"id-{name}",
            "Type": kind,
            "Visible": True,
            "Enabled": True,
            "Min": "1",
            "Max": "5",
            "Variants": [],
            "Mappings": {},
        }
        sensor_description.update(overrides)
        return sensor_description

    return build


@pytest.fixture
def model_payload(configuration):
    """Describe our pretend stove's controls and newer-model ping protocol."""

    def group(name, configs):
        """Keep related controls together, just as the cloud response does."""
        return {
            "ConfigurationName": name,
            "ConfigurationId": f"config-{name}",
            "Timed": False,
            "Limitations": None,
            "Configurations": configs,
        }

    # Most clock fields are numbers; the AM/PM flag is a yes/no value.
    clock_configurations = []
    for sensor_name in (
        "giorno_sett",
        "anno",
        "mese",
        "giorno",
        "ore",
        "minuti",
        "secondi",
        "am_pm",
    ):
        if sensor_name == "am_pm":
            sensor_type = ControlValueType.BOOLEAN.value
        else:
            sensor_type = ControlValueType.INT.value
        clock_configurations.append(configuration(sensor_name, sensor_type))

    return {
        "ModelName": "Synthetic Air Stove",
        "ModelId": "model-1",
        "SensorSetTypeId": "sensors-1",
        "SensorIds": [],
        "Properties": [],
        "ModelConfigurations": [
            group(
                "Spegnimento",
                [configuration("com_on_off", ControlValueType.BOOLEAN.value)],
            ),
            group(
                "Set_amb_temp",
                [
                    configuration(
                        "set_amb1", ControlValueType.DOUBLE.value, Min="5", Max="35"
                    ),
                ],
            ),
            group(
                "set_mod",
                [
                    configuration(
                        "mod_funz",
                        Variants=["manual", "dynamic", "comfort"],
                        Mappings={"manual": 0, "dynamic": 1, "comfort": 2},
                    ),
                ],
            ),
            group("Manuale", [configuration("set_vent_v1")]),
            group("Auto", [configuration("set_vent_v1", Enabled=False)]),
            group("Set_pot", [configuration("set_pot_man")]),
            group(
                "Start&Stop",
                [
                    configuration("att_eco", ControlValueType.BOOLEAN.value),
                    configuration("rit_usc_standby", Min="0", Max="120"),
                ],
            ),
            group("Toni", [configuration("toni_buzz", Min="1", Max="2")]),
            group(
                "Reset Allarme",
                [
                    configuration("com_reset_allarm", ControlValueType.BOOLEAN.value),
                ],
            ),
            group("Orodatario", clock_configurations),
            group(
                "cod_for_spe_mqtt",
                [configuration("cod_for_spe_mqtt", Mappings={"Ping": 1122})],
            ),
        ],
    }


@pytest.fixture
def controller(stove_info_payload, model_payload):
    """Stand in for the cloud while keeping the real response-parsing code."""
    mocked_controller = AsyncMock(spec=MaestroController)
    mocked_controller.lifecycle_for.side_effect = MockedController(None).lifecycle_for
    mocked_controller.is_authenticated = True
    mocked_controller.supports_firmware_metadata = False
    mocked_controller.get_consumption_for_stove.return_value = ConsumptionHistory(
        days=(), total=0, vs_previous_interval=None
    )
    mocked_controller.get_counters_for_stove.return_value = Counters({})
    mocked_controller.retrieve_linked_stove_infos.return_value = [
        StoveInfo(deepcopy(stove_info_payload))
    ]
    mocked_controller.get_stove_model_for_stove.return_value = Model(
        deepcopy(model_payload)
    )
    mocked_controller.get_stove_state_for_stove.return_value = State(
        {
            "temp_amb_install": 20.5,
            "set_amb1": 22.0,
            "mod_lav_att": "manual",
            "IsInError": False,
            "last_alarm": "A00",
        }
    )
    mocked_controller.get_stove_status_for_stove.return_value = Status(
        {
            "IsConnected": True,
            "stato_stufa": 3,
            "fase_op": "working",
            "mod_lav_att": "manual",
            "temp_amb_install": 20.5,
            "set_amb1": 22.0,
            "IsInError": False,
            "set_vent_v1": 3,
            "silent_enabled": False,
            "set_pot_man": 3,
            "rit_usc_standby": 15,
            "att_eco": True,
            "toni_buzz": 1,
            "anno": 2026,
            "mese": 10,
            "giorno": 30,
            "ore": 14,
            "minuti": 20,
            "secondi": 10,
            "giorno_sett": 4,
            "am_pm": True,
            "sm_nome_app": "DM2.AIR",
            "sm_sn": "BOARD-001",
            "sm_vs_app": "01.02.003",
            "mc_vs_app": "3",
            "nome_banca_dati_sel": "database",
        }
    )
    return mocked_controller


@pytest.fixture
async def stove(controller, hass, entry):
    """Load and refresh the stove, so tests start with known readings.

    Tests checking request counts reset the controller's recorded calls first:
    this initial refresh has already made requests.
    """
    stove_info = controller.retrieve_linked_stove_infos.return_value[0]
    living_room_stove = MaestroStove(
        controller,
        stove_info,
    )
    await living_room_stove.async_init()
    await living_room_stove.refresh()
    return living_room_stove


@pytest.fixture
async def coordinator(hass, entry, stove, controller):
    """Provide normal refresh ownership and clean up native timers after standalone scenarios."""
    account = MaestroAccount(controller, [stove])
    account_coordinator = MczAccountCoordinator(hass, entry, "test-account", account)
    account_coordinator.last_update_success = True
    account_coordinator.update_data_after_set = AsyncMock()
    entry.runtime_data = MczRuntimeData(
        account=account, coordinator=account_coordinator
    )
    yield account_coordinator
    await account_coordinator.async_shutdown()


@pytest.fixture
def ble_device():
    """Provide an already resolved device, with no scanner or physical adapter."""
    from bleak.backends.device import BLEDevice

    return BLEDevice(
        "AA:BB:CC:DD:EE:FF",
        "MCZ",
        {"source": "test-adapter", "path": "/org/bluez/hci0/dev_AA_BB_CC_DD_EE_FF"},
    )


@pytest.fixture
def ble_setup_settle_delay(monkeypatch):
    """Skip idle settling in hardware-free tests while retaining its real value for timing scenarios."""
    from custom_components.maestro_mcz.maestro.ble import ble_client

    delay = ble_client._SETUP_SETTLE_DELAY
    monkeypatch.setattr(ble_client, "_SETUP_SETTLE_DELAY", 0.0)
    return delay


@pytest.fixture
def ble_gatt(ble_setup_settle_delay):
    """Stand in for GATT, including the negotiated write-without-response limit."""
    from types import SimpleNamespace
    from unittest.mock import Mock

    from habluetooth import HaBleakClientWrapper

    gatt = Mock(spec=HaBleakClientWrapper)
    gatt.is_connected = True
    gatt.services.get_characteristic.return_value = SimpleNamespace(
        max_write_without_response_size=244
    )
    with patch("habluetooth.wrappers.get_manager", return_value=Mock()):
        yield gatt


@pytest.fixture
def ble_connector(monkeypatch, ble_gatt):
    """Replace only connection establishment; retain the real MCZ exchange code."""
    from custom_components.maestro_mcz.maestro.ble import ble_client

    connector = AsyncMock(return_value=ble_gatt)
    monkeypatch.setattr(ble_client, "establish_connection", connector)
    return connector


@pytest.fixture
async def connected_ble_client(ble_device, ble_connector):
    """Open one explicit session and close it after each hardware-free scenario."""
    from custom_components.maestro_mcz.maestro.ble.ble_client import MczBleClient

    client = MczBleClient()
    await client.connect(ble_device)
    yield client
    await client.disconnect()


@pytest.fixture
def ble_reply(ble_gatt):
    """Deliver one encrypted reply through the actual subscribed notification callback."""

    def reply(client, pdu):
        async def write(*args, **kwargs):
            callback = ble_gatt.start_notify.await_args.args[1]
            callback(None, bytearray(client._build_frame(pdu)))

        ble_gatt.write_gatt_char.side_effect = write

    return reply
