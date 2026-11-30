"""Export cached account/coordinator snapshots for Home Assistant diagnostics.

Own export layout and configured-field redaction, without refreshing devices,
sending commands or changing the cached objects used by entity platforms.
"""

from __future__ import annotations

import dataclasses
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant

from .coordinator import MczAccountCoordinator, MczConfigEntry

CONFIG_FIELDS_TO_REDACT = [CONF_USERNAME, CONF_PASSWORD]
DATA_FIELDS_TO_REDACT = ["UniqueCode", "sm_sn", "ssid_wifi", "pwd_wifi", "mac_wifi"]
OPTION_FIELDS_TO_REDACT: list[str] = []


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, config_entry: MczConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    coordinator: MczAccountCoordinator = config_entry.runtime_data.coordinator

    diagnostics_data: dict[str, Any] = {
        "config_entry_data": async_redact_data(
            dict(config_entry.data), CONFIG_FIELDS_TO_REDACT
        ),
        "devices": {},
        "options": async_redact_data(config_entry.options, OPTION_FIELDS_TO_REDACT),
    }

    for shared_stove in coordinator.stoves.values():
        if (
            metadata := coordinator.saved_model_entities(shared_stove.UniqueCode)
        ) is not None:
            diagnostics_data["devices"][shared_stove.Name] = {
                "model_metadata": {
                    "source": "saved_cloud_model",
                    "fetched_at": metadata.saved.fetched_at.isoformat(),
                    "model_id": metadata.saved.request.model_id,
                    "sensor_set_type_id": metadata.saved.request.sensor_set_type_id,
                    "model": dataclasses.asdict(metadata.saved.model),
                },
                "live_readings_available": False,
                "live_commands_available": False,
                "deferred_discovery": dict(metadata.deferred),
            }
            continue
        stove = coordinator.cloud_stove(shared_stove.UniqueCode)
        assert stove.State is not None
        assert stove.Status is not None
        assert stove.Model is not None
        diagnostics_data["devices"][stove.Name] = async_redact_data(
            {
                "coordinator.stove_data": {
                    "Id": stove.Id,
                    "ModelId": stove.ModelId,
                    "SensorSetTypeId": stove.SensorSetTypeId,
                    "Name": stove.Name,
                    "UniqueCode": stove.UniqueCode,
                    "State": dataclasses.asdict(stove.State),
                    "Status": dataclasses.asdict(stove.Status),
                    "Model": dataclasses.asdict(stove.Model),
                },
            },
            DATA_FIELDS_TO_REDACT,
        )
        history = coordinator.consumption_coordinators.get(stove.UniqueCode)
        if history is not None:
            data = history.data
            diagnostics_data["devices"][stove.Name]["consumption"] = {
                "last_update_success": history.last_update_success,
                "consumption_date": data.date.isoformat() if data is not None else None,
                "value": data.value if data is not None else None,
                "last_successful_update": (
                    data.last_updated.isoformat() if data is not None else None
                ),
            }
        counters = coordinator.counters_coordinators.get(stove.UniqueCode)
        if counters is not None:
            counter_data = counters.data
            diagnostics_data["devices"][stove.Name]["counters"] = {
                "last_update_success": counters.last_update_success,
                "values": (
                    dataclasses.asdict(counter_data.values)
                    if counter_data is not None
                    else None
                ),
                "last_successful_update": (
                    counter_data.last_updated.isoformat()
                    if counter_data is not None
                    else None
                ),
            }
    return diagnostics_data
