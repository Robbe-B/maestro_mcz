"""Declare supported/legacy feature bindings and explicit value catalogues.

Schema types live in models_types; cached-field interpretation lives in the
value reader. HA metadata and translation keys are intentional here, while
localized labels live in strings/translations. Treat shared definitions as
read-only, keeping matched controls and per-entity state outside this catalogue.
"""

from homeassistant.components.binary_sensor import BinarySensorDeviceClass
from homeassistant.components.number import NumberDeviceClass, NumberMode
from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass
from homeassistant.const import (
    REVOLUTIONS_PER_MINUTE,
    EntityCategory,
    UnitOfTemperature,
    UnitOfTime,
)

from .models_types import (
    BinarySensorMczConfigItem,
    ButtonMczConfigItem,
    ClimateFunctionModeMczConfigItem,
    CounterMczConfigItem,
    DateTimeMczConfigItem,
    FanMczConfigItem,
    InstallationRule,
    MczResponseSource,
    MczStoveModelGeneration,
    NumberMczConfigItem,
    PotMczConfigItem,
    PowerSettingMczConfigItem,
    SelectMczConfigItem,
    SensorMczConfigItem,
    SwitchMczConfigItem,
    ThermostatMczConfigItem,
    TimeSyncButtonMczConfigItem,
    WaterHeaterMczConfigItem,
)

SUPPORTED_ALARM_CODES = frozenset(
    {
        # Meanings describe the current translated labels, not every MCZ model.
        # Consult the model's manual for exact triggers; these are not diagnoses.
        # Ignition alarm (The stove did not establish a flame during startup.)
        "A01",
        # Flame alarm (The fire went out unexpectedly during operation.)
        "A02",
        # Pellet safety alarm (The pellet-hopper temperature exceeded its safety
        # limit, triggering the stove's overheating protection.)
        "A03",
        # Flue-gas temperature alarm (The exhaust-gas temperature exceeded the
        # permitted safety limit.)
        "A04",
        # Obstruction alarm (The stove reports inadequate exhaust draught or
        # combustion airflow; this code alone does not identify a blockage.)
        "A05",
        # Water temperature alarm (The stove reports a water-temperature problem;
        # the precise trigger for this code has not been verified.)
        "A07",
        # Flue-gas fan alarm (The stove reports that its exhaust fan is not
        # operating correctly; this does not establish why.)
        "A08",
        # Thermocouple alarm (The flue-gas temperature sensor is not providing
        # a valid exhaust-temperature measurement.)
        "A09",
        # Auger alarm (The motor that drives the pellet-feed screw is reported
        # to be operating incorrectly.)
        "A11",
        # Gear motor sensor alarm (The feedback sensor monitoring the
        # pellet-feed motor is reported faulty.)
        "A12",
        # Circuit board temperature alarm (The stove's electronic control board
        # has reached an excessive temperature.)
        "A13",
        # Active sensor alarm (The stove reports a fault in its Active
        # combustion-air sensor, not the room-temperature sensor.)
        "A14",
        # Auger lock alarm (The pellet-feed screw is reported blocked; the code
        # does not identify what is obstructing it.)
        "A17",
        # Water safety thermostat alarm (A water-circuit safety input has
        # triggered; the exact thermostat or pressure condition is model-specific.)
        "A18",
        # Water sensor alarm (The stove reports a fault in its water-temperature
        # probe, rather than a confirmed high-water-temperature reading.)
        "A19",
        # Auxiliary sensor alarm (The additional probe connected to the heating
        # installation is reported faulty; its role depends on the installation.)
        "A20",
        # Safety alarm (A safety input has triggered, such as a door, pellet-lid
        # or air-pressure check; the applicable inputs depend on the model.)
        "A21",
        # Room sensor alarm (The sensor used to measure room temperature is
        # reported faulty.)
        "A22",
        # Brazier closure alarm (The stove has not confirmed that the brazier
        # is closed.)
        "A23",
        # Pump fault (The circulation pump is reported blocked or not
        # operating correctly.)
        "A24",
        # Power supply alarm (The stove reports a power-supply problem;
        # the precise trigger for this code has not been verified.)
        "A99",
    }
)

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

SUPPORTED_CURRENT_STATES = (
    frozenset(
        {
            "off",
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
        }
    )
    | frozenset(CURRENT_STATE_ALIASES.values())
    | frozenset(f"alarm-{code.lower()}" for code in SUPPORTED_ALARM_CODES)
)

# Docs: docs/entities/current-state/README.md
CURRENT_STATE_SENSOR = SensorMczConfigItem(
    "Current state",
    "state",
    "current_state",
    None,
    None,
    None,
    None,
    None,
    True,
    api_value_renames=CURRENT_STATE_ALIASES,
    raw_text_attribute="raw_state",
)

# Docs: docs/entities/climate/README.md
supported_power_settings = [
    PowerSettingMczConfigItem(
        user_friendly_name="Power",
        sensor_get_name="stato_stufa",
        sensor_set_name=None,
        sensor_set_config_name="Spegnimento",
        fase_sensor_get_name="fase_op",
        sub_fase_sensor_get_name="sub_fase_op",
        enabled_by_default=True,
        sensor_set_name_m1="m1_stato_stufa",
        sensor_set_name_m2="com_on_off",
    ),
]

# Docs: docs/entities/climate/README.md
supported_climate_function_modes = [
    ClimateFunctionModeMczConfigItem(
        user_friendly_name="Mode",
        sensor_get_name="mod_lav_att",
        sensor_set_name=None,
        sensor_set_config_name="set_mod",
        enabled_by_default=True,
        api_mappings_key_rename=None,
        api_mappings_key_rename_m1={"dynamic": "auto", "power": "turbo"},
        api_mappings_key_rename_m2={"dynamic": "auto"},
        sensor_set_name_m1="m1_mod_lav_att",
        sensor_set_name_m2="mod_funz",
    ),
]

