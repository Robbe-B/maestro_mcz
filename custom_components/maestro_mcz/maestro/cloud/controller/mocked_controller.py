"""Supply Cloud responses from saved diagnostics without making HTTP requests."""

import asyncio
import json
import logging
import os
from collections.abc import Callable
from datetime import date
from pathlib import Path

from ...diagnostics_formats import parse_diagnostics_file
from ...features.identity import StoveIdentity
from ..requests.activate_program import ProgramCommand
from ..response_types import JsonObject, require_json_object
from ..responses.consumption import ConsumptionHistory
from ..responses.counters import Counters
from ..responses.model import Model
from ..responses.state import State
from ..responses.status import Status
from ..responses.stove_info import AccessControl, Node, StoveInfo
from .controller import MaestroConnectionException
from .controller_interface import MaestroControllerInterface
from .lifecycle import CloudDeviceLifecycle

_LOGGER = logging.getLogger(__name__)


def _normalize_mocked_report(report: object) -> JsonObject:
    """Adapt versioned exports to the historical, private Cloud replay shape.

    Accept Home Assistant's ``data`` envelope or a recognized direct payload.
    Cloud-less devices have no HTTP replies to replay and are explicitly skipped.
    Redacted physical identities are never restored; replay keeps its existing
    synthetic identity based on the saved name and Cloud/model IDs.
    """
    parsed = parse_diagnostics_file(report)
    if parsed.schema_version == 0:
        legacy = require_json_object(report)
        return legacy if "data" in legacy else {"data": legacy}
    normalized_devices: JsonObject = {}
    for display_name, device in parsed.devices.items():
        if device["cloud"] is None:
            _LOGGER.warning(
                "Skipping diagnostics device %s: no Cloud snapshot to replay",
                display_name,
            )
            continue
        cloud = require_json_object(device["cloud"])
        identity = require_json_object(device.get("identity"))
        model = require_json_object(device.get("model"))
        stove_data = {
            "Id": cloud.get("device_id"),
            "Name": identity.get("name"),
            "ModelId": model.get("model_id"),
            "SensorSetTypeId": model.get("sensor_set_type_id"),
            "Model": model.get("definition"),
            "State": cloud.get("State"),
            "Status": cloud.get("Status"),
        }
        for field in ("Id", "Name", "ModelId", "SensorSetTypeId"):
            if not isinstance(stove_data[field], str) or not stove_data[field]:
                raise ValueError(
                    f"Cloud diagnostics device {display_name!r} requires {field}"
                )
        for field in ("Model", "State", "Status"):
            if stove_data[field] is not None:
                require_json_object(stove_data[field])
        normalized_devices[display_name] = {
            "coordinator.stove_data": stove_data,
            "consumption": cloud.get("consumption"),
            "counters": cloud.get("counters"),
        }
    return {"data": {"devices": normalized_devices}}


def _load_mocked_file(file_path: str) -> JsonObject:
    """Read diagnostics and convert only exact integer firmware to legacy text."""
    with open(file_path) as file:
        data = _normalize_mocked_report(json.load(file))
    for device in data["data"]["devices"].values():
        saved_status = device["coordinator.stove_data"].get("Status")
        if saved_status is not None:
            firmware = saved_status.get("sm_vs_app")
            if type(firmware) is int:
                saved_status["sm_vs_app"] = str(firmware)
    return data


def _get_mocked_files(folder_path: str) -> list[str]:
    """List, filter, and sort saved reports from a folder."""
    file_paths = []
    for file in os.listdir(folder_path):
        full_path = Path(folder_path) / file
        if full_path.is_file():
            file_paths.append(str(full_path))
    return sorted(file_paths, key=lambda path: (os.path.getmtime(path), path))


