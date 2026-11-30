"""Declare feature-configuration schemas, enums and generic defaults.

These are integration definitions, including HA metadata, not API response
models. Concrete bindings belong in model_definitions; network operations,
runtime caches and entity behavior do not belong in these schema classes.
"""

from dataclasses import dataclass
from enum import Enum

from homeassistant.components.binary_sensor import BinarySensorDeviceClass
from homeassistant.components.number import NumberDeviceClass, NumberMode
from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass
from homeassistant.const import EntityCategory


class MczStoveModelGeneration(Enum):
    """Label protocol families for bindings; stove identity is detected separately."""

    M1 = 1
    M2_PLUS = 2


class MczResponseSource(Enum):
    """Select the single cached API response supplying a feature reading."""

    STATUS = 1
    STATE = 2


@dataclass(frozen=True)
class InstallationRule:
    """Declare model, generation and installation support independently of transport."""

    model_keyword: str
    generation: MczStoveModelGeneration
    installation_sensor_get_name: str | None = None
    supported_installations: frozenset[int] = frozenset()
    measured_temperature_installations: frozenset[int] = frozenset()

    def supports(
        self,
        model_name: str | None,
        generation: MczStoveModelGeneration,
        installation: int | None,
        *,
        measured_temperature: bool = False,
    ) -> bool:
        """Check scalar installation data, distinguishing measurements from targets."""
        if (
            not isinstance(model_name, str)
            or self.model_keyword.casefold() not in model_name.casefold()
            or generation is not self.generation
        ):
            return False
        if self.installation_sensor_get_name is None:
            return True
        allowed = (
            self.measured_temperature_installations
            if measured_temperature
            else self.supported_installations
        )
        return type(installation) is int and installation in allowed


type InstallationSupport = (
    InstallationRule | dict[MczStoveModelGeneration, InstallationRule]
)


@dataclass
class MczConfigItem:
    """Describe a feature's API bindings and Home Assistant metadata.

    Shared catalogue instances are read-only definitions, not loaded stoves or
    entity state. Keep matched controls and derived presentation mappings local
    to their consumers; honor the declared response source without fallback.
    """

    sensor_get_name: str | None = (
        None  # name used for getting data out of the state and status reponses
    )
    sensor_set_name: str | None = (
        None  # name used for setting data trough the API (resolved in configs first)
    )
    sensor_set_config_name: str | None = None
    sensor_set_name_m1: str | None = None
    sensor_set_name_m2: str | None = None

    stove_model_generation: MczStoveModelGeneration | None = (
        None  # for sensors this will be null
    )

    # optional
    mode_to_configuration_name_mapping: dict[str, str] | None = (
        None  # key => Mode | value => Configuration Name
    )
    user_friendly_name: str | None = None
    translation_key: str | None = None
    enabled_by_default: bool = True
    category: EntityCategory | None = None
    value_response_source: (
        MczResponseSource | dict[MczStoveModelGeneration, MczResponseSource]
    ) = MczResponseSource.STATUS
    installation_rule: InstallationSupport | None = None
    # Tank thermostats support settings, but only probes provide temperatures.
    requires_temperature_probe: bool = False

    def __init__(
        self,
        user_friendly_name: str,
        stove_model_generation: MczStoveModelGeneration | None,
        sensor_set_name_m1: str | None = None,
        sensor_set_name_m2: str | None = None,
        *,
        installation_rule: InstallationSupport | None = None,
        requires_temperature_probe: bool = False,
    ) -> None:
        """Create a generic MCZ config item."""
        self.user_friendly_name = user_friendly_name
        self.stove_model_generation = stove_model_generation
        self.sensor_set_name_m1 = sensor_set_name_m1
        self.sensor_set_name_m2 = sensor_set_name_m2
        self.installation_rule = installation_rule
        self.requires_temperature_probe = requires_temperature_probe


