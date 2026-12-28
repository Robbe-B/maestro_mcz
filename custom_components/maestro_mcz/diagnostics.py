"""Export organized cached evidence without requests or connection changes.

Shared configuration, failover decisions and each transport's own observations
have separate homes. Historical file compatibility belongs to input readers,
not duplicated legacy paths in new exports.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Iterable, Sequence
from datetime import datetime
from typing import Any

from homeassistant.components.diagnostics import REDACTED, async_redact_data
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .const import (
    CONF_BLE_ASSOCIATIONS,
    CONF_CONNECTION_PREFERENCE,
    CONF_STOVE_METADATA,
    MOCKED_FOLDER,
)
from .coordinator import (
    MczAccountCoordinator,
    MczConfigEntry,
    StoveTransportState,
)
from .maestro.ble import feature_bindings as ble_bindings
from .maestro.ble.binding_types import BleReadingBinding
from .maestro.ble.data import SERIAL_REGISTER, SERIAL_WORD_COUNT, BleData
from .maestro.ble.operations.readings import BleReading
from .maestro.cloud.operations.updates import supports_firmware_updates
from .maestro.cloud.stove import CloudStove
from .maestro.diagnostics_formats import CURRENT_DIAGNOSTICS_VERSION
from .maestro.feature_mappings import ConfiguredFeature
from .maestro.features.types import FeatureValue, Reading
from .maestro.stove import MaestroStove

CONFIG_FIELDS_TO_REDACT = [
    CONF_USERNAME,
    CONF_PASSWORD,
    CONF_STOVE_METADATA,
    CONF_BLE_ASSOCIATIONS,
    MOCKED_FOLDER,
]
DATA_FIELDS_TO_REDACT = ["UniqueCode", "sm_sn", "ssid_wifi", "pwd_wifi", "mac_wifi"]


def _connection_diagnostics(
    coordinator: MczAccountCoordinator,
    config_entry: MczConfigEntry,
    stove: MaestroStove,
    state: StoveTransportState | None,
    now: float,
) -> dict[str, Any]:
    """Keep policy and provisional recovery evidence out of measured BLE data."""
    code = stove.UniqueCode
    association = config_entry.data.get(CONF_BLE_ASSOCIATIONS, {}).get(code, {})
    ble_connected = stove.ble is not None and stove.ble.connected
    cloud_connected = stove.cloud is not None and stove.cloud.connected
    return {
        "selected_preference": coordinator.selected_mode(code).value,
        "preference_source": "saved"
        if CONF_CONNECTION_PREFERENCE in association
        else "default",
        "effective_mode": state.effective.value
        if state is not None
        else coordinator.selected_mode(code).value,
        "active_transport": "ble"
        if ble_connected
        else "cloud"
        if cloud_connected
        else None,
        "connection_phase": state.phase if state is not None else "cloud",
        "transition_reason": state.reason if state is not None else None,
        "last_transition": state.changed_at.isoformat()
        if state is not None and state.changed_at is not None
        else None,
        "cloud_check_remaining_seconds": max(0, state.cloud_check_deadline - now)
        if state is not None and state.phase == "checking_cloud"
        else None,
        "retry_in_seconds": max(0, state.retry_at - now) if state is not None else None,
        "ble_retry_blocked": state.blocked if state is not None else None,
        "last_ble_failure": {
            "category": state.last_failure.category,
            "stage": state.last_failure.stage,
            "captured_at": state.last_failure.captured_at.isoformat(),
        }
        if state is not None and state.last_failure is not None
        else None,
        "cloud_retry_in_seconds": max(0, coordinator.cloud_retry_at - now),
        "cloud_reauthentication_pending": coordinator.cloud_auth_failed,
        "recovery_observation": {
            "candidate_source": "cloud.Status.last_stdt",
            "before_disconnect": state.baseline if state is not None else None,
            "last_observed": state.marker if state is not None else None,
            "advances": state.advances if state is not None else 0,
            "unchanged_for_seconds": max(0, now - state.marker_seen_at)
            if state is not None and state.marker_seen_at
            else None,
        },
        "provisional_rules": {
            "cloud_staleness": "A failed/offline update or 60 seconds without LastSTDT advancing starts BLE failover. Unchanged does not prove a stale stove.",
            "cloud_recovery": "Release BLE; require connected status and two LastSTDT advances beyond the retained baseline. Heuristic, not verified stove freshness.",
        },
    }


def _decoded_readings[Operation: Reading[FeatureValue]](
    readings: Sequence[ConfiguredFeature[Operation]], data: BleData
) -> dict[str, Any]:
    """Decode retained evidence through the same typed bindings as live readings."""
    bindings = (
        reading.binding
        for configured in readings
        if isinstance(reading := configured.sources.get("ble"), BleReading)
    )
    return _decoded_bindings(bindings, data)


def _decoded_bindings[T](
    bindings: Iterable[BleReadingBinding[T]], data: BleData
) -> dict[str, Any]:
    """Keep unknown captured values explicit without discovering an HA entity."""
    decoded = {}
    for binding in bindings:
        address = data.address_for(binding)
        block = (
            data.block_for(address, binding.word_count) if address is not None else None
        )
        decoded[binding.feature.key] = (
            {
                "value": data.read(binding),
                "captured_at": block.captured_at.isoformat(),
                "origin": block.origin,
            }
            if block is not None
            else None
        )
    return decoded


def _ble_diagnostics(
    stove: MaestroStove, state: StoveTransportState | None, captured_at: datetime
) -> dict[str, Any]:
    """Serialize actual measurement blocks, not identity exchanges or policy state."""
    snapshot = None
    if state is not None and state.source.controller is not None:
        data = state.source.controller.data
        information = state.source.controller.information
        registers = data.registers + information.registers
        if data.captured_at is not None:
            decoded = {
                **_decoded_readings(state.features.readings, BleData(registers)),
                **_decoded_readings(state.features.binary_readings, data),
                **_decoded_bindings(ble_bindings.SYSTEM_INFO_READINGS, information),
            }
            snapshot = {
                "captured_at": data.captured_at.isoformat(),
                "age_seconds": (captured_at - data.captured_at).total_seconds(),
                "available": any(
                    (configured.data is data or configured.data is information)
                    and configured.available
                    for configured in state.source.operations.iter_readings()
                ),
                "registers": [
                    {
                        "address": block.address,
                        # Retain complete safe captures, never serial-containing words.
                        "values": REDACTED
                        if block.address < SERIAL_REGISTER + SERIAL_WORD_COUNT
                        and block.address + len(block.values) > SERIAL_REGISTER
                        or block.address < 158
                        and block.address + len(block.values) > 150
                        or block.address < 108
                        and block.address + len(block.values) > 100
                        else list(block.values),
                        "captured_at": block.captured_at.isoformat(),
                        "origin": block.origin,
                    }
                    for block in registers
                ],
                "state": decoded,
            }
    return {
        "connection": {
            "configured": stove.ble is not None and stove.ble.configured,
            "connected": stove.ble is not None and stove.ble.connected,
            "client_owned": state.source.reserved if state is not None else False,
        },
        "snapshot": snapshot,
    }


def _firmware_observation_fields(
    group: str | None, version: str | None, firmware_name: str | None
) -> dict[str, Any]:
    """Limit diagnostic text explicitly while retaining normal protocol values verbatim."""
    fields = {"Group": group, "Version": version, "FirmwareName": firmware_name}
    return {
        **{
            key: value[:256] if value is not None else None
            for key, value in fields.items()
        },
        "truncated_fields": [
            key
            for key, value in fields.items()
            if value is not None and len(value) > 256
        ],
    }


def _firmware_diagnostics(stove: CloudStove) -> dict[str, Any]:
    """Explain cached component availability without exposing request addresses or payloads."""
    provider = stove._cloud_provider
    supported = supports_firmware_updates(stove)
    components = {}
    for group in ("board", "panel"):
        value = provider.firmware.get(group)
        reason = None
        if not provider.live_enabled:
            reason = "cloud_inactive"
        elif not supported:
            reason = "unsupported_model_or_controller"
        elif not provider.firmware_update_success:
            reason = (
                "check_in_progress"
                if provider.firmware_result == "in_progress"
                else "check_failed"
                if provider.firmware_attempted_at is not None
                else "not_checked"
            )
        elif group not in provider.firmware_current_groups:
            reason = "missing_current_component"
        elif value is None or value.installed_version is None:
            reason = "missing_installed_version"
        update_reason = None
        if reason is None:
            if value is not None and value.no_applicable_update:
                update_reason = None
            elif group not in provider.firmware_latest_groups:
                update_reason = "missing_latest_component"
            elif value is not None and value.latest_version is None:
                update_reason = "missing_latest_version"
        components[group] = {
            "available": reason is None,
            "unavailable_reason": reason,
            "update_status_unknown_reason": reason or update_reason,
            "update_available": (
                value.effective_latest_version != value.installed_version
                if reason is None and update_reason is None and value is not None
                else None
            ),
            "effective_latest_version": value.effective_latest_version
            if reason is None and value is not None
            else None,
            "latest_version_derivation": "no_applicable_update"
            if reason is None and value is not None and value.no_applicable_update
            else None,
            "current_component_observed": group in provider.firmware_current_groups,
            "latest_component_observed": group in provider.firmware_latest_groups,
        }
    return {
        "last_update_success": provider.firmware_update_success,
        "last_attempt": provider.firmware_attempted_at.isoformat()
        if provider.firmware_attempted_at is not None
        else None,
        "last_result": provider.firmware_result,
        "failed_request": provider.firmware_failed_request
        if provider.firmware_result not in (None, "success", "in_progress")
        else None,
        "components": components,
        "latest_response": {
            "captured_at": provider.firmware_updated_at.isoformat(),
            "stale": not provider.firmware_update_success or not provider.live_enabled,
            "record_count": provider.firmware_latest_observation_count,
            "truncated": (
                provider.firmware_latest_observation_count is not None
                and provider.firmware_latest_observation_count
                > len(provider.firmware_latest_observations)
            ),
            "records": [
                _firmware_observation_fields(
                    observation.group,
                    observation.version,
                    observation.firmware_name,
                )
                for observation in provider.firmware_latest_observations
            ],
        }
        if provider.firmware_updated_at is not None
        else None,
        "values": {
            group: {
                **dataclasses.asdict(value),
                "captured_at": value.captured_at.isoformat(),
            }
            for group, value in provider.firmware.items()
        }
        if provider.firmware_updated_at is not None
        else None,
        "last_successful_update": provider.firmware_updated_at.isoformat()
        if provider.firmware_updated_at is not None
        else None,
    }


def _cloud_diagnostics(
    coordinator: MczAccountCoordinator, shared_stove: MaestroStove
) -> dict[str, Any] | None:
    """Keep original Cloud reply fields and independently scheduled statistics."""
    code = shared_stove.UniqueCode
    if not coordinator.has_cloud_stove(code):
        return None
    stove = coordinator.cloud_stove(code)
    link = shared_stove.cloud
    cloud: dict[str, Any] = {
        "device_id": stove.Id,
        "connection": {
            "configured": link is not None and link.configured,
            "connected": link is not None and link.connected,
            "service_connected": link.service_connected if link is not None else None,
            "stove_connected": link.stove_connected if link is not None else None,
            "last_observed_connected": stove.cloud_observed_connected,
        },
        "State": dataclasses.asdict(stove.State) if stove.State is not None else None,
        "Status": dataclasses.asdict(stove.Status)
        if stove.Status is not None
        else None,
        "consumption": None,
        "counters": None,
    }
    history = coordinator.consumption_coordinators.get(code)
    if history is not None:
        data = history.data
        cloud["consumption"] = {
            "last_update_success": history.last_update_success,
            "consumption_date": data.date.isoformat() if data is not None else None,
            "value": data.value if data is not None else None,
            "last_successful_update": data.last_updated.isoformat()
            if data is not None
            else None,
        }
    provider = stove._cloud_provider
    cloud["counters"] = {
        "last_update_success": provider.counters_update_success,
        "values": dataclasses.asdict(provider.counters)
        if provider.counters is not None
        else None,
        "last_successful_update": provider.counters_updated_at.isoformat()
        if provider.counters_updated_at is not None
        else None,
    }
    cloud["firmware"] = _firmware_diagnostics(stove)
    return async_redact_data(cloud, DATA_FIELDS_TO_REDACT)


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, config_entry: MczConfigEntry
) -> dict[str, Any]:
    """Return one consistently ordered snapshot, including saved-only stoves."""
    coordinator: MczAccountCoordinator = config_entry.runtime_data.coordinator
    captured_at = dt_util.utcnow()
    now = hass.loop.time()
    devices: dict[str, Any] = {}
    for stove in coordinator.stoves.values():
        code = stove.UniqueCode
        state = coordinator.transports.get(code)
        cloud_stove = (
            coordinator.cloud_stove(code) if coordinator.has_cloud_stove(code) else None
        )
        saved = (
            cloud_stove.saved_model
            if cloud_stove is not None
            else coordinator.saved_models.get(code)
        )
        model = cloud_stove.Model if cloud_stove is not None else None
        if model is None and saved is not None:
            model = saved.model
        identity = stove.identity
        # Names are display labels, not unique identities. Do not lose same-name stoves.
        label = stove.Name
        suffix = 2
        while label in devices:
            label = f"{stove.Name} ({suffix})"
            suffix += 1
        devices[label] = {
            "identity": {
                "name": identity.name,
                "unique_code": REDACTED,
                "serial_number": REDACTED
                if identity.serial_number is not None
                else None,
                "model_name": identity.model_name,
            },
            "model": {
                "model_id": cloud_stove.ModelId
                if cloud_stove is not None
                else saved.request.model_id
                if saved is not None
                else None,
                "sensor_set_type_id": cloud_stove.SensorSetTypeId
                if cloud_stove is not None
                else saved.request.sensor_set_type_id
                if saved is not None
                else None,
                "source": "saved_cloud_model"
                if saved is not None
                else "cloud"
                if model is not None
                else None,
                "fetched_at": saved.fetched_at.isoformat()
                if saved is not None
                else None,
                "definition": async_redact_data(
                    dataclasses.asdict(model), DATA_FIELDS_TO_REDACT
                )
                if model is not None
                else None,
                "deferred_features": dict(stove.features.deferred),
            },
            "connection": _connection_diagnostics(
                coordinator, config_entry, stove, state, now
            ),
            "cloud": _cloud_diagnostics(coordinator, stove),
            "ble": _ble_diagnostics(stove, state, captured_at),
        }
    return {
        "schema_version": CURRENT_DIAGNOSTICS_VERSION,
        "captured_at": captured_at.isoformat(),
        "configuration": {
            "entry": async_redact_data(
                dict(config_entry.data), CONFIG_FIELDS_TO_REDACT
            ),
            "options": async_redact_data(
                dict(config_entry.options), CONFIG_FIELDS_TO_REDACT
            ),
        },
        "devices": devices,
    }
