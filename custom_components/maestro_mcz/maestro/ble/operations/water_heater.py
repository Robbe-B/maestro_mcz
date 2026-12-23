"""Water-heater targets over current BLE installation, probe and limit observations."""

from collections.abc import Callable, Iterable, Sequence

from ...features.catalogue import (
    ResolvedFeature,
    feature_instance_key,
    match_feature_entry,
)
from ...features.types import NumericRange
from ...features.water_heater import (
    WaterCapabilities,
    WaterHeater,
    WaterHeaterState,
    WaterHeaterTargetError,
    WaterHeaterTargetErrorKind,
    validate_water_heater_target,
    water_temperature,
)
from ..binding_types import BleReadingBinding, BleRegisterWrite, BleWaterHeaterBinding
from .readings import BleReading, installation_facts


class BleWaterHeater(BleReading[float]):
    """Keep target acknowledgements separate from observed temperature and stove power."""

    def __init__(
        self,
        binding: BleWaterHeaterBinding,
        connected: Callable[[], bool],
        write: BleRegisterWrite,
        capabilities: Callable[[], WaterCapabilities],
    ) -> None:
        super().__init__(binding, connected)
        self._water_heater_binding = binding
        self._write = write
        self.capabilities = capabilities

    @property
    def reading_precision(self) -> float | None:
        return self.capabilities().precision

    def _temperature[Value](self, binding: BleReadingBinding[Value]) -> float | None:
        value = self.data.read(binding) if self.is_current(binding) else None
        return water_temperature(value)

    @property
    def reading_available(self) -> bool:
        facts = installation_facts(
            self.data, self._water_heater_binding.installation_address
        )
        return (
            self._connected()
            and self.capabilities().installation.evaluate(facts) is True
            and self._temperature(self.binding) is not None
        )

    @property
    def write_available(self) -> bool:
        facts = installation_facts(
            self.data, self._water_heater_binding.installation_address
        )
        probe_required = self.capabilities().probe.evaluate(facts)
        return (
            self.reading_available
            and self.capabilities().enabled
            and self.bounds() is not None
            and (
                probe_required is False
                or (
                    probe_required is True
                    and self._temperature(self._water_heater_binding.temperature)
                    is not None
                )
            )
        )

    @property
    def power_on(self) -> bool | None:
        binding = self._water_heater_binding.power
        power = self.data.read(binding) if self.is_current(binding) else None
        return power[0] if self.reading_available and power is not None else None

    def bounds(self) -> tuple[float, float] | None:
        bounds = self.capabilities().bounds
        if bounds is None:
            return None
        maximum = bounds.maximum
        limit = self._water_heater_binding.maximum_temperature
        if limit is not None:
            cap = self._temperature(limit)
            if cap is None:
                return None
            maximum = min(maximum, cap)
        return (bounds.minimum, maximum) if bounds.minimum <= maximum else None

    def read_state(self) -> WaterHeaterState:
        current = None
        target = None
        capabilities = self.capabilities()
        if self.reading_available:
            target = self._temperature(self.binding)
            facts = installation_facts(
                self.data, self._water_heater_binding.installation_address
            )
            probe = self._water_heater_binding.temperature
            if capabilities.probe.evaluate(facts) is True and self.is_current(probe):
                current = self._temperature(probe)
        return WaterHeaterState(
            current,
            target,
            self.bounds(),
            self.write_available,
            capabilities.bounds.integer if capabilities.bounds is not None else False,
        )

    async def set_target(self, temperature: object) -> None:
        if not self.write_available:
            raise WaterHeaterTargetError(WaterHeaterTargetErrorKind.UNAVAILABLE)
        capabilities = self.capabilities()
        bounds = self.bounds()
        assert bounds is not None and capabilities.bounds is not None
        value = validate_water_heater_target(
            temperature, NumericRange(*bounds, capabilities.bounds.integer)
        )
        word = self._water_heater_binding.encode(value)

        def validate() -> None:
            if (
                not self.write_available
                or self.capabilities() != capabilities
                or self.bounds() != bounds
            ):
                raise WaterHeaterTargetError(WaterHeaterTargetErrorKind.UNAVAILABLE)

        await self._write(
            self._water_heater_binding.write_address, word, validate=validate
        )


def prepare_water_heaters(
    bindings: Sequence[BleWaterHeaterBinding],
    connected: Callable[[], bool],
    write: BleRegisterWrite,
    declarations: Sequence[ResolvedFeature[WaterHeater]],
    previous: Iterable[WaterHeater],
) -> list[ResolvedFeature[WaterHeater]]:
    """Retain water-heater operations using the same normalized model declarations."""
    retained = [item for item in previous if isinstance(item, BleWaterHeater)]
    prepared: list[ResolvedFeature[WaterHeater]] = []
    consumed: set[int] = set()
    for binding in bindings:
        declaration = match_feature_entry(
            declarations,
            feature_instance_key(
                binding.feature, binding.presentation_key, binding.identity_suffix
            ),
            consumed,
        )
        if declaration is None or declaration.water_heater is None:
            continue
        water_heater = next(
            (item for item in retained if item.binding == binding), None
        )
        if water_heater is None:
            water_heater = BleWaterHeater(
                binding, connected, write, declaration.water_heater
            )
        else:
            retained.remove(water_heater)
            water_heater.capabilities = declaration.water_heater
        prepared.append(
            ResolvedFeature(
                water_heater,
                declaration.presentation_key,
                declaration.identity_suffix,
                water_heater=declaration.water_heater,
            )
        )
    for water_heater in retained:
        water_heater.invalidate()
    return prepared