@dataclass
class PowerSettingMczConfigItem(MczConfigItem):
    """Declare power commands and the primary/phase fields used to read them."""

    value_response_source: MczResponseSource = MczResponseSource.STATUS
    bootloader_response_source: MczResponseSource = MczResponseSource.STATUS
    fase_sensor_get_name: str | None = (
        None  # name used for getting data out of the state and status reponses
    )

    sub_fase_sensor_get_name: str | None = (
        None  # name used for getting data out of the state and status reponses
    )

    def __init__(
        self,
        user_friendly_name: str,
        sensor_get_name: str,
        sensor_set_name: str | None,
        sensor_set_config_name: str,
        fase_sensor_get_name: str,
        sub_fase_sensor_get_name: str,
        enabled_by_default: bool,
        stove_model_generation: MczStoveModelGeneration | None = None,
        sensor_set_name_m1: str | None = None,
        sensor_set_name_m2: str | None = None,
        *,
        installation_rule: InstallationSupport | None = None,
        requires_temperature_probe: bool = False,
    ) -> None:
        """Create a 'Power Setting' MCZ config item."""
        super().__init__(
            user_friendly_name,
            stove_model_generation,
            sensor_set_name_m1,
            sensor_set_name_m2,
            installation_rule=installation_rule,
            requires_temperature_probe=requires_temperature_probe,
        )
        self.sensor_get_name = sensor_get_name
        self.sensor_set_name = sensor_set_name
        self.sensor_set_config_name = sensor_set_config_name
        self.fase_sensor_get_name = fase_sensor_get_name
        self.sub_fase_sensor_get_name = sub_fase_sensor_get_name
        self.enabled_by_default = enabled_by_default


@dataclass
class ClimateFunctionModeMczConfigItem(MczConfigItem):
    """Declare mode-control bindings and canonical preset aliases by command family."""

    api_mappings_key_rename: dict[str, str] | None = None
    api_mappings_key_rename_m1: dict[str, str] | None = None
    api_mappings_key_rename_m2: dict[str, str] | None = None
    value_response_source: MczResponseSource = MczResponseSource.STATUS

    def __init__(
        self,
        user_friendly_name: str,
        sensor_get_name: str,
        sensor_set_name: str | None,
        sensor_set_config_name: str,
        enabled_by_default: bool,
        stove_model_generation: MczStoveModelGeneration | None = None,
        api_mappings_key_rename: dict[str, str] | None = None,
        sensor_set_name_m1: str | None = None,
        sensor_set_name_m2: str | None = None,
        api_mappings_key_rename_m1: dict[str, str] | None = None,
        api_mappings_key_rename_m2: dict[str, str] | None = None,
        *,
        installation_rule: InstallationSupport | None = None,
        requires_temperature_probe: bool = False,
    ) -> None:
        """Create a 'Climate Function Mode' MCZ config item."""
        super().__init__(
            user_friendly_name,
            stove_model_generation,
            sensor_set_name_m1,
            sensor_set_name_m2,
            installation_rule=installation_rule,
            requires_temperature_probe=requires_temperature_probe,
        )
        self.sensor_get_name = sensor_get_name
        self.sensor_set_name = sensor_set_name
        self.sensor_set_config_name = sensor_set_config_name
        self.enabled_by_default = enabled_by_default
        self.api_mappings_key_rename = api_mappings_key_rename
        self.api_mappings_key_rename_m1 = api_mappings_key_rename_m1
        self.api_mappings_key_rename_m2 = api_mappings_key_rename_m2


@dataclass
class ThermostatMczConfigItem(MczConfigItem):
    """Declare target-temperature controls and temperature response sources."""

    current_temperature_response_source: MczResponseSource = MczResponseSource.STATUS

    def __init__(
        self,
        user_friendly_name: str,
        sensor_get_name: str,
        sensor_set_name: str | None,
        sensor_set_config_name: str,
        enabled_by_default: bool,
        stove_model_generation: MczStoveModelGeneration | None = None,
        value_response_source: MczResponseSource = MczResponseSource.STATUS,
        sensor_set_name_m1: str | None = None,
        sensor_set_name_m2: str | None = None,
        *,
        installation_rule: InstallationSupport | None = None,
        requires_temperature_probe: bool = False,
    ) -> None:
        """Create a 'Thermostat' MCZ config item."""
        super().__init__(
            user_friendly_name,
            stove_model_generation,
            sensor_set_name_m1,
            sensor_set_name_m2,
            installation_rule=installation_rule,
            requires_temperature_probe=requires_temperature_probe,
        )
        self.sensor_get_name = sensor_get_name
        self.sensor_set_name = sensor_set_name
        self.sensor_set_config_name = sensor_set_config_name
        self.enabled_by_default = enabled_by_default
        self.value_response_source = value_response_source


