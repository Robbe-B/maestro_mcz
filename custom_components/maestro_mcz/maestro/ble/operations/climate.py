"""Prepare existing room-heating controls over cached BLE observations."""

from collections.abc import Callable, Iterable, Sequence
from datetime import UTC, datetime

from ...features.catalogue import ResolvedFeature, take_retained
from ...features.climate import (
    ClimateCapabilities,
    ClimateFeature,
    ClimateState,
    HeatingActivity,
)
from ...features.errors import FeatureUnavailable
from ...features.types import (
    NumericRange,
    validate_choice_value,
    validate_numeric_value,
)
from ..binding_types import (
    BleClimateBinding,
    BleRegisterWrite,
    BleSettingBinding,
    encode_boolean,
)
from ..data import BleData
from .readings import BleReading


class BleClimateFeature(BleReading[float]):
    """Keep actual observations separate from acknowledged power and setting requests.

    Power is a toggle: dispatch rechecks its permission under the connection lock,
    and another toggle waits until a later observation confirms the requested state
    or a new verified session replaces the old one. Routine cache invalidation
    does not establish a new session. Acknowledgements never predict stove state.
    """

    def __init__(
        self,
        binding: BleClimateBinding,
        connected: Callable[[], bool],
        write: BleRegisterWrite,
        capabilities: ClimateCapabilities,
    ) -> None:
        self._climate_binding = binding
        self._power_request: tuple[bool, datetime] | None = None
        super().__init__(binding, connected)
        self._write = write
        self.capabilities = capabilities

    def invalidate(self, *, new_session: bool = False) -> None:
        super().invalidate(new_session=new_session)
        if new_session:
            self._power_request = None

    @property
    def data(self) -> BleData:
        return self._data

    @data.setter
    def data(self, data: BleData) -> None:
        self._data = data
        if self._power_request is None:
            return
        enabled, submitted_at = self._power_request
        binding = self._climate_binding.power
        capture = data.block_for(binding.address, binding.word_count)
        power = data.read(binding)
        if (
            capture is not None
            and capture.captured_at > submitted_at
            and self.is_current(binding)
            and power is not None
            and power[0] == enabled
        ):
            self._power_request = None

    def _target(self) -> BleSettingBinding[float] | None:
        return next(
            (
                target
                for target in self._climate_binding.targets
                if target.feature == self.capabilities.target_definition
            ),
            None,
        )

    @property
    def available(self) -> bool:
        target = self._target()
        return (
            super().available
            and self.is_current(self._climate_binding.power)
            and (
                self.capabilities.presets is None
                or self.is_current(self._climate_binding.mode)
            )
            and (
                self.capabilities.target_temperature_range is None
                or target is not None
                and self.is_current(target)
            )
        )

    @property
    def state(self) -> ClimateState:
        if not self.available:
            return ClimateState(None, None, None, None, None)
        power = self.data.read(self._climate_binding.power)
        target = self._target()
        preset = self.data.read(self._climate_binding.mode)
        return ClimateState(
            power[0] if power is not None else None,
            power[1] if power is not None else None,
            self.data.read(self.binding),
            self.data.read(target) if target is not None else None,
            preset if preset in (self.capabilities.presets or ()) else None,
        )

    def _require_available(self) -> None:
        if not self.available:
            raise FeatureUnavailable("BLE climate has no current supported observation")

    def _power_change_required(self, enabled: bool) -> bool:
        self._require_available()
        if not self.capabilities.power_control:
            raise FeatureUnavailable("The model does not declare heating power control")
        binding = self._climate_binding.power
        power = self.data.read(binding)
        if power is None:
            raise FeatureUnavailable("Heating power is unknown; a toggle is unsafe")
        if self._power_request is not None:
            raise FeatureUnavailable(
                "The previous heating power request has not been observed yet"
            )
        if power[0] == enabled:
            return False
        if enabled and power[1] is not HeatingActivity.OFF:
            raise FeatureUnavailable(
                "Heating can start only after the stove is fully off"
            )
        return True

    async def set_heating_enabled(self, enabled: bool) -> bool:
        encode_boolean(enabled)
        if not self._power_change_required(enabled):
            return False

        def validate() -> None:
            if not self._power_change_required(enabled):
                raise FeatureUnavailable(
                    "Heating power changed while the command was waiting"
                )
            self._power_request = (enabled, datetime.now(UTC))

        await self._write(
            self._climate_binding.power_address, encode_boolean(True), validate=validate
        )
        return True

    async def set_target_temperature(self, temperature: float) -> bool:
        target = self._target()
        if target is None:
            raise FeatureUnavailable("The declared target has no BLE implementation")

        def prepare() -> int:
            self._require_available()
            if self._target() != target:
                raise FeatureUnavailable(
                    "The selected room target changed before admission"
                )
            limits = self.capabilities.target_temperature_range
            validate_numeric_value(
                temperature, NumericRange(*limits) if limits is not None else None
            )
            return target.encode(temperature)

        await self._write(target.write_address, prepare)
        return True

    async def set_preset(self, preset: str) -> bool:
        mode = self._climate_binding.mode

        def prepare() -> int:
            self._require_available()
            validate_choice_value(preset, self.capabilities.presets or ())
            return mode.encode(preset)

        await self._write(mode.write_address, prepare)
        return True


def prepare_climates(
    bindings: Sequence[BleClimateBinding],
    connected: Callable[[], bool],
    write: BleRegisterWrite,
    declarations: Sequence[ResolvedFeature[ClimateFeature]],
    previous: Iterable[ClimateFeature],
) -> list[ResolvedFeature[ClimateFeature]]:
    """Retain ordinary composite instances while refreshing their declared capabilities."""
    retained = [item for item in previous if isinstance(item, BleClimateFeature)]
    prepared: list[ResolvedFeature[ClimateFeature]] = []
    for declaration in declarations:
        if declaration.climate is None:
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
        climate = take_retained(retained, lambda item: item.binding == binding)
        if climate is None:
            climate = BleClimateFeature(binding, connected, write, declaration.climate)
        else:
            climate.capabilities = declaration.climate
        prepared.append(
            ResolvedFeature(
                climate,
                declaration.presentation_key,
                declaration.identity_suffix,
                climate=declaration.climate,
            )
        )
    for climate in retained:
        climate.invalidate()
    return prepared
