"""Home Assistant names, display options and entity identity suffixes."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from homeassistant.components.binary_sensor import BinarySensorDeviceClass
from homeassistant.components.number import NumberDeviceClass, NumberMode
from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass
from homeassistant.const import EntityCategory


@dataclass(frozen=True, kw_only=True)
class StoveEntityDescription:
    """Keep existing registry identity separate from semantic feature identity."""

    identity_suffix: str
    name: str | None
    translation_key: str | None = None
    translation_placeholders: dict[str, str] = field(default_factory=dict)
    enabled_by_default: bool = True
    category: EntityCategory | None = None
    unit: str | None = None
    sensor_device_class: SensorDeviceClass | None = None
    number_device_class: NumberDeviceClass | None = None
    binary_device_class: BinarySensorDeviceClass | None = None
    state_class: SensorStateClass | None = None
    display_precision: int | None = None
    number_mode: NumberMode = NumberMode.AUTO
    step: float | None = None
    raw_text_attribute: str | None = None
    icon: str | None = None
    requires_coordinator_success: bool = True
    sensor_options: tuple[str, ...] | None = None
    state_attributes: Callable[[], Mapping[str, str | int | None]] | None = None