@dataclass(kw_only=True)
class WaterHeaterMczConfigItem(MczConfigItem):
    """Bind a HYDRO water temperature to its target, reading and installation rules.

    M1 discovers tanks through probe inputs; M2 discovers them through the
    installation number. Tanks using a thermostat have a target but no
    measured water temperature. These rules do not control stove power.
    """

    current_temperature_sensor_get_name: str = ""
    maximum_temperature_sensor_get_name: str | None = None
    value_response_source: MczResponseSource = MczResponseSource.STATE

    def __init__(
        self,
        *,
        user_friendly_name: str,
        translation_key: str,
        stove_model_generation: MczStoveModelGeneration,
        sensor_get_name: str,
        sensor_set_name: str,
        sensor_set_config_name: str,
        current_temperature_sensor_get_name: str,
        installation_rule: InstallationSupport | None = None,
        maximum_temperature_sensor_get_name: str | None = None,
        requires_temperature_probe: bool = False,
    ) -> None:
        """Declare concrete Cloud bindings without storing a stove's live state."""
        super().__init__(
            user_friendly_name,
            stove_model_generation,
            installation_rule=installation_rule,
            requires_temperature_probe=requires_temperature_probe,
        )
        self.translation_key = translation_key
        self.sensor_get_name = sensor_get_name
        self.sensor_set_name = sensor_set_name
        self.sensor_set_config_name = sensor_set_config_name
        self.current_temperature_sensor_get_name = current_temperature_sensor_get_name
        self.maximum_temperature_sensor_get_name = maximum_temperature_sensor_get_name


@dataclass
class FanMczConfigItem(MczConfigItem):
    """Declare fan readings, enable flags and mode-dependent command groups."""

    translation_placeholders: dict[str, str] | None = None
    silent_enabled_get_name: str | None = None
    value_response_source: MczResponseSource = MczResponseSource.STATUS
    mode_response_source: MczResponseSource = MczResponseSource.STATUS
    mode_sensor_get_name: str = ""
    mode_to_configuration_name_mapping_m1: dict[str, str] | None = None
    mode_to_configuration_name_mapping_m2: dict[str, str] | None = None

    def __init__(
        self,
        user_friendly_name: str,
        sensor_get_name: str,
        sensor_set_name: str | None,
        mode_to_configuration_name_mapping: dict[str, str] | None,
        silent_enabled_get_name: str | None,
        enabled_by_default: bool,
        stove_model_generation: MczStoveModelGeneration | None,
        mode_sensor_get_name: str,
        sensor_set_config_name: str | None = None,
        sensor_set_name_m1: str | None = None,
        sensor_set_name_m2: str | None = None,
        mode_to_configuration_name_mapping_m1: dict[str, str] | None = None,
        mode_to_configuration_name_mapping_m2: dict[str, str] | None = None,
        translation_key: str | None = None,
        translation_placeholders: dict[str, str] | None = None,
        *,
        installation_rule: InstallationSupport | None = None,
        requires_temperature_probe: bool = False,
    ) -> None:
        """Create a 'Fan' MCZ config item."""
        super().__init__(
            user_friendly_name,
            stove_model_generation,
            sensor_set_name_m1,
            sensor_set_name_m2,
            installation_rule=installation_rule,
            requires_temperature_probe=requires_temperature_probe,
        )
        self.sensor_get_name = sensor_get_name
        self.translation_key = translation_key
        self.translation_placeholders = translation_placeholders
        self.sensor_set_name = sensor_set_name
        self.sensor_set_config_name = sensor_set_config_name
        self.mode_to_configuration_name_mapping = mode_to_configuration_name_mapping  # means we want to find the sensor name in the different mode configs
        self.silent_enabled_get_name = silent_enabled_get_name
        self.enabled_by_default = enabled_by_default
        self.mode_sensor_get_name = mode_sensor_get_name
        self.mode_to_configuration_name_mapping_m1 = (
            mode_to_configuration_name_mapping_m1
        )
        self.mode_to_configuration_name_mapping_m2 = (
            mode_to_configuration_name_mapping_m2
        )


