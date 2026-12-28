"""Read saved BLE diagnostics without connecting to Bluetooth hardware."""

import asyncio
import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Self, cast

from ...diagnostics_formats import parse_diagnostics_file
from ...features.identity import StoveIdentity
from ..data import BleData
from .controller_interface import BleRegisterValues, MaestroBleControllerInterface
from .lifecycle import BleDeviceLifecycle


class MockedBleControllerInactiveError(Exception):
    """The mocked controller has not been started, or has already stopped."""


class MockedBleRegistersMissingError(LookupError):
    """The recording cannot answer the requested register range."""


@dataclass(frozen=True)
class BleDiagnosticsRecording:
    """Keep saved register words, identity and optional raw evidence separate."""

    identity: StoveIdentity
    captured_at: datetime
    registers: tuple[BleRegisterValues, ...]
    recorded_serial: str | None
    raw_evidence: tuple[str, ...] = ()


def _object(value: object, field: str) -> dict[str, object]:
    if not isinstance(value, dict) or any(not isinstance(key, str) for key in value):
        raise ValueError(f"{field} must be an object with string keys")
    return cast(dict[str, object], value)


def _timestamp(value: object) -> datetime:
    """Keep local recording times aware; never replace missing times with now."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Mocked BLE captured_at must be an aware ISO timestamp")
    try:
        timestamp = datetime.fromisoformat(value)
    except ValueError as err:
        raise ValueError(
            "Mocked BLE captured_at must be an aware ISO timestamp"
        ) from err
    if timestamp.utcoffset() is None:
        raise ValueError("BLE capture timestamp must be timezone-aware")
    return timestamp


def _version1_ble_data(data: object, identity: StoveIdentity) -> dict[str, object]:
    """Select one identity-bearing BLE snapshot from the organized export."""
    report = parse_diagnostics_file(data)
    if report.schema_version != 1:
        raise ValueError("Legacy Cloud diagnostics contain no replayable BLE recording")
    matches = [
        device
        for device in report.devices.values()
        if _object(device.get("identity"), "Diagnostics identity").get("unique_code")
        == identity.unique_code
    ]
    if not matches:
        raise ValueError(
            "BLE recording identity must match the physical unique_code; "
            "redacted diagnostics cannot verify identity"
        )
    if len(matches) != 1:
        raise ValueError("Multiple BLE recordings match the physical stove")
    device = matches[0]
    ble = _object(device.get("ble"), "Diagnostics BLE section")
    snapshot = _object(ble.get("snapshot"), "Diagnostics BLE snapshot")
    return {
        "identity": device["identity"],
        "captured_at": snapshot.get("captured_at"),
        "registers": snapshot.get("registers"),
    }


def parse_mocked_diagnostics(
    data: object, *, identity: StoveIdentity
) -> BleDiagnosticsRecording:
    """Read retained register-recording v1 or organized diagnostics schema v1.

    Version 1 requires format ``maestro_ble_registers``, integer ``version``,
    ``identity.unique_code``, an aware ISO ``captured_at``, and ``registers``:
    a list of nonoverlapping blocks with integer ``address`` and ``values``.
    These are already-decoded unsigned Modbus words, without feature meanings
    or a claim that the file is a captured BLE wire exchange.
    ``identity.serial_number`` and opaque hex-string ``raw_evidence`` are
    optional. Evidence is retained separately and never used to derive words.
    Organized exports retain each block's capture time. Public redacted reports
    cannot establish physical identity and are deliberately rejected for BLE.
    """
    diagnostics = _object(data, "Mocked BLE diagnostics")
    legacy = diagnostics.get("format") == "maestro_ble_registers"
    if legacy:
        version = diagnostics.get("version")
        if type(version) is not int or version != 1:
            raise ValueError("Unsupported mocked BLE diagnostics version")
    elif any(key in diagnostics for key in ("schema_version", "devices", "data")):
        diagnostics = _version1_ble_data(data, identity)
    else:
        raise ValueError("Unsupported mocked BLE diagnostics format")
    recorded_identity = _object(diagnostics.get("identity"), "Mocked BLE identity")
    unique_code = recorded_identity.get("unique_code")
    if (
        not isinstance(unique_code, str)
        or not unique_code.strip()
        or unique_code == "**REDACTED**"
        or unique_code != identity.unique_code
    ):
        raise ValueError("Mocked BLE identity must match the physical unique_code")
    serial = recorded_identity.get("serial_number")
    if serial is not None and (
        not isinstance(serial, str) or not serial.strip() or serial == "**REDACTED**"
    ):
        raise ValueError("Mocked BLE serial_number must be nonempty text or null")
    if (
        serial is not None
        and identity.serial_number is not None
        and serial != identity.serial_number
    ):
        raise ValueError("Mocked BLE serial_number does not match the physical stove")
    captured_at = _timestamp(diagnostics.get("captured_at"))
    blocks = diagnostics.get("registers")
    if not isinstance(blocks, list):
        raise TypeError("Mocked BLE registers must be a list of register blocks")
    registers: list[BleRegisterValues] = []
    addresses: set[int] = set()
    for raw_block in blocks:
        block = _object(raw_block, "Mocked BLE register block")
        address = block.get("address")
        values = block.get("values")
        if type(address) is not int or not isinstance(values, list):
            raise ValueError(
                "BLE register block requires an integer address and list of values"
            )
        # Validate before constructing the typed register result; never coerce booleans or floats.
        if any(type(value) is not int for value in values):
            raise ValueError("BLE register values must be unsigned 16-bit integers")
        block_time = captured_at if legacy else _timestamp(block.get("captured_at"))
        if block_time > captured_at:
            raise ValueError("BLE block capture time exceeds its snapshot capture time")
        if not legacy and block.get("origin") not in ("live", "mocked_diagnostics"):
            raise ValueError("Unsupported recorded BLE register origin")
        result = BleRegisterValues(
            address, tuple(values), block_time, origin="mocked_diagnostics"
        )
        block_addresses = set(range(address, address + len(values)))
        if addresses & block_addresses:
            raise ValueError("Mocked BLE register blocks must not overlap")
        addresses.update(block_addresses)
        registers.append(result)
    evidence = diagnostics.get("raw_evidence", [])
    if not isinstance(evidence, list) or any(
        not isinstance(item, str)
        or not item
        or len(item) % 2
        or any(character not in "0123456789abcdefABCDEF" for character in item)
        for item in evidence
    ):
        raise ValueError("BLE raw_evidence must be a list of opaque hex strings")
    return BleDiagnosticsRecording(
        identity, captured_at, tuple(registers), serial, tuple(evidence)
    )


def _load_mocked_file(
    file_path: Path, identity: StoveIdentity
) -> BleDiagnosticsRecording:
    with file_path.open(encoding="utf-8") as file:
        data: object = json.load(file)
    return parse_mocked_diagnostics(data, identity=identity)


class _RecordedRegisters:
    """Resolve saved words and capture times without acquiring an external connection."""

    def __init__(self, recording: BleDiagnosticsRecording) -> None:
        self.recording = recording

    @property
    def owns_connection(self) -> bool:
        return False

    async def disconnect(self) -> None:
        """Recorded register lookup acquires no external resource to close."""

    async def read_registers(self, address: int, count: int) -> BleRegisterValues:
        if (
            type(address) is not int
            or type(count) is not int
            or not 0 <= address <= 0xFFFF
            or not 1 <= count <= 125
            or address + count > 0x10000
        ):
            raise ValueError("Invalid Modbus holding-register range")
        words = {
            block.address + offset: value
            for block in self.recording.registers
            for offset, value in enumerate(block.values)
        }
        captures = {
            block.address + offset: block.captured_at
            for block in self.recording.registers
            for offset in range(len(block.values))
        }
        requested = range(address, address + count)
        if any(index not in words for index in requested):
            raise MockedBleRegistersMissingError(
                "Requested registers are absent from BLE diagnostics"
            )
        return BleRegisterValues(
            address,
            tuple(words[index] for index in requested),
            # A combined range must not appear newer than its oldest saved word.
            min(captures[index] for index in requested),
            origin="mocked_diagnostics",
        )


class MockedBleController(MaestroBleControllerInterface):
    """Read saved diagnostics without simulating a Bluetooth connection."""

    def __init__(self, recording: BleDiagnosticsRecording) -> None:
        self.data = BleData(recording.registers)
        self._lifecycle = BleDeviceLifecycle(_RecordedRegisters(recording))

    @classmethod
    async def async_from_diagnostics_file(
        cls, file_path: str | Path, *, identity: StoveIdentity
    ) -> Self:
        """Load and validate saved diagnostics without blocking the event loop."""
        recording = await asyncio.to_thread(
            _load_mocked_file, Path(file_path), identity
        )
        return cls(recording)

    @property
    def recording(self) -> BleDiagnosticsRecording:
        return self._lifecycle.client.recording

    @property
    def identity(self) -> StoveIdentity:
        return self.recording.identity

    def lifecycle_for(
        self, device: StoveIdentity
    ) -> BleDeviceLifecycle[_RecordedRegisters]:
        """Scope recording admission exactly like the real single-stove controller."""
        if device.unique_code != self.identity.unique_code:
            raise ValueError("BLE controller belongs to a different stove")
        return self._lifecycle

    @property
    def serial(self) -> str | None:
        """Return recorded metadata, not a serial read from connected hardware."""
        return self.recording.recorded_serial

    @property
    def is_connected(self) -> bool:
        return False

    @property
    def can_start(self) -> bool:
        """The validated recording is already loaded; no external device is needed."""
        return True

    async def async_start(self) -> None:
        self._lifecycle.admitted = True

    async def async_stop(self) -> None:
        await self._lifecycle.async_stop()

    async def read_registers(self, address: int, count: int) -> BleRegisterValues:
        if not self._lifecycle.admitted:
            raise MockedBleControllerInactiveError(
                "Mocked BLE controller is not active"
            )
        return await self._lifecycle.client.read_registers(address, count)

    async def write_register(self, address: int, value: int) -> None:
        raise NotImplementedError(
            "Mocked BLE diagnostics do not implement register writes"
        )

    async def write_registers(self, address: int, values: tuple[int, ...]) -> None:
        raise NotImplementedError(
            "Mocked BLE diagnostics do not implement register writes"
        )