class MockedController(MaestroControllerInterface):
    """Implement the controller contract from saved reports without HTTP.

    Own saved-diagnostics compatibility and simulated command completion, not live
    account-membership guarantees or Home Assistant entity behavior.
    """

    def __init__(self, folder_path: str | None) -> None:
        """Initialize the MockedController."""
        self._mocked_stoves: dict[tuple[str, str], MockedStove] = {}
        self._folder_path = folder_path
        self._username = "username"
        self._password = "password"
        self._is_authenticated = True
        self._token = "token"
        self._lifecycles: dict[str, CloudDeviceLifecycle] = {}

    def lifecycle_for(self, device: StoveIdentity) -> CloudDeviceLifecycle:
        """Use the same per-stove admission as live Cloud, without a network client."""
        if device.unique_code not in self._lifecycles:
            self._lifecycles[device.unique_code] = CloudDeviceLifecycle()
        return self._lifecycles[device.unique_code]

    @property
    def is_authenticated(self) -> bool:
        """Returns the current authentication state."""
        return self._is_authenticated

    @property
    def supports_firmware_metadata(self) -> bool:
        """Diagnostics recordings contain no live firmware catalogue."""
        return False

    async def make_request(
        self,
        method: str,
        url: str,
        headers: dict[str, str] | None = None,
        body: object = None,
    ) -> None:
        """Simulates making a request to the API (not in mocked implementation)."""
        pass  # noqa: PIE790

    async def retrieve_linked_stove_infos(
        self, *, require_unique_codes: bool = False
    ) -> list[StoveInfo]:
        """Simulates getting information about the stoves linked to the user account. (from json mock files)."""
        if require_unique_codes:
            raise MaestroConnectionException(
                "Saved diagnostics do not provide current cloud account membership"
            )
        # fill the mocked controller with stove models from the json file(s)
        self._mocked_stoves.clear()
        file_paths = await self.get_mocked_files()
        if file_paths is not None:
            for _file_path in file_paths:
                try:
                    loop = asyncio.get_running_loop()
                    data = await loop.run_in_executor(
                        None, _load_mocked_file, _file_path
                    )
                    devices = data["data"]["devices"]
                    for stove in list(devices.values()):
                        stove_data = stove["coordinator.stove_data"]
                        node = Node(None, True)
                        node.id = stove_data["Id"]
                        node.name = stove_data["Name"]
                        node.model_id = stove_data["ModelId"]
                        node.sensor_set_type_id = stove_data["SensorSetTypeId"]
                        node.unique_code = (
                            stove_data["Name"]
                            + "_"
                            + stove_data["Id"]
                            + "_"
                            + stove_data["ModelId"]
                        )
                        maestro_stove_data = StoveInfo(None, True)
                        maestro_stove_data.node = node
                        maestro_stove_data.access_control = AccessControl(None, True)

                        model = (
                            Model(stove_data["Model"], True)
                            if stove_data.get("Model") is not None
                            else None
                        )
                        state = (
                            State(stove_data["State"], True)
                            if stove_data.get("State") is not None
                            else None
                        )
                        status = (
                            Status(stove_data["Status"], True)
                            if stove_data.get("Status") is not None
                            else None
                        )
                        if status is not None:
                            status.sm_sn = maestro_stove_data.node.unique_code
                        self._mocked_stoves[(node.id, node.name)] = MockedStove(
                            maestro_stove_data,
                            model,
                            state,
                            status,
                            stove.get("consumption"),
                            stove.get("counters"),
                        )
                except Exception as error:  # noqa: BLE001
                    _LOGGER.error(
                        "Mocked controller failed for (%s) due to a unexpected error: %s",
                        _file_path,
                        error,
                    )
        return [stove.stove_info for stove in self._mocked_stoves.values()]

    async def get_mocked_files(self) -> list[str] | None:
        """Check if there are mocked files, if so returns it."""
        try:
            loop = asyncio.get_running_loop()
            folder_path = self._folder_path
            if folder_path is None:
                return None
            return await loop.run_in_executor(None, _get_mocked_files, folder_path)
        except Exception as e:  # noqa: BLE001
            _LOGGER.debug("Failed to check mocked files: %s", e)
            return None

    async def do_ping_for_stove(self, device_id: str, device_name: str) -> None:
        """Pings the stove to check connectivity."""
        pass  # noqa: PIE790

    async def get_stove_model_for_stove(
        self, model_id: str, device_name: str
    ) -> Model | None:
        """Gets the stove model for a given model ID."""
        stove = next(
            (
                stove
                for stove in self._mocked_stoves.values()
                if stove.stove_info.node is not None
                and stove.stove_info.node.model_id == model_id
                and stove.stove_info.node.name == device_name
            ),
            None,
        )
        if stove:
            return stove.model
        return None

    async def get_stove_status_for_stove(
        self, device_id: str, device_name: str
    ) -> Status | None:
        """Gets the stove status for a given device ID."""
        stove = self._mocked_stoves.get((device_id, device_name))
        if stove:
            return stove.status
        return None

    async def get_stove_state_for_stove(
        self, device_id: str, device_name: str
    ) -> State | None:
        """Gets the stove state for a given device ID."""
        stove = self._mocked_stoves.get((device_id, device_name))
        if stove:
            return stove.state
        return None

    async def activate_program_with_commands_for_stove(
        self,
        device_id: str,
        model_id: str,
        configuration_id: str | None,
        sensor_set_type_id: str,
        commands: list[ProgramCommand],
        callback_on_success: Callable[[], None] | None = None,
    ) -> None:
        """Activate a program on the stove with multiple commands for a given device ID."""
        if callback_on_success is not None:
            callback_on_success()

    async def get_consumption_for_stove(
        self, unique_code: str, anchor_date: date
    ) -> ConsumptionHistory:
        """Use the saved value for the requested day, without Cloud requests."""
        stove = next(
            (
                stove
                for stove in self._mocked_stoves.values()
                if stove.stove_info.node is not None
                and stove.stove_info.node.unique_code == unique_code
            ),
            None,
        )
        if stove is None or stove.consumption is None:
            return ConsumptionHistory(days=(), total=0, vs_previous_interval=None)
        if not isinstance(stove.consumption, dict):
            raise TypeError("Consumption diagnostics must be an object")
        value = stove.consumption.get("value")
        if value is None:
            return ConsumptionHistory(days=(), total=0, vs_previous_interval=None)
        return ConsumptionHistory.from_response(
            {
                "Data": [
                    {"Date": anchor_date.strftime("%Y%m%d"), "Consumption": value}
                ],
                "Total": value,
            }
        )

    async def get_counters_for_stove(
        self, device_id: str, device_name: str
    ) -> Counters:
        """Read saved counters; older diagnostics have no statistics readings."""
        stove = self._mocked_stoves.get((device_id, device_name))
        if stove is None or stove.counters is None:
            return Counters({})
        if not isinstance(stove.counters, dict):
            raise TypeError("Counters diagnostics must be an object")
        values = stove.counters.get("values")
        return Counters(values if values is not None else {})


class MockedStove:
    """Keep one mocked device's parsed replies and optional saved statistics."""

    stove_info: StoveInfo
    model: Model | None
    state: State | None
    status: Status | None
    consumption: object | None = None
    counters: object | None = None

    def __init__(
        self,
        stove_info: StoveInfo,
        model: Model | None,
        state: State | None,
        status: Status | None,
        consumption: object | None = None,
        counters: object | None = None,
    ) -> None:
        """Initialize the MockedStove."""
        self.stove_info = stove_info
        self.model = model
        self.state = state
        self.status = status
        self.consumption = consumption
        self.counters = counters