# Docs: docs/entities/climate/README.md
legacy_climate_function_modes = [
    ClimateFunctionModeMczConfigItem(
        "Mode",
        "mod_lav_att",
        "m1_automode",
        "Cambio_mod_2MOD",
        True,
        MczStoveModelGeneration.M1,
        {"dynamic": "auto"},
    ),
]

# Docs: docs/entities/climate/README.md
legacy_climate_recipe_modes = [
    ClimateFunctionModeMczConfigItem(
        "Mode",
        "mod_lav_att",
        "m1_mod_lav_att",
        "Ricetta Pellet",
        True,
        MczStoveModelGeneration.M1,
        {"power": "turbo"},
    ),
]

# Docs: docs/entities/climate/README.md
supported_thermostats = [
    ThermostatMczConfigItem(
        user_friendly_name="Ambient temperature",
        sensor_get_name="set_amb1",
        sensor_set_name=None,
        sensor_set_config_name="Set_amb_temp",
        enabled_by_default=True,
        sensor_set_name_m1="m1_set_amb1",
        sensor_set_name_m2="set_amb1",
    ),
    ThermostatMczConfigItem(
        user_friendly_name="Ambient temperature 2",
        sensor_get_name="set_amb2",
        sensor_set_name=None,
        sensor_set_config_name="Set_amb_temp",
        enabled_by_default=True,
        value_response_source=MczResponseSource.STATUS,
        sensor_set_name_m1="m1_set_amb2",
        sensor_set_name_m2="set_amb2",
    ),
    ThermostatMczConfigItem(
        user_friendly_name="Ambient temperature 3",
        sensor_get_name="set_amb3",
        sensor_set_name=None,
        sensor_set_config_name="Set_amb_temp",
        enabled_by_default=True,
        value_response_source=MczResponseSource.STATUS,
        sensor_set_name_m1="m1_set_amb3",
        sensor_set_name_m2="set_amb3",
    ),
]

# Keep the generation-specific rules explicit. M1 uses NTC
# inputs (0: probe, 1: thermostat, 255: disconnected), not conf_imp.
# M2 uses installations 1-6. Installation 2 is instantaneous
# sanitary water, not the domestic storage tank requested here.
# Storage uses installations 3/4; buffer uses 5/6. The first of each pair
# has a thermostat, the second a temperature probe.
HEATING_WATER_INSTALLATIONS = {
    MczStoveModelGeneration.M1: InstallationRule(
        model_keyword="hydro", generation=MczStoveModelGeneration.M1
    ),
    MczStoveModelGeneration.M2_PLUS: InstallationRule(
        model_keyword="hydro",
        generation=MczStoveModelGeneration.M2_PLUS,
        installation_sensor_get_name="conf_imp",
        supported_installations=frozenset({1, 2, 3, 4, 5, 6}),
        measured_temperature_installations=frozenset({1, 2, 3, 4, 5, 6}),
    ),
}
DOMESTIC_WATER_INSTALLATIONS = {
    MczStoveModelGeneration.M1: InstallationRule(
        model_keyword="hydro",
        generation=MczStoveModelGeneration.M1,
        installation_sensor_get_name="ingr_ntc3",
        supported_installations=frozenset({0, 1}),
        measured_temperature_installations=frozenset({0}),
    ),
    MczStoveModelGeneration.M2_PLUS: InstallationRule(
        model_keyword="hydro",
        generation=MczStoveModelGeneration.M2_PLUS,
        installation_sensor_get_name="conf_imp",
        supported_installations=frozenset({3, 4}),
        measured_temperature_installations=frozenset({4}),
    ),
}
BUFFER_INSTALLATIONS = {
    MczStoveModelGeneration.M1: InstallationRule(
        model_keyword="hydro",
        generation=MczStoveModelGeneration.M1,
        installation_sensor_get_name="ingr_ntc2",
        supported_installations=frozenset({0, 1}),
        measured_temperature_installations=frozenset({0}),
    ),
    MczStoveModelGeneration.M2_PLUS: InstallationRule(
        model_keyword="hydro",
        generation=MczStoveModelGeneration.M2_PLUS,
        installation_sensor_get_name="conf_imp",
        supported_installations=frozenset({5, 6}),
        measured_temperature_installations=frozenset({6}),
    ),
}

