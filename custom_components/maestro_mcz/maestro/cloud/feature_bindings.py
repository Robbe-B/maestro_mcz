"""Supported Cloud fields and commands, in model-matching priority order."""

from ..features.definitions import BOARD_UPDATE, FEATURES, PANEL_UPDATE
from ..features.installation import InstallationSupport
from .binding_types import (
    CloudActionBinding,
    CloudBinaryReadingBinding,
    CloudBooleanSettingBinding,
    CloudChoiceSettingBinding,
    CloudClimateModeBinding,
    CloudClockBinding,
    CloudClockSyncBinding,
    CloudCounterBinding,
    CloudFanBinding,
    CloudFirmwareBinding,
    CloudInstallationRule,
    CloudNumericSettingBinding,
    CloudPowerBinding,
    CloudPowerLevelBinding,
    CloudResponseSource,
    CloudRoomThermostatBinding,
    CloudSensorReadingBinding,
    CloudWaterHeaterBinding,
    StoveGeneration,
)

# Docs: docs/entities/firmware-updates/README.md
BOARD_FIRMWARE = CloudFirmwareBinding(
    feature=BOARD_UPDATE, binding_id="board_update", group="board"
)
# Docs: docs/entities/firmware-updates/README.md
PANEL_FIRMWARE = CloudFirmwareBinding(
    feature=PANEL_UPDATE, binding_id="panel_update", group="panel"
)
FIRMWARE_UPDATES = (BOARD_FIRMWARE, PANEL_FIRMWARE)

CURRENT_STATE_ALIASES = {
    "attesa allarme sicurezze": "safety-alarm-wait",
    "clean a caldo": "cleaning-hot",
    "clean a freddo": "cleaning-cold",
    "load a caldo": "loading-hot",
    "load a freddo": "loading-cold",
    "potenza 1": "power-1",
    "potenza 2": "power-2",
    "potenza 3": "power-3",
    "potenza 4": "power-4",
    "potenza 5": "power-5",
    "pulizia high": "cleaning-high",
    "raffreddamento": "cooling-down",
    "spegnimento": "turning-off",
    "stabilizzazione": "stabilization",
    "standby": "standby",
    "start 1 a caldo": "start-1-hot",
    "start 1 a freddo": "start-1-cold",
    "start 2 a freddo": "start-2-cold",
    "stufa spenta": "off",
}

# Docs: docs/entities/ambient-temperature/README.md
ROOM_TEMPERATURE = CloudSensorReadingBinding(
    feature=FEATURES["room_temperature"],
    binding_id="room_temperature",
    sensor_get_name="temp_amb_install",
    value_response_source={
        StoveGeneration.M1: CloudResponseSource.STATUS,
        StoveGeneration.M2_PLUS: CloudResponseSource.STATE,
    },
)
# Docs: docs/entities/current-mode/README.md
CURRENT_MODE = CloudSensorReadingBinding(
    feature=FEATURES["current_mode"],
    binding_id="current_mode",
    sensor_get_name="mode",
    api_value_renames={"dynamic": "auto", "power": "turbo"},
)
# Docs: docs/entities/alarm/README.md
ALARM = CloudBinaryReadingBinding(
    sensor_get_name="is_in_error", feature=FEATURES["alarm"], binding_id="alarm"
)
# Docs: docs/entities/current-state/README.md
CURRENT_STATE = CloudSensorReadingBinding(
    sensor_get_name="state",
    api_value_renames=CURRENT_STATE_ALIASES,
    feature=FEATURES["current_state"],
    binding_id="current_state",
)
# Docs: docs/entities/exhaust-temperature/README.md
EXHAUST_TEMPERATURE = CloudSensorReadingBinding(
    sensor_get_name="temp_fumi",
    feature=FEATURES["exhaust_temperature"],
    binding_id="exhaust_temperature",
)
# Docs: docs/entities/board-temperature/README.md
BOARD_TEMPERATURE = CloudSensorReadingBinding(
    sensor_get_name="temp_scheda",
    feature=FEATURES["board_temperature"],
    binding_id="board_temperature",
)
# Docs: docs/entities/exhaust-fan-speed/README.md
EXHAUST_FAN_SPEED = CloudSensorReadingBinding(
    sensor_get_name="vel_real_ventola_fumi",
    feature=FEATURES["exhaust_fan_speed"],
    binding_id="exhaust_fan_speed",
)
# Docs: docs/entities/auger-screw-speed/README.md
TRANSPORT_SCREW_SPEED = CloudSensorReadingBinding(
    sensor_get_name="vel_real_coclea",
    feature=FEATURES["transport_screw_speed"],
    binding_id="transport_screw_speed",
)
# Docs: docs/entities/exhaust-fan-speed-target/README.md
EXHAUST_FAN_SPEED_TARGET = CloudSensorReadingBinding(
    sensor_get_name="vel_imp_ventola_fumi",
    status_condition_m1=("act", False),
    value_response_source=CloudResponseSource.STATE,
    feature=FEATURES["exhaust_fan_speed_target"],
    binding_id="exhaust_fan_speed_target",
)
# Docs: docs/entities/auger-screw-speed-target/README.md
TRANSPORT_SCREW_SPEED_TARGET = CloudSensorReadingBinding(
    sensor_get_name="vel_imp_coclea",
    value_response_source=CloudResponseSource.STATE,
    feature=FEATURES["transport_screw_speed_target"],
    binding_id="transport_screw_speed_target",
)
# Docs: docs/entities/next-maintenance/README.md
NEXT_MAINTENANCE = CloudSensorReadingBinding(
    sensor_get_name="ore_prox_manut",
    value_response_source=CloudResponseSource.STATUS,
    feature=FEATURES["next_maintenance"],
    binding_id="next_maintenance",
)

