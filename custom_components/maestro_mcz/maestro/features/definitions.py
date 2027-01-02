"""Stable feature keys, value types and units shared by all transports."""

from .types import FeatureDefinition, ValueKind

ROOM_SETPOINT_1 = FeatureDefinition("room_setpoint_1", ValueKind.NUMBER, "celsius")
ROOM_SETPOINT_2 = FeatureDefinition("room_setpoint_2", ValueKind.NUMBER, "celsius")
ROOM_SETPOINT_3 = FeatureDefinition("room_setpoint_3", ValueKind.NUMBER, "celsius")
STOVE_POWER = FeatureDefinition("stove_power", ValueKind.BOOLEAN)
OPERATING_MODE = FeatureDefinition("operating_mode", ValueKind.TEXT)
CLOCK = FeatureDefinition("clock", ValueKind.DATETIME)
ALARM_RESET = FeatureDefinition("alarm_reset", ValueKind.BOOLEAN)
ROOM_CLIMATE = FeatureDefinition("room_climate", ValueKind.COMPOSITE)
BOARD_UPDATE = FeatureDefinition("board_update", ValueKind.COMPOSITE)
PANEL_UPDATE = FeatureDefinition("panel_update", ValueKind.COMPOSITE)

SCALAR_FEATURES = {
    definition.key: definition
    for definition in (
        FeatureDefinition("start_stop", ValueKind.BOOLEAN),
        FeatureDefinition("timer", ValueKind.BOOLEAN),
        FeatureDefinition("ignition_delay", ValueKind.NUMBER, "seconds"),
        FeatureDefinition("shutdown_delay", ValueKind.NUMBER, "seconds"),
        FeatureDefinition(
            "start_stop_negative_hysteresis", ValueKind.NUMBER, "celsius"
        ),
        FeatureDefinition(
            "start_stop_positive_hysteresis", ValueKind.NUMBER, "celsius"
        ),
        FeatureDefinition("ambient_negative_hysteresis", ValueKind.NUMBER, "celsius"),
        FeatureDefinition("ambient_positive_hysteresis", ValueKind.NUMBER, "celsius"),
        FeatureDefinition(
            "heating_water_negative_hysteresis", ValueKind.NUMBER, "celsius"
        ),
        FeatureDefinition(
            "heating_water_positive_hysteresis", ValueKind.NUMBER, "celsius"
        ),
        FeatureDefinition(
            "domestic_hot_water_negative_hysteresis", ValueKind.NUMBER, "celsius"
        ),
        FeatureDefinition(
            "domestic_hot_water_positive_hysteresis", ValueKind.NUMBER, "celsius"
        ),
        FeatureDefinition("buffer_negative_hysteresis", ValueKind.NUMBER, "celsius"),
        FeatureDefinition("buffer_positive_hysteresis", ValueKind.NUMBER, "celsius"),
        FeatureDefinition(
            "circulation_pump_minimum_temperature", ValueKind.NUMBER, "celsius"
        ),
        FeatureDefinition("tones", ValueKind.TEXT),
        FeatureDefinition("manual_power", ValueKind.TEXT),
        FeatureDefinition("pump_running", ValueKind.BOOLEAN),
        FeatureDefinition("alarm", ValueKind.BOOLEAN),
        FeatureDefinition("pellet_level_low", ValueKind.BOOLEAN),
        FeatureDefinition("integration_cloud_connection", ValueKind.BOOLEAN),
        FeatureDefinition("stove_cloud_connection", ValueKind.BOOLEAN),
        FeatureDefinition("integration_stove_ble_connection", ValueKind.BOOLEAN),
        FeatureDefinition("ble_status", ValueKind.TEXT),
        FeatureDefinition("cloud_status", ValueKind.TEXT),
        FeatureDefinition("consumption_yesterday", ValueKind.NUMBER, "kWh"),
        FeatureDefinition("motherboard_firmware", ValueKind.TEXT),
        FeatureDefinition("active_database", ValueKind.TEXT),
        FeatureDefinition("panel_firmware", ValueKind.TEXT),
        FeatureDefinition("last_alarm", ValueKind.TEXT),
        FeatureDefinition("current_state", ValueKind.TEXT),
        FeatureDefinition("room_temperature", ValueKind.NUMBER, "celsius"),
        FeatureDefinition("water_temperature", ValueKind.NUMBER, "celsius"),
        FeatureDefinition(
            "domestic_hot_water_temperature", ValueKind.NUMBER, "celsius"
        ),
        FeatureDefinition("puffer_temperature", ValueKind.NUMBER, "celsius"),
        FeatureDefinition("wifi_probe_temperature", ValueKind.NUMBER, "celsius"),
        FeatureDefinition("current_mode", ValueKind.TEXT),
        FeatureDefinition("power_level", ValueKind.INTEGER),
        FeatureDefinition("exhaust_temperature", ValueKind.NUMBER, "celsius"),
        FeatureDefinition("board_temperature", ValueKind.NUMBER, "celsius"),
        FeatureDefinition("exhaust_fan_speed", ValueKind.NUMBER, "rpm"),
        FeatureDefinition("transport_screw_speed", ValueKind.NUMBER, "rpm"),
        FeatureDefinition("exhaust_fan_speed_target", ValueKind.NUMBER, "rpm"),
        FeatureDefinition("transport_screw_speed_target", ValueKind.NUMBER, "rpm"),
        FeatureDefinition("active_actual", ValueKind.NUMBER),
        FeatureDefinition("active_setpoint", ValueKind.NUMBER),
        FeatureDefinition("next_maintenance", ValueKind.NUMBER, "hours"),
        FeatureDefinition("ignition_count", ValueKind.INTEGER),
        FeatureDefinition("total_operating_time", ValueKind.NUMBER, "hours"),
        *(
            FeatureDefinition(
                f"operating_time_power_{power}", ValueKind.NUMBER, "hours"
            )
            for power in range(1, 6)
        ),
    )
}

FEATURES = {
    **SCALAR_FEATURES,
    **{
        definition.key: definition
        for definition in (
            ROOM_SETPOINT_1,
            ROOM_SETPOINT_2,
            ROOM_SETPOINT_3,
            STOVE_POWER,
            OPERATING_MODE,
            CLOCK,
            ALARM_RESET,
            ROOM_CLIMATE,
            BOARD_UPDATE,
            PANEL_UPDATE,
            FeatureDefinition("clock_sync", ValueKind.DATETIME),
            FeatureDefinition("heating_water_setpoint", ValueKind.NUMBER, "celsius"),
            FeatureDefinition(
                "domestic_hot_water_setpoint", ValueKind.NUMBER, "celsius"
            ),
            FeatureDefinition("buffer_setpoint", ValueKind.NUMBER, "celsius"),
            *(
                FeatureDefinition(f"room_fan_{number}", ValueKind.INTEGER)
                for number in range(1, 4)
            ),
        )
    },
}