supported_water_heaters = [
    # Docs: docs/entities/heating-water/README.md
    WaterHeaterMczConfigItem(
        user_friendly_name="Heating water",
        translation_key="heating_water",
        stove_model_generation=MczStoveModelGeneration.M1,
        sensor_get_name="set_cald",
        sensor_set_name="m1_set_cald",
        sensor_set_config_name="temp_avanzate",
        current_temperature_sensor_get_name="temp_caldaia",
        installation_rule=HEATING_WATER_INSTALLATIONS[MczStoveModelGeneration.M1],
    ),
    # Docs: docs/entities/domestic-hot-water/README.md
    WaterHeaterMczConfigItem(
        user_friendly_name="Domestic hot water",
        translation_key="domestic_hot_water",
        stove_model_generation=MczStoveModelGeneration.M1,
        sensor_get_name="set_boiler",
        sensor_set_name="m1_set_boiler",
        sensor_set_config_name="temp_avanzate",
        current_temperature_sensor_get_name="temp_bollitore",
        installation_rule=DOMESTIC_WATER_INSTALLATIONS[MczStoveModelGeneration.M1],
    ),
    # Docs: docs/entities/buffer-tank/README.md
    WaterHeaterMczConfigItem(
        user_friendly_name="Buffer tank",
        translation_key="buffer_tank",
        stove_model_generation=MczStoveModelGeneration.M1,
        sensor_get_name="set_puffer",
        sensor_set_name="m1_set_puffer",
        sensor_set_config_name="temp_avanzate",
        current_temperature_sensor_get_name="temp_puffer",
        installation_rule=BUFFER_INSTALLATIONS[MczStoveModelGeneration.M1],
    ),
    # Docs: docs/entities/heating-water/README.md
    WaterHeaterMczConfigItem(
        user_friendly_name="Heating water",
        translation_key="heating_water",
        stove_model_generation=MczStoveModelGeneration.M2_PLUS,
        sensor_get_name="set_cald",
        sensor_set_name="set_cald",
        sensor_set_config_name="cmd_temp_set_caldaia",
        current_temperature_sensor_get_name="temp_caldaia",
        installation_rule=HEATING_WATER_INSTALLATIONS[MczStoveModelGeneration.M2_PLUS],
        maximum_temperature_sensor_get_name="temp_max_mand",
    ),
    # Docs: docs/entities/domestic-hot-water/README.md
    WaterHeaterMczConfigItem(
        user_friendly_name="Domestic hot water",
        translation_key="domestic_hot_water",
        stove_model_generation=MczStoveModelGeneration.M2_PLUS,
        sensor_get_name="set_boiler",
        sensor_set_name="set_boiler",
        sensor_set_config_name="RA_Boiler",
        current_temperature_sensor_get_name="temp_bollitore",
        installation_rule=DOMESTIC_WATER_INSTALLATIONS[MczStoveModelGeneration.M2_PLUS],
    ),
    # Docs: docs/entities/buffer-tank/README.md
    WaterHeaterMczConfigItem(
        user_friendly_name="Buffer tank",
        translation_key="buffer_tank",
        stove_model_generation=MczStoveModelGeneration.M2_PLUS,
        sensor_get_name="set_puffer",
        sensor_set_name="set_puffer",
        sensor_set_config_name="RA_puffer",
        current_temperature_sensor_get_name="temp_puffer",
        installation_rule=BUFFER_INSTALLATIONS[MczStoveModelGeneration.M2_PLUS],
    ),
]

# Docs: docs/entities/manual-power/README.md
supported_pots = [
    PotMczConfigItem(
        user_friendly_name="Manual power",
        translation_key="manual_power",
        sensor_get_name="set_pot_man",
        sensor_set_name=None,
        sensor_set_config_name="Set_pot",
        enabled_by_default=True,
        sensor_set_name_m1="m1_potenza_att",
        sensor_set_name_m2="set_pot_man",
    ),
]

supported_fans = [
    # Docs: docs/entities/fans/README.md
    FanMczConfigItem(
        user_friendly_name="Fan 1",
        translation_key="main_fan",
        translation_placeholders={"number": "1"},
        sensor_get_name="set_vent_v1",
        sensor_set_name=None,
        mode_to_configuration_name_mapping=None,
        silent_enabled_get_name="silent_enabled",
        enabled_by_default=True,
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
    ),
    # Docs: docs/entities/fans/README.md
    FanMczConfigItem(
        user_friendly_name="Fan 2",
        translation_key="main_fan",
        translation_placeholders={"number": "2"},
        sensor_get_name="set_vent_v2",
        sensor_set_name=None,
        mode_to_configuration_name_mapping=None,
        silent_enabled_get_name="silent_enabled",
        enabled_by_default=True,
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
    ),
    # Docs: docs/entities/fans/README.md
    FanMczConfigItem(
        user_friendly_name="Fan 3",
        translation_key="main_fan",
        translation_placeholders={"number": "3"},
        sensor_get_name="set_vent_v3",
        sensor_set_name=None,
        mode_to_configuration_name_mapping=None,
        silent_enabled_get_name="silent_enabled",
        enabled_by_default=True,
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
    ),
    # Docs: docs/entities/room-fan/README.md
    FanMczConfigItem(
        user_friendly_name="Room fan",
        translation_key="room_fan",
        sensor_get_name="set_vent_v1",
        sensor_set_name=None,
        mode_to_configuration_name_mapping=None,
        silent_enabled_get_name="silent_enabled",
        enabled_by_default=True,
        mode_sensor_get_name="mod_lav_att",
        sensor_set_config_name="BOILER",
        stove_model_generation=None,
        sensor_set_name_m1="m1_set_vent_v1",
        sensor_set_name_m2="set_vent_v1",
    ),
]

supported_switches = [
    # Docs: docs/entities/start-stop/README.md
    SwitchMczConfigItem(
        user_friendly_name="Start / stop",
        sensor_get_name="att_eco",
        sensor_set_name=None,
        sensor_set_config_name="Start&Stop",
        translation_key="start_stop",
        category=None,
        enabled_by_default=True,
        sensor_set_name_m1="m1_att_eco",
        sensor_set_name_m2="att_eco",
    ),
    # Docs: docs/entities/timer/README.md
    SwitchMczConfigItem(
        user_friendly_name="Timer",
        sensor_get_name="crono_enabled",
        sensor_set_name=None,
        sensor_set_config_name="Crono",
        translation_key="timer",
        category=None,
        enabled_by_default=True,
        sensor_set_name_m1="m1_crono_enabled",
        sensor_set_name_m2="att",
    ),
]

