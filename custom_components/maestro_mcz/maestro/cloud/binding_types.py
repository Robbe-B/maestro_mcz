"""Types connecting a stove feature to Cloud fields and commands."""

from dataclasses import dataclass
from enum import Enum

from ..features.installation import InstallationSupport
from ..features.types import FeatureDefinition


class ControlValueType(Enum):
    """Value encodings advertised by the Cloud model."""

    BOOLEAN = "boolean"
    DOUBLE = "double"
    INT = "int"
    STRING = "string"


class StoveGeneration(Enum):
    """Label protocol families for bindings; stove identity is detected separately."""

    M1 = 1
    M2_PLUS = 2


@dataclass(frozen=True, kw_only=True)
class CloudFirmwareBinding:
    """Select one explicitly reported firmware group, not a Status diagnostic alias."""

    feature: FeatureDefinition
    binding_id: str
    group: str


class CloudResponseSource(Enum):
    """Select the single cached API response supplying a feature reading."""

    STATUS = 1
    STATE = 2
    COUNTERS = 3


@dataclass(frozen=True)
class CloudInstallationRule:
    """Bind normalized eligibility to one Cloud generation and cached field."""

    eligibility: InstallationSupport
    generation: StoveGeneration
    installation_sensor_get_name: str | None = None


type CloudInstallationRules = (
    CloudInstallationRule | dict[StoveGeneration, CloudInstallationRule]
)


@dataclass(kw_only=True)
class CloudFeatureBinding:
    """Declare an ordered Cloud binding alternative.

    Keyword-only arguments keep feature, binding identity and Cloud source/field
    names explicit, avoiding positional mix-ups. ``feature`` is the shared meaning;
    ``binding_id`` is the declaration's presentation reference, not a wire address
    or a replacement for the feature key.
    """

    feature: FeatureDefinition
    binding_id: str
    sensor_get_name: str | None = None
    sensor_set_name: str | None = None
    sensor_set_config_name: str | None = None
    sensor_set_name_m1: str | None = None
    sensor_set_name_m2: str | None = None
    stove_model_generation: StoveGeneration | None = None
    mode_to_configuration_name_mapping: dict[str, str] | None = None
    value_response_source: (
        CloudResponseSource | dict[StoveGeneration, CloudResponseSource]
    ) = CloudResponseSource.STATUS
    installation_rule: CloudInstallationRules | None = None
    requires_temperature_probe: bool = False


@dataclass(kw_only=True)
class CloudPowerBinding(CloudFeatureBinding):
    """Declare power commands and the primary/phase fields used to read them."""

    value_response_source: CloudResponseSource = CloudResponseSource.STATUS
    bootloader_response_source: CloudResponseSource = CloudResponseSource.STATUS
    fase_sensor_get_name: str | None = None
    sub_fase_sensor_get_name: str | None = None


@dataclass(kw_only=True)
class CloudClimateModeBinding(CloudFeatureBinding):
    """Declare mode-control bindings and canonical preset aliases by command family."""

    api_mappings_key_rename: dict[str, str] | None = None
    api_mappings_key_rename_m1: dict[str, str] | None = None
    api_mappings_key_rename_m2: dict[str, str] | None = None
    value_response_source: CloudResponseSource = CloudResponseSource.STATUS


@dataclass(kw_only=True)
class CloudRoomThermostatBinding(CloudFeatureBinding):
    """Declare target-temperature controls and temperature response sources."""

    current_temperature_response_source: CloudResponseSource = (
        CloudResponseSource.STATUS
    )


@dataclass(kw_only=True)
class CloudWaterHeaterBinding(CloudFeatureBinding):
    """Bind a HYDRO water temperature to its target, reading and installation rules.

    M1 discovers tanks through probe inputs; M2 discovers them through the
    installation number. Tanks using a thermostat have a target but no
    measured water temperature. These rules do not control stove power."""

    current_temperature_sensor_get_name: str = ""
    maximum_temperature_sensor_get_name: str | None = None
    value_response_source: CloudResponseSource = CloudResponseSource.STATE


@dataclass(kw_only=True)
class CloudFanBinding(CloudFeatureBinding):
    """Declare fan readings, enable flags and mode-dependent command groups."""

    silent_enabled_get_name: str | None = None
    value_response_source: CloudResponseSource = CloudResponseSource.STATUS
    mode_response_source: CloudResponseSource = CloudResponseSource.STATUS
    mode_sensor_get_name: str = ""
    mode_to_configuration_name_mapping_m1: dict[str, str] | None = None
    mode_to_configuration_name_mapping_m2: dict[str, str] | None = None


@dataclass(kw_only=True)
class CloudActionBinding(CloudFeatureBinding):
    """Declare an action's command binding."""


@dataclass(kw_only=True)
class CloudBooleanSettingBinding(CloudFeatureBinding):
    """Declare a boolean control's read/write bindings."""

    value_response_source: CloudResponseSource = CloudResponseSource.STATUS


@dataclass(kw_only=True)
class CloudNumericSettingBinding(CloudFeatureBinding):
    """Declare numeric-control bindings."""


@dataclass(kw_only=True)
class CloudChoiceSettingBinding(CloudFeatureBinding):
    """Declare selectable-control bindings and option aliases, not current choices."""

    value_mappings: dict[str, str] | None = None
    map_back_before_sending_to_api: bool | None = None


@dataclass(kw_only=True)
class CloudClockBinding(CloudFeatureBinding):
    """Declare calendar read/write fields without constructing dates or commands."""

    value_response_source: CloudResponseSource = CloudResponseSource.STATUS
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


@dataclass(kw_only=True)
class CloudClockSyncBinding(CloudClockBinding):
    """Reuse calendar-field bindings for a clock-synchronization action."""


@dataclass(kw_only=True)
class CloudPowerLevelBinding(CloudChoiceSettingBinding):
    """Specialize selectable-control bindings for a stove's power-level setting."""


@dataclass(kw_only=True)
class CloudBinaryReadingBinding(CloudFeatureBinding):
    """Declare a binary reading's source, interpretation and enable condition.

    These remain separate from sensor bindings because Cloud booleans can need
    enable fields, inversion and numeric flag conversion rather than value aliases.
    """

    value_response_source: CloudResponseSource = CloudResponseSource.STATUS
    enabled_sensor_get_name: str | None = None
    inverted: bool = False
    on_when_positive: bool = False


@dataclass(kw_only=True)
class CloudSensorReadingBinding(CloudFeatureBinding):
    """Declare sensor fields and canonical value aliases.

    M1 may reuse a State field for a different meaning depending on an explicit
    Status boolean. Keep that condition separate from the field's wire name.
    """

    value_response_source: (
        CloudResponseSource | dict[StoveGeneration, CloudResponseSource]
    ) = CloudResponseSource.STATE
    api_value_renames: dict[str, str] | None = None
    sensor_get_name_m1: str | None = None
    status_condition_m1: tuple[str, bool] | None = None


@dataclass(kw_only=True)
class CloudCounterBinding(CloudSensorReadingBinding):
    """Describe a counter using ordered response fields and their unit divisors."""

    value_response_source: (
        CloudResponseSource | dict[StoveGeneration, CloudResponseSource]
    ) = CloudResponseSource.COUNTERS
    value_sources: dict[str, int | dict[StoveGeneration, int]]
