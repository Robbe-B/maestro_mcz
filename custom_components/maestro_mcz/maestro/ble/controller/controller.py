"""Explicit, serial-verified BLE lifecycle and register access."""

import logging
import struct
from collections.abc import Callable
from datetime import UTC, datetime

from bleak.backends.device import BLEDevice
from bleak.exc import BleakError

from ...features.identity import StoveIdentity
from ..binding_types import decode_alarm_history_offset
from ..ble_client import (
    MczBleClient,
    MczBleConnectionError,
    MczBleIdentityError,
    MczBleProtocolError,
)
from ..data import (
    ALARM_HISTORY_HEADER,
    ALARM_HISTORY_RECORD_WORD_COUNT,
    ALARM_HISTORY_START,
    INFORMATION_BLOCKS,
    SERIAL_REGISTER,
    SERIAL_WORD_COUNT,
    BleData,
)
from .controller_interface import BleRegisterValues, MaestroBleControllerInterface
from .lifecycle import BleDeviceLifecycle

_LOGGER = logging.getLogger(__name__)


async def async_read_serial_number(client: MczBleClient) -> str:
    """Read the verified serial block; the caller owns the connection lifecycle."""
    words = await client.read_registers(SERIAL_REGISTER, SERIAL_WORD_COUNT)
    if len(words) != SERIAL_WORD_COUNT or any(
        type(word) is not int or not 0 <= word <= 0xFFFF for word in words
    ):
        raise MczBleProtocolError(
            "Invalid BLE serial-number register block", safe_to_log=True
        )
    raw = b"".join(struct.pack("<H", word) for word in words)
    try:
        serial = raw.split(b"\x00", 1)[0].decode("ascii").strip()
    except UnicodeDecodeError as error:
        raise MczBleProtocolError(
            "Invalid ASCII BLE serial number", safe_to_log=True
        ) from error
    if not serial or any(not character.isprintable() for character in serial):
        raise MczBleProtocolError("Invalid BLE serial number", safe_to_log=True)
    return serial


async def async_identify_stove(device: BLEDevice, *, client: MczBleClient) -> str:
    """Read only physical identity, then release BLE so Cloud can resume.

    Read eight serial words at 0x0ADC. Unlike numeric Modbus
    fields, each serial word stores its first ASCII character in the low byte.
    No stove-feature bindings or long-lived controller are enabled here. The
    caller retains the supplied client until disconnect succeeds.
    """
    try:
        await client.connect(device)
        return await async_read_serial_number(client)
    finally:
        await client.disconnect()


class MaestroBleController(MaestroBleControllerInterface):
    """Own one verified session; callers explicitly schedule connection retries."""

    def __init__(
        self, identity: StoveIdentity, resolve_device: Callable[[], BLEDevice | None]
    ) -> None:
        self._identity = identity
        self._resolve_device = resolve_device
        self._lifecycle = BleDeviceLifecycle(MczBleClient())
        self.address: str | None = None
        self.data = BleData()
        self.information = BleData()

    @property
    def identity(self) -> StoveIdentity:
        """Return supplied physical identity, not information read over BLE."""
        return self._identity

    def lifecycle_for(self, device: StoveIdentity) -> BleDeviceLifecycle[MczBleClient]:
        """Reject cross-stove release; this controller owns exactly one physical link."""
        if device.unique_code != self.identity.unique_code:
            raise ValueError("BLE controller belongs to a different stove")
        return self._lifecycle

    @property
    def serial(self) -> str | None:
        """Return known metadata without pretending to query hardware."""
        return self.identity.serial_number

    @property
    def is_connected(self) -> bool:
        return self._lifecycle.admitted and self._lifecycle.client.is_connected

    @property
    def can_start(self) -> bool:
        """Check injected cached device/path readiness without retaining a candidate."""
        return self.is_connected or self._resolve_device() is not None

    async def async_start(self) -> None:
        """Resolve a current HA device and verify physical identity before use."""
        if self.is_connected:
            return
        device = self._resolve_device()
        if device is None:
            raise MczBleConnectionError("No connectable Bluetooth device is available")
        self.address = device.address
        try:
            await self._lifecycle.client.connect(device)
            if (
                await async_read_serial_number(self._lifecycle.client)
                != self.identity.unique_code
            ):
                raise MczBleIdentityError(
                    "BLE serial does not match the paired stove", safe_to_log=True
                )
            if not self._lifecycle.client.is_connected:
                raise MczBleConnectionError("BLE disconnected during identification")
            self._lifecycle.admitted = True
        except BaseException:
            try:
                await self.async_stop()
            except (BleakError, TimeoutError):
                _LOGGER.exception("BLE identification cleanup failed")
            raise

    async def async_stop(self) -> None:
        """Retain the client object if cleanup fails, preventing overlapping links."""
        await self._lifecycle.async_stop()

    async def read_registers(self, address: int, count: int) -> BleRegisterValues:
        registers = await self._read_register_values(address, count)
        self.data = BleData(
            tuple(
                block
                for block in self.data.registers
                if block.address + len(block.values) <= address
                or address + count <= block.address
            )
            + (registers,)
        )
        return registers

    async def _read_register_values(
        self, address: int, count: int
    ) -> BleRegisterValues:
        if not self.is_connected:
            raise MczBleConnectionError("BLE identity has not been verified")
        words = await self._lifecycle.client.read_registers(address, count)
        if len(words) != count:
            raise MczBleProtocolError(
                "Invalid BLE register reply length", safe_to_log=True
            )
        return BleRegisterValues(address, tuple(words), datetime.now(UTC), "live")

    async def async_refresh_information(self) -> None:
        """Capture session information and one coherent newest stored alarm, separately from live values."""
        blocks = {
            block.address: block
            for block in self.information.registers
            if any(block.address == item.address for item in INFORMATION_BLOCKS)
        }
        for definition in INFORMATION_BLOCKS:
            registers = await self._read_register_values(
                definition.address, definition.word_count
            )
            blocks[registers.address] = registers
            # Retain successful captures for diagnostics even if the following exchange fails.
            self.information = BleData(tuple(blocks.values()))
        header = await self._read_register_values(
            ALARM_HISTORY_HEADER.address, ALARM_HISTORY_HEADER.word_count
        )
        captures = BleData((header,))
        offset = decode_alarm_history_offset(header.values)
        if offset is not None:
            record = await self._read_register_values(
                ALARM_HISTORY_START + offset, ALARM_HISTORY_RECORD_WORD_COUNT
            )
            confirmed = await self._read_register_values(
                ALARM_HISTORY_HEADER.address, ALARM_HISTORY_HEADER.word_count
            )
            if confirmed.values == header.values:
                captures = BleData((header, record))
            else:
                _LOGGER.warning(
                    "BLE alarm history changed during acquisition; last alarm is unavailable"
                )
                captures = BleData((confirmed,))
        self.information = BleData(tuple(blocks.values()) + captures.registers)

    async def write_register(self, address: int, value: int) -> None:
        if not self.is_connected:
            raise MczBleConnectionError("BLE identity has not been verified")
        await self._lifecycle.client.write_register(address, value)

    async def write_registers(self, address: int, values: tuple[int, ...]) -> None:
        if not self.is_connected:
            raise MczBleConnectionError("BLE identity has not been verified")
        await self._lifecycle.client.write_registers(address, values)