supported_numbers = [
    # start/stop
    # Docs: docs/entities/ignition-delay/README.md
    NumberMczConfigItem(
        user_friendly_name="Start / stop - delay in ignition",
        sensor_get_name="rit_usc_standby",
        sensor_set_name=None,
        sensor_set_config_name="Start&Stop",
        mode=NumberMode.AUTO,
        translation_key="ignition_delay",
        unit=UnitOfTime.SECONDS,
        category=EntityCategory.CONFIG,
        device_class=None,
        enabled_by_default=True,
        sensor_set_name_m1="m1_rit_usc_standby",
        sensor_set_name_m2="rit_usc_standby",
    ),
    # Docs: docs/entities/start-stop-shutdown-delay/README.md
    NumberMczConfigItem(
        user_friendly_name="Start / stop - delay in shutdown",
        sensor_get_name="rit_ing_standby",
        sensor_set_name=None,
        sensor_set_config_name="Start&Stop",
        mode=NumberMode.AUTO,
        translation_key="shutdown_delay",
        unit=UnitOfTime.SECONDS,
        category=EntityCategory.CONFIG,
        device_class=None,
        enabled_by_default=True,
        sensor_set_name_m1="m1_rit_ing_standby",
        sensor_set_name_m2="rit_ing_standby",
    ),
    # Docs: docs/entities/start-stop-negative-hysteresis/README.md
    NumberMczConfigItem(
        user_friendly_name="Start / stop - negative hysteresis",
        sensor_get_name="ist_eco_neg_amb",
        sensor_set_name=None,
        sensor_set_config_name="Start&Stop",
        mode=NumberMode.AUTO,
        translation_key="start_stop_negative_hysteresis",
        unit=UnitOfTemperature.CELSIUS,
        category=EntityCategory.CONFIG,
        device_class=NumberDeviceClass.TEMPERATURE,
        enabled_by_default=True,
        sensor_set_name_m1="m1_ist_eco_neg_amb",
        sensor_set_name_m2="ist_eco_neg_amb",
    ),
    # Docs: docs/entities/start-stop-positive-hysteresis/README.md
    NumberMczConfigItem(
        user_friendly_name="Start / stop - positive hysteresis",
        sensor_get_name="ist_eco_pos_amb",
        sensor_set_name=None,
        sensor_set_config_name="Start&Stop",
        mode=NumberMode.AUTO,
        translation_key="start_stop_positive_hysteresis",
        unit=UnitOfTemperature.CELSIUS,
        category=EntityCategory.CONFIG,
        device_class=NumberDeviceClass.TEMPERATURE,
        enabled_by_default=True,
        sensor_set_name_m1="m1_ist_eco_pos_amb",
        sensor_set_name_m2="ist_eco_pos_amb",
    ),
    # ambient
    # Docs: docs/entities/ambient-negative-hysteresis/README.md
    NumberMczConfigItem(
        user_friendly_name="Ambient - negative hysteresis",
        sensor_get_name="ist_neg_amb",
        sensor_set_name=None,
        sensor_set_config_name="Ambiente",
        mode=NumberMode.AUTO,
        translation_key="ambient_negative_hysteresis",
        unit=UnitOfTemperature.CELSIUS,
        category=EntityCategory.CONFIG,
        device_class=NumberDeviceClass.TEMPERATURE,
        enabled_by_default=True,
        sensor_set_name_m1="m1_ist_neg_amb",
        sensor_set_name_m2="ist_neg_amb",
    ),
    # Docs: docs/entities/ambient-positive-hysteresis/README.md
    NumberMczConfigItem(
        user_friendly_name="Ambient - positive hysteresis",
        sensor_get_name="ist_pos_amb",
        sensor_set_name=None,
        sensor_set_config_name="Ambiente",
        mode=NumberMode.AUTO,
        translation_key="ambient_positive_hysteresis",
        unit=UnitOfTemperature.CELSIUS,
        category=EntityCategory.CONFIG,
        device_class=NumberDeviceClass.TEMPERATURE,
        enabled_by_default=True,
        sensor_set_name_m1="m1_ist_pos_amb",
        sensor_set_name_m2="ist_pos_amb",
    ),
    # HYDRO - M1 heating-water margins
    # Docs: docs/entities/heating-water-negative-hysteresis/README.md
    NumberMczConfigItem(
        user_friendly_name="Heating water - negative hysteresis",
        sensor_get_name="ist_neg_cald",
        sensor_set_name="m1_ist_neg_cald",
        sensor_set_config_name="temp_avanzate",
        installation_rule=HEATING_WATER_INSTALLATIONS[MczStoveModelGeneration.M1],
        mode=NumberMode.AUTO,
        translation_key="heating_water_negative_hysteresis",
        unit=UnitOfTemperature.CELSIUS,
        category=EntityCategory.CONFIG,
        device_class=NumberDeviceClass.TEMPERATURE,
        enabled_by_default=True,
        stove_model_generation=MczStoveModelGeneration.M1,
    ),
    # Docs: docs/entities/heating-water-positive-hysteresis/README.md
    NumberMczConfigItem(
        user_friendly_name="Heating water - positive hysteresis",
        sensor_get_name="ist_pos_cald",
        sensor_set_name="m1_ist_pos_cald",
        sensor_set_config_name="temp_avanzate",
        installation_rule=HEATING_WATER_INSTALLATIONS[MczStoveModelGeneration.M1],
        mode=NumberMode.AUTO,
        translation_key="heating_water_positive_hysteresis",
        unit=UnitOfTemperature.CELSIUS,
        category=EntityCategory.CONFIG,
        device_class=NumberDeviceClass.TEMPERATURE,
        enabled_by_default=True,
        stove_model_generation=MczStoveModelGeneration.M1,
    ),
    # HYDRO - M2 heating-water margins
    # Docs: docs/entities/heating-water-negative-hysteresis/README.md
    NumberMczConfigItem(
        user_friendly_name="Heating water - negative hysteresis",
        sensor_get_name="ist_neg_cald",
        sensor_set_name="ist_neg_cald",
        sensor_set_config_name="Set isteresi caldaia",
        installation_rule=HEATING_WATER_INSTALLATIONS[MczStoveModelGeneration.M2_PLUS],
        mode=NumberMode.AUTO,
        step=0.1,
        translation_key="heating_water_negative_hysteresis",
        unit=UnitOfTemperature.CELSIUS,
        category=EntityCategory.CONFIG,
        device_class=NumberDeviceClass.TEMPERATURE,
        enabled_by_default=True,
        stove_model_generation=MczStoveModelGeneration.M2_PLUS,
    ),
    # Docs: docs/entities/heating-water-positive-hysteresis/README.md
    NumberMczConfigItem(
        user_friendly_name="Heating water - positive hysteresis",
        sensor_get_name="ist_pos_cald",
        sensor_set_name="ist_pos_cald",
        sensor_set_config_name="Set isteresi caldaia",
        installation_rule=HEATING_WATER_INSTALLATIONS[MczStoveModelGeneration.M2_PLUS],
        mode=NumberMode.AUTO,
        step=0.1,
        translation_key="heating_water_positive_hysteresis",
        unit=UnitOfTemperature.CELSIUS,
        category=EntityCategory.CONFIG,
        device_class=NumberDeviceClass.TEMPERATURE,
        enabled_by_default=True,
        stove_model_generation=MczStoveModelGeneration.M2_PLUS,
    ),
    # HYDRO - M1 domestic hot-water margins
    # Docs: docs/entities/domestic-hot-water-negative-hysteresis/README.md
    NumberMczConfigItem(
        user_friendly_name="Domestic hot water - negative hysteresis",
        sensor_get_name="ist_neg_boiler",
        sensor_set_name="m1_ist_neg_boiler",
        sensor_set_config_name="temp_avanzate",
        installation_rule=DOMESTIC_WATER_INSTALLATIONS[MczStoveModelGeneration.M1],
        mode=NumberMode.AUTO,
        translation_key="domestic_hot_water_negative_hysteresis",
        unit=UnitOfTemperature.CELSIUS,
        category=EntityCategory.CONFIG,
        device_class=NumberDeviceClass.TEMPERATURE,
        enabled_by_default=True,
        stove_model_generation=MczStoveModelGeneration.M1,
    ),
    # Docs: docs/entities/domestic-hot-water-positive-hysteresis/README.md
    NumberMczConfigItem(
        user_friendly_name="Domestic hot water - positive hysteresis",
        sensor_get_name="ist_pos_boiler",
        sensor_set_name="m1_ist_pos_boiler",
        sensor_set_config_name="temp_avanzate",
        installation_rule=DOMESTIC_WATER_INSTALLATIONS[MczStoveModelGeneration.M1],
        mode=NumberMode.AUTO,
        translation_key="domestic_hot_water_positive_hysteresis",
        unit=UnitOfTemperature.CELSIUS,
        category=EntityCategory.CONFIG,
        device_class=NumberDeviceClass.TEMPERATURE,
        enabled_by_default=True,
        stove_model_generation=MczStoveModelGeneration.M1,
    ),
    # HYDRO - M2 domestic hot-water margins
    # Docs: docs/entities/domestic-hot-water-negative-hysteresis/README.md
    NumberMczConfigItem(
        user_friendly_name="Domestic hot water - negative hysteresis",
        sensor_get_name="ist_neg_boiler",
        sensor_set_name="ist_neg_boiler",
        sensor_set_config_name="RA_Boiler",
        installation_rule=DOMESTIC_WATER_INSTALLATIONS[MczStoveModelGeneration.M2_PLUS],
        mode=NumberMode.AUTO,
        step=0.1,
        translation_key="domestic_hot_water_negative_hysteresis",
        unit=UnitOfTemperature.CELSIUS,
        category=EntityCategory.CONFIG,
        device_class=NumberDeviceClass.TEMPERATURE,
        enabled_by_default=True,
        stove_model_generation=MczStoveModelGeneration.M2_PLUS,
    ),
    # Docs: docs/entities/domestic-hot-water-positive-hysteresis/README.md
    NumberMczConfigItem(
        user_friendly_name="Domestic hot water - positive hysteresis",
        sensor_get_name="ist_pos_boiler",
        sensor_set_name="ist_pos_boiler",
        sensor_set_config_name="RA_Boiler",
        installation_rule=DOMESTIC_WATER_INSTALLATIONS[MczStoveModelGeneration.M2_PLUS],
        mode=NumberMode.AUTO,
        step=0.1,
        translation_key="domestic_hot_water_positive_hysteresis",
        unit=UnitOfTemperature.CELSIUS,
        category=EntityCategory.CONFIG,
        device_class=NumberDeviceClass.TEMPERATURE,
        enabled_by_default=True,
        stove_model_generation=MczStoveModelGeneration.M2_PLUS,
    ),
    # Docs: docs/entities/buffer-negative-hysteresis/README.md
    NumberMczConfigItem(
        user_friendly_name="Buffer tank - negative hysteresis",
        sensor_get_name="ist_neg_puffer",
        sensor_set_name="m1_ist_neg_puffer",
        sensor_set_config_name="temp_avanzate",
        installation_rule=BUFFER_INSTALLATIONS[MczStoveModelGeneration.M1],
        mode=NumberMode.AUTO,
        translation_key="buffer_negative_hysteresis",
        unit=UnitOfTemperature.CELSIUS,
        category=EntityCategory.CONFIG,
        device_class=NumberDeviceClass.TEMPERATURE,
        enabled_by_default=True,
        stove_model_generation=MczStoveModelGeneration.M1,
    ),
    # Docs: docs/entities/buffer-positive-hysteresis/README.md
    NumberMczConfigItem(
        user_friendly_name="Buffer tank - positive hysteresis",
        sensor_get_name="ist_pos_puffer",
        sensor_set_name="m1_ist_pos_puffer",
        sensor_set_config_name="temp_avanzate",
        installation_rule=BUFFER_INSTALLATIONS[MczStoveModelGeneration.M1],
        mode=NumberMode.AUTO,
        translation_key="buffer_positive_hysteresis",
        unit=UnitOfTemperature.CELSIUS,
        category=EntityCategory.CONFIG,
        device_class=NumberDeviceClass.TEMPERATURE,
        enabled_by_default=True,
        stove_model_generation=MczStoveModelGeneration.M1,
    ),
    # Docs: docs/entities/buffer-negative-hysteresis/README.md
    NumberMczConfigItem(
        user_friendly_name="Buffer tank - negative hysteresis",
        sensor_get_name="ist_neg_puffer",
        sensor_set_name="ist_neg_puffer",
        sensor_set_config_name="RA_puffer",
        installation_rule=BUFFER_INSTALLATIONS[MczStoveModelGeneration.M2_PLUS],
        mode=NumberMode.AUTO,
        step=0.1,
        translation_key="buffer_negative_hysteresis",
        unit=UnitOfTemperature.CELSIUS,
        category=EntityCategory.CONFIG,
        device_class=NumberDeviceClass.TEMPERATURE,
        enabled_by_default=True,
        stove_model_generation=MczStoveModelGeneration.M2_PLUS,
    ),
    # Docs: docs/entities/buffer-positive-hysteresis/README.md
    NumberMczConfigItem(
        user_friendly_name="Buffer tank - positive hysteresis",
        sensor_get_name="ist_pos_puffer",
        sensor_set_name="ist_pos_puffer",
        sensor_set_config_name="RA_puffer",
        installation_rule=BUFFER_INSTALLATIONS[MczStoveModelGeneration.M2_PLUS],
        mode=NumberMode.AUTO,
        step=0.1,
        translation_key="buffer_positive_hysteresis",
        unit=UnitOfTemperature.CELSIUS,
        category=EntityCategory.CONFIG,
        device_class=NumberDeviceClass.TEMPERATURE,
        enabled_by_default=True,
        stove_model_generation=MczStoveModelGeneration.M2_PLUS,
    ),
    # HYDRO - circulation pump
    # Docs: docs/entities/pump-minimum-temperature/README.md
    NumberMczConfigItem(
        user_friendly_name="Circulation pump - on - minimum temperature",
        sensor_get_name="temp_min_circ_on",
        sensor_set_name=None,
        sensor_set_config_name="temp_avanzate",
        mode=NumberMode.AUTO,
        translation_key="circulation_pump_minimum_temperature",
        unit=UnitOfTemperature.CELSIUS,
        category=EntityCategory.CONFIG,
        device_class=NumberDeviceClass.TEMPERATURE,
        enabled_by_default=True,
        value_response_source=MczResponseSource.STATUS,
        sensor_set_name_m1="m1_temp_min_circ_on",
        sensor_set_name_m2="temp_min_circ_on",
    ),
]

