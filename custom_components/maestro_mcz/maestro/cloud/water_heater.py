"""Match Cloud water-heater controls, read temperatures and send targets."""

from __future__ import annotations

import logging
import math
from typing import TYPE_CHECKING

from ..features.types import FeatureDefinition
from ..features.water_heater import (
    WaterHeaterState,
    WaterHeaterTargetError,
    WaterHeaterTargetErrorKind,
)
from . import feature_bindings
from .binding_types import (
    CloudWaterHeaterBinding,
    ControlValueType,
    StoveGeneration,
)
from .model_value_reader import get_response_value
from .responses.model import SensorConfiguration

if TYPE_CHECKING:
    from .stove import CloudStove

_LOGGER = logging.getLogger(__name__)


def _temperature(value: object) -> float | None:
    """Keep numeric temperatures, excluding flags and disconnected probes."""
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    temperature = float(value)
    if not math.isfinite(temperature) or temperature == 255:
        return None
    return temperature


class CloudWaterHeater:
    """Provide one HYDRO water heater's readings and target controls."""

    def __init__(
        self,
        stove: CloudStove,
        binding: CloudWaterHeaterBinding,
        configuration: SensorConfiguration,
    ) -> None:
        """Match one water heater without confusing control and probe support."""
        self._stove = stove
        self._binding = binding
        self._configuration = configuration
        self.reading_precision = (
            0.1 if binding.stove_model_generation is StoveGeneration.M2_PLUS else None
        )

    @property
    def definition(self) -> FeatureDefinition:
        """Return the water-heater feature's transport-independent identity."""
        return self._binding.feature

    @property
    def reading_available(self) -> bool:
        """Keep thermostat targets available even without a measured probe."""
        return self._stove.is_connected and self._stove.is_feature_supported(
            self._binding
        )

    @property
    def write_available(self) -> bool:
        """Require current installation support and a usable numeric command."""
        return self.reading_available and self._can_set_target()

    @property
    def power_on(self) -> bool | None:
        """Interpret shared stove power, never whether water is being heated."""
        if not self._stove.is_feature_supported(self._binding):
            return None
        power = get_response_value(
            feature_bindings.supported_power_settings[0],
            self._stove.State,
            self._stove.Status,
            self._stove.model_generation,
        )
        if type(power) is not int:
            return None
        if self._stove.model_generation is StoveGeneration.M1:
            if power in {0, 1, 40, 41, 51}:
                return False
            if power in {3, 5, 46}:
                return True
        else:
            if power in {0, 1}:
                return False
            if power in {2, 3}:
                return True
        return None

    def bounds(self) -> tuple[float, float] | None:
        """Let the live heating-flow limit lower, but never raise, model bounds."""
        control = self._configuration.configuration
        if (
            control.min is None
            or control.max is None
            or isinstance(control.min, bool)
            or isinstance(control.max, bool)
        ):
            return None
        try:
            minimum = float(control.min)
            maximum = float(control.max)
        except (TypeError, ValueError):
            return None
        if self._binding.maximum_temperature_sensor_get_name is not None:
            live_maximum = get_response_value(
                self._binding,
                self._stove.State,
                self._stove.Status,
                sensor_get_name=self._binding.maximum_temperature_sensor_get_name,
            )
            if live_maximum is not None:
                cap = _temperature(live_maximum)
                if cap is None:
                    return None
                maximum = min(maximum, cap)
        if (
            not math.isfinite(minimum)
            or not math.isfinite(maximum)
            or minimum > maximum
        ):
            return None
        return minimum, maximum

    def _can_set_target(self) -> bool:
        control = self._configuration.configuration
        return (
            control.enabled is True
            and control.visible is True
            and control.type
            in {ControlValueType.INT.value, ControlValueType.DOUBLE.value}
            and isinstance(control.sensor_id, str)
            and bool(control.sensor_id)
            and isinstance(self._configuration.configuration_id, str)
            and bool(self._configuration.configuration_id)
            and self.bounds() is not None
        )

    def read_state(self) -> WaterHeaterState:
        """Read each temperature independently and advertise only valid controls."""
        bounds = self.bounds()
        current_temperature = None
        target_temperature = None
        can_set_target = False
        if self._stove.is_feature_supported(self._binding):
            target_temperature = _temperature(
                get_response_value(self._binding, self._stove.State, self._stove.Status)
            )
            if self._stove.is_feature_supported(
                self._binding, measured_temperature=True
            ):
                current_temperature = _temperature(
                    get_response_value(
                        self._binding,
                        self._stove.State,
                        self._stove.Status,
                        sensor_get_name=self._binding.current_temperature_sensor_get_name,
                    )
                )
            can_set_target = self._can_set_target()
        return WaterHeaterState(
            current_temperature,
            target_temperature,
            bounds,
            can_set_target,
            self._configuration.configuration.type == ControlValueType.INT.value,
        )

    async def set_target(self, temperature: object) -> None:
        """Validate before sending, preserving integer and decimal command types."""
        if not self.write_available:
            raise WaterHeaterTargetError(WaterHeaterTargetErrorKind.UNAVAILABLE)
        value = _temperature(temperature)
        bounds = self.bounds()
        assert bounds is not None
        if value is None or not bounds[0] <= value <= bounds[1]:
            raise WaterHeaterTargetError(
                WaterHeaterTargetErrorKind.INVALID_TEMPERATURE, bounds
            )
        command_value: int | float = value
        if self._configuration.configuration.type == ControlValueType.INT.value:
            if not value.is_integer():
                raise WaterHeaterTargetError(
                    WaterHeaterTargetErrorKind.WHOLE_TEMPERATURE
                )
            command_value = int(value)
        await self._stove.activateProgram(
            self._configuration.configuration.sensor_id,
            self._configuration.configuration_id,
            command_value,
        )


def discover_water_heaters(stove: CloudStove) -> list[CloudWaterHeater]:
    """Keep supported read-only water heaters and warn about invalid controls."""
    water_heaters = []
    for definition, configuration in (
        stove.match_supported(feature_bindings.supported_water_heaters) or []
    ):
        water_heater = CloudWaterHeater(stove, definition, configuration)
        if (
            configuration.configuration.enabled
            and configuration.configuration.visible
            and not water_heater._can_set_target()
        ):
            _LOGGER.warning(
                "Hydro control %s has incomplete or invalid command metadata; it is read-only",
                definition.sensor_get_name,
            )
        water_heaters.append(water_heater)
    return water_heaters
