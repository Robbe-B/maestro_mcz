"""Prepare existing fan operations over cached BLE observations and word commands."""

from collections.abc import Callable, Iterable, Sequence

from ...features.catalogue import ResolvedFeature, take_retained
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
from ..binding_types import BleFanBinding, BleRegisterWriteSequence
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
        write: BleRegisterWriteSequence,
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
        """Combine trusted command observations with the active mode's permission.

        A displayed speed may be unknown after a mode change without preventing
        a valid corrective request. That request is validated after admission.
        """
        modes = self._modes()
        capabilities = self._capabilities()
        return self._has_command_observations(modes) and capabilities.supports_commands

    def _has_command_observations(self, modes: FanModes) -> bool:
        """Require fresh control evidence, allowing a recognized previous-mode value."""
        value = self.data.read(self.binding)
        # A mode change can leave a recognized old request outside the new mode's range.
        # Keep observation validity separate from validation of the next command.
        known_value = any(
            candidate.supports_commands
            and (
                value in (candidate.presets or ())
                if isinstance(value, str)
                else type(value) is int
                and (
                    value == 0
                    or candidate.bounds is not None
                    and candidate.bounds.minimum <= value <= candidate.bounds.maximum
                )
            )
            for _, candidate in modes
        )
        return (
            self.available
            and known_value
            and self.is_current(self._fan_binding.silent)
            and (
                any(mode is None for mode, _ in modes)
                or self.is_current(self._fan_binding.mode)
            )
        )

    @property
    def reading_available(self) -> bool:
        """Preserve fan display policy: active Silent hides readings, not commands."""
        return (
            self.write_available and self.data.read(self._fan_binding.silent) is False
        )

    def read_state(self) -> FanState:
        capabilities = self._capabilities()
        if self.reading_available:
            value = self.value
            self._state = fan_state(
                value,
                capabilities,
                value
                if isinstance(value, str) and value in (capabilities.presets or ())
                else None,
            )
        return FanState(
            capabilities.supports_speed,
            capabilities.speed_count,
            capabilities.presets,
            self._state.is_on,
            self._state.speed,
            self._state.speed_range,
            self._state.preset,
            supports_off=capabilities.supports_off,
        )

    def require_write_support(self) -> None:
        if not self.write_available:
            raise FeatureUnavailable("BLE fan has no current supported observation")

    async def set_speed(self, speed: int) -> bool:
        def prepare() -> tuple[tuple[int, int], ...]:
            self.require_write_support()
            validate_fan_speed(speed, self._capabilities())
            return self._fan_binding.encode(speed)

        await self._write(prepare)
        return True

    async def set_preset(self, preset: str) -> bool:
        def prepare() -> tuple[tuple[int, int], ...]:
            self.require_write_support()
            validate_choice_value(preset, self._capabilities().presets or ())
            return self._fan_binding.encode(preset)

        await self._write(prepare)
        return True

    async def turn_off(self) -> bool:
        return await self.set_speed(0)


def prepare_fans(
    bindings: Sequence[BleFanBinding],
    connected: Callable[[], bool],
    write: BleRegisterWriteSequence,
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

        def matches_binding(
            item: BleFan, expected: BleFanBinding | None = binding
        ) -> bool:
            return item.binding == expected

        fan = take_retained(retained, matches_binding)
        if fan is None:
            fan = BleFan(binding, connected, write, declaration.fan_modes)
        else:
            fan._modes = declaration.fan_modes
        prepared.append(
            ResolvedFeature(
                fan, declaration.presentation_key, declaration.identity_suffix
            )
        )
    for fan in retained:
        fan.invalidate()
    return prepared