# Docs: docs/entities/tones/README.md
supported_selectors = [
    SelectMczConfigItem(
        user_friendly_name="Tones",
        sensor_get_name="toni_buzz",
        sensor_set_name=None,
        sensor_set_config_name="Toni",
        translation_key="tones",
        category=EntityCategory.CONFIG,
        enabled_by_default=True,
        value_mappings={"0": "silent", "1": "normal", "2": "high"},
        sensor_set_name_m1="m1_toni_buzz",
        sensor_set_name_m2="toni_buzz",
    ),
]

# Docs: docs/entities/date-time/README.md
supported_date_times = [
    DateTimeMczConfigItem(
        "Date & time",
        "giorno",
        "giorno",
        "giorno_sett",
        "giorno_sett",
        "anno",
        "anno",
        "mese",
        "mese",
        "giorno",
        "giorno",
        "ore",
        "ore",
        "minuti",
        "minuti",
        "secondi",
        "secondi",
        "am_pm",
        "am_pm",
        "Orodatario",
        "date_time",
        EntityCategory.CONFIG,
        False,
        MczStoveModelGeneration.M2_PLUS,
    ),
    DateTimeMczConfigItem(
        "Date & time",
        "giorno",
        "m1_giorno",
        None,
        None,
        "anno",
        "m1_anno",
        "mese",
        "m1_mese",
        "giorno",
        "m1_giorno",
        "ore",
        "m1_ore",
        "minuti",
        "m1_minuti",
        None,
        None,
        None,
        None,
        "Orodatario",
        "date_time",
        EntityCategory.CONFIG,
        False,
        MczStoveModelGeneration.M1,
    ),
]

