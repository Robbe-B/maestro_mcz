"""Retain the supported saved-diagnostics formats at one file boundary.

The unversioned baseline is the exporter tagged 1.9.0 (c8c44e05); the organized
layout starts at schema version one, independently of integration releases.
"""

from dataclasses import dataclass
from typing import Literal, NotRequired, TypedDict

CURRENT_DIAGNOSTICS_VERSION: Literal[1] = 1


class LegacyCloudSnapshot(TypedDict):
    """Describe the unversioned Cloud snapshot retained for older downloads."""

    Id: str
    Name: str
    ModelId: str
    SensorSetTypeId: str
    UniqueCode: str
    Model: dict[str, object] | None
    State: dict[str, object] | None
    Status: dict[str, object] | None


LegacyDiagnosticsDevice = TypedDict(
    "LegacyDiagnosticsDevice",
    {
        "coordinator.stove_data": LegacyCloudSnapshot,
        "consumption": NotRequired[dict[str, object] | None],
        "counters": NotRequired[dict[str, object] | None],
    },
)


class LegacyDiagnosticsPayload(TypedDict):
    """Describe the released, unversioned diagnostics device collection."""

    config_entry_data: dict[str, object]
    devices: dict[str, LegacyDiagnosticsDevice]
    options: dict[str, object]


class DiagnosticsIdentity(TypedDict):
    """Keep the shared device identity separate from either transport."""

    name: str
    unique_code: str
    serial_number: str | None
    model_name: str | None


class DiagnosticsModel(TypedDict):
    """Retain the original model and its provenance without replaying it live."""

    model_id: str | None
    sensor_set_type_id: str | None
    source: Literal["cloud", "saved_cloud_model"]
    fetched_at: str | None
    definition: dict[str, object] | None
    deferred_features: dict[str, object]


class CloudDiagnosticsSnapshot(TypedDict):
    """Retain nullable raw replies and independently collected Cloud statistics."""

    device_id: str
    connection: dict[str, object]
    State: dict[str, object] | None
    Status: dict[str, object] | None
    consumption: dict[str, object] | None
    counters: dict[str, object] | None


class BleDiagnosticsSnapshot(TypedDict):
    """Keep Bluetooth connection facts and its separately owned recording."""

    connection: dict[str, object]
    snapshot: dict[str, object] | None


class DiagnosticsDeviceV1(TypedDict):
    """Describe one physical device in the organized version-one export."""

    identity: DiagnosticsIdentity
    model: DiagnosticsModel
    connection: dict[str, object]
    cloud: CloudDiagnosticsSnapshot | None
    ble: BleDiagnosticsSnapshot


class DiagnosticsConfiguration(TypedDict):
    """Keep account-entry settings separate from entity/device state."""

    entry: dict[str, object]
    options: dict[str, object]


class DiagnosticsPayloadV1(TypedDict):
    """Describe the version-one payload, before an optional HA envelope."""

    schema_version: Literal[1]
    captured_at: str
    configuration: DiagnosticsConfiguration
    devices: dict[str, DiagnosticsDeviceV1]


@dataclass(frozen=True)
class DiagnosticsFile:
    """Expose the recognized version and devices to their owning readers."""

    schema_version: Literal[0, 1]
    devices: dict[str, dict[str, object]]


def _object(value: object, label: str) -> dict[str, object]:
    """Reject malformed containers before transport-specific fields are read."""
    if not isinstance(value, dict) or any(not isinstance(key, str) for key in value):
        raise TypeError(f"{label} must be an object with string keys")
    return value


def _read_legacy(payload: dict[str, object]) -> DiagnosticsFile:
    """Read the retained unversioned release format, not a BLE recording."""
    devices = _object(payload.get("devices"), "Legacy diagnostics devices")
    parsed_devices: dict[str, dict[str, object]] = {}
    for name, value in devices.items():
        device = _object(value, f"Legacy diagnostics device {name!r}")
        _object(
            device.get("coordinator.stove_data"),
            f"Legacy diagnostics device {name!r} Cloud snapshot",
        )
        parsed_devices[name] = device
    return DiagnosticsFile(schema_version=0, devices=parsed_devices)


def _read_v1(payload: dict[str, object]) -> DiagnosticsFile:
    """Read version one's organized device containers without decoding replies."""
    devices = _object(payload.get("devices"), "Version 1 diagnostics devices")
    parsed_devices: dict[str, dict[str, object]] = {}
    for name, value in devices.items():
        device = _object(value, f"Version 1 diagnostics device {name!r}")
        for field in ("identity", "model", "connection", "ble"):
            _object(device.get(field), f"Diagnostics device {name!r} {field}")
        if "cloud" not in device:
            raise ValueError(f"Diagnostics device {name!r} lacks cloud")
        if device["cloud"] is not None:
            _object(device["cloud"], f"Diagnostics device {name!r} cloud")
        parsed_devices[name] = device
    return DiagnosticsFile(schema_version=1, devices=parsed_devices)


def parse_diagnostics_file(data: object) -> DiagnosticsFile:
    """Unwrap HA downloads and dispatch only explicitly supported file formats.

    Version zero identifies the known unversioned release layout, not an accepted
    explicit version number. Standalone ``maestro_ble_registers`` recordings use
    a different format/version namespace and remain the BLE reader's concern.
    """
    envelope = _object(data, "Diagnostics file")
    payload = _object(envelope.get("data", envelope), "Diagnostics payload")
    if "format" in payload:
        raise ValueError("Standalone recordings are not integration diagnostics")
    if "schema_version" not in payload:
        return _read_legacy(payload)
    version = payload["schema_version"]
    if type(version) is not int or version != 1:
        raise ValueError(f"Unsupported diagnostics schema_version: {version!r}")
    return _read_v1(payload)
