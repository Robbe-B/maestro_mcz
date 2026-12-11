"""Prepare existing fan operations over cached BLE observations and word commands."""

from collections.abc import Awaitable, Callable, Iterable, Sequence

from ...features.catalogue import ResolvedFeature
from ...features.errors import FeatureUnavailable
from ...features.fan import (
    Fan,
    FanCapabilities,
    FanModes,
    FanState,
    fan_state,
    select_fan_capabilities,
    validate_fan_speed,
)
from ...features.types import validate_choice_value
from ..binding_types import BleFanBinding
from .readings import BleReading


class BleFan(BleReading[str | int]):
    """Use one normalized model declaration without borrowing a Cloud implementation.

    Observed global Silent suppresses readings but not commands, just as on Cloud.
    Ordinary commands clear Silent globally. A sequence stops on its first failed
    acknowledgement; it is never retried, rolled back or optimistically published.
    """

    def __init__(
        self,
        binding: BleFanBinding,
        connected: Callable[[], bool],
        write: Callable[[tuple[tuple[int, int], ...]], Awaitable[None]],
        modes: Callable[[], FanModes],
    ) -> None:
        super().__init__(binding, connected)
        self._fan_binding = binding
        self._write = write
        self._modes = modes
        self._state = FanState(False, 0, None, None, None, None, None)

    def _capabilities(self) -> FanCapabilities:
        mode = self.data.read(self._fan_binding.mode)
        return select_fan_capabilities(
            self._modes(), mode if isinstance(mode, str) else None
        )

    @property
    def write_available(self) -> bool:
        modes = self._modes()
        capabilities = self._capabilities()
        value = self.data.read(self.binding)
        bounds = capabilities.bounds
        known_value = (
            value in (capabilities.presets or ())
            if isinstance(value, str)
            else value is not None
            and (
                value == 0
                or bounds is not None
                and bounds.minimum <= value <= bounds.maximum
            )
        )
        return (
            self.available
            and known_value
            and self.is_current(self._fan_binding.silent)
            and (
                any(mode is None for mode, _ in modes)
                or self.is_current(self._fan_binding.mode)
            )
            and capabilities.supports_speed
        )

    @property
    def reading_available(self) -> bool:
        return (
            self.write_available and self.data.read(self._fan_binding.silent) is False
        )

    def read_state(self) -> FanState:
        capabilities = self._capabilities()
        if self.reading_available:
            value = self.value
            self._state = fan_state(
                value, capabilities, value if isinstance(value, str) else None
            )
        return FanState(
            capabilities.supports_speed,
            capabilities.speed_count,
            capabilities.presets,
            self._state.is_on,
            self._state.speed,
            self._state.speed_range,
            self._state.preset,
        )

    def require_write_support(self) -> None:
        if not self.write_available:
            raise FeatureUnavailable("BLE fan has no current supported observation")

    async def _command(self, value: str | int) -> bool:
        self.require_write_support()
        await self._write(self._fan_binding.encode(value))
        return True

    async def set_speed(self, speed: int) -> bool:
        validate_fan_speed(speed, self._capabilities())
        return await self._command(speed)

    async def set_preset(self, preset: str) -> bool:
        validate_choice_value(preset, self._capabilities().presets or ())
        return await self._command(preset)

    async def turn_off(self) -> bool:
        return await self._command(0)


def prepare_fans(
    bindings: Sequence[BleFanBinding],
    connected: Callable[[], bool],
    write: Callable[[tuple[tuple[int, int], ...]], Awaitable[None]],
    declarations: Sequence[ResolvedFeature[Fan]],
    previous: Iterable[Fan],
) -> list[ResolvedFeature[Fan]]:
    """Retain every declared instance, including fixed alternatives of the same fan."""
    retained = [item for item in previous if isinstance(item, BleFan)]
    prepared: list[ResolvedFeature[Fan]] = []
    for declaration in declarations:
        if declaration.fan_modes is None:
            continue
        binding = next(
            (
                item
                for item in bindings
                if item.feature == declaration.operation.definition
            ),
            None,
        )
        if binding is None:
            continue
        fan = next((item for item in retained if item.binding == binding), None)
        if fan is None:
            fan = BleFan(binding, connected, write, declaration.fan_modes)
        else:
            retained.remove(fan)
            fan._modes = declaration.fan_modes
        prepared.append(
            ResolvedFeature(
                fan, declaration.presentation_key, declaration.identity_suffix
            )
        )
    return prepared
