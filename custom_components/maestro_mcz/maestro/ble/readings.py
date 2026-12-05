"""The standalone room-temperature reading, not thermostat selection."""

from datetime import UTC, datetime

from ..features.definitions import FEATURES
from .controller.controller_interface import (
    BleRegisterValues,
    MaestroBleControllerInterface,
)
from .data import STATUS_REGISTER, STATUS_WORD_COUNT, decode_room_temperature

READING_MAX_AGE = 30


class BleRoomTemperature:
    """Decode signed big-endian register words in tenths of a degree.

    Only the standalone temperature word in the status block is decoded.
    Firmware-specific sentinel/source validity remains provisional: do not
    invent a numeric cutoff or use this as a thermostat's selected probe.
    """

    definition = FEATURES["room_temperature"]
    supported = True
    raw_text = None

    def __init__(self, controller: MaestroBleControllerInterface) -> None:
        self._controller = controller
        self.reading: BleRegisterValues | None = None

    def invalidate(self) -> None:
        self.reading = None

    @property
    def available(self) -> bool:
        return (
            self._controller.is_connected
            and self.reading is not None
            and self.reading.origin == "live"
            and 0
            <= (datetime.now(UTC) - self.reading.captured_at).total_seconds()
            <= READING_MAX_AGE
        )

    @property
    def value(self) -> float | None:
        if not self.available:
            return None
        assert self.reading is not None
        return decode_room_temperature(self.reading)

    async def async_refresh(self) -> None:
        """Read one status block; failures invalidate rather than retain temperature."""
        self.invalidate()
        reading = await self._controller.read_registers(
            STATUS_REGISTER, STATUS_WORD_COUNT
        )
        if (
            reading.address != STATUS_REGISTER
            or len(reading.values) != STATUS_WORD_COUNT
        ):
            raise ValueError("Invalid BLE room-temperature register block")
        self.reading = reading