@dataclass
class ButtonMczConfigItem(MczConfigItem):
    """Declare an action's command binding and button presentation metadata."""

    def __init__(
        self,
        user_friendly_name: str,
        sensor_set_name: str | None,
        sensor_set_config_name: str,
        translation_key: str,
        category: EntityCategory | None,
        enabled_by_default: bool,
        stove_model_generation: MczStoveModelGeneration | None = None,
        sensor_set_name_m1: str | None = None,
        sensor_set_name_m2: str | None = None,
        *,
        installation_rule: InstallationSupport | None = None,
        requires_temperature_probe: bool = False,
    ) -> None:
        """Create a 'Button' MCZ config item."""
        super().__init__(
            user_friendly_name,
            stove_model_generation,
            sensor_set_name_m1,
            sensor_set_name_m2,
            installation_rule=installation_rule,
            requires_temperature_probe=requires_temperature_probe,
        )
        self.translation_key = translation_key
        self.sensor_set_name = sensor_set_name
        self.sensor_set_config_name = sensor_set_config_name
        self.category = category
        self.enabled_by_default = enabled_by_default


@dataclass
class SwitchMczConfigItem(MczConfigItem):
    """Declare a boolean control's read/write bindings and entity metadata."""

    value_response_source: MczResponseSource = MczResponseSource.STATUS

    def __init__(
        self,
        user_friendly_name: str,
        sensor_get_name: str,
        sensor_set_name: str | None,
        sensor_set_config_name: str,
        translation_key: str,
        category: EntityCategory | None,
        enabled_by_default: bool,
        stove_model_generation: MczStoveModelGeneration | None = None,
        sensor_set_name_m1: str | None = None,
        sensor_set_name_m2: str | None = None,
        *,
        installation_rule: InstallationSupport | None = None,
        requires_temperature_probe: bool = False,
    ) -> None:
        """Create a 'Switch' MCZ config item."""
        super().__init__(
            user_friendly_name,
            stove_model_generation,
            sensor_set_name_m1,
            sensor_set_name_m2,
            installation_rule=installation_rule,
            requires_temperature_probe=requires_temperature_probe,
        )
        self.sensor_get_name = sensor_get_name
        self.translation_key = translation_key
        self.sensor_set_name = sensor_set_name
        self.sensor_set_config_name = sensor_set_config_name
        self.category = category
        self.enabled_by_default = enabled_by_default


@dataclass
class NumberMczConfigItem(MczConfigItem):
    """Declare numeric-control bindings, units and Home Assistant presentation."""

    device_class: NumberDeviceClass | None = None
    unit: str | None = None
    mode: NumberMode = NumberMode.AUTO
    step: float | None = None

    def __init__(
        self,
        user_friendly_name: str,
        sensor_get_name: str,
        sensor_set_name: str | None,
        sensor_set_config_name: str,
        mode: NumberMode,
        translation_key: str,
        unit: str | None,
        category: EntityCategory | None,
        device_class: NumberDeviceClass | None,
        enabled_by_default: bool,
        stove_model_generation: MczStoveModelGeneration | None = None,
        value_response_source: MczResponseSource = MczResponseSource.STATUS,
        sensor_set_name_m1: str | None = None,
        sensor_set_name_m2: str | None = None,
        step: float | None = None,
        installation_rule: InstallationSupport | None = None,
        requires_temperature_probe: bool = False,
    ) -> None:
        """Create a 'Number' MCZ config item."""
        super().__init__(
            user_friendly_name,
            stove_model_generation,
            sensor_set_name_m1,
            sensor_set_name_m2,
            installation_rule=installation_rule,
            requires_temperature_probe=requires_temperature_probe,
        )
        self.sensor_get_name = sensor_get_name
        self.mode = mode
        self.step = step
        self.translation_key = translation_key
        self.unit = unit
        self.sensor_set_name = sensor_set_name
        self.sensor_set_config_name = sensor_set_config_name
        self.category = category
        self.device_class = device_class
        self.enabled_by_default = enabled_by_default
        self.value_response_source = value_response_source


