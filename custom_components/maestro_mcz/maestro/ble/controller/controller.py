"""Real BLE controller boundary; hardware communication is not implemented."""

from ...features.identity import StoveIdentity
from .controller_interface import BleRegisterValues, MaestroBleControllerInterface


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
