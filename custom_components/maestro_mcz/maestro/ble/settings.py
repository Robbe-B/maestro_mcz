"""Confirmed boolean commands over the owned BLE connection."""

from collections.abc import Awaitable, Callable, Iterable, Sequence

from ..features.errors import FeatureUnavailable
from ..features.types import Setting
from .binding_types import BleBooleanSettingBinding
from .readings import BleReading


class BleBooleanSetting(BleReading[bool]):
    """Keep command acknowledgment distinct from subsequently observed state."""

    def __init__(
        self,
        binding: BleBooleanSettingBinding,
        connected: Callable[[], bool],
        write: Callable[[int, int], Awaitable[None]],
    ) -> None:
        super().__init__(binding, connected)
        self._write_address = binding.write_address
        self._write = write

    @property
    def writable(self) -> bool:
        return self.available

    async def set_value(self, value: bool) -> None:
        if not self.writable:
            raise FeatureUnavailable("BLE setting has no current observation")
        await self._write(self._write_address, int(value))


def prepare_settings(
    bindings: Sequence[BleBooleanSettingBinding],
    connected: Callable[[], bool],
    write: Callable[[int, int], Awaitable[None]],
    previous: Iterable[Setting[bool]],
) -> list[BleBooleanSetting]:
    """Attach implemented commands to retained BLE observations, without model inference."""
    retained = [item for item in previous if isinstance(item, BleBooleanSetting)]
    return [
        next((item for item in retained if item.binding == binding), None)
        or BleBooleanSetting(binding, connected, write)
        for binding in bindings
    ]
