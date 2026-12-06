"""Ordered implemented BLE readings; mappings are assembled beside their Cloud peers."""

from ..feature_mappings import (
    ALARM_BLE,
    CURRENT_MODE_BLE,
    CURRENT_STATE_BLE,
    ROOM_TEMPERATURE_BLE,
)

SENSOR_READINGS = (ROOM_TEMPERATURE_BLE, CURRENT_MODE_BLE, CURRENT_STATE_BLE)
BINARY_READINGS = (ALARM_BLE,)
