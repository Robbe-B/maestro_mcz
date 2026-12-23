"""Confirmed setting commands over the owned BLE connection."""

from collections.abc import Callable, Iterable, Sequence

from ...features.catalogue import (
    ResolvedFeature,
    feature_instance_key,
    match_feature_entry,
    take_retained,
)
from ...features.errors import FeatureUnavailable
from ...features.installation import ModelRequirement
from ...features.types import (
    ChoiceSetting,
    NumericRange,
    NumericSetting,
    Setting,
    validate_choice_value,
    validate_numeric_value,
)
from ..binding_types import BleRegisterWrite, BleSettingBinding
from .readings import BleReading


class BleSetting[T](BleReading[T]):
    """Share cached availability and one acknowledged word command across settings."""

    def __init__(
        self,
        binding: BleSettingBinding[T],
        connected: Callable[[], bool],
        write: BleRegisterWrite,
    ) -> None:
        super().__init__(binding, connected)
        self._write_address = binding.write_address
        self._write = write
        self._encode = binding.encode
        self._enabled: Callable[[], bool] = lambda: True

    @property
    def writable(self) -> bool:
        return self.available and self._enabled()

    def _prepare_value(self, value: T) -> int:
        if not self.writable:
            raise FeatureUnavailable("BLE setting has no current observation")
        word = self._encode(value)
        if type(word) is not int or not 0 <= word <= 0xFFFF:
            raise FeatureUnavailable("The encoded command must be an unsigned BLE word")
        return word

    async def set_value(self, value: T) -> None:
        await self._write(self._write_address, lambda: self._prepare_value(value))


def prepare_boolean_settings(
    bindings: Sequence[BleSettingBinding[bool]],
    connected: Callable[[], bool],
    write: BleRegisterWrite,
    declarations: Sequence[ResolvedFeature[Setting[bool]]],
    previous: Iterable[Setting[bool]],
) -> list[BleSetting[bool]]:
    """Attach implemented commands to retained BLE observations, without model inference."""
    retained = [item for item in previous if isinstance(item, BleSetting)]
    prepared: list[BleSetting[bool]] = []
    consumed: set[int] = set()
    for binding in bindings:
        setting: BleSetting[bool] | None = take_retained(
            retained, lambda item: item.binding == binding
        )
        if setting is None:
            setting = BleSetting(binding, connected, write)
        declaration = match_feature_entry(
            declarations,
            feature_instance_key(
                binding.feature, binding.presentation_key, binding.identity_suffix
            ),
            consumed,
        )
        setting.requirement = (
            declaration.requirement
            if declaration is not None
            else ModelRequirement(False)
        )
        setting._enabled = (
            declaration.setting_enabled or (lambda: True)
            if declaration is not None
            else lambda: False
        )
        prepared.append(setting)
    for setting in retained:
        setting.invalidate()
    return prepared


class BleNumericSetting(BleSetting[float]):
    """Validate model limits before the binding checks physical word precision."""

    def __init__(
        self,
        binding: BleSettingBinding[float],
        connected: Callable[[], bool],
        write: BleRegisterWrite,
        bounds: Callable[[], NumericRange | None],
    ) -> None:
        self._bounds = bounds
        super().__init__(binding, connected, write)

    @property
    def bounds(self) -> NumericRange | None:
        return self._bounds()

    @property
    def available(self) -> bool:
        return super().available and self.bounds is not None

    def _prepare_value(self, value: float) -> int:
        validate_numeric_value(value, self.bounds)
        return super()._prepare_value(value)


def prepare_numeric_settings(
    bindings: Sequence[BleSettingBinding[float]],
    connected: Callable[[], bool],
    write: BleRegisterWrite,
    declarations: Sequence[ResolvedFeature[NumericSetting]],
    previous: Iterable[NumericSetting],
) -> list[BleNumericSetting]:
    """Pair retained numeric caches with normalized model limits, not Cloud commands."""
    retained = [item for item in previous if isinstance(item, BleNumericSetting)]
    prepared: list[BleNumericSetting] = []
    consumed: set[int] = set()
    for binding in bindings:
        setting = take_retained(retained, lambda item: item.binding == binding)
        declaration = match_feature_entry(
            declarations,
            feature_instance_key(
                binding.feature, binding.presentation_key, binding.identity_suffix
            ),
            consumed,
        )

        def read_bounds(
            entry: ResolvedFeature[NumericSetting] | None = declaration,
        ) -> NumericRange | None:
            return (
                entry.numeric.bounds
                if entry is not None and entry.numeric is not None
                else None
            )

        if setting is None:
            setting = BleNumericSetting(binding, connected, write, read_bounds)
        else:
            setting._bounds = read_bounds
        setting.requirement = (
            declaration.requirement
            if declaration is not None
            else ModelRequirement(False)
        )
        setting._enabled = (
            declaration.numeric.enabled
            if declaration is not None and declaration.numeric is not None
            else lambda: False
        )
        prepared.append(setting)
    for setting in retained:
        setting.invalidate()
    return prepared


class BleChoiceSetting(BleSetting[str]):
    """Validate declared options while the binding owns their protocol encoding."""

    def __init__(
        self,
        binding: BleSettingBinding[str],
        connected: Callable[[], bool],
        write: BleRegisterWrite,
        options: Callable[[], tuple[str, ...]],
    ) -> None:
        self._options = options
        super().__init__(binding, connected, write)

    @property
    def options(self) -> tuple[str, ...]:
        return self._options()

    @property
    def available(self) -> bool:
        value = self.data.read(self.binding)
        return super().available and value is not None and value in self.options

    def _prepare_value(self, value: str) -> int:
        validate_choice_value(value, self.options)
        return super()._prepare_value(value)


def prepare_choice_settings(
    bindings: Sequence[BleSettingBinding[str]],
    connected: Callable[[], bool],
    write: BleRegisterWrite,
    declarations: Sequence[ResolvedFeature[ChoiceSetting]],
    previous: Iterable[ChoiceSetting],
) -> list[BleChoiceSetting]:
    """Retain cache owners with caller-supplied model options and no model parser."""
    retained = [item for item in previous if isinstance(item, BleChoiceSetting)]
    prepared: list[BleChoiceSetting] = []
    consumed: set[int] = set()
    for binding in bindings:
        setting = take_retained(retained, lambda item: item.binding == binding)
        declaration = match_feature_entry(
            declarations,
            feature_instance_key(
                binding.feature, binding.presentation_key, binding.identity_suffix
            ),
            consumed,
        )

        def read_options(
            entry: ResolvedFeature[ChoiceSetting] | None = declaration,
        ) -> tuple[str, ...]:
            return (
                entry.choices.options
                if entry is not None and entry.choices is not None
                else ()
            )

        if setting is None:
            setting = BleChoiceSetting(binding, connected, write, read_options)
        else:
            setting._options = read_options
        setting.requirement = (
            declaration.requirement
            if declaration is not None
            else ModelRequirement(False)
        )
        setting._enabled = (
            declaration.setting_enabled or (lambda: True)
            if declaration is not None
            else lambda: False
        )
        prepared.append(setting)
    for setting in retained:
        setting.invalidate()
    return prepared
