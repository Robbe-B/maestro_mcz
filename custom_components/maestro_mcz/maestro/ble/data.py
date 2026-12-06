"""Cached BLE measurements, separate from connection policy and Cloud replies."""

from dataclasses import dataclass
from datetime import datetime

from .binding_types import BleReadingBinding
from .controller.controller_interface import BleRegisterValues

STATUS_REGISTER = 800
STATUS_WORD_COUNT = 67
SERIAL_REGISTER = 0x0ADC
SERIAL_WORD_COUNT = 8


@dataclass(frozen=True)
class BleData:
    """The latest successful measurement batch, not a claim of live availability.

    Each update captures status words 800 through 866 in one read. Bindings
    decode only declared values; other words remain uninterpreted evidence.
    Keep the actual block and local capture time. Identity exchanges are separate.
    """

    registers: tuple[BleRegisterValues, ...] = ()

    @property
    def captured_at(self) -> datetime | None:
        return max((block.captured_at for block in self.registers), default=None)

    def block_for(self, address: int, word_count: int = 1) -> BleRegisterValues | None:
        """Find actual captured words without inventing missing ranges."""
        return next(
            (
                block
                for block in self.registers
                if block.address <= address
                and address + word_count <= block.address + len(block.values)
            ),
            None,
        )

    def read[T](self, binding: BleReadingBinding[T]) -> T | None:
        """Decode from the containing block; missing words remain unknown."""
        block = self.block_for(binding.address, binding.word_count)
        if block is None:
            return None
        offset = binding.address - block.address
        return binding.decode(block.values[offset : offset + binding.word_count])
