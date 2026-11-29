"""Expose Cloud Hydro circuits without adding independent stove power controls."""

from __future__ import annotations

import logging
import math

from homeassistant.components.water_heater import (
    WaterHeaterEntity,
    WaterHeaterEntityFeature,
)
from homeassistant.const import (
    ATTR_TEMPERATURE,
    PRECISION_TENTHS,
    STATE_OFF,
    STATE_ON,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import MczAccountCoordinator, MczConfigEntry
from .maestro.cloud.model_value_reader import (
    get_response_value,
    is_installation_supported,
)
from .maestro.cloud.responses.model import SensorConfiguration
from .maestro.models.model_definitions import (
    supported_power_settings,
    supported_water_heaters,
)
from .maestro.models.models_types import (
    MczStoveModelGeneration,
    WaterHeaterMczConfigItem,
)
from .maestro.stove import MaestroStove
from .maestro.types.enums import SensorTypeEnum

_LOGGER = logging.getLogger(__name__)


def _is_supported_circuit(
    stove: MaestroStove,
    definition: WaterHeaterMczConfigItem,
    *,
    measured_temperature: bool = False,
) -> bool:
    """Use the shared installation rule for target or measured-temperature support."""
    return is_installation_supported(
        definition.installation_rule,
        stove.Model.model_name if stove.Model is not None else None,
        stove.model_generation,
        stove.State,
        measured_temperature=measured_temperature,
    )


def _temperature(value: object) -> float | None:
    """Keep genuine numeric readings, never disconnected probes or ON/OFF flags."""
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    temperature = float(value)
    # The service uses 255 for a disconnected probe, not a temperature reading.
    if not math.isfinite(temperature) or temperature == 255:
        return None
    return temperature


class MczWaterHeaterEntity(CoordinatorEntity[MczAccountCoordinator], WaterHeaterEntity):
    """Read one circuit and send its model-addressed temperature command.

    Installation support is checked on every update and before every write.
    Losing a probe configuration must not leave a formerly enabled circuit
    writable. Thermostat-only tanks keep their target without inventing a
    current temperature. Stove power remains on the existing climate control.
    """

    _attr_has_entity_name = True
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS

    def __init__(
        self,
        coordinator: MczAccountCoordinator,
        stove_unique_code: str,
        definition: WaterHeaterMczConfigItem,
        configuration: SensorConfiguration,
    ) -> None:
        """Keep catalogue metadata separate from this stove's matched control."""
        super().__init__(coordinator)
        self._stove = coordinator.stoves[stove_unique_code]
        self._definition = definition
        self._configuration = configuration
        self._attr_unique_id = f"{stove_unique_code}-{definition.sensor_get_name}"
        self._attr_translation_key = definition.translation_key
        self._attr_device_info = self._stove.get_device_info()
        if definition.stove_model_generation is MczStoveModelGeneration.M2_PLUS:
            # M2 temperatures display tenths; integer-only commands still use
            # whole-degree adjustment buttons, independently of reading precision.
            self._attr_precision = PRECISION_TENTHS
        # Capability placeholders only: invalid bounds disable temperature writes.
        self._attr_min_temp = 0.0
        self._attr_max_temp = 0.0
        self._handle_coordinator_update_internal()

    @property
    def available(self) -> bool:
        """Hide stale circuit readings when Cloud or installation support is lost."""
        return (
            super().available
            and self._stove.is_connected
            and _is_supported_circuit(self._stove, self._definition)
        )

    @property
    def current_operation(self) -> str | None:
        """Report shared stove power, not whether this circuit is receiving heat.

        Home Assistant uses this read-only value as the entity's displayed state.
        Standby still means power is enabled; missing or unrecognized status
        cannot establish power. No circuit operation or power service is exposed.
        """
        if not _is_supported_circuit(self._stove, self._definition):
            return None
        power = get_response_value(
            supported_power_settings[0],
            self._stove.State,
            self._stove.Status,
            self._stove.model_generation,
        )
        if type(power) is not int:
            return None
        if self._stove.model_generation is MczStoveModelGeneration.M1:
            # Match the existing climate power interpretation, not heat delivery.
            if power in {
                0,  # Off.
                1,  # Climate treats this as Off; its exact phase is unspecified.
                40,  # Turning off.
                41,  # Cooling down after shutdown.
                51,  # Alarm.
            }:
                return STATE_OFF
            if power in {
                3,  # Starting up.
                5,  # Startup phase 2.
                46,  # Standby: power remains enabled while waiting for demand.
            }:
                return STATE_ON
        else:
            if power in {
                0,  # Off.
                1,  # Turning off / cooling down.
            }:
                return STATE_OFF
            if power in {
                2,  # Standby: power remains enabled.
                3,  # Enabled: starting up or working, depending on its phase.
            }:
                return STATE_ON
        # Disconnected (-1) and unrecognized codes cannot establish shared power.
        return None

    def _get_bounds(self) -> tuple[float, float] | None:
        """Read the matched Cloud model's Min/Max, like climate and number controls.

        The catalogue selects the command and its group; it does not prescribe
        temperature bounds. Those come from this stove's matched configuration.
        M2's live heating-flow limit can only lower the model maximum, never
        enlarge its range or change the independent storage/buffer ranges.
        The same effective bounds supply HA capabilities and validate writes.
        """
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
        if self._definition.maximum_temperature_sensor_get_name is not None:
            live_maximum = get_response_value(
                self._definition,
                self._stove.State,
                self._stove.Status,
                sensor_get_name=self._definition.maximum_temperature_sensor_get_name,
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

    def _can_set_temperature(self) -> bool:
        """Require an enabled, addressable numeric control and a valid range."""
        control = self._configuration.configuration
        return (
            control.enabled is True
            and control.visible is True
            and control.type in {SensorTypeEnum.INT.value, SensorTypeEnum.DOUBLE.value}
            and isinstance(control.sensor_id, str)
            and bool(control.sensor_id)
            and isinstance(self._configuration.configuration_id, str)
            and bool(self._configuration.configuration_id)
            and self._get_bounds() is not None
        )

    async def async_set_temperature(self, **kwargs: object) -> None:
        """Validate a target without truncation, then use the ordinary Cloud path."""
        if not self.available or not self._can_set_temperature():
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="water_heater_unavailable"
            )
        temperature = _temperature(kwargs.get(ATTR_TEMPERATURE))
        bounds = self._get_bounds()
        assert bounds is not None
        if temperature is None or not bounds[0] <= temperature <= bounds[1]:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="water_heater_invalid_temperature",
                translation_placeholders={
                    "minimum": str(bounds[0]),
                    "maximum": str(bounds[1]),
                },
            )
        value: int | float = temperature
        if self._configuration.configuration.type == SensorTypeEnum.INT.value:
            if not temperature.is_integer():
                raise ServiceValidationError(
                    translation_domain=DOMAIN,
                    translation_key="water_heater_whole_temperature",
                )
            value = int(temperature)
        await self._stove.activateProgram(
            self._configuration.configuration.sensor_id,
            self._configuration.configuration_id,
            value,
        )
        await self.coordinator.update_data_after_set()

    @callback
    def _handle_coordinator_update(self) -> None:
        self._handle_coordinator_update_internal()
        self.async_write_ha_state()

    def _handle_coordinator_update_internal(self) -> None:
        """Refresh each temperature independently; never turn a missing value into zero."""
        self._attr_native_current_temperature = None
        self._attr_native_target_temperature = None
        self._attr_supported_features = WaterHeaterEntityFeature(0)
        self._attr_target_temperature_step = None
        bounds = self._get_bounds()
        if bounds is not None:
            self._attr_min_temp, self._attr_max_temp = bounds
        if not _is_supported_circuit(self._stove, self._definition):
            return
        self._attr_native_target_temperature = _temperature(
            get_response_value(self._definition, self._stove.State, self._stove.Status)
        )
        if _is_supported_circuit(
            self._stove, self._definition, measured_temperature=True
        ):
            self._attr_native_current_temperature = _temperature(
                get_response_value(
                    self._definition,
                    self._stove.State,
                    self._stove.Status,
                    sensor_get_name=self._definition.current_temperature_sensor_get_name,
                )
            )
        if self._can_set_temperature():
            self._attr_supported_features = WaterHeaterEntityFeature.TARGET_TEMPERATURE
            # Integer commands need whole-degree buttons. M2 decimal controls
            # use tenths; M1 decimal controls retain an unspecified increment.
            # UI steps do not round or restrict submitted decimal values.
            if self._configuration.configuration.type == SensorTypeEnum.INT.value:
                self._attr_target_temperature_step = 1.0
            elif (
                self._definition.stove_model_generation
                is MczStoveModelGeneration.M2_PLUS
            ):
                self._attr_target_temperature_step = PRECISION_TENTHS


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MczConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create supported circuits using the same catalogue matching as other platforms."""
    coordinator = entry.runtime_data.coordinator
    entities = []
    for stove in coordinator.stoves.values():
        entities.extend(_getStoveWaterHeaterEntities(coordinator, stove))
    async_add_entities(entities)


def _getStoveWaterHeaterEntities(
    coordinator: MczAccountCoordinator, stove: MaestroStove
) -> list[MczWaterHeaterEntity]:
    """Create only installed circuits, never every target found in the payload."""
    entities = []
    for definition, configuration in (
        stove.get_supported_sensor_configurations(supported_water_heaters) or []
    ):
        if not _is_supported_circuit(stove, definition):
            continue
        entity = MczWaterHeaterEntity(
            coordinator, stove.UniqueCode, definition, configuration
        )
        if (
            configuration.configuration.enabled
            and configuration.configuration.visible
            and not entity._can_set_temperature()
        ):
            _LOGGER.warning(
                "Hydro control %s has incomplete or invalid command metadata; it is read-only",
                definition.sensor_get_name,
            )
        entities.append(entity)
    return entities
