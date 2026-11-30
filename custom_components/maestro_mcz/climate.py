"""Platform for Climate integration."""

from __future__ import annotations

import logging
import re
from typing import Any

from homeassistant.components.climate import (
    ClimateEntity,
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
)
from homeassistant.const import Platform, UnitOfTemperature
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .coordinator import MczAccountCoordinator, MczConfigEntry
from .entity import prevent_duplicate_unique_ids
from .maestro.cloud.model_value_reader import get_response_value, read_response_value
from .maestro.cloud.responses.model import SensorConfiguration
from .maestro.models import model_definitions, models_types
from .maestro.stove import MaestroStove
from .maestro.types.enums import SensorTypeEnum

_LOGGER = logging.getLogger(__name__)


class MczClimateEntity(CoordinatorEntity[MczAccountCoordinator], ClimateEntity):
    """Adapt stove readings and advertised controls to HA climate capabilities.

    Present HVAC modes/actions, presets and temperatures; dispatch user actions
    through the stove. Keep display aliases local rather than modifying shared
    response/model metadata, and leave polling/retries to their owners.
    """

    _attr_has_entity_name = True
    _attr_hvac_mode: HVACMode | None = None
    _attr_hvac_action: HVACAction | None = None
    _attr_native_current_temperature: float | None = None
    _attr_native_target_temperature: float | None = None
    _attr_preset_mode = None
    _attr_preset_modes: list[str] | None = None
    _attr_translation_key: str = "main_climate"
    _attr_hvac_modes_mappings: dict[HVACMode, int | str]
    _attr_preset_modes_mappings: dict[str, bool | int | str] | None = None

    _supported_power_sensor: models_types.PowerSettingMczConfigItem | None = None
    _supported_thermostat: models_types.ThermostatMczConfigItem | None = None
    _supported_climate_function_mode: (
        models_types.ClimateFunctionModeMczConfigItem | None
    ) = None

    _climate_function_mode_configuration: SensorConfiguration | None = None
    _power_configuration: SensorConfiguration | None = None
    _thermostat_configuration: SensorConfiguration | None = None

    def __init__(
        self,
        coordinator: MczAccountCoordinator,
        stove_unique_code: str,
        supported_power_sensor: models_types.PowerSettingMczConfigItem,
        matching_power_configuration: SensorConfiguration,
    ) -> None:
        """Initialize the climate entity."""
        super().__init__(coordinator)
        self.coordinator: MczAccountCoordinator = coordinator
        self._stove: MaestroStove = coordinator.stoves[stove_unique_code]
        self._support_definitions: list[models_types.MczConfigItem] = [
            supported_power_sensor
        ]
        self._legacy_preset_commands: dict[
            str, tuple[SensorConfiguration, bool | int]
        ] = {}
        self._preset_name_mapping: dict[str, str] = {}

        # general
        self._attr_name = None
        self._attr_unique_id = f"{stove_unique_code}"
        self._attr_device_info = self._stove.get_device_info()

        # set power on/off config
        self._supported_power_sensor = supported_power_sensor
        self._set_power_configuration(matching_power_configuration)

        # set thermostat config
        first_supported_thermostat = (
            self._stove.get_first_supported_sensor_configuration(
                model_definitions.supported_thermostats
            )
        )
        if (
            first_supported_thermostat is not None
            and first_supported_thermostat[0] is not None
            and first_supported_thermostat[1] is not None
        ):
            self._supported_thermostat = first_supported_thermostat[0]
            self._support_definitions.append(self._supported_thermostat)
            self.entity_registry_enabled_default = (
                self._supported_thermostat.enabled_by_default
            )
            self.entity_category = self._supported_thermostat.category
            self._set_thermostat_configuration(first_supported_thermostat[1])

        # Standard metadata defines the advertised presets and their readback names.
        # Choosing a compatibility command must not hide those presets.
        first_supported_climate_function_mode = (
            self._stove.get_first_supported_sensor_configuration(
                model_definitions.supported_climate_function_modes
            )
        )
        if self._uses_legacy_mode_commands():
            legacy_mode = self._set_legacy_preset_commands()
            # Only fall back to a two-preset list when no standard list exists.
            if first_supported_climate_function_mode is None:
                first_supported_climate_function_mode = legacy_mode
        if (
            first_supported_climate_function_mode is not None
            and first_supported_climate_function_mode[0] is not None
            and first_supported_climate_function_mode[1] is not None
        ):
            self._supported_climate_function_mode = (
                first_supported_climate_function_mode[0]
            )
            self._support_definitions.append(self._supported_climate_function_mode)
            self._set_climate_function_mode_configuration(
                first_supported_climate_function_mode[1]
            )

        # getting the initial update directly without delay
        self._handle_coordinator_update_internal()

    @property
    def available(self) -> bool:
        """Check availability based on coordinator and stove connection."""
        # Check 1: coordinator is available
        if not super().available:
            return False
        # This composite entity needs all bound controls to remain supported.
        return self._stove.is_connected and all(
            self._stove.is_feature_supported(definition)
            for definition in self._support_definitions
        )

    @property
    def hvac_mode(self) -> HVACMode | None:
        return self._attr_hvac_mode

    @property
    def hvac_action(self) -> HVACAction | None:
        return self._attr_hvac_action

    @property
    def preset_mode(self) -> str | None:
        return self._attr_preset_mode

    def _uses_legacy_mode_commands(self) -> bool:
        """Check command compatibility without inferring the stove's mode count."""
        if self._stove.model_generation != models_types.MczStoveModelGeneration.M1:
            return False

        bootloader = read_response_value(
            models_types.PowerSettingMczConfigItem.bootloader_response_source,
            self._stove.State,
            self._stove.Status,
            "sm_vs_bootloader",
        )
        version = (
            re.fullmatch(r"([0-9]+)\.([0-9]+)(?:\.[0-9]+)*", bootloader)
            if isinstance(bootloader, str)
            else None
        )
        if version is None:
            # Unknown versions must not opt into an older command format.
            _LOGGER.warning(
                "Cannot determine bootloader version for '%s'; retaining standard mode commands",
                self._stove.Name,
            )
            return False

        # Compare numbers, not text: 1.10 is newer than 1.3. This threshold only
        # selects command format; it does not prove that a stove has two modes.
        return (int(version[1]), int(version[2])) < (1, 3)

    def _get_legacy_mode_configuration(
        self,
        mode: models_types.ClimateFunctionModeMczConfigItem,
        expected_type: SensorTypeEnum,
    ) -> SensorConfiguration | None:
        """Resolve a usable legacy control, or keep the standard command."""
        match = self._stove.get_first_matching_sensor_configuration_by_model_configuration_name_and_sensor_name(
            [mode]
        )
        configuration = match[1] if match is not None else None
        sensor = configuration.configuration if configuration is not None else None

        # Both legacy controls need the same checks. A matching name is not
        # enough: disabled controls, missing IDs or a wrong value type are unsafe.
        if (
            configuration is None
            or sensor is None
            or not sensor.enabled
            or sensor.type != expected_type.value
            or not sensor.sensor_id
            or not configuration.configuration_id
        ):
            _LOGGER.warning(
                "Legacy %s command is missing or invalid for '%s'; retaining standard mode commands",
                mode.sensor_set_config_name,
                self._stove.Name,
            )
            return None
        self._support_definitions.append(mode)
        return configuration

    def _set_legacy_preset_commands(
        self,
    ) -> (
        tuple[models_types.ClimateFunctionModeMczConfigItem, SensorConfiguration] | None
    ):
        """Build command overrides and return the optional two-mode fallback."""
        mode = model_definitions.legacy_climate_function_modes[0]
        mode_configuration = self._get_legacy_mode_configuration(
            mode, SensorTypeEnum.BOOLEAN
        )
        if mode_configuration is not None:
            # Manual/Auto need actual booleans, not the standard integer values.
            self._legacy_preset_commands["manual"] = (mode_configuration, False)
            self._legacy_preset_commands["auto"] = (mode_configuration, True)

        recipe = model_definitions.legacy_climate_recipe_modes[0]
        recipe_configuration = self._get_legacy_mode_configuration(
            recipe, SensorTypeEnum.INT
        )
        if recipe_configuration is not None:
            recipe_sensor = recipe_configuration.configuration
            assert recipe_sensor is not None  # Validated by the shared lookup.
            preset_names = recipe.api_mappings_key_rename or {}
            for name in ("overnight", "comfort", "power"):
                mappings = recipe_sensor.mappings
                # Each recipe preset is independent. A bad or absent mapping
                # must not disable the other presets or replace their commands.
                if (
                    recipe_sensor.variants is None
                    or name not in recipe_sensor.variants
                    or not isinstance(mappings, dict)
                    or type(mappings.get(name)) is not int
                ):
                    _LOGGER.warning(
                        "Legacy preset '%s' is missing or invalid for '%s'; retaining standard preset command",
                        name,
                        self._stove.Name,
                    )
                    continue
                # Keep the model's values and IDs; only rename power to Turbo.
                preset = preset_names.get(name, name)
                mapped_value = mappings[name]
                assert isinstance(mapped_value, int)
                self._legacy_preset_commands[preset] = (
                    recipe_configuration,
                    mapped_value,
                )

        # This fallback exposes Manual/Auto only if no standard mode list exists.
        if mode_configuration is not None:
            return mode, mode_configuration
        return None

    def _set_power_configuration(
        self, matching_power_configuration: SensorConfiguration
    ) -> None:
        self._power_configuration = matching_power_configuration
        if (
            matching_power_configuration.configuration.type
            == SensorTypeEnum.BOOLEAN.value
        ):
            self._attr_supported_features |= (
                ClimateEntityFeature.TURN_OFF | ClimateEntityFeature.TURN_ON
            )
            self._attr_hvac_modes = [HVACMode.OFF, HVACMode.HEAT]
        elif (
            matching_power_configuration.configuration.type == SensorTypeEnum.INT.value
        ):
            self._attr_supported_features |= (
                ClimateEntityFeature.TURN_OFF | ClimateEntityFeature.TURN_ON
            )
            self._attr_hvac_modes = [HVACMode.OFF, HVACMode.HEAT]
            self._attr_hvac_modes_mappings = {}
            assert matching_power_configuration.configuration.variants is not None
            assert matching_power_configuration.configuration.mappings is not None
            for key in matching_power_configuration.configuration.variants:
                if key in matching_power_configuration.configuration.mappings:
                    mapped_value = matching_power_configuration.configuration.mappings[
                        key
                    ]
                    if key == "on":
                        self._attr_hvac_modes_mappings[HVACMode.HEAT] = mapped_value
                    elif key == "off":
                        self._attr_hvac_modes_mappings[HVACMode.OFF] = mapped_value

    def _set_thermostat_configuration(
        self, matching_thermostat_configuration: SensorConfiguration
    ) -> None:
        self._thermostat_configuration = matching_thermostat_configuration
        if (
            matching_thermostat_configuration.configuration.type
            == SensorTypeEnum.DOUBLE.value
        ):
            assert matching_thermostat_configuration.configuration.min is not None
            assert matching_thermostat_configuration.configuration.max is not None
            self._attr_min_temp = float(
                matching_thermostat_configuration.configuration.min
            )
            self._attr_max_temp = float(
                matching_thermostat_configuration.configuration.max
            )
            self._attr_native_temperature_unit = UnitOfTemperature.CELSIUS
            self._attr_supported_features |= ClimateEntityFeature.TARGET_TEMPERATURE

    def _set_climate_function_mode_configuration(
        self, matching_climate_function_mode_configuration: SensorConfiguration
    ) -> None:
        self._climate_function_mode_configuration = (
            matching_climate_function_mode_configuration
        )
        # The matched command selects display names; the shared definition stays unchanged.
        mode = self._supported_climate_function_mode
        assert mode is not None
        control_name = (
            matching_climate_function_mode_configuration.configuration.sensor_name
        )
        assert control_name is not None
        renames = mode.api_mappings_key_rename
        if (
            mode.sensor_set_name_m2 is not None
            and control_name.casefold() == mode.sensor_set_name_m2.casefold()
        ):
            if mode.api_mappings_key_rename_m2 is not None:
                renames = mode.api_mappings_key_rename_m2
        elif (
            mode.sensor_set_name_m1 is not None
            and control_name.casefold() == mode.sensor_set_name_m1.casefold()
        ):
            if mode.api_mappings_key_rename_m1 is not None:
                renames = mode.api_mappings_key_rename_m1
        self._preset_name_mapping = renames if renames is not None else {}
        if (
            matching_climate_function_mode_configuration.configuration.type
            == SensorTypeEnum.BOOLEAN.value
        ):
            self._attr_preset_modes = ["manual", "auto"]
            self._attr_preset_modes_mappings = {"manual": False, "auto": True}
            self._attr_supported_features |= ClimateEntityFeature.PRESET_MODE
        elif (
            matching_climate_function_mode_configuration.configuration.type
            == SensorTypeEnum.INT.value
        ):
            self._attr_preset_modes = []
            self._attr_preset_modes_mappings = (
                matching_climate_function_mode_configuration.configuration.mappings
            )
            assert self._attr_preset_modes_mappings is not None
            assert (
                matching_climate_function_mode_configuration.configuration.variants
                is not None
            )
            for (
                key
            ) in matching_climate_function_mode_configuration.configuration.variants:
                if key in self._preset_name_mapping:
                    self._attr_preset_modes.append(self._preset_name_mapping[key])
                    # Add the internal mapped key (from the config) in the public mappings (api mappings), with same value but mapped key
                    if key in self._attr_preset_modes_mappings:
                        self._attr_preset_modes_mappings[
                            self._preset_name_mapping[key]
                        ] = self._attr_preset_modes_mappings[key]
                else:
                    self._attr_preset_modes.append(key)
            self._attr_supported_features |= ClimateEntityFeature.PRESET_MODE

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        """Set the climate preset mode."""
        # Recheck the bound controls before any cached climate command is used.
        self._stove.require_feature_support(*self._support_definitions)
        if self._climate_function_mode_configuration is None:
            return
        if (
            self._attr_preset_modes_mappings is None
            or preset_mode not in self._attr_preset_modes_mappings
        ):
            return

        # Validate against the normal preset mappings first. Compatibility
        # overrides change how a preset is sent, not which presets are offered.
        mode_configuration, value = self._legacy_preset_commands.get(
            preset_mode,
            (
                self._climate_function_mode_configuration,
                self._attr_preset_modes_mappings[preset_mode],
            ),
        )
        await self._stove.activateProgram(
            mode_configuration.configuration.sensor_id,
            mode_configuration.configuration_id,
            value,
        )
        await self.coordinator.update_data_after_set()

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        """Set the climate hvac mode."""
        self._stove.require_feature_support(*self._support_definitions)
        if self._power_configuration is not None:
            if (
                self.hvac_mode is not None and self.hvac_mode is not hvac_mode
            ):  # avoid sending the same hvac mode to the API because this will result in a toggle of the power setting of the stove
                if (
                    self._power_configuration.configuration.type
                    == SensorTypeEnum.BOOLEAN.value
                ):
                    await self._stove.activateProgram(
                        self._power_configuration.configuration.sensor_id,
                        self._power_configuration.configuration_id,
                        True,
                    )
                    await self.coordinator.update_data_after_set()
                elif (
                    self._power_configuration.configuration.type
                    == SensorTypeEnum.INT.value
                ):
                    if (
                        self._attr_hvac_modes_mappings
                        and hvac_mode in self._attr_hvac_modes_mappings
                    ):
                        await self._stove.activateProgram(
                            self._power_configuration.configuration.sensor_id,
                            self._power_configuration.configuration_id,
                            int(self._attr_hvac_modes_mappings[hvac_mode]),
                        )
                        await self.coordinator.update_data_after_set()

    async def async_set_temperature(self, **kwargs: Any) -> None:
        """Set the climate temperature."""
        self._stove.require_feature_support(*self._support_definitions)
        if self._thermostat_configuration is not None:
            await self._stove.activateProgram(
                self._thermostat_configuration.configuration.sensor_id,
                self._thermostat_configuration.configuration_id,
                float(kwargs["temperature"]),
            )
            await self.coordinator.update_data_after_set()

    @callback
    def _handle_coordinator_update(self) -> None:
        self._handle_coordinator_update_internal()
        self.async_write_ha_state()

    def _handle_coordinator_update_internal(self) -> None:
        # HVAC mode
        if (
            self._supported_power_sensor is not None
            and self._supported_power_sensor.sensor_get_name is not None
            and hasattr(
            self._stove.Status,
            self._supported_power_sensor.sensor_get_name,
            )
        ):
            stato_stufa = get_response_value(
                self._supported_power_sensor,
                self._stove.State,
                self._stove.Status,
                self._stove.model_generation,
            )

            fase_op = get_response_value(
                self._supported_power_sensor,
                self._stove.State,
                self._stove.Status,
                self._stove.model_generation,
                self._supported_power_sensor.fase_sensor_get_name,
            )

            if stato_stufa is not None:
                match self._stove.model_generation:
                    case models_types.MczStoveModelGeneration.M1:
                        match stato_stufa:
                            case -1:  # disconnected
                                self._attr_hvac_action = HVACAction.OFF
                                self._attr_hvac_mode = HVACMode.OFF
                            case 0:  # off
                                self._attr_hvac_action = HVACAction.OFF
                                self._attr_hvac_mode = HVACMode.OFF
                            case 1:  # turning off ?????
                                self._attr_hvac_action = HVACAction.IDLE
                                self._attr_hvac_mode = HVACMode.OFF
                            case 3:  # turning-on (loading, start-1, start-2, stabilization, anti-condensation)
                                self._attr_hvac_action = HVACAction.PREHEATING
                                self._attr_hvac_mode = HVACMode.HEAT
                            case 40:  # turning off
                                self._attr_hvac_action = HVACAction.IDLE
                                self._attr_hvac_mode = HVACMode.OFF
                            case 41:  # cooling-down
                                self._attr_hvac_action = HVACAction.IDLE
                                self._attr_hvac_mode = HVACMode.OFF
                            case 46:  # standby
                                self._attr_hvac_action = HVACAction.IDLE
                                self._attr_hvac_mode = HVACMode.HEAT
                            case 51:  # alarm
                                self._attr_hvac_action = HVACAction.OFF
                                self._attr_hvac_mode = HVACMode.OFF
                            case _:  # default (on)
                                self._attr_hvac_action = HVACAction.HEATING
                                self._attr_hvac_mode = HVACMode.HEAT
                    case models_types.MczStoveModelGeneration.M2_PLUS:
                        match stato_stufa:
                            case -1:  # disconnected
                                self._attr_hvac_action = HVACAction.OFF
                                self._attr_hvac_mode = HVACMode.OFF
                            case 0:  # off
                                self._attr_hvac_action = HVACAction.OFF
                                self._attr_hvac_mode = HVACMode.OFF
                            case 1:  # turning-off (cooling-down)
                                if fase_op is not None and fase_op == "turning-off":
                                    self._attr_hvac_action = HVACAction.IDLE
                                    self._attr_hvac_mode = HVACMode.OFF
                                else:
                                    self._attr_hvac_action = HVACAction.OFF
                                    self._attr_hvac_mode = HVACMode.OFF
                            case 2:  # standby
                                # cooling down => turning-off (turning-off 2)
                                if fase_op is not None and fase_op == "turning-off":
                                    self._attr_hvac_action = HVACAction.IDLE
                                    self._attr_hvac_mode = HVACMode.HEAT
                                else:  # really off => off (null)
                                    self._attr_hvac_action = HVACAction.IDLE
                                    self._attr_hvac_mode = HVACMode.HEAT
                            case 3:  # on
                                # starting up (preheat) => turning-on (loading, start-1, start-2, stabilization, anti-condensation)
                                if fase_op is not None and fase_op == "turning-on":
                                    self._attr_hvac_action = HVACAction.PREHEATING
                                    self._attr_hvac_mode = HVACMode.HEAT
                                else:  # on (working) => on (null)
                                    self._attr_hvac_action = HVACAction.HEATING
                                    self._attr_hvac_mode = HVACMode.HEAT
                            case _:  # default (on)
                                self._attr_hvac_action = HVACAction.HEATING
                                self._attr_hvac_mode = HVACMode.HEAT
                    case _:
                        self._attr_hvac_action = None
                        self._attr_hvac_mode = None
            else:
                self._attr_hvac_action = HVACAction.OFF
                self._attr_hvac_mode = HVACMode.OFF
        else:
            self._attr_hvac_mode = None
            self._attr_hvac_action = None

        # current temp
        current_temperature = read_response_value(
            models_types.ThermostatMczConfigItem.current_temperature_response_source,
            self._stove.State,
            self._stove.Status,
            "temp_amb_install",
        )
        assert current_temperature is None or isinstance(
            current_temperature, (int, float)
        )
        self._attr_native_current_temperature = current_temperature

        # target temp
        if self._supported_thermostat is not None:
            target_temperature = get_response_value(
                self._supported_thermostat,
                self._stove.State,
                self._stove.Status,
                self._stove.model_generation,
            )
            assert target_temperature is None or isinstance(
                target_temperature, (int, float)
            )
            self._attr_native_target_temperature = target_temperature
        else:
            self._attr_native_target_temperature = None

        # preset modes
        if self._supported_climate_function_mode is not None:
            preset_mode_value_raw = get_response_value(
                self._supported_climate_function_mode,
                self._stove.State,
                self._stove.Status,
                self._stove.model_generation,
            )
            if preset_mode_value_raw is not None:
                preset_mode_value = str(preset_mode_value_raw)
                # Rename dynamic to auto only for display. Keep the shared raw
                # state unchanged because fan controls select commands by that mode.
                if preset_mode_value in self._preset_name_mapping:
                    self._attr_preset_mode = self._preset_name_mapping[
                        preset_mode_value
                    ]
                else:
                    self._attr_preset_mode = preset_mode_value
            else:
                self._attr_preset_mode = None
        else:
            self._attr_preset_mode = None


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MczConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up climate entities from a config entry."""
    # Reject conflicting climate identities without affecting other platforms.
    async_add_entities = prevent_duplicate_unique_ids(
        Platform.CLIMATE, async_add_entities
    )
    coordinator: MczAccountCoordinator = entry.runtime_data.coordinator
    entities = []
    for stove in coordinator.stoves.values():
        entities.extend(_getStoveClimateEntities(coordinator, stove))
    async_add_entities(entities)


def _getStoveClimateEntities(
    coordinator: MczAccountCoordinator, stove: MaestroStove
) -> list[CoordinatorEntity[MczAccountCoordinator]]:
    """Get the climate entities to create for this stove."""
    entities: list[CoordinatorEntity[MczAccountCoordinator]] = []
    first_supported_power_sensor = stove.get_first_supported_sensor_configuration(
        # Shared matching omits unsupported controls, including optional capabilities.
        model_definitions.supported_power_settings
    )
    if (
        first_supported_power_sensor is not None
        and first_supported_power_sensor[0] is not None
        and first_supported_power_sensor[1] is not None
    ):
        entities.append(
            MczClimateEntity(
                coordinator,
                stove.UniqueCode,
                first_supported_power_sensor[0],
                first_supported_power_sensor[1],
            )
        )
    return entities
