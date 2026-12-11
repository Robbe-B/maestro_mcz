"""Resolve the stove calendar once and encode Cloud clock commands."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, tzinfo
from typing import TYPE_CHECKING

from ...features.types import ClockCapabilities, ClockField
from ..binding_types import CloudClockBinding
from ..model_value_reader import get_response_value
from ..requests.activate_program import ProgramCommand
from ..responses.model import SensorConfiguration

if TYPE_CHECKING:
    from ..stove import CloudStove


class CloudClock:
    """Keep calendar fields and partial clock commands out of HA entities."""

    def __init__(
        self,
        stove: CloudStove,
        binding: CloudClockBinding,
        command: SensorConfiguration,
        timezone: Callable[[], tzinfo],
        capabilities: ClockCapabilities,
    ) -> None:
        self._stove = stove
        self.definition = binding.feature
        self._binding = binding
        self._command = command
        self._timezone = timezone
        self._fields: dict[ClockField, SensorConfiguration] = {}
        group = binding.sensor_set_config_name
        if group is None:
            return
        for field in capabilities.fields:
            suffix = "am_pm" if field == "afternoon" else field
            name = getattr(binding, f"sensor_set_name_{suffix}")
            if name is None:
                continue
            control = stove.find_control(group, name)
            if control is not None:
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

    def _read(self, field: ClockField) -> int | None:
        if field not in self._fields:
            return None
        suffix = "am_pm" if field == "afternoon" else field
        name = getattr(self._binding, f"sensor_get_name_{suffix}")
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
        value = self._read("afternoon")
        assert value is None or isinstance(value, bool)
        return value

    @property
    def value(self) -> datetime | None:
        fields: tuple[ClockField, ...] = (
            "year",
            "month",
            "day",
            "hour",
            "minute",
            "second",
        )
        year, month, day, hour, minute, second = (self._read(field) for field in fields)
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
            "afternoon": self.afternoon,
        }
        commands = [
            ProgramCommand(control.configuration.sensor_id, values[field])
            for field, control in self._fields.items()
        ]
        await self._stove.activateProgramMultipleCommands(
            self._command.configuration_id, commands
        )