@dataclass
class SelectMczConfigItem(MczConfigItem):
    """Declare selectable-control bindings and option aliases, not current choices."""

    value_mappings: dict[str, str] | None = None
    map_back_before_sending_to_api: bool | None = (
        None  # Still needs implementation when needed
    )

    def __init__(
        self,
        user_friendly_name: str,
        sensor_get_name: str,
        sensor_set_name: str | None,
        sensor_set_config_name: str,
        translation_key: str,
        category: EntityCategory | None,
        enabled_by_default: bool,
        stove_model_generation: MczStoveModelGeneration | None = None,
        value_mappings: dict[str, str] | None = None,
        value_response_source: MczResponseSource = MczResponseSource.STATUS,
        sensor_set_name_m1: str | None = None,
        sensor_set_name_m2: str | None = None,
        *,
        installation_rule: InstallationSupport | None = None,
        requires_temperature_probe: bool = False,
    ) -> None:
        """Create a 'Select' MCZ config item."""
        super().__init__(
            user_friendly_name,
            stove_model_generation,
            sensor_set_name_m1,
            sensor_set_name_m2,
            installation_rule=installation_rule,
            requires_temperature_probe=requires_temperature_probe,
        )
        self.sensor_get_name = sensor_get_name
        self.translation_key = translation_key
        self.category = category
        self.sensor_set_name = sensor_set_name
        self.sensor_set_config_name = sensor_set_config_name
        self.enabled_by_default = enabled_by_default
        self.value_mappings = value_mappings
        self.value_response_source = value_response_source


@dataclass
class DateTimeMczConfigItem(MczConfigItem):
    """Declare calendar read/write fields without constructing dates or commands."""

    value_response_source: MczResponseSource = MczResponseSource.STATUS
    sensor_set_name_weekday: str | None = None
    sensor_get_name_weekday: str | None = None

    sensor_set_name_year: str | None = None
    sensor_get_name_year: str | None = None

    sensor_set_name_month: str | None = None
    sensor_get_name_month: str | None = None

    sensor_set_name_day: str | None = None
    sensor_get_name_day: str | None = None

    sensor_set_name_hour: str | None = None
    sensor_get_name_hour: str | None = None

    sensor_set_name_minute: str | None = None
    sensor_get_name_minute: str | None = None

    sensor_set_name_second: str | None = None
    sensor_get_name_second: str | None = None

    sensor_set_name_am_pm: str | None = None
    sensor_get_name_am_pm: str | None = None

    def __init__(
        self,
        user_friendly_name: str,
        sensor_get_name: str,
        sensor_set_name: str,
        sensor_get_name_weekday: str | None,
        sensor_set_name_weekday: str | None,
        sensor_get_name_year: str | None,
        sensor_set_name_year: str | None,
        sensor_get_name_month: str | None,
        sensor_set_name_month: str | None,
        sensor_get_name_day: str | None,
        sensor_set_name_day: str | None,
        sensor_get_name_hour: str | None,
        sensor_set_name_hour: str | None,
        sensor_get_name_minute: str | None,
        sensor_set_name_minute: str | None,
        sensor_get_name_second: str | None,
        sensor_set_name_second: str | None,
        sensor_get_name_am_pm: str | None,
        sensor_set_name_am_pm: str | None,
        sensor_set_config_name: str,
        translation_key: str,
        category: EntityCategory | None,
        enabled_by_default: bool,
        stove_model_generation: MczStoveModelGeneration,
        *,
        installation_rule: InstallationSupport | None = None,
        requires_temperature_probe: bool = False,
    ) -> None:
        """Create a 'DateTime' MCZ config item."""
        super().__init__(
            user_friendly_name,
            stove_model_generation,
            installation_rule=installation_rule,
            requires_temperature_probe=requires_temperature_probe,
        )
        self.sensor_get_name = sensor_get_name
        self.sensor_get_name_weekday = sensor_get_name_weekday
        self.sensor_get_name_year = sensor_get_name_year
        self.sensor_get_name_month = sensor_get_name_month
        self.sensor_get_name_day = sensor_get_name_day
        self.sensor_get_name_hour = sensor_get_name_hour
        self.sensor_get_name_minute = sensor_get_name_minute
        self.sensor_get_name_second = sensor_get_name_second
        self.sensor_get_name_am_pm = sensor_get_name_am_pm
        self.translation_key = translation_key
        self.category = category
        self.sensor_set_name = sensor_set_name
        self.sensor_set_name_weekday = sensor_set_name_weekday
        self.sensor_set_name_year = sensor_set_name_year
        self.sensor_set_name_month = sensor_set_name_month
        self.sensor_set_name_day = sensor_set_name_day
        self.sensor_set_name_hour = sensor_set_name_hour
        self.sensor_set_name_minute = sensor_set_name_minute
        self.sensor_set_name_second = sensor_set_name_second
        self.sensor_set_config_name = sensor_set_config_name
        self.sensor_set_name_am_pm = sensor_set_name_am_pm
        self.enabled_by_default = enabled_by_default


