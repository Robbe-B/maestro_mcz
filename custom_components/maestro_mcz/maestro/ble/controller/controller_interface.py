"""Feature-neutral BLE register operations shared by real and mocked controllers."""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol

from ...connection import TransportController, TransportLifecycle
from ...features.identity import StoveIdentity


@dataclass(frozen=True)
class BleRegisterValues:
    """Unsigned register words, before any interpretation as stove features."""

    address: int
    values: tuple[int, ...]
    captured_at: datetime
    origin: Literal["live", "mocked_diagnostics"]

    def __post_init__(self) -> None:
        if type(self.address) is not int or not 0 <= self.address <= 0xFFFF:
            raise ValueError("BLE register address must be an unsigned 16-bit integer")
        if (
            not isinstance(self.values, tuple)
            or not 1 <= len(self.values) <= 125
            or self.address + len(self.values) > 0x10000
            or any(
                type(value) is not int or not 0 <= value <= 0xFFFF
                for value in self.values
            )
        ):
            raise ValueError(
                "BLE register values must contain 1 to 125 unsigned 16-bit words"
            )
        if (
            not isinstance(self.captured_at, datetime)
            or self.captured_at.utcoffset() is None
        ):
            raise ValueError("BLE capture timestamp must be timezone-aware")
        if self.origin not in ("live", "mocked_diagnostics"):
            raise ValueError("Unsupported BLE register origin")


class MaestroBleControllerInterface(TransportController, Protocol):
    """Keep BLE consumers independent of live hardware or saved diagnostics.

    Controllers supply register words, not feature values, Cloud responses or HA state.
    A mocked controller never claims a physical connection.
    """

    def lifecycle_for(self, device: StoveIdentity) -> TransportLifecycle:
        """Return this controller's lifecycle only for its configured physical stove."""
        ...

    @property
    def identity(self) -> StoveIdentity: ...

    @property
    def serial(self) -> str | None: ...

    @property
    def is_connected(self) -> bool: ...

    @property
    def can_start(self) -> bool:
        """Report known resources for an attempt, not a verified connection."""
        ...

    async def async_start(self) -> None: ...

    async def async_stop(self) -> None: ...

    async def read_registers(self, address: int, count: int) -> BleRegisterValues: ...

    async def write_register(self, address: int, value: int) -> None: ...

    async def write_registers(self, address: int, values: tuple[int, ...]) -> None: ...
