"""BLE register mappings and ordered implemented readings for shared features."""

from dataclasses import replace
from functools import partial

from ..features.definitions import (
    FEATURES,
    OPERATING_MODE,
    ROOM_CLIMATE,
    ROOM_SETPOINT_1,
    ROOM_SETPOINT_2,
    ROOM_SETPOINT_3,
    STOVE_POWER,
)
from ..features.types import FeatureValue
from .binding_types import (
    BleClimateBinding,
    BleClockBinding,
    BleFanBinding,
    BleReadingBinding,
    BleSettingBinding,
    decode_alarm,
    decode_boolean_word,
    decode_calendar,
    decode_clock_format,
    decode_current_mode,
    decode_current_state,
    decode_database_name,
    decode_fan_level,
    decode_heating_state,
    decode_motherboard_firmware,
    decode_operating_hours,
    decode_power_level,
    decode_service_hours,
    decode_signed_tenths,
    decode_silent_enabled,
    decode_text,
    decode_timer_enabled,
    decode_tones,
    decode_unsigned_dword,
    decode_unsigned_word,
    decode_weekday,
    encode_boolean,
    encode_calendar,
    encode_fan_command,
    encode_operating_mode,
    encode_power_level,
    encode_signed_tenths,
    encode_temperature,
    encode_tones,
    encode_unsigned_word,
)

CLOCK = BleClockBinding(
    feature=FEATURES["clock"],
    address=900,
    word_count=5,
    decode=decode_calendar,
    weekday=BleReadingBinding(
        feature=FEATURES["clock"],
        address=903,
        word_count=1,
        decode=decode_weekday,
        presentation_key="clock",
    ),
    afternoon=BleReadingBinding(
        feature=FEATURES["clock"],
        address=904,
        word_count=1,
        decode=decode_clock_format,
        presentation_key="clock",
    ),
    write_address=900,
    encode=encode_calendar,
    presentation_key="clock",
)
CLOCK_SYNC = replace(
    CLOCK, feature=FEATURES["clock_sync"], presentation_key="clock_sync"
)

CHOICE_SETTINGS = (
    BleSettingBinding[str](
        feature=FEATURES["manual_power"],
        address=1003,
        word_count=1,
        decode=decode_power_level,
        write_address=1003,
        encode=encode_power_level,
        presentation_key="manual_power",
    ),
    BleSettingBinding[str](
        feature=FEATURES["tones"],
        address=1010,
        word_count=1,
        decode=decode_tones,
        write_address=1010,
        encode=encode_tones,
        presentation_key="tones",
    ),
)

NUMERIC_SETTINGS = tuple(
    BleSettingBinding(
        feature=FEATURES[key],
        address=address,
        word_count=1,
        decode=decode_signed_tenths,
        write_address=address,
        encode=encode_signed_tenths,
        presentation_key=key,
    )
    for key, address in (
        ("ambient_negative_hysteresis", 1011),
        ("ambient_positive_hysteresis", 1012),
        ("start_stop_negative_hysteresis", 1013),
        ("start_stop_positive_hysteresis", 1014),
        ("circulation_pump_minimum_temperature", 1027),
        ("heating_water_negative_hysteresis", 1028),
        ("heating_water_positive_hysteresis", 1029),
        ("domestic_hot_water_negative_hysteresis", 1032),
        ("domestic_hot_water_positive_hysteresis", 1033),
        ("buffer_negative_hysteresis", 1040),
        ("buffer_positive_hysteresis", 1041),
    )
) + tuple(
    BleSettingBinding[float](
        feature=FEATURES[key],
        address=address,
        word_count=1,
        decode=decode_unsigned_word,
        write_address=address,
        encode=encode_unsigned_word,
        presentation_key=key,
    )
    for key, address in (
        ("ignition_delay", 1789),
        ("shutdown_delay", 1790),
    )
)

BOOLEAN_SETTINGS = (
    BleSettingBinding[bool](
        feature=FEATURES["start_stop"],
        address=1022,
        word_count=1,
        decode=decode_boolean_word,
        write_address=1022,
        encode=encode_boolean,
        presentation_key="start_stop",
    ),
    BleSettingBinding[bool](
        feature=FEATURES["timer"],
        address=818,
        word_count=2,
        decode=decode_timer_enabled,
        write_address=2766,
        encode=encode_boolean,
        presentation_key="timer",
    ),
)