# Docs: docs/entities/alarm-reset/README.md
supported_buttons = [
    ButtonMczConfigItem(
        user_friendly_name="Alarm reset",
        sensor_set_name=None,
        sensor_set_config_name="Reset Allarme",
        translation_key="alarm_reset",
        category=EntityCategory.CONFIG,
        enabled_by_default=True,
        sensor_set_name_m1="m1_com_reset_allarm",
        sensor_set_name_m2="com_reset_allarm",
    ),
]

# Docs: docs/entities/set-system-date-time/README.md
supported_time_sync_buttons = [
    TimeSyncButtonMczConfigItem(
        "Set system date & time",
        "giorno",
        "giorno",
        "giorno_sett",
        "giorno_sett",
        "anno",
        "anno",
        "mese",
        "mese",
        "giorno",
        "giorno",
        "ore",
        "ore",
        "minuti",
        "minuti",
        "secondi",
        "secondi",
        "am_pm",
        "am_pm",
        "Orodatario",
        "system_date_time",
        EntityCategory.CONFIG,
        True,
        MczStoveModelGeneration.M2_PLUS,
    ),
    TimeSyncButtonMczConfigItem(
        "Set system date & time",
        "giorno",
        "m1_giorno",
        None,
        None,
        "anno",
        "m1_anno",
        "mese",
        "m1_mese",
        "giorno",
        "m1_giorno",
        "ore",
        "m1_ore",
        "minuti",
        "m1_minuti",
        None,
        None,
        None,
        None,
        "Orodatario",
        "system_date_time",
        EntityCategory.CONFIG,
        True,
        MczStoveModelGeneration.M1,
    ),
]

