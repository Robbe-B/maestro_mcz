"""Cloud-specific action values and command resolution."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ...features.errors import FeatureUnavailable
from ..binding_types import CloudActionBinding, CloudFeatureBinding, ControlValueType
from ..model_matching import get_control_names
from ..responses.model import SensorConfiguration

if TYPE_CHECKING:
    from ..stove import CloudStove


def action_identity(binding: CloudFeatureBinding, command: SensorConfiguration) -> str:
    """Preserve the declared alias spelling, independently of command addresses."""
    actual_name = command.configuration.sensor_name
    assert actual_name is not None
    return next(
        (
            name
            for name in get_control_names(binding)
            if name.casefold() == actual_name.casefold()
        ),
        actual_name,
    )


def get_action_value(command: SensorConfiguration) -> bool | int | None:
    """Resolve the model's declared action value without a live controller."""
    control = command.configuration
    if control.type == ControlValueType.BOOLEAN.value:
        return True
    if (
        control.type == ControlValueType.INT.value
        and control.variants is not None
        and control.mappings is not None
        and "reset" in control.variants
        and "reset" in control.mappings
    ):
        value = control.mappings["reset"]
        if isinstance(value, bool):
            return None
        try:
            return int(value)
        except (TypeError, ValueError):
            return None
    return None


class CloudAction:
    """Keep boolean toggles and numeric reset encodings out of button entities."""

    def __init__(
        self,
        stove: CloudStove,
        binding: CloudActionBinding,
        command: SensorConfiguration,
    ) -> None:
        self._stove = stove
        self.definition = binding.feature
        self._binding = binding
        self._command = command
        self._value = get_action_value(command)

    @property
    def supported(self) -> bool:
        return self._value is not None and self._stove.is_feature_supported(
            self._binding
        )

    @property
    def available(self) -> bool:
        return self._stove.is_connected and self.supported

    async def invoke(self) -> None:
        self._stove.require_feature_support(self._binding)
        if self._value is None:
            raise FeatureUnavailable("The model does not advertise an action value")
        await self._stove.activateProgram(
            self._command.configuration.sensor_id,
            self._command.configuration_id,
            self._value,
        )
