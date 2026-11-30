"""Read saved BLE diagnostics without connecting to Bluetooth hardware."""

import asyncio
import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Self, cast

from ...features.identity import StoveIdentity
from .controller_interface import BleRegisterValues, MaestroBleControllerInterface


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


def parse_mocked_diagnostics(
    data: object, *, identity: StoveIdentity
) -> BleDiagnosticsRecording:
    """Validate saved BLE diagnostics against the caller's stove identity.

    Version 1 requires format ``maestro_ble_registers``, integer ``version``,
    ``identity.unique_code``, an aware ISO ``captured_at``, and ``registers``:
    a list of nonoverlapping blocks with integer ``address`` and ``values``.
    These are already-decoded unsigned Modbus words, without feature meanings
    or a claim that the file is a captured BLE wire exchange.
    ``identity.serial_number`` and opaque hex-string ``raw_evidence`` are
    optional. Evidence is retained separately and never used to derive words.
    Existing Cloud diagnostics and historical BLE snapshots are not this format.
    """
    diagnostics = _object(data, "Mocked BLE diagnostics")
    if diagnostics.get("format") != "maestro_ble_registers":
        raise ValueError("Unsupported mocked BLE diagnostics format")
    version = diagnostics.get("version")
    if type(version) is not int or version != 1:
        raise ValueError("Unsupported mocked BLE diagnostics version")
    recorded_identity = _object(diagnostics.get("identity"), "Mocked BLE identity")
    unique_code = recorded_identity.get("unique_code")
    if (
        not isinstance(unique_code, str)
        or not unique_code.strip()
        or unique_code != identity.unique_code
    ):
        raise ValueError("Mocked BLE identity must match the physical unique_code")
    serial = recorded_identity.get("serial_number")
    if serial is not None and (not isinstance(serial, str) or not serial.strip()):
        raise ValueError("Mocked BLE serial_number must be nonempty text or null")
    if (
        serial is not None
        and identity.serial_number is not None
        and serial != identity.serial_number
    ):
        raise ValueError("Mocked BLE serial_number does not match the physical stove")
    timestamp = diagnostics.get("captured_at")
    if not isinstance(timestamp, str) or not timestamp.strip():
        raise ValueError("Mocked BLE captured_at must be an aware ISO timestamp")
    try:
        captured_at = datetime.fromisoformat(timestamp)
    except ValueError as err:
        raise ValueError(
            "Mocked BLE captured_at must be an aware ISO timestamp"
        ) from err
    if captured_at.utcoffset() is None:
        raise ValueError("BLE capture timestamp must be timezone-aware")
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
        result = BleRegisterValues(
            address, tuple(values), captured_at, origin="mocked_diagnostics"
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


class MockedBleController(MaestroBleControllerInterface):
    """Read saved diagnostics without simulating a Bluetooth connection."""

    def __init__(self, recording: BleDiagnosticsRecording) -> None:
        self.recording = recording
        self._active = False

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
    def identity(self) -> StoveIdentity:
        return self.recording.identity

    @property
    def serial(self) -> str | None:
        """Return recorded metadata, not a serial read from connected hardware."""
        return self.recording.recorded_serial

    @property
    def is_connected(self) -> bool:
        return False

    async def async_start(self) -> None:
        self._active = True

    async def async_stop(self) -> None:
        self._active = False

    async def read_registers(self, address: int, count: int) -> BleRegisterValues:
        if not self._active:
            raise MockedBleControllerInactiveError(
                "Mocked BLE controller is not active"
            )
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
        requested = range(address, address + count)
        if any(index not in words for index in requested):
            raise MockedBleRegistersMissingError(
                "Requested registers are absent from BLE diagnostics"
            )
        return BleRegisterValues(
            address,
            tuple(words[index] for index in requested),
            self.recording.captured_at,
            origin="mocked_diagnostics",
        )

    async def write_register(self, address: int, value: int) -> None:
        raise NotImplementedError(
            "Mocked BLE diagnostics do not implement register writes"
        )
