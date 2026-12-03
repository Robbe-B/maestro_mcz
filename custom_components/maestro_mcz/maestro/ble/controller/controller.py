"""Temporary BLE identity checks and the unwired runtime controller boundary."""

import struct

from bleak.backends.device import BLEDevice

from ...features.identity import StoveIdentity
from ..ble_client import MczBleClient, MczBleProtocolError
from .controller_interface import BleRegisterValues, MaestroBleControllerInterface

_SERIAL_REGISTER = 0x0ADC
_SERIAL_WORD_COUNT = 8


async def async_read_serial_number(client: MczBleClient) -> str:
    """Read the verified serial block; the caller owns the connection lifecycle."""
    words = await client.read_registers(_SERIAL_REGISTER, _SERIAL_WORD_COUNT)
    if len(words) != _SERIAL_WORD_COUNT or any(
        type(word) is not int or not 0 <= word <= 0xFFFF for word in words
    ):
        raise MczBleProtocolError("Invalid BLE serial-number register block")
    raw = b"".join(struct.pack("<H", word) for word in words)
    try:
        serial = raw.split(b"\x00", 1)[0].decode("ascii").strip()
    except UnicodeDecodeError as error:
        raise MczBleProtocolError("Invalid ASCII BLE serial number") from error
    if not serial or any(not character.isprintable() for character in serial):
        raise MczBleProtocolError("Invalid BLE serial number")
    return serial


async def async_identify_stove(device: BLEDevice) -> str:
    """Read only physical identity, then release BLE so Cloud can resume.

    BLE_UPDATE reads eight serial words at 0x0ADC. Unlike numeric Modbus
    fields, each serial word stores its first ASCII character in the low byte.
    No stove-feature bindings or long-lived controller are enabled here.
    """
    client = MczBleClient()
    try:
        await client.connect(device)
        return await async_read_serial_number(client)
    finally:
        await client.disconnect()


class MaestroBleController(MaestroBleControllerInterface):
    """Reserve live BLE ownership without starting discovery or connections."""

    def __init__(self, identity: StoveIdentity) -> None:
        self._identity = identity

    @property
    def identity(self) -> StoveIdentity:
        """Return supplied physical identity, not information read over BLE."""
        return self._identity

    @property
    def serial(self) -> str | None:
        """Return known metadata without pretending to query hardware."""
        return self.identity.serial_number

    @property
    def is_connected(self) -> bool:
        return False

    async def async_start(self) -> None:
        raise NotImplementedError("Live BLE connections are not implemented")

    async def async_stop(self) -> None:
        raise NotImplementedError("Live BLE connections are not implemented")

    async def read_registers(self, address: int, count: int) -> BleRegisterValues:
        raise NotImplementedError(
            "Live BLE controller register reads are not implemented"
        )

    async def write_register(self, address: int, value: int) -> None:
        raise NotImplementedError(
            "Live BLE controller register writes are not implemented"
        )
