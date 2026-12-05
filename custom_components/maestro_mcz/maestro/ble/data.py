"""Cached BLE measurements, separate from connection policy and Cloud replies."""

from dataclasses import dataclass
from datetime import datetime

from .controller.controller_interface import BleRegisterValues

ROOM_TEMPERATURE_REGISTER = 806
STATUS_REGISTER = 800
STATUS_WORD_COUNT = 67
SERIAL_REGISTER = 0x0ADC
SERIAL_WORD_COUNT = 8


def decode_room_temperature(registers: BleRegisterValues) -> float | None:
    """Decode only the verified ambient-temperature word, including inside a block."""
    offset = ROOM_TEMPERATURE_REGISTER - registers.address
    if not 0 <= offset < len(registers.values):
        return None
    word = registers.values[offset]
    return (word - 0x10000 if word & 0x8000 else word) / 10


@dataclass(frozen=True)
class BleData:
    """The latest successful measurement batch, not a claim of live availability.

    Each update captures status words 800 through 866 in one read. Only ambient
    temperature is decoded; the other words remain uninterpreted evidence.
    Keep the actual block and local capture time. Identity exchanges are separate.
    """

    registers: tuple[BleRegisterValues, ...] = ()

    @property
    def captured_at(self) -> datetime | None:
        return max((block.captured_at for block in self.registers), default=None)

    @property
    def room_temperature_registers(self) -> BleRegisterValues | None:
        return next(
            (
                block
                for block in self.registers
                if block.address
                <= ROOM_TEMPERATURE_REGISTER
                < block.address + len(block.values)
            ),
            None,
        )

    @property
    def room_temperature(self) -> float | None:
        """Return the captured value even when old; the consumer owns availability."""
        block = self.room_temperature_registers
        return decode_room_temperature(block) if block is not None else None