supported_binary_sensors = [
    # Pump indication applies to every HYDRO installation configuration,
    # independently of the tank probes and temperature-control eligibility.
    # Docs: docs/entities/pump-running/README.md
    BinarySensorMczConfigItem(
        user_friendly_name="Pump running",
        sensor_get_name="pompa",
        translation_key="pump_running",
        category=None,
        device_class=BinarySensorDeviceClass.RUNNING,
        enabled_by_default=True,
        value_response_source=MczResponseSource.STATE,
        on_when_positive=True,
        installation_rule={
            generation: InstallationRule(model_keyword="hydro", generation=generation)
            for generation in MczStoveModelGeneration
        },
    ),
    # Docs: docs/entities/alarm/README.md
    BinarySensorMczConfigItem(
        "Alarm",
        "is_in_error",
        "alarm",
        EntityCategory.DIAGNOSTIC,
        BinarySensorDeviceClass.PROBLEM,
        True,
    ),
    # 'sens_liv_pel' is the live reading of the pellet level probe:
    # True = enough pellets, False = pellet reserve warning (stove beeps).
    # Docs: docs/entities/pellet-level-low/README.md
    BinarySensorMczConfigItem(
        user_friendly_name="Pellet level low",
        sensor_get_name="sens_liv_pel",
        translation_key="pellet_level_low",
        category=None,
        device_class=BinarySensorDeviceClass.PROBLEM,
        enabled_by_default=True,
        inverted=True,
        enabled_sensor_get_name="sens_liv_pellet",
        sensor_set_name=None,
        sensor_set_config_name="Sensore Livello Pellet",
        sensor_set_name_m1="m1_sens_liv_pellet",
        sensor_set_name_m2="sens_liv_pellet",
    ),
]

supported_system_info_sensors = [
    # Docs: docs/entities/motherboard-firmware/README.md
    SensorMczConfigItem(
        user_friendly_name="Motherboard firmware",
        sensor_get_name="sm_vs_app",
        translation_key="motherboard_firmware",
        unit=None,
        display_precision=None,
        category=EntityCategory.DIAGNOSTIC,
        device_class=None,
        state_class=None,
        enabled_by_default=True,
        value_response_source=MczResponseSource.STATUS,
    ),
    # Docs: docs/entities/active-database/README.md
    SensorMczConfigItem(
        user_friendly_name="Active database",
        sensor_get_name="nome_banca_dati_sel",
        translation_key="active_database",
        unit=None,
        display_precision=None,
        category=EntityCategory.DIAGNOSTIC,
        device_class=None,
        state_class=None,
        enabled_by_default=True,
        value_response_source=MczResponseSource.STATUS,
    ),
    # Docs: docs/entities/panel-firmware/README.md
    SensorMczConfigItem(
        user_friendly_name="Panel firmware",
        sensor_get_name="mc_vs_app",
        translation_key="panel_firmware",
        unit=None,
        display_precision=None,
        category=EntityCategory.DIAGNOSTIC,
        device_class=None,
        state_class=None,
        enabled_by_default=True,
        value_response_source=MczResponseSource.STATUS,
    ),
]