@dataclass
class TimeSyncButtonMczConfigItem(DateTimeMczConfigItem):
    """Reuse calendar-field bindings for a clock-synchronization action."""

    def __init__(
        self,
        user_friendly_name: str,
        sensor_get_name: str,
        sensor_set_name: str,
        sensor_get_name_weekday: str | None,
        sensor_set_name_weekday: str | None,
        sensor_get_name_year: str | None,
        sensor_set_name_year: str | None,
        sensor_get_name_month: str | None,
        sensor_set_name_month: str | None,
        sensor_get_name_day: str | None,
        sensor_set_name_day: str | None,
        sensor_get_name_hour: str | None,
        sensor_set_name_hour: str | None,
        sensor_get_name_minute: str | None,
        sensor_set_name_minute: str | None,
        sensor_get_name_second: str | None,
        sensor_set_name_second: str | None,
        sensor_get_name_am_pm: str | None,
        sensor_set_name_am_pm: str | None,
        sensor_set_config_name: str,
        translation_key: str,
        category: EntityCategory | None,
        enabled_by_default: bool,
        stove_model_generation: MczStoveModelGeneration,
        *,
        installation_rule: InstallationSupport | None = None,
        requires_temperature_probe: bool = False,
    ) -> None:
        """Create a 'Time Sync Button' MCZ config item."""
        super().__init__(
            user_friendly_name,
            sensor_get_name,
            sensor_set_name,
            sensor_get_name_weekday,
            sensor_set_name_weekday,
            sensor_get_name_year,
            sensor_set_name_year,
            sensor_get_name_month,
            sensor_set_name_month,
            sensor_get_name_day,
            sensor_set_name_day,
            sensor_get_name_hour,
            sensor_set_name_hour,
            sensor_get_name_minute,
            sensor_set_name_minute,
            sensor_get_name_second,
            sensor_set_name_second,
            sensor_get_name_am_pm,
            sensor_set_name_am_pm,
            sensor_set_config_name,
            translation_key,
            category,
            enabled_by_default,
            stove_model_generation,
            installation_rule=installation_rule,
            requires_temperature_probe=requires_temperature_probe,
        )


@dataclass
class PotMczConfigItem(SelectMczConfigItem):
    """Specialize selectable-control bindings for a stove's power-level setting."""

    def __init__(
        self,
        user_friendly_name: str,
        sensor_get_name: str,
        sensor_set_name: str | None,
        sensor_set_config_name: str,
        enabled_by_default: bool,
        translation_key: str,
        stove_model_generation: MczStoveModelGeneration | None = None,
        sensor_set_name_m1: str | None = None,
        sensor_set_name_m2: str | None = None,
        *,
        installation_rule: InstallationSupport | None = None,
        requires_temperature_probe: bool = False,
    ) -> None:
        """Create a 'Pot' MCZ config item."""
        super().__init__(
            user_friendly_name,
            sensor_get_name,
            sensor_set_name,
            sensor_set_config_name,
            translation_key,
            None,
            enabled_by_default,
            stove_model_generation,
            None,
            sensor_set_name_m1=sensor_set_name_m1,
            sensor_set_name_m2=sensor_set_name_m2,
            installation_rule=installation_rule,
            requires_temperature_probe=requires_temperature_probe,
        )


