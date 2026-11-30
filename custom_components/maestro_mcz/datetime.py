"""Platform for DateTime integration."""

from __future__ import annotations

from datetime import datetime
from typing import cast

import homeassistant.util.dt as dt_util
from homeassistant.components.datetime import DateTimeEntity
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .coordinator import MczAccountCoordinator, MczConfigEntry
from .entity import prevent_duplicate_unique_ids
from .maestro.cloud.model_value_reader import get_response_value
from .maestro.cloud.requests.activate_program import ProgramCommand
from .maestro.cloud.responses.model import SensorConfiguration
from .maestro.models import model_definitions, models_types
from .maestro.stove import MaestroStove
from .maestro.types.enums import SensorTypeEnum


class MczDateTimeEntity(CoordinatorEntity[MczAccountCoordinator], DateTimeEntity):
    """Adapt configured stove calendar fields to HA datetime reads and writes.

    Use cached replies for reads and the stove for user commands; the
    coordinator owns refresh timing rather than this entity polling the API.
    """

    _attr_has_entity_name = True
    _attr_native_value = None
    _attr_am_pm = None
    _attr_weekday = None

    _supported_date_time_sensor: models_types.DateTimeMczConfigItem
    _date_time_configuration: SensorConfiguration | None = None

    _sensor_configuration_weekday: SensorConfiguration | None = None
    _sensor_configuration_year: SensorConfiguration | None = None
    _sensor_configuration_month: SensorConfiguration | None = None
    _sensor_configuration_day: SensorConfiguration | None = None
    _sensor_configuration_hour: SensorConfiguration | None = None
    _sensor_configuration_minute: SensorConfiguration | None = None
    _sensor_configuration_second: SensorConfiguration | None = None
    _sensor_configuration_am_pm: SensorConfiguration | None = None

    def __init__(
        self,
        coordinator: MczAccountCoordinator,
        stove_unique_code: str,
        supported_date_time: models_types.DateTimeMczConfigItem,
        matching_date_time_configuration: SensorConfiguration,
    ) -> None:
        """Initialize the date/time entity."""
        super().__init__(coordinator)
        self.coordinator: MczAccountCoordinator = coordinator
        self._stove: MaestroStove = coordinator.stoves[stove_unique_code]
        if supported_date_time.translation_key is None:
            self._attr_name = supported_date_time.user_friendly_name
        self._attr_unique_id = (
            f"{stove_unique_code}-{supported_date_time.sensor_set_name}"
        )
        self._attr_translation_key = supported_date_time.translation_key
        self._attr_device_info = self._stove.get_device_info()
        self._prop = supported_date_time.sensor_set_name
        self.entity_registry_enabled_default = supported_date_time.enabled_by_default
        self.entity_category = supported_date_time.category

        self._supported_date_time_sensor = supported_date_time
        self.set_date_time_configuration(matching_date_time_configuration)

        self._handle_coordinator_update_internal()  # getting the initial update directly without delay

    @property
    def available(self) -> bool:
        """Check availability based on coordinator and stove connection."""
        # Check 1: coordinator is available
        if not super().available:
            return False
        # Clock definitions can declare support that changes after discovery.
        return self._stove.is_connected and self._stove.is_feature_supported(
            self._supported_date_time_sensor
        )

    @property
    def native_value(self) -> datetime | None:
        return self._attr_native_value

    @property
    def am_pm(self) -> bool | None:
        return self._attr_am_pm

    @property
    def weekday(self) -> int | None:
        return self._attr_weekday

    def set_date_time_configuration(
        self, matching_date_time_configuration: SensorConfiguration
    ) -> None:
        self._date_time_configuration = matching_date_time_configuration

        if self._supported_date_time_sensor.sensor_set_config_name is not None:
            # set weekday config
            if self._supported_date_time_sensor.sensor_set_name is not None:
                supported_sensor_weekday = self._stove.get_sensor_configuration_by_model_configuration_name_and_sensor_name(
                    self._supported_date_time_sensor.sensor_set_config_name,
                    self._supported_date_time_sensor.sensor_set_name_weekday,
                )
                if (
                    supported_sensor_weekday is not None
                    and supported_sensor_weekday.configuration is not None
                    and supported_sensor_weekday.configuration.type
                    == SensorTypeEnum.INT.value
                ):
                    self._sensor_configuration_weekday = supported_sensor_weekday
            # set year config
            if self._supported_date_time_sensor.sensor_set_name_year is not None:
                supported_sensor_year = self._stove.get_sensor_configuration_by_model_configuration_name_and_sensor_name(
                    self._supported_date_time_sensor.sensor_set_config_name,
                    self._supported_date_time_sensor.sensor_set_name_year,
                )
                if (
                    supported_sensor_year is not None
                    and supported_sensor_year.configuration is not None
                    and supported_sensor_year.configuration.type
                    == SensorTypeEnum.INT.value
                ):
                    self._sensor_configuration_year = supported_sensor_year
            # set month config
            if self._supported_date_time_sensor.sensor_set_name_month is not None:
                supported_sensor_month = self._stove.get_sensor_configuration_by_model_configuration_name_and_sensor_name(
                    self._supported_date_time_sensor.sensor_set_config_name,
                    self._supported_date_time_sensor.sensor_set_name_month,
                )
                if (
                    supported_sensor_month is not None
                    and supported_sensor_month.configuration is not None
                    and supported_sensor_month.configuration.type
                    == SensorTypeEnum.INT.value
                ):
                    self._sensor_configuration_month = supported_sensor_month
            # set day config
            if self._supported_date_time_sensor.sensor_set_name_day is not None:
                supported_sensor_day = self._stove.get_sensor_configuration_by_model_configuration_name_and_sensor_name(
                    self._supported_date_time_sensor.sensor_set_config_name,
                    self._supported_date_time_sensor.sensor_set_name_day,
                )
                if (
                    supported_sensor_day is not None
                    and supported_sensor_day.configuration is not None
                    and supported_sensor_day.configuration.type
                    == SensorTypeEnum.INT.value
                ):
                    self._sensor_configuration_day = supported_sensor_day
            # set hour config
            if self._supported_date_time_sensor.sensor_set_name_hour is not None:
                supported_sensor_hour = self._stove.get_sensor_configuration_by_model_configuration_name_and_sensor_name(
                    self._supported_date_time_sensor.sensor_set_config_name,
                    self._supported_date_time_sensor.sensor_set_name_hour,
                )
                if (
                    supported_sensor_hour is not None
                    and supported_sensor_hour.configuration is not None
                    and supported_sensor_hour.configuration.type
                    == SensorTypeEnum.INT.value
                ):
                    self._sensor_configuration_hour = supported_sensor_hour
            # set minute config
            if self._supported_date_time_sensor.sensor_set_name_minute is not None:
                supported_sensor_minute = self._stove.get_sensor_configuration_by_model_configuration_name_and_sensor_name(
                    self._supported_date_time_sensor.sensor_set_config_name,
                    self._supported_date_time_sensor.sensor_set_name_minute,
                )
                if (
                    supported_sensor_minute is not None
                    and supported_sensor_minute.configuration is not None
                    and supported_sensor_minute.configuration.type
                    == SensorTypeEnum.INT.value
                ):
                    self._sensor_configuration_minute = supported_sensor_minute
            # set second config
            if self._supported_date_time_sensor.sensor_set_name_second is not None:
                supported_sensor_second = self._stove.get_sensor_configuration_by_model_configuration_name_and_sensor_name(
                    self._supported_date_time_sensor.sensor_set_config_name,
                    self._supported_date_time_sensor.sensor_set_name_second,
                )
                if (
                    supported_sensor_second is not None
                    and supported_sensor_second.configuration is not None
                    and supported_sensor_second.configuration.type
                    == SensorTypeEnum.INT.value
                ):
                    self._sensor_configuration_second = supported_sensor_second
            # set am pm config
            if self._supported_date_time_sensor.sensor_set_name_am_pm is not None:
                supported_sensor_am_pm = self._stove.get_sensor_configuration_by_model_configuration_name_and_sensor_name(
                    self._supported_date_time_sensor.sensor_set_config_name,
                    self._supported_date_time_sensor.sensor_set_name_am_pm,
                )
                if (
                    supported_sensor_am_pm is not None
                    and supported_sensor_am_pm.configuration is not None
                    and supported_sensor_am_pm.configuration.type
                    == SensorTypeEnum.BOOLEAN.value
                ):
                    self._sensor_configuration_am_pm = supported_sensor_am_pm

    async def async_set_value(self, value: datetime) -> None:
        """Update the date/time."""
        # Do not send a cached clock command after its declared support is lost.
        self._stove.require_feature_support(self._supported_date_time_sensor)
        list_of_commands: list[ProgramCommand] = []
        converted_to_timezone = value.astimezone(dt_util.DEFAULT_TIME_ZONE)
        if converted_to_timezone is not None:
            if self._date_time_configuration is not None:
                if (
                    self._sensor_configuration_weekday is not None
                    and self._sensor_configuration_weekday.configuration.type
                    == SensorTypeEnum.INT.value
                ):
                    list_of_commands.append(
                        ProgramCommand(
                            self._sensor_configuration_weekday.configuration.sensor_id,
                            converted_to_timezone.weekday(),
                        )
                    )
                if (
                    self._sensor_configuration_year is not None
                    and self._sensor_configuration_year.configuration.type
                    == SensorTypeEnum.INT.value
                ):
                    list_of_commands.append(
                        ProgramCommand(
                            self._sensor_configuration_year.configuration.sensor_id,
                            converted_to_timezone.year,
                        )
                    )
                if (
                    self._sensor_configuration_month is not None
                    and self._sensor_configuration_month.configuration.type
                    == SensorTypeEnum.INT.value
                ):
                    list_of_commands.append(
                        ProgramCommand(
                            self._sensor_configuration_month.configuration.sensor_id,
                            converted_to_timezone.month,
                        )
                    )
                if (
                    self._sensor_configuration_day is not None
                    and self._sensor_configuration_day.configuration.type
                    == SensorTypeEnum.INT.value
                ):
                    list_of_commands.append(
                        ProgramCommand(
                            self._sensor_configuration_day.configuration.sensor_id,
                            converted_to_timezone.day,
                        )
                    )
                if (
                    self._sensor_configuration_hour is not None
                    and self._sensor_configuration_hour.configuration.type
                    == SensorTypeEnum.INT.value
                ):
                    list_of_commands.append(
                        ProgramCommand(
                            self._sensor_configuration_hour.configuration.sensor_id,
                            converted_to_timezone.hour,
                        )
                    )
                if (
                    self._sensor_configuration_minute is not None
                    and self._sensor_configuration_minute.configuration.type
                    == SensorTypeEnum.INT.value
                ):
                    list_of_commands.append(
                        ProgramCommand(
                            self._sensor_configuration_minute.configuration.sensor_id,
                            converted_to_timezone.minute,
                        )
                    )
                if (
                    self._sensor_configuration_second is not None
                    and self._sensor_configuration_second.configuration.type
                    == SensorTypeEnum.INT.value
                ):
                    list_of_commands.append(
                        ProgramCommand(
                            self._sensor_configuration_second.configuration.sensor_id,
                            converted_to_timezone.second,
                        )
                    )
                if (
                    self._sensor_configuration_am_pm is not None
                    and self._sensor_configuration_am_pm.configuration.type
                    == SensorTypeEnum.BOOLEAN.value
                ):
                    list_of_commands.append(
                        ProgramCommand(
                            self._sensor_configuration_am_pm.configuration.sensor_id,
                            self.am_pm,
                        )
                    )

                await self._stove.activateProgramMultipleCommands(
                    self._date_time_configuration.configuration_id, list_of_commands
                )

                await self.coordinator.update_data_after_set()

    @callback
    def _handle_coordinator_update(self) -> None:
        self._handle_coordinator_update_internal()
        self.async_write_ha_state()

    def _read_clock_field(
        self, configuration: SensorConfiguration | None, field_name: str | None
    ) -> int | None:
        """Read a supported calendar field without inventing missing clock values."""
        if configuration is None:
            return None
        assert field_name is not None
        if not hasattr(self._stove.Status, field_name):
            return None
        # Calendar readings are integers; AM/PM is the one boolean (an int subtype).
        return cast(
            int | None,
            get_response_value(
                self._supported_date_time_sensor,
                self._stove.State,
                self._stove.Status,
                self._stove.model_generation,
                field_name,
            ),
        )

    def _handle_coordinator_update_internal(self) -> None:

        weekday: int | None = None
        year: int | None = None
        month: int | None = None
        day: int | None = None
        hour: int | None = None
        minute: int | None = None
        second: int | None = None
        am_pm: bool | None = None

        if self._supported_date_time_sensor is not None:
            weekday = self._read_clock_field(
                self._sensor_configuration_weekday,
                self._supported_date_time_sensor.sensor_get_name_weekday,
            )
            year = self._read_clock_field(
                self._sensor_configuration_year,
                self._supported_date_time_sensor.sensor_get_name_year,
            )
            month = self._read_clock_field(
                self._sensor_configuration_month,
                self._supported_date_time_sensor.sensor_get_name_month,
            )
            day = self._read_clock_field(
                self._sensor_configuration_day,
                self._supported_date_time_sensor.sensor_get_name_day,
            )
            hour = self._read_clock_field(
                self._sensor_configuration_hour,
                self._supported_date_time_sensor.sensor_get_name_hour,
            )
            minute = self._read_clock_field(
                self._sensor_configuration_minute,
                self._supported_date_time_sensor.sensor_get_name_minute,
            )
            second = self._read_clock_field(
                self._sensor_configuration_second,
                self._supported_date_time_sensor.sensor_get_name_second,
            )
            am_pm = cast(
                bool | None,
                self._read_clock_field(
                    self._sensor_configuration_am_pm,
                    self._supported_date_time_sensor.sensor_get_name_am_pm,
                ),
            )

        if weekday is not None:
            self._attr_weekday = weekday
        else:
            self._attr_weekday = None

        if (
            year is not None
            and year != 0
            and month is not None
            and month != 0
            and day is not None
            and day != 0
            and hour is not None
            and minute is not None
        ):
            if second is None:
                second = 0

            try:
                self._attr_native_value = datetime(
                    year=year,
                    month=month,
                    day=day,
                    hour=hour,
                    minute=minute,
                    second=second,
                    tzinfo=dt_util.DEFAULT_TIME_ZONE,
                )
            except Exception as e:  # noqa: BLE001
                self._attr_native_value = None
        else:
            self._attr_native_value = None

        if am_pm is not None:
            self._attr_am_pm = am_pm
        else:
            self._attr_am_pm = None


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MczConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up datetime entities from a config entry."""
    # Overlapping clock definitions must not publish the same datetime twice.
    async_add_entities = prevent_duplicate_unique_ids(
        Platform.DATETIME, async_add_entities
    )
    coordinator: MczAccountCoordinator = entry.runtime_data.coordinator
    entities = []
    for stove in coordinator.stoves.values():
        entities.extend(_getStoveDateTimeEntities(coordinator, stove))
    async_add_entities(entities)


def _getStoveDateTimeEntities(
    coordinator: MczAccountCoordinator,
    stove: MaestroStove,
) -> list[CoordinatorEntity[MczAccountCoordinator]]:
    """Get the date time entities to create for this stove."""
    entities: list[CoordinatorEntity[MczAccountCoordinator]] = []
    supported_date_times = stove.get_all_matching_sensor_configurations_by_model_configuration_name_and_sensor_name(
        # Shared matching omits unsupported clock definitions before creating entities.
        model_definitions.supported_date_times
    )
    if supported_date_times is not None:
        entities.extend(
            MczDateTimeEntity(coordinator, stove.UniqueCode, dt[0], dt[1])
            for dt in supported_date_times
            if dt[0] is not None and dt[1] is not None
        )
    return entities
