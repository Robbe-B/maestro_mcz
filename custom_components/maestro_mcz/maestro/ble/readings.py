"""Live availability for BLE bindings over an already-collected measurement batch."""

from collections.abc import Callable
from datetime import UTC, datetime

from ..features.types import FeatureDefinition
from .binding_types import BleReadingBinding
from .data import BleData

READING_MAX_AGE = 30


class BleReading[T]:
    """Read cached words only; the scheduler and controller own acquisition.

    Invalidation drops live availability, not the controller's retained evidence.
    """

    supported = True
    raw_text = None

    def __init__(
        self,
        binding: BleReadingBinding[T],
        connected: Callable[[], bool],
        *,
        max_age: int | None = READING_MAX_AGE,
    ) -> None:
        self.binding = binding
        self._connected = connected
        # Session information is refreshed on reconnect, not each live update.
        self._max_age = max_age
        self.data = BleData()

    @property
    def definition(self) -> FeatureDefinition:
        return self.binding.feature

    def invalidate(self) -> None:
        self.data = BleData()

    @property
    def available(self) -> bool:
        block = self.data.block_for(self.binding.address, self.binding.word_count)
        return (
            self._connected()
            and block is not None
            and block.origin == "live"
            and (age := (datetime.now(UTC) - block.captured_at).total_seconds()) >= 0
            and (self._max_age is None or age <= self._max_age)
            and self.data.read(self.binding) is not None
        )

    @property
    def value(self) -> T | None:
        if not self.available:
            return None
        return self.data.read(self.binding)