SUPPORTED_ALARM_CODES = frozenset(
    {
        "A01",
        "A02",
        "A03",
        "A04",
        "A05",
        "A07",
        "A08",
        "A09",
        "A11",
        "A12",
        "A13",
        "A14",
        "A17",
        "A18",
        "A19",
        "A20",
        "A21",
        "A22",
        "A23",
        "A24",
        "A99",
    }
)
SUPPORTED_CURRENT_STATES = (
    frozenset(
        {
            "off",
            "check",
            "cleaning",
            "loading",
            "start-1",
            "start-2",
            "stabilization",
            "anti-condensation",
            "on",
            "turning-off",
            "cooling-down",
            "working",
            "turning-off-1",
            "turning-off-2",
            "hypercombustion",
            "alarm",
            "cold-test",
            "feed-screw-loading",
            "power-on",
            "turning-on",
        }
    )
    | frozenset(CURRENT_STATE_ALIASES.values())
    | frozenset(f"alarm-{code.lower()}" for code in SUPPORTED_ALARM_CODES)
)
supported_power_settings = [
    # Docs: docs/entities/climate/README.md
    CloudPowerBinding(
        sensor_get_name="stato_stufa",
        sensor_set_name=None,
        sensor_set_config_name="Spegnimento",
        fase_sensor_get_name="fase_op",
        sub_fase_sensor_get_name="sub_fase_op",
        sensor_set_name_m1="m1_stato_stufa",
        sensor_set_name_m2="com_on_off",
        feature=FEATURES["stove_power"],
        binding_id="stove_power",
    )
]
supported_climate_modes = [
    # Docs: docs/entities/climate/README.md
    CloudClimateModeBinding(
        sensor_get_name="mod_lav_att",
        sensor_set_name=None,
        sensor_set_config_name="set_mod",
        api_mappings_key_rename=None,
        api_mappings_key_rename_m1={"dynamic": "auto", "power": "turbo"},
        api_mappings_key_rename_m2={"dynamic": "auto"},
        sensor_set_name_m1="m1_mod_lav_att",
        sensor_set_name_m2="mod_funz",
        feature=FEATURES["operating_mode"],
        binding_id="operating_mode",
    )
]
legacy_climate_modes = [
    # Docs: docs/entities/climate/README.md
    CloudClimateModeBinding(
        sensor_get_name="mod_lav_att",
        sensor_set_name="m1_automode",
        sensor_set_config_name="Cambio_mod_2MOD",
        stove_model_generation=StoveGeneration.M1,
        api_mappings_key_rename={"dynamic": "auto"},
        feature=FEATURES["operating_mode"],
        binding_id="operating_mode:alternative-2",
    )
]
legacy_climate_recipe_modes = [
    # Docs: docs/entities/climate/README.md
    CloudClimateModeBinding(
        sensor_get_name="mod_lav_att",
        sensor_set_name="m1_mod_lav_att",
        sensor_set_config_name="Ricetta Pellet",
        stove_model_generation=StoveGeneration.M1,
        api_mappings_key_rename={"power": "turbo"},
        feature=FEATURES["operating_mode"],
        binding_id="operating_mode:alternative-3",
    )
]
supported_room_thermostats = [
    # Docs: docs/entities/climate/README.md
    CloudRoomThermostatBinding(
        sensor_get_name="set_amb1",
        sensor_set_name=None,
        sensor_set_config_name="Set_amb_temp",
        sensor_set_name_m1="m1_set_amb1",
        sensor_set_name_m2="set_amb1",
        feature=FEATURES["room_setpoint_1"],
        binding_id="room_setpoint_1",
    ),
    # Docs: docs/entities/climate/README.md
    CloudRoomThermostatBinding(
        sensor_get_name="set_amb2",
        sensor_set_name=None,
        sensor_set_config_name="Set_amb_temp",
        value_response_source=CloudResponseSource.STATUS,
        sensor_set_name_m1="m1_set_amb2",
        sensor_set_name_m2="set_amb2",
        feature=FEATURES["room_setpoint_2"],
        binding_id="room_setpoint_2",
    ),
    # Docs: docs/entities/climate/README.md
    CloudRoomThermostatBinding(
        sensor_get_name="set_amb3",
        sensor_set_name=None,
        sensor_set_config_name="Set_amb_temp",
        value_response_source=CloudResponseSource.STATUS,
        sensor_set_name_m1="m1_set_amb3",
        sensor_set_name_m2="set_amb3",
        feature=FEATURES["room_setpoint_3"],
        binding_id="room_setpoint_3",
    ),
]
HEATING_WATER_INSTALLATIONS = {
    StoveGeneration.M1: CloudInstallationRule(
        eligibility=InstallationSupport(model_keyword="hydro"),
        generation=StoveGeneration.M1,
    ),
    StoveGeneration.M2_PLUS: CloudInstallationRule(
        eligibility=InstallationSupport(
            model_keyword="hydro",
            supported_installations=frozenset({1, 2, 3, 4, 5, 6}),
            measured_temperature_installations=frozenset({1, 2, 3, 4, 5, 6}),
        ),
        generation=StoveGeneration.M2_PLUS,
        installation_sensor_get_name="conf_imp",
    ),
}
DOMESTIC_WATER_INSTALLATIONS = {
    StoveGeneration.M1: CloudInstallationRule(
        eligibility=InstallationSupport(
            model_keyword="hydro",
            supported_installations=frozenset({0, 1}),
            measured_temperature_installations=frozenset({0}),
        ),
        generation=StoveGeneration.M1,
        installation_sensor_get_name="ingr_ntc3",
    ),
    StoveGeneration.M2_PLUS: CloudInstallationRule(
        eligibility=InstallationSupport(
            model_keyword="hydro",
            supported_installations=frozenset({3, 4}),
            measured_temperature_installations=frozenset({4}),
        ),
        generation=StoveGeneration.M2_PLUS,
        installation_sensor_get_name="conf_imp",
    ),
}
BUFFER_INSTALLATIONS = {
    StoveGeneration.M1: CloudInstallationRule(
        eligibility=InstallationSupport(
            model_keyword="hydro",
            supported_installations=frozenset({0, 1}),
            measured_temperature_installations=frozenset({0}),
        ),
        generation=StoveGeneration.M1,
        installation_sensor_get_name="ingr_ntc2",
    ),
    StoveGeneration.M2_PLUS: CloudInstallationRule(
        eligibility=InstallationSupport(
            model_keyword="hydro",
            supported_installations=frozenset({5, 6}),
            measured_temperature_installations=frozenset({6}),
        ),
        generation=StoveGeneration.M2_PLUS,
        installation_sensor_get_name="conf_imp",
    ),
}
supported_water_heaters = [
    # Docs: docs/entities/heating-water/README.md
    CloudWaterHeaterBinding(
        stove_model_generation=StoveGeneration.M1,
        sensor_get_name="set_cald",
        sensor_set_name="m1_set_cald",
        sensor_set_config_name="temp_avanzate",
        current_temperature_sensor_get_name="temp_caldaia",
        installation_rule=HEATING_WATER_INSTALLATIONS[StoveGeneration.M1],
        feature=FEATURES["heating_water_setpoint"],
        binding_id="heating_water_setpoint",
    ),
    # Docs: docs/entities/domestic-hot-water/README.md
    CloudWaterHeaterBinding(
        stove_model_generation=StoveGeneration.M1,
        sensor_get_name="set_boiler",
        sensor_set_name="m1_set_boiler",
        sensor_set_config_name="temp_avanzate",
        current_temperature_sensor_get_name="temp_bollitore",
        installation_rule=DOMESTIC_WATER_INSTALLATIONS[StoveGeneration.M1],
        feature=FEATURES["domestic_hot_water_setpoint"],
        binding_id="domestic_hot_water_setpoint",
    ),
    # Docs: docs/entities/buffer-tank/README.md
    CloudWaterHeaterBinding(
        stove_model_generation=StoveGeneration.M1,
        sensor_get_name="set_puffer",
        sensor_set_name="m1_set_puffer",
        sensor_set_config_name="temp_avanzate",
        current_temperature_sensor_get_name="temp_puffer",
        installation_rule=BUFFER_INSTALLATIONS[StoveGeneration.M1],
        feature=FEATURES["buffer_setpoint"],
        binding_id="buffer_setpoint",
    ),
    # Docs: docs/entities/heating-water/README.md
    CloudWaterHeaterBinding(
        stove_model_generation=StoveGeneration.M2_PLUS,
        sensor_get_name="set_cald",
        sensor_set_name="set_cald",
        sensor_set_config_name="cmd_temp_set_caldaia",
        current_temperature_sensor_get_name="temp_caldaia",
        installation_rule=HEATING_WATER_INSTALLATIONS[StoveGeneration.M2_PLUS],
        maximum_temperature_sensor_get_name="temp_max_mand",
        feature=FEATURES["heating_water_setpoint"],
        binding_id="heating_water_setpoint:alternative-2",
    ),
    # Docs: docs/entities/domestic-hot-water/README.md
    CloudWaterHeaterBinding(
        stove_model_generation=StoveGeneration.M2_PLUS,
        sensor_get_name="set_boiler",
        sensor_set_name="set_boiler",
        sensor_set_config_name="RA_Boiler",
        current_temperature_sensor_get_name="temp_bollitore",
        installation_rule=DOMESTIC_WATER_INSTALLATIONS[StoveGeneration.M2_PLUS],
        feature=FEATURES["domestic_hot_water_setpoint"],
        binding_id="domestic_hot_water_setpoint:alternative-2",
    ),
    # Docs: docs/entities/buffer-tank/README.md
    CloudWaterHeaterBinding(
        stove_model_generation=StoveGeneration.M2_PLUS,
        sensor_get_name="set_puffer",
        sensor_set_name="set_puffer",
        sensor_set_config_name="RA_puffer",
        current_temperature_sensor_get_name="temp_puffer",
        installation_rule=BUFFER_INSTALLATIONS[StoveGeneration.M2_PLUS],
        feature=FEATURES["buffer_setpoint"],
        binding_id="buffer_setpoint:alternative-2",
    ),
]
supported_power_levels = [
    # Docs: docs/entities/manual-power/README.md
    CloudPowerLevelBinding(
        sensor_get_name="set_pot_man",
        sensor_set_name=None,
        sensor_set_config_name="Set_pot",
        sensor_set_name_m1="m1_potenza_att",
        sensor_set_name_m2="set_pot_man",
        feature=FEATURES["manual_power"],
        binding_id="manual_power",
    )
]
supported_fans = [
    # Docs: docs/entities/fans/README.md
    CloudFanBinding(
        sensor_get_name="set_vent_v1",
        sensor_set_name=None,
        mode_to_configuration_name_mapping=None,
        silent_enabled_get_name="silent_enabled",
        mode_sensor_get_name="mod_lav_att",
        mode_to_configuration_name_mapping_m1={
            "manual": "Manuale",
            "dynamic": "Dynamic",
            "overnight": "Overnight",
            "comfort": "Comfort",
            "power": "Power",
        },
        mode_to_configuration_name_mapping_m2={
            "manual": "Manuale",
            "auto": "Auto",
            "overnight": "Overnight",
            "comfort": "Comfort",
            "turbo": "Turbo",
        },
        stove_model_generation=None,
        sensor_set_name_m1="m1_set_vent_v1",
        sensor_set_name_m2="set_vent_v1",
        feature=FEATURES["room_fan_1"],
        binding_id="room_fan_1",
    ),
    # Docs: docs/entities/fans/README.md
    CloudFanBinding(
        sensor_get_name="set_vent_v2",
        sensor_set_name=None,
        mode_to_configuration_name_mapping=None,
        silent_enabled_get_name="silent_enabled",
        mode_sensor_get_name="mod_lav_att",
        mode_to_configuration_name_mapping_m1={
            "manual": "Manuale",
            "dynamic": "Dynamic",
            "overnight": "Overnight",
            "comfort": "Comfort",
            "power": "Power",
        },
        mode_to_configuration_name_mapping_m2={
            "manual": "Manuale",
            "auto": "Auto",
            "overnight": "Overnight",
            "comfort": "Comfort",
            "turbo": "Turbo",
        },
        stove_model_generation=None,
        sensor_set_name_m1="m1_set_vent_v2",
        sensor_set_name_m2="set_vent_v2",
        feature=FEATURES["room_fan_2"],
        binding_id="room_fan_2",
    ),
    # Docs: docs/entities/fans/README.md
    CloudFanBinding(
        sensor_get_name="set_vent_v3",
        sensor_set_name=None,
        mode_to_configuration_name_mapping=None,
        silent_enabled_get_name="silent_enabled",
        mode_sensor_get_name="mod_lav_att",
        mode_to_configuration_name_mapping_m1={
            "manual": "Manuale",
            "dynamic": "Dynamic",
            "overnight": "Overnight",
            "comfort": "Comfort",
            "power": "Power",
        },
        mode_to_configuration_name_mapping_m2={
            "manual": "Manuale",
            "auto": "Auto",
            "overnight": "Overnight",
            "comfort": "Comfort",
            "turbo": "Turbo",
        },
        stove_model_generation=None,
        sensor_set_name_m1="m1_set_vent_v3",
        sensor_set_name_m2="set_vent_v3",
        feature=FEATURES["room_fan_3"],
        binding_id="room_fan_3",
    ),
    # Docs: docs/entities/room-fan/README.md
    CloudFanBinding(
        sensor_get_name="set_vent_v1",
        sensor_set_name=None,
        mode_to_configuration_name_mapping=None,
        silent_enabled_get_name="silent_enabled",
        mode_sensor_get_name="mod_lav_att",
        sensor_set_config_name="BOILER",
        stove_model_generation=None,
        sensor_set_name_m1="m1_set_vent_v1",
        sensor_set_name_m2="set_vent_v1",
        feature=FEATURES["room_fan_1"],
        binding_id="room_fan_1:alternative-2",
    ),
]
supported_boolean_settings = [
    # Docs: docs/entities/start-stop/README.md
    CloudBooleanSettingBinding(
        sensor_get_name="att_eco",
        sensor_set_name=None,
        sensor_set_config_name="Start&Stop",
        sensor_set_name_m1="m1_att_eco",
        sensor_set_name_m2="att_eco",
        feature=FEATURES["start_stop"],
        binding_id="start_stop",
    ),
    # Docs: docs/entities/timer/README.md
    CloudBooleanSettingBinding(
        sensor_get_name="crono_enabled",
        sensor_set_name=None,
        sensor_set_config_name="Crono",
        sensor_set_name_m1="m1_crono_enabled",
        sensor_set_name_m2="att",
        feature=FEATURES["timer"],
        binding_id="timer",
    ),
]
supported_numeric_settings = [
    # Docs: docs/entities/ignition-delay/README.md
    CloudNumericSettingBinding(
        sensor_get_name="rit_usc_standby",
        sensor_set_name=None,
        sensor_set_config_name="Start&Stop",
        sensor_set_name_m1="m1_rit_usc_standby",
        sensor_set_name_m2="rit_usc_standby",
        feature=FEATURES["ignition_delay"],
        binding_id="ignition_delay",
    ),
    # Docs: docs/entities/start-stop-shutdown-delay/README.md
    CloudNumericSettingBinding(
        sensor_get_name="rit_ing_standby",
        sensor_set_name=None,
        sensor_set_config_name="Start&Stop",
        sensor_set_name_m1="m1_rit_ing_standby",
        sensor_set_name_m2="rit_ing_standby",
        feature=FEATURES["shutdown_delay"],
        binding_id="shutdown_delay",
    ),
    # Docs: docs/entities/start-stop-negative-hysteresis/README.md
    CloudNumericSettingBinding(
        sensor_get_name="ist_eco_neg_amb",
        sensor_set_name=None,
        sensor_set_config_name="Start&Stop",
        sensor_set_name_m1="m1_ist_eco_neg_amb",
        sensor_set_name_m2="ist_eco_neg_amb",
        feature=FEATURES["start_stop_negative_hysteresis"],
        binding_id="start_stop_negative_hysteresis",
    ),
    # Docs: docs/entities/start-stop-positive-hysteresis/README.md
    CloudNumericSettingBinding(
        sensor_get_name="ist_eco_pos_amb",
        sensor_set_name=None,
        sensor_set_config_name="Start&Stop",
        sensor_set_name_m1="m1_ist_eco_pos_amb",
        sensor_set_name_m2="ist_eco_pos_amb",
        feature=FEATURES["start_stop_positive_hysteresis"],
        binding_id="start_stop_positive_hysteresis",
    ),
    # Docs: docs/entities/ambient-negative-hysteresis/README.md
    CloudNumericSettingBinding(
        sensor_get_name="ist_neg_amb",
        sensor_set_name=None,
        sensor_set_config_name="Ambiente",
        sensor_set_name_m1="m1_ist_neg_amb",
        sensor_set_name_m2="ist_neg_amb",
        feature=FEATURES["ambient_negative_hysteresis"],
        binding_id="ambient_negative_hysteresis",
    ),
    # Docs: docs/entities/ambient-positive-hysteresis/README.md
    CloudNumericSettingBinding(
        sensor_get_name="ist_pos_amb",
        sensor_set_name=None,
        sensor_set_config_name="Ambiente",
        sensor_set_name_m1="m1_ist_pos_amb",
        sensor_set_name_m2="ist_pos_amb",
        feature=FEATURES["ambient_positive_hysteresis"],
        binding_id="ambient_positive_hysteresis",
    ),
    # Docs: docs/entities/heating-water-negative-hysteresis/README.md
    CloudNumericSettingBinding(
        sensor_get_name="ist_neg_cald",
        sensor_set_name="m1_ist_neg_cald",
        sensor_set_config_name="temp_avanzate",
        installation_rule=HEATING_WATER_INSTALLATIONS[StoveGeneration.M1],
        stove_model_generation=StoveGeneration.M1,
        feature=FEATURES["heating_water_negative_hysteresis"],
        binding_id="heating_water_negative_hysteresis",
    ),
    # Docs: docs/entities/heating-water-positive-hysteresis/README.md
    CloudNumericSettingBinding(
        sensor_get_name="ist_pos_cald",
        sensor_set_name="m1_ist_pos_cald",
        sensor_set_config_name="temp_avanzate",
        installation_rule=HEATING_WATER_INSTALLATIONS[StoveGeneration.M1],
        stove_model_generation=StoveGeneration.M1,
        feature=FEATURES["heating_water_positive_hysteresis"],
        binding_id="heating_water_positive_hysteresis",
    ),
    # Docs: docs/entities/heating-water-negative-hysteresis/README.md
    CloudNumericSettingBinding(
        sensor_get_name="ist_neg_cald",
        sensor_set_name="ist_neg_cald",
        sensor_set_config_name="Set isteresi caldaia",
        installation_rule=HEATING_WATER_INSTALLATIONS[StoveGeneration.M2_PLUS],
        stove_model_generation=StoveGeneration.M2_PLUS,
        feature=FEATURES["heating_water_negative_hysteresis"],
        binding_id="heating_water_negative_hysteresis:alternative-2",
    ),
    # Docs: docs/entities/heating-water-positive-hysteresis/README.md
    CloudNumericSettingBinding(
        sensor_get_name="ist_pos_cald",
        sensor_set_name="ist_pos_cald",
        sensor_set_config_name="Set isteresi caldaia",
        installation_rule=HEATING_WATER_INSTALLATIONS[StoveGeneration.M2_PLUS],
        stove_model_generation=StoveGeneration.M2_PLUS,
        feature=FEATURES["heating_water_positive_hysteresis"],
        binding_id="heating_water_positive_hysteresis:alternative-2",
    ),
    # Docs: docs/entities/domestic-hot-water-negative-hysteresis/README.md
    CloudNumericSettingBinding(
        sensor_get_name="ist_neg_boiler",
        sensor_set_name="m1_ist_neg_boiler",
        sensor_set_config_name="temp_avanzate",
        installation_rule=DOMESTIC_WATER_INSTALLATIONS[StoveGeneration.M1],
        stove_model_generation=StoveGeneration.M1,
        feature=FEATURES["domestic_hot_water_negative_hysteresis"],
        binding_id="domestic_hot_water_negative_hysteresis",
    ),
    # Docs: docs/entities/domestic-hot-water-positive-hysteresis/README.md
    CloudNumericSettingBinding(
        sensor_get_name="ist_pos_boiler",
        sensor_set_name="m1_ist_pos_boiler",
        sensor_set_config_name="temp_avanzate",
        installation_rule=DOMESTIC_WATER_INSTALLATIONS[StoveGeneration.M1],
        stove_model_generation=StoveGeneration.M1,
        feature=FEATURES["domestic_hot_water_positive_hysteresis"],
        binding_id="domestic_hot_water_positive_hysteresis",
    ),
    # Docs: docs/entities/domestic-hot-water-negative-hysteresis/README.md
    CloudNumericSettingBinding(
        sensor_get_name="ist_neg_boiler",
        sensor_set_name="ist_neg_boiler",
        sensor_set_config_name="RA_Boiler",
        installation_rule=DOMESTIC_WATER_INSTALLATIONS[StoveGeneration.M2_PLUS],
        stove_model_generation=StoveGeneration.M2_PLUS,
        feature=FEATURES["domestic_hot_water_negative_hysteresis"],
        binding_id="domestic_hot_water_negative_hysteresis:alternative-2",
    ),
    # Docs: docs/entities/domestic-hot-water-positive-hysteresis/README.md
    CloudNumericSettingBinding(
        sensor_get_name="ist_pos_boiler",
        sensor_set_name="ist_pos_boiler",
        sensor_set_config_name="RA_Boiler",
        installation_rule=DOMESTIC_WATER_INSTALLATIONS[StoveGeneration.M2_PLUS],
        stove_model_generation=StoveGeneration.M2_PLUS,
        feature=FEATURES["domestic_hot_water_positive_hysteresis"],
        binding_id="domestic_hot_water_positive_hysteresis:alternative-2",
    ),
    # Docs: docs/entities/buffer-negative-hysteresis/README.md
    CloudNumericSettingBinding(
        sensor_get_name="ist_neg_puffer",
        sensor_set_name="m1_ist_neg_puffer",
        sensor_set_config_name="temp_avanzate",
        installation_rule=BUFFER_INSTALLATIONS[StoveGeneration.M1],
        stove_model_generation=StoveGeneration.M1,
        feature=FEATURES["buffer_negative_hysteresis"],
        binding_id="buffer_negative_hysteresis",
    ),
    # Docs: docs/entities/buffer-positive-hysteresis/README.md
    CloudNumericSettingBinding(
        sensor_get_name="ist_pos_puffer",
        sensor_set_name="m1_ist_pos_puffer",
        sensor_set_config_name="temp_avanzate",
        installation_rule=BUFFER_INSTALLATIONS[StoveGeneration.M1],
        stove_model_generation=StoveGeneration.M1,
        feature=FEATURES["buffer_positive_hysteresis"],
        binding_id="buffer_positive_hysteresis",
    ),
    # Docs: docs/entities/buffer-negative-hysteresis/README.md
    CloudNumericSettingBinding(
        sensor_get_name="ist_neg_puffer",
        sensor_set_name="ist_neg_puffer",
        sensor_set_config_name="RA_puffer",
        installation_rule=BUFFER_INSTALLATIONS[StoveGeneration.M2_PLUS],
        stove_model_generation=StoveGeneration.M2_PLUS,
        feature=FEATURES["buffer_negative_hysteresis"],
        binding_id="buffer_negative_hysteresis:alternative-2",
    ),
    # Docs: docs/entities/buffer-positive-hysteresis/README.md
    CloudNumericSettingBinding(
        sensor_get_name="ist_pos_puffer",
        sensor_set_name="ist_pos_puffer",
        sensor_set_config_name="RA_puffer",
        installation_rule=BUFFER_INSTALLATIONS[StoveGeneration.M2_PLUS],
        stove_model_generation=StoveGeneration.M2_PLUS,
        feature=FEATURES["buffer_positive_hysteresis"],
        binding_id="buffer_positive_hysteresis:alternative-2",
    ),
    # Docs: docs/entities/pump-minimum-temperature/README.md
    CloudNumericSettingBinding(
        sensor_get_name="temp_min_circ_on",
        sensor_set_name=None,
        sensor_set_config_name="temp_avanzate",
        value_response_source=CloudResponseSource.STATUS,
        sensor_set_name_m1="m1_temp_min_circ_on",
        sensor_set_name_m2="temp_min_circ_on",
        feature=FEATURES["circulation_pump_minimum_temperature"],
        binding_id="circulation_pump_minimum_temperature",
    ),
]
supported_choice_settings = [
    # Docs: docs/entities/tones/README.md
    CloudChoiceSettingBinding(
        sensor_get_name="toni_buzz",
        sensor_set_name=None,
        sensor_set_config_name="Toni",
        value_mappings={"0": "silent", "1": "normal", "2": "high"},
        sensor_set_name_m1="m1_toni_buzz",
        sensor_set_name_m2="toni_buzz",
        feature=FEATURES["tones"],
        binding_id="tones",
    )
]
supported_clocks = [
    # Docs: docs/entities/date-time/README.md
    CloudClockBinding(
        sensor_get_name="giorno",
        sensor_set_name="giorno",
        sensor_get_name_weekday="giorno_sett",
        sensor_set_name_weekday="giorno_sett",
        sensor_get_name_year="anno",
        sensor_set_name_year="anno",
        sensor_get_name_month="mese",
        sensor_set_name_month="mese",
        sensor_get_name_day="giorno",
        sensor_set_name_day="giorno",
        sensor_get_name_hour="ore",
        sensor_set_name_hour="ore",
        sensor_get_name_minute="minuti",
        sensor_set_name_minute="minuti",
        sensor_get_name_second="secondi",
        sensor_set_name_second="secondi",
        sensor_get_name_am_pm="am_pm",
        sensor_set_name_am_pm="am_pm",
        sensor_set_config_name="Orodatario",
        stove_model_generation=StoveGeneration.M2_PLUS,
        feature=FEATURES["clock"],
        binding_id="clock",
    ),
    # Docs: docs/entities/date-time/README.md
    CloudClockBinding(
        sensor_get_name="giorno",
        sensor_set_name="m1_giorno",
        sensor_get_name_weekday=None,
        sensor_set_name_weekday=None,
        sensor_get_name_year="anno",
        sensor_set_name_year="m1_anno",
        sensor_get_name_month="mese",
        sensor_set_name_month="m1_mese",
        sensor_get_name_day="giorno",
        sensor_set_name_day="m1_giorno",
        sensor_get_name_hour="ore",
        sensor_set_name_hour="m1_ore",
        sensor_get_name_minute="minuti",
        sensor_set_name_minute="m1_minuti",
        sensor_get_name_second=None,
        sensor_set_name_second=None,
        sensor_get_name_am_pm=None,
        sensor_set_name_am_pm=None,
        sensor_set_config_name="Orodatario",
        stove_model_generation=StoveGeneration.M1,
        feature=FEATURES["clock"],
        binding_id="clock:alternative-2",
    ),
]
supported_actions = [
    # Docs: docs/entities/alarm-reset/README.md
    CloudActionBinding(
        sensor_set_name=None,
        sensor_set_config_name="Reset Allarme",
        sensor_set_name_m1="m1_com_reset_allarm",
        sensor_set_name_m2="com_reset_allarm",
        feature=FEATURES["alarm_reset"],
        binding_id="alarm_reset",
    )
]
supported_clock_sync = [
    # Docs: docs/entities/set-system-date-time/README.md
    CloudClockSyncBinding(
        sensor_get_name="giorno",
        sensor_set_name="giorno",
        sensor_get_name_weekday="giorno_sett",
        sensor_set_name_weekday="giorno_sett",
        sensor_get_name_year="anno",
        sensor_set_name_year="anno",
        sensor_get_name_month="mese",
        sensor_set_name_month="mese",
        sensor_get_name_day="giorno",
        sensor_set_name_day="giorno",
        sensor_get_name_hour="ore",
        sensor_set_name_hour="ore",
        sensor_get_name_minute="minuti",
        sensor_set_name_minute="minuti",
        sensor_get_name_second="secondi",
        sensor_set_name_second="secondi",
        sensor_get_name_am_pm="am_pm",
        sensor_set_name_am_pm="am_pm",
        sensor_set_config_name="Orodatario",
        stove_model_generation=StoveGeneration.M2_PLUS,
        feature=FEATURES["clock_sync"],
        binding_id="clock_sync",
    ),
    # Docs: docs/entities/set-system-date-time/README.md
    CloudClockSyncBinding(
        sensor_get_name="giorno",
        sensor_set_name="m1_giorno",
        sensor_get_name_weekday=None,
        sensor_set_name_weekday=None,
        sensor_get_name_year="anno",
        sensor_set_name_year="m1_anno",
        sensor_get_name_month="mese",
        sensor_set_name_month="m1_mese",
        sensor_get_name_day="giorno",
        sensor_set_name_day="m1_giorno",
        sensor_get_name_hour="ore",
        sensor_set_name_hour="m1_ore",
        sensor_get_name_minute="minuti",
        sensor_set_name_minute="m1_minuti",
        sensor_get_name_second=None,
        sensor_set_name_second=None,
        sensor_get_name_am_pm=None,
        sensor_set_name_am_pm=None,
        sensor_set_config_name="Orodatario",
        stove_model_generation=StoveGeneration.M1,
        feature=FEATURES["clock_sync"],
        binding_id="clock_sync:alternative-2",
    ),
]
BINARY_READINGS = [
    # Docs: docs/entities/pump-running/README.md
    CloudBinaryReadingBinding(
        sensor_get_name="pompa",
        value_response_source=CloudResponseSource.STATE,
        on_when_positive=True,
        installation_rule={
            generation: CloudInstallationRule(
                eligibility=InstallationSupport(model_keyword="hydro"),
                generation=generation,
            )
            for generation in StoveGeneration
        },
        feature=FEATURES["pump_running"],
        binding_id="pump_running",
    ),
    # Docs: docs/entities/alarm/README.md
    ALARM,
    # Docs: docs/entities/pellet-level-low/README.md
    CloudBinaryReadingBinding(
        sensor_get_name="sens_liv_pel",
        inverted=True,
        enabled_sensor_get_name="sens_liv_pellet",
        sensor_set_name=None,
        sensor_set_config_name="Sensore Livello Pellet",
        sensor_set_name_m1="m1_sens_liv_pellet",
        sensor_set_name_m2="sens_liv_pellet",
        feature=FEATURES["pellet_level_low"],
        binding_id="pellet_level_low",
    ),
]
supported_device_info_readings = [
    # Docs: docs/entities/motherboard-firmware/README.md
    CloudSensorReadingBinding(
        sensor_get_name="sm_vs_app",
        value_response_source=CloudResponseSource.STATUS,
        feature=FEATURES["motherboard_firmware"],
        binding_id="motherboard_firmware",
    ),
    # Docs: docs/entities/active-database/README.md
    CloudSensorReadingBinding(
        sensor_get_name="nome_banca_dati_sel",
        value_response_source=CloudResponseSource.STATUS,
        feature=FEATURES["active_database"],
        binding_id="active_database",
    ),
    # Docs: docs/entities/panel-firmware/README.md
    CloudSensorReadingBinding(
        sensor_get_name="mc_vs_app",
        value_response_source=CloudResponseSource.STATUS,
        feature=FEATURES["panel_firmware"],
        binding_id="panel_firmware",
    ),
]
SENSOR_READINGS: list[CloudSensorReadingBinding] = [
    # Docs: docs/entities/last-alarm-code/README.md
    CloudSensorReadingBinding(
        sensor_get_name="last_alarm",
        value_response_source=CloudResponseSource.STATE,
        feature=FEATURES["last_alarm"],
        binding_id="last_alarm",
    ),
    CURRENT_STATE,
    # Docs: docs/entities/ambient-temperature/README.md
    ROOM_TEMPERATURE,
    # Docs: docs/entities/heating-water-temperature/README.md
    CloudSensorReadingBinding(
        sensor_get_name="temp_caldaia",
        value_response_source={
            StoveGeneration.M1: CloudResponseSource.STATUS,
            StoveGeneration.M2_PLUS: CloudResponseSource.STATE,
        },
        installation_rule=HEATING_WATER_INSTALLATIONS,
        requires_temperature_probe=True,
        feature=FEATURES["water_temperature"],
        binding_id="water_temperature",
    ),
    # Docs: docs/entities/domestic-hot-water-temperature/README.md
    CloudSensorReadingBinding(
        sensor_get_name="temp_bollitore",
        value_response_source=CloudResponseSource.STATE,
        installation_rule=DOMESTIC_WATER_INSTALLATIONS,
        requires_temperature_probe=True,
        feature=FEATURES["domestic_hot_water_temperature"],
        binding_id="domestic_hot_water_temperature",
    ),
    # Docs: docs/entities/buffer-tank-temperature/README.md
    CloudSensorReadingBinding(
        sensor_get_name="temp_puffer",
        value_response_source=CloudResponseSource.STATUS,
        installation_rule=BUFFER_INSTALLATIONS,
        requires_temperature_probe=True,
        feature=FEATURES["puffer_temperature"],
        binding_id="puffer_temperature",
    ),
    # Docs: docs/entities/wifi-probe-temperature/README.md
    CloudSensorReadingBinding(
        sensor_get_name="sondaWifi",
        value_response_source=CloudResponseSource.STATUS,
        feature=FEATURES["wifi_probe_temperature"],
        binding_id="wifi_probe_temperature",
    ),
    # Docs: docs/entities/current-mode/README.md
    CURRENT_MODE,
    # Docs: docs/entities/power-level/README.md
    CloudSensorReadingBinding(
        sensor_get_name="potenza_att",
        value_response_source=CloudResponseSource.STATE,
        feature=FEATURES["power_level"],
        binding_id="power_level",
    ),
    # Docs: docs/entities/exhaust-temperature/README.md
    EXHAUST_TEMPERATURE,
    # Docs: docs/entities/board-temperature/README.md
    BOARD_TEMPERATURE,
    # Docs: docs/entities/exhaust-fan-speed/README.md
    EXHAUST_FAN_SPEED,
    # Docs: docs/entities/auger-screw-speed/README.md
    TRANSPORT_SCREW_SPEED,
    # Docs: docs/entities/exhaust-fan-speed-target/README.md
    EXHAUST_FAN_SPEED_TARGET,
    # Docs: docs/entities/auger-screw-speed-target/README.md
    TRANSPORT_SCREW_SPEED_TARGET,
    # Docs: docs/entities/combustion-air/README.md
    CloudSensorReadingBinding(
        sensor_get_name="pressione",
        value_response_source=CloudResponseSource.STATE,
        feature=FEATURES["active_actual"],
        binding_id="active_actual",
    ),
    # Docs: docs/entities/combustion-air-target/README.md
    CloudSensorReadingBinding(
        sensor_get_name="pressione_imp",
        sensor_get_name_m1="vel_imp_ventola_fumi",
        status_condition_m1=("act", True),
        value_response_source=CloudResponseSource.STATE,
        feature=FEATURES["active_setpoint"],
        binding_id="active_setpoint",
    ),
    # Docs: docs/entities/next-maintenance/README.md
    NEXT_MAINTENANCE,
    # Docs: docs/entities/ignition-count/README.md
    CloudCounterBinding(
        sensor_get_name="num_acc",
        value_sources={"num_acc": 1},
        feature=FEATURES["ignition_count"],
        binding_id="ignition_count",
    ),
    # Docs: docs/entities/total-operating-time/README.md
    CloudCounterBinding(
        sensor_get_name="total_operating_hours",
        value_sources={"cont_tot_h_lavoro": 1, "cont_tot_t_lavoro": 3600},
        feature=FEATURES["total_operating_time"],
        binding_id="total_operating_time",
    ),
    *(
        # Docs: docs/entities/operating-time-at-power/README.md
        CloudCounterBinding(
            sensor_get_name=f"cont_tot_t_lav{power}",
            value_sources={
                f"cont_tot_t_lav{power}": {
                    StoveGeneration.M1: 3600,
                    StoveGeneration.M2_PLUS: 1,
                }
            },
            feature=FEATURES[f"operating_time_power_{power}"],
            binding_id=f"operating_time_power_{power}",
        )
        for power in range(1, 6)
    ),
]
