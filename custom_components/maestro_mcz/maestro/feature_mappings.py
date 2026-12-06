"""Assemble separate transport mappings beside the same semantic feature.

This module knows the transports; shared feature definitions and operations do not.
Each transport consumes only its own typed bindings.
"""

from .ble.binding_types import (
    BleReadingBinding,
    decode_alarm,
    decode_current_mode,
    decode_current_state,
    decode_signed_tenths,
)
from .cloud.binding_types import (
    CURRENT_STATE_ALIASES,
    CloudBinaryReadingBinding,
    CloudResponseSource,
    CloudSensorReadingBinding,
    StoveGeneration,
)
from .features.definitions import FEATURES, ROOM_TEMPERATURE
from .features.types import FeatureValue

ROOM_TEMPERATURE_CLOUD = CloudSensorReadingBinding(
    feature=ROOM_TEMPERATURE,
    binding_id="room_temperature",
    sensor_get_name="temp_amb_install",
    value_response_source={
        StoveGeneration.M1: CloudResponseSource.STATUS,
        StoveGeneration.M2_PLUS: CloudResponseSource.STATE,
    },
)
ROOM_TEMPERATURE_BLE: BleReadingBinding[FeatureValue] = BleReadingBinding(
    ROOM_TEMPERATURE,
    address=806,
    word_count=1,
    decode=decode_signed_tenths,
    presentation_key="room_temperature",
    limitations="Standalone room word 806, signed 16-bit / 10. Firmware sentinel/source validity unverified; not a thermostat probe.",
)

CURRENT_MODE_CLOUD = CloudSensorReadingBinding(
    feature=FEATURES["current_mode"],
    binding_id="current_mode",
    sensor_get_name="mode",
    api_value_renames={"dynamic": "auto", "power": "turbo"},
)
CURRENT_MODE_BLE: BleReadingBinding[FeatureValue] = BleReadingBinding(
    FEATURES["current_mode"],
    address=814,
    word_count=1,
    decode=decode_current_mode,
    presentation_key="current_mode",
    limitations="Current mode word 814, unsigned 16-bit codes 0-4. Unknown codes are unavailable; an observation does not establish preset or write support.",
)

ALARM_CLOUD = CloudBinaryReadingBinding(
    sensor_get_name="is_in_error", feature=FEATURES["alarm"], binding_id="alarm"
)
ALARM_BLE = BleReadingBinding(
    FEATURES["alarm"],
    address=802,
    word_count=1,
    decode=decode_alarm,
    presentation_key="alarm",
    limitations="Alarm state is the low byte of word 802, code 4. Model and firmware compatibility needs hardware testing.",
)

CURRENT_STATE_CLOUD = CloudSensorReadingBinding(
    sensor_get_name="state",
    api_value_renames=CURRENT_STATE_ALIASES,
    feature=FEATURES["current_state"],
    binding_id="current_state",
)
CURRENT_STATE_BLE: BleReadingBinding[FeatureValue] = BleReadingBinding(
    FEATURES["current_state"],
    address=800,
    word_count=4,
    decode=decode_current_state,
    presentation_key="current_state",
    limitations="Word 802's low-byte category is refined by word 800's low/high phase bytes, including startup subphases and On. Cooling and active A-numbers from word 803's low byte precede normal phase detail; Standby, Cold test and Feed screw loading remain distinct. Unmapped categories or alarm numbers are unavailable. Power levels, hot/cold variants and special cleaning/shutdown labels lack confirmed state-selection rules. Model and firmware compatibility needs hardware testing.",
)