@dataclass
class BinarySensorMczConfigItem(MczConfigItem):
    """Declare a binary reading's source, interpretation and enable condition."""

    value_response_source: MczResponseSource = MczResponseSource.STATUS
    device_class: BinarySensorDeviceClass | None = None
    enabled_sensor_get_name: str | None = None
    inverted: bool = False
    # Opt in to numeric interpretation: zero is off and positive integers are on;
    # negative, missing or invalid readings stay unknown. False keeps boolean handling.
    on_when_positive: bool = False

    def __init__(
        self,
        user_friendly_name: str,
        sensor_get_name: str,
        translation_key: str,
        category: EntityCategory | None,
        device_class: BinarySensorDeviceClass | None,
        enabled_by_default: bool,
        inverted: bool = False,
        enabled_sensor_get_name: str | None = None,
        sensor_set_name: str | None = None,
        sensor_set_config_name: str | None = None,
        stove_model_generation: MczStoveModelGeneration | None = None,
        sensor_set_name_m1: str | None = None,
        sensor_set_name_m2: str | None = None,
        *,
        value_response_source: MczResponseSource = MczResponseSource.STATUS,
        on_when_positive: bool = False,
        installation_rule: InstallationSupport | None = None,
        requires_temperature_probe: bool = False,
    ) -> None:
        """Create a 'Binary Sensor' MCZ config item."""
        super().__init__(
            user_friendly_name,
            stove_model_generation,
            sensor_set_name_m1,
            sensor_set_name_m2,
            installation_rule=installation_rule,
            requires_temperature_probe=requires_temperature_probe,
        )
        self.sensor_get_name = sensor_get_name
        self.translation_key = translation_key
        self.category = category
        self.device_class = device_class
        self.enabled_by_default = enabled_by_default
        self.inverted = inverted
        self.enabled_sensor_get_name = enabled_sensor_get_name
        self.sensor_set_name = sensor_set_name
        self.sensor_set_config_name = sensor_set_config_name
        self.stove_model_generation = stove_model_generation
        self.value_response_source = value_response_source
        self.on_when_positive = on_when_positive


@dataclass
class SensorMczConfigItem(MczConfigItem):
    """Declare sensor fields, value aliases, raw-text attributes and HA metadata."""

    unit: str | None = None
    display_precision: int | None = None
    device_class: SensorDeviceClass | None = None
    state_class: SensorStateClass | None = None
    api_value_renames: dict[str, str] | None = None
    raw_text_attribute: str | None = None

    def __init__(
        self,
        user_friendly_name: str,
        sensor_get_name: str,
        translation_key: str | None,
        unit: str | None,
        display_precision: int | None,
        category: EntityCategory | None,
        device_class: SensorDeviceClass | None,
        state_class: SensorStateClass | None,
        enabled_by_default: bool,
        api_value_renames: dict[str, str] | None = None,
        value_response_source: (
            MczResponseSource | dict[MczStoveModelGeneration, MczResponseSource]
        ) = MczResponseSource.STATE,
        raw_text_attribute: str | None = None,
        installation_rule: InstallationSupport | None = None,
        requires_temperature_probe: bool = False,
    ) -> None:
        """Create a 'Sensor' MCZ config item."""
        super().__init__(
            user_friendly_name,
            None,
            installation_rule=installation_rule,
            requires_temperature_probe=requires_temperature_probe,
        )
        self.sensor_get_name = sensor_get_name
        self.translation_key = translation_key
        self.unit = unit
        self.display_precision = display_precision
        self.category = category
        self.device_class = device_class
        self.state_class = state_class
        self.enabled_by_default = enabled_by_default
        self.api_value_renames = api_value_renames
        self.value_response_source = value_response_source
        self.raw_text_attribute = raw_text_attribute


@dataclass(kw_only=True)
class CounterMczConfigItem(SensorMczConfigItem):
    """Describe a counter using ordered response fields and their unit divisors."""

    value_sources: dict[str, int | dict[MczStoveModelGeneration, int]]
