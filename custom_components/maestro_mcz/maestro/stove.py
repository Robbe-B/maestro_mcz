"""One physical stove and its resolved semantic features."""

from collections.abc import Callable

from .features.climate import ClimateFeature
from .features.fan import Fan
from .features.identity import StoveIdentity
from .features.types import (
    Action,
    ChoiceSetting,
    Clock,
    NumericSetting,
    Reading,
    SensorReading,
    Setting,
)
from .features.water_heater import WaterHeater


class MaestroStove:
    """Keep identity and operations independent of discovery and wire protocols.

    Composition registers working operations after resolving a source's actual
    capabilities. Readings and commands need not use the same implementation.
    No model snapshot alone grants command support.
    """

    def __init__(
        self,
        identity: Callable[[], StoveIdentity],
        connected: Callable[[], bool],
    ) -> None:
        self._identity = identity
        self._connected = connected
        self.readings: dict[str, SensorReading] = {}
        self.binary_readings: dict[str, Reading[bool]] = {}
        self.numeric_settings: dict[str, NumericSetting] = {}
        self.boolean_settings: dict[str, Setting[bool]] = {}
        self.choice_settings: dict[str, ChoiceSetting] = {}
        self.actions: dict[str, Action] = {}
        self.clocks: dict[str, Clock] = {}
        self.climate: ClimateFeature | None = None
        self.fans: dict[str, Fan] = {}
        self.water_heaters: dict[str, WaterHeater] = {}

    @property
    def identity(self) -> StoveIdentity:
        return self._identity()

    @property
    def UniqueCode(self) -> str:
        return self.identity.unique_code

    @property
    def Name(self) -> str:
        return self.identity.name

    @property
    def is_connected(self) -> bool:
        return self._connected()
