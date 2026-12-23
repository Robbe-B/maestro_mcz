"""Prepare the same cached BLE calendar for the datetime entity and explicit sync."""

from collections.abc import Callable, Iterable, Sequence
from datetime import datetime, tzinfo

from ...features.catalogue import (
    ResolvedFeature,
    feature_instance_key,
    match_feature_entry,
    take_retained,
)
from ...features.errors import FeatureUnavailable
from ...features.types import Clock, ClockCapabilities
from ..binding_types import BleClockBinding, BleRegisterWriteMultiple
from .readings import BleReading


class BleClock(BleReading[datetime]):
    """Own no timer or host-time readback; write the cached calendar's exact format."""

    def __init__(
        self,
        binding: BleClockBinding,
        connected: Callable[[], bool],
        write: BleRegisterWriteMultiple,
        timezone: Callable[[], tzinfo],
        capabilities: ClockCapabilities,
    ) -> None:
        super().__init__(binding, connected)
        self._clock_binding = binding
        self._write = write
        self._timezone = timezone
        self._capabilities = capabilities

    @property
    def available(self) -> bool:
        # An atomic calendar commit must not grant components absent from the model.
        return (
            all(
                field in self._capabilities.fields
                for field in (
                    "year",
                    "month",
                    "day",
                    "hour",
                    "minute",
                    "second",
                    "weekday",
                    "afternoon",
                )
            )
            and super().available
        )

    @property
    def value(self) -> datetime | None:
        value = super().value
        return value.replace(tzinfo=self._timezone()) if value is not None else None

    @property
    def weekday(self) -> int | None:
        binding = self._clock_binding.weekday
        return self.data.read(binding) if self.is_current(binding) else None

    @property
    def afternoon(self) -> bool | None:
        binding = self._clock_binding.afternoon
        return self.data.read(binding) if self.is_current(binding) else None

    @property
    def writable(self) -> bool:
        return self.available and self.afternoon is not None

    def _require_writable(self) -> None:
        if not self.writable:
            raise FeatureUnavailable("BLE clock has no complete current observation")

    async def set_value(self, value: datetime) -> None:
        def prepare() -> tuple[int, ...]:
            self._require_writable()
            afternoon = self.afternoon
            assert afternoon is not None
            local = value.astimezone(self._timezone())
            return self._clock_binding.encode(local, afternoon)

        await self._write(self._clock_binding.write_address, prepare)


def prepare_clocks(
    binding: BleClockBinding,
    connected: Callable[[], bool],
    write: BleRegisterWriteMultiple,
    timezone: Callable[[], tzinfo],
    declarations: Sequence[ResolvedFeature[Clock]],
    previous: Iterable[Clock],
) -> list[ResolvedFeature[Clock]]:
    """Pair model components with retained clocks, never executable Cloud fields."""
    retained = [item for item in previous if isinstance(item, BleClock)]
    consumed: set[int] = set()
    prepared: list[ResolvedFeature[Clock]] = []
    for _ in declarations:
        declaration = match_feature_entry(
            declarations,
            feature_instance_key(
                binding.feature, binding.presentation_key, binding.identity_suffix
            ),
            consumed,
        )
        if declaration is None or declaration.clock is None:
            continue
        clock = take_retained(retained, lambda item: item.binding == binding)
        if clock is None:
            clock = BleClock(binding, connected, write, timezone, declaration.clock)
        else:
            clock._capabilities = declaration.clock
        prepared.append(
            ResolvedFeature(
                clock,
                binding.presentation_key,
                declaration.identity_suffix,
                clock=declaration.clock,
            )
        )
    for clock in retained:
        clock.invalidate()
    return prepared
