"""Resolve the stove calendar once and encode Cloud clock commands."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, tzinfo
from typing import TYPE_CHECKING

from .binding_types import CloudClockBinding, ControlValueType
from .model_value_reader import get_response_value
from .requests.activate_program import ProgramCommand
from .responses.model import SensorConfiguration

if TYPE_CHECKING:
    from .stove import CloudStove


class CloudClock:
    """Keep calendar fields and partial clock commands out of HA entities."""

    _FIELDS = ("weekday", "year", "month", "day", "hour", "minute", "second", "am_pm")

    def __init__(
        self,
        stove: CloudStove,
        binding: CloudClockBinding,
        command: SensorConfiguration,
        timezone: Callable[[], tzinfo],
    ) -> None:
        self._stove = stove
        self.definition = binding.feature
        self._binding = binding
        self._command = command
        self._timezone = timezone
        self._fields: dict[str, SensorConfiguration] = {}
        group = binding.sensor_set_config_name
        if group is None:
            return
        for field in self._FIELDS:
            name = getattr(binding, f"sensor_set_name_{field}")
            if name is None:
                continue
            control = stove.find_control(group, name)
            expected_type = (
                ControlValueType.BOOLEAN if field == "am_pm" else ControlValueType.INT
            )
            if (
                control is not None
                and control.configuration.type == expected_type.value
            ):
                self._fields[field] = control

    @property
    def supported(self) -> bool:
        return self._stove.is_feature_supported(self._binding)

    @property
    def available(self) -> bool:
        return self._stove.is_connected and self.supported

    @property
    def writable(self) -> bool:
        return self.supported

    def _read(self, field: str) -> int | None:
        if field not in self._fields:
            return None
        name = getattr(self._binding, f"sensor_get_name_{field}")
        if name is None or not hasattr(self._stove.Status, name):
            return None
        value = get_response_value(
            self._binding,
            self._stove.State,
            self._stove.Status,
            self._stove.model_generation,
            name,
        )
        assert value is None or isinstance(value, int)
        return value

    @property
    def weekday(self) -> int | None:
        return self._read("weekday")

    @property
    def afternoon(self) -> bool | None:
        value = self._read("am_pm")
        assert value is None or isinstance(value, bool)
        return value

    @property
    def value(self) -> datetime | None:
        year, month, day, hour, minute, second = (
            self._read(field)
            for field in ("year", "month", "day", "hour", "minute", "second")
        )
        if not year or not month or not day or hour is None or minute is None:
            return None
        try:
            return datetime(
                year, month, day, hour, minute, second or 0, tzinfo=self._timezone()
            )
        except ValueError:
            # A malformed calendar reading is unknown, not the current HA time.
            return None

    async def set_value(self, value: datetime) -> None:
        """Send only advertised fields, preserving the reported AM/PM convention."""
        self._stove.require_feature_support(self._binding)
        local = value.astimezone(self._timezone())
        values: dict[str, int | bool | None] = {
            "weekday": local.weekday(),
            "year": local.year,
            "month": local.month,
            "day": local.day,
            "hour": local.hour,
            "minute": local.minute,
            "second": local.second,
            "am_pm": self.afternoon,
        }
        commands = [
            ProgramCommand(control.configuration.sensor_id, values[field])
            for field, control in self._fields.items()
        ]
        await self._stove.activateProgramMultipleCommands(
            self._command.configuration_id, commands
        )