supported_sensors = [
    # Docs: docs/entities/last-alarm-code/README.md
    SensorMczConfigItem(
        "Last alarm code",
        "last_alarm",
        "last_alarm",
        None,
        None,
        EntityCategory.DIAGNOSTIC,
        None,
        None,
        True,
        value_response_source=MczResponseSource.STATE,
    ),
    CURRENT_STATE_SENSOR,
    # Docs: docs/entities/ambient-temperature/README.md
    SensorMczConfigItem(
        "Ambient temperature",
        "temp_amb_install",
        "ambient_temperature",
        UnitOfTemperature.CELSIUS,
        None,
        None,
        SensorDeviceClass.TEMPERATURE,
        SensorStateClass.MEASUREMENT,
        True,
        value_response_source={
            MczStoveModelGeneration.M1: MczResponseSource.STATUS,
            MczStoveModelGeneration.M2_PLUS: MczResponseSource.STATE,
        },
    ),
    # Docs: docs/entities/heating-water-temperature/README.md
    SensorMczConfigItem(
        "Heating water temperature",
        "temp_caldaia",
        "water_temperature",
        UnitOfTemperature.CELSIUS,
        None,
        None,
        SensorDeviceClass.TEMPERATURE,
        SensorStateClass.MEASUREMENT,
        True,
        value_response_source={
            MczStoveModelGeneration.M1: MczResponseSource.STATUS,
            MczStoveModelGeneration.M2_PLUS: MczResponseSource.STATE,
        },
        installation_rule=HEATING_WATER_INSTALLATIONS,
        requires_temperature_probe=True,
    ),
    # Docs: docs/entities/domestic-hot-water-temperature/README.md
    SensorMczConfigItem(
        "Domestic hot water temperature",
        "temp_bollitore",
        "domestic_hot_water_temperature",
        UnitOfTemperature.CELSIUS,
        None,
        None,
        SensorDeviceClass.TEMPERATURE,
        SensorStateClass.MEASUREMENT,
        True,
        value_response_source=MczResponseSource.STATE,
        installation_rule=DOMESTIC_WATER_INSTALLATIONS,
        requires_temperature_probe=True,
    ),
    # Docs: docs/entities/buffer-tank-temperature/README.md
    SensorMczConfigItem(
        "Buffer tank temperature",
        "temp_puffer",
        "puffer_temperature",
        UnitOfTemperature.CELSIUS,
        None,
        None,
        SensorDeviceClass.TEMPERATURE,
        SensorStateClass.MEASUREMENT,
        True,
        value_response_source=MczResponseSource.STATUS,
        installation_rule=BUFFER_INSTALLATIONS,
        requires_temperature_probe=True,
    ),
    # Docs: docs/entities/wifi-probe-temperature/README.md
    SensorMczConfigItem(
        "Wi-Fi probe temperature",
        "sondaWifi",
        "wifi_probe_temperature",
        UnitOfTemperature.CELSIUS,
        None,
        None,
        SensorDeviceClass.TEMPERATURE,
        SensorStateClass.MEASUREMENT,
        True,
        value_response_source=MczResponseSource.STATUS,
    ),
    # Docs: docs/entities/current-mode/README.md
    SensorMczConfigItem(
        "Current mode",
        "mode",
        "current_mode",
        None,
        None,
        None,
        None,
        None,
        True,
        {"dynamic": "auto", "power": "turbo"},
    ),  # renames are needed for first generation M1+ (for consistency in the different modes compaired to other models)
    # Docs: docs/entities/exhaust-temperature/README.md
    SensorMczConfigItem(
        "Exhaust temperature",
        "temp_fumi",
        "exhaust_temperature",
        UnitOfTemperature.CELSIUS,
        None,
        EntityCategory.DIAGNOSTIC,
        SensorDeviceClass.TEMPERATURE,
        SensorStateClass.MEASUREMENT,
        True,
    ),
    # Docs: docs/entities/board-temperature/README.md
    SensorMczConfigItem(
        "Board temperature",
        "temp_scheda",
        "board_temperature",
        UnitOfTemperature.CELSIUS,
        None,
        EntityCategory.DIAGNOSTIC,
        SensorDeviceClass.TEMPERATURE,
        SensorStateClass.MEASUREMENT,
        True,
    ),
    # Docs: docs/entities/exhaust-fan-speed/README.md
    SensorMczConfigItem(
        "Exhaust fan speed",
        "vel_real_ventola_fumi",
        "exhaust_fan_speed",
        REVOLUTIONS_PER_MINUTE,
        None,
        EntityCategory.DIAGNOSTIC,
        None,
        SensorStateClass.MEASUREMENT,
        True,
    ),
    # Docs: docs/entities/auger-screw-speed/README.md
    SensorMczConfigItem(
        "Auger screw speed",
        "vel_real_coclea",
        "transport_screw_speed",
        REVOLUTIONS_PER_MINUTE,
        None,
        EntityCategory.DIAGNOSTIC,
        None,
        SensorStateClass.MEASUREMENT,
        True,
    ),
    # Docs: docs/entities/next-maintenance/README.md
    SensorMczConfigItem(
        "Next maintenance",
        "ore_prox_manut",
        "next_maintenance",
        UnitOfTime.HOURS,
        0,
        EntityCategory.DIAGNOSTIC,
        SensorDeviceClass.DURATION,
        SensorStateClass.MEASUREMENT,
        True,
        value_response_source=MczResponseSource.STATUS,
    ),
]

supported_counters = [
    # Docs: docs/entities/ignition-count/README.md
    CounterMczConfigItem(
        user_friendly_name="Ignition count",
        sensor_get_name="num_acc",
        translation_key="ignition_count",
        value_sources={"num_acc": 1},
        display_precision=0,
        category=EntityCategory.DIAGNOSTIC,
        state_class=SensorStateClass.TOTAL_INCREASING,
    ),
    # Docs: docs/entities/total-operating-time/README.md
    CounterMczConfigItem(
        user_friendly_name="Total operating time",
        sensor_get_name="total_operating_hours",
        translation_key="total_operating_time",
        value_sources={"cont_tot_h_lavoro": 1, "cont_tot_t_lavoro": 3600},
        unit=UnitOfTime.HOURS,
        display_precision=0,
        category=EntityCategory.DIAGNOSTIC,
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.TOTAL_INCREASING,
    ),
    # Docs: docs/entities/operating-time-at-power/README.md
    *(
        CounterMczConfigItem(
            user_friendly_name=f"Operating time at power {power}",
            sensor_get_name=f"cont_tot_t_lav{power}",
            translation_key=f"operating_time_power_{power}",
            value_sources={
                f"cont_tot_t_lav{power}": {
                    MczStoveModelGeneration.M1: 3600,
                    MczStoveModelGeneration.M2_PLUS: 1,
                }
            },
            unit=UnitOfTime.HOURS,
            display_precision=0,
            category=EntityCategory.DIAGNOSTIC,
            device_class=SensorDeviceClass.DURATION,
            state_class=SensorStateClass.TOTAL_INCREASING,
        )
        for power in range(1, 6)
    ),
]
