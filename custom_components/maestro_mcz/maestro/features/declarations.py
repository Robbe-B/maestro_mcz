"""Feature declarations with separate typed mappings for each implemented transport.

Only ambient temperature is consolidated here. Other features retain their
existing Cloud declarations; a missing transport mapping can be expressed as None.
"""

from dataclasses import dataclass

from ..ble.binding_types import BleReadingBinding, decode_signed_tenths
from ..cloud.binding_types import (
    CloudResponseSource,
    CloudSensorReadingBinding,
    StoveGeneration,
)
from .definitions import ROOM_TEMPERATURE as ROOM_TEMPERATURE_DEFINITION
from .types import FeatureDefinition, FeatureValue


@dataclass(frozen=True)
class FeatureDeclaration:
    """Keep semantic meaning and distinct transport mappings together, without I/O."""

    definition: FeatureDefinition
    cloud: CloudSensorReadingBinding | None
    ble: BleReadingBinding[FeatureValue] | None
    presentation_key: str
    identity_suffix: str | None = None
    ble_limitations: str | None = None


ROOM_TEMPERATURE = FeatureDeclaration(
    definition=ROOM_TEMPERATURE_DEFINITION,
    cloud=CloudSensorReadingBinding(
        feature=ROOM_TEMPERATURE_DEFINITION,
        binding_id="room_temperature",
        sensor_get_name="temp_amb_install",
        value_response_source={
            StoveGeneration.M1: CloudResponseSource.STATUS,
            StoveGeneration.M2_PLUS: CloudResponseSource.STATE,
        },
    ),
    ble=BleReadingBinding(ROOM_TEMPERATURE_DEFINITION, 806, decode_signed_tenths),
    presentation_key="room_temperature",
    ble_limitations="Standalone room word 806, signed 16-bit / 10. Firmware sentinel/source validity unverified; not a thermostat probe.",
)

READING_DECLARATIONS = (ROOM_TEMPERATURE,)