ROOM_TEMPERATURE: BleReadingBinding[FeatureValue] = BleReadingBinding(
    feature=FEATURES["room_temperature"],
    address=806,
    word_count=1,
    decode=decode_signed_tenths,
    presentation_key="room_temperature",
)
CURRENT_MODE: BleReadingBinding[FeatureValue] = BleReadingBinding(
    feature=FEATURES["current_mode"],
    address=814,
    word_count=1,
    decode=decode_current_mode,
    presentation_key="current_mode",
)
CLIMATES = (
    BleClimateBinding(
        feature=ROOM_CLIMATE,
        address=806,
        word_count=1,
        decode=decode_signed_tenths,
        presentation_key="main_climate",
        identity_suffix="climate",
        power=BleReadingBinding(
            feature=STOVE_POWER,
            address=800,
            word_count=4,
            decode=decode_heating_state,
            presentation_key="main_climate",
        ),
        power_address=906,
        mode=BleSettingBinding(
            feature=OPERATING_MODE,
            address=814,
            word_count=1,
            decode=decode_current_mode,
            presentation_key="main_climate",
            write_address=1001,
            encode=encode_operating_mode,
        ),
        targets=tuple(
            BleSettingBinding(
                feature=definition,
                address=address,
                word_count=1,
                decode=decode_signed_tenths,
                presentation_key="main_climate",
                write_address=address,
                encode=encode_temperature,
            )
            for definition, address in (
                (ROOM_SETPOINT_1, 1015),
                (ROOM_SETPOINT_2, 1016),
                (ROOM_SETPOINT_3, 1017),
            )
        ),
    ),
)
FANS = tuple(
    BleFanBinding(
        feature=FEATURES[f"room_fan_{number}"],
        address=address,
        word_count=1,
        decode=decode_fan_level,
        presentation_key=f"room_fan_{number}",
        mode=CURRENT_MODE,
        silent=BleReadingBinding(
            feature=FEATURES[f"room_fan_{number}"],
            address=818,
            word_count=2,
            decode=decode_silent_enabled,
            presentation_key=f"room_fan_{number}",
        ),
        encode=partial(encode_fan_command, 1004, address),
    )
    for number, address in enumerate((1018, 1019, 1020), start=1)
)
ALARM = BleReadingBinding(
    feature=FEATURES["alarm"],
    address=802,
    word_count=1,
    decode=decode_alarm,
    presentation_key="alarm",
)
CURRENT_STATE: BleReadingBinding[FeatureValue] = BleReadingBinding(
    feature=FEATURES["current_state"],
    address=800,
    word_count=4,
    decode=decode_current_state,
    presentation_key="current_state",
)
EXHAUST_TEMPERATURE: BleReadingBinding[FeatureValue] = BleReadingBinding(
    feature=FEATURES["exhaust_temperature"],
    address=709,
    word_count=1,
    decode=decode_signed_tenths,
    presentation_key="exhaust_temperature",
)
BOARD_TEMPERATURE: BleReadingBinding[FeatureValue] = BleReadingBinding(
    feature=FEATURES["board_temperature"],
    address=705,
    word_count=1,
    decode=decode_signed_tenths,
    presentation_key="board_temperature",
)
EXHAUST_FAN_SPEED: BleReadingBinding[FeatureValue] = BleReadingBinding(
    feature=FEATURES["exhaust_fan_speed"],
    address=722,
    word_count=1,
    decode=decode_unsigned_word,
    presentation_key="exhaust_fan_speed",
)
TRANSPORT_SCREW_SPEED: BleReadingBinding[FeatureValue] = BleReadingBinding(
    feature=FEATURES["transport_screw_speed"],
    address=719,
    word_count=1,
    decode=decode_unsigned_word,
    presentation_key="transport_screw_speed",
)
NEXT_MAINTENANCE: BleReadingBinding[FeatureValue] = BleReadingBinding(
    feature=FEATURES["next_maintenance"],
    address=846,
    word_count=2,
    decode=decode_service_hours,
    presentation_key="next_maintenance",
)
IGNITION_COUNT: BleReadingBinding[FeatureValue] = BleReadingBinding(
    feature=FEATURES["ignition_count"],
    address=820,
    word_count=2,
    decode=decode_unsigned_dword,
    presentation_key="ignition_count",
)
TOTAL_OPERATING_TIME: BleReadingBinding[FeatureValue] = BleReadingBinding(
    feature=FEATURES["total_operating_time"],
    address=832,
    word_count=2,
    decode=decode_operating_hours,
    presentation_key="total_operating_time",
)

SENSOR_READINGS = (
    ROOM_TEMPERATURE,
    CURRENT_MODE,
    CURRENT_STATE,
    EXHAUST_TEMPERATURE,
    BOARD_TEMPERATURE,
    EXHAUST_FAN_SPEED,
    TRANSPORT_SCREW_SPEED,
    NEXT_MAINTENANCE,
    IGNITION_COUNT,
    TOTAL_OPERATING_TIME,
    *(
        BleReadingBinding[FeatureValue](
            feature=FEATURES[f"operating_time_power_{power}"],
            address=822 + (power - 1) * 2,
            word_count=2,
            decode=decode_operating_hours,
            presentation_key=f"operating_time_power_{power}",
        )
        for power in range(1, 6)
    ),
)
BINARY_READINGS = (ALARM,)

MOTHERBOARD_FIRMWARE: BleReadingBinding[FeatureValue] = BleReadingBinding(
    feature=FEATURES["motherboard_firmware"],
    address=132,
    word_count=16,
    decode=decode_motherboard_firmware,
    presentation_key="motherboard_firmware",
)
ACTIVE_DATABASE: BleReadingBinding[FeatureValue] = BleReadingBinding(
    feature=FEATURES["active_database"],
    address=1991,
    word_count=8,
    decode=decode_database_name,
    presentation_key="active_database",
)
PANEL_FIRMWARE: BleReadingBinding[FeatureValue] = BleReadingBinding(
    feature=FEATURES["panel_firmware"],
    address=190,
    word_count=8,
    decode=decode_text,
    presentation_key="panel_firmware",
)
SYSTEM_INFO_READINGS = (MOTHERBOARD_FIRMWARE, ACTIVE_DATABASE, PANEL_FIRMWARE)
