"""Shared feature values, readings, settings and commands."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from math import isfinite
from typing import ClassVar, Literal, Protocol

from .errors import FeatureUnavailable

type FeatureValue = bool | int | float | str


class ValueKind(StrEnum):
    """Semantic scalar and composite kinds, not transport encodings."""

    BOOLEAN = "boolean"
    INTEGER = "integer"
    NUMBER = "number"
    TEXT = "text"
    DATETIME = "datetime"
    COMPOSITE = "composite"


@dataclass(frozen=True)
class FeatureDefinition:
    """A feature's stable key, value type and unit across transports."""

    key: str
    value_kind: ValueKind
    unit: str | None = None


class Reading[T](Protocol):
    """A cached observation, not permission to change the stove.

    ``supported`` reflects the source's model/installation requirement.
    ``available`` adds its observation and connection policy. Some sources keep
    a cached ``value`` while unavailable; consumers must not infer freshness
    or command permission from that value alone.
    """

    @property
    def definition(self) -> FeatureDefinition: ...

    @property
    def supported(self) -> bool: ...

    @property
    def available(self) -> bool: ...

    @property
    def value(self) -> T | None: ...


@dataclass(frozen=True)
class CachedReading[T]:
    """Adapt already-owned cached state without fetching data or owning a transport."""

    definition: FeatureDefinition
    read: Callable[[], T | None]
    is_available: Callable[[], bool]
    read_raw_text: Callable[[], str | None] | None = field(default=None, kw_only=True)
    supported: ClassVar[bool] = True

    @property
    def available(self) -> bool:
        return self.is_available()

    @property
    def value(self) -> T | None:
        return self.read()

    @property
    def raw_text(self) -> str | None:
        if self.read_raw_text is not None:
            return self.read_raw_text()
        value = self.value
        return value if isinstance(value, str) else None


class Setting[T](Reading[T], Protocol):
    """A reading with a separately evaluated command path.

    ``writable`` describes current readiness, not a reservation to execute.
    Request validation and transport admission remain execution responsibilities;
    observing a value never grants a write.
    """

    @property
    def writable(self) -> bool: ...

    async def set_value(self, value: T) -> None: ...


@dataclass(frozen=True)
class CachedSetting[T](CachedReading[T]):
    """Adapt cached observations and an explicitly supplied command operation."""

    can_write: Callable[[], bool]
    write: Callable[[T], Awaitable[None]]

    @property
    def writable(self) -> bool:
        return self.can_write()

    async def set_value(self, value: T) -> None:
        await self.write(value)


class SensorReading(Reading[FeatureValue], Protocol):
    """A sensor value with optional original text for diagnostics."""

    @property
    def raw_text(self) -> str | None: ...


class Action(Protocol):
    """An explicitly supported action, without transport addressing."""

    @property
    def definition(self) -> FeatureDefinition: ...

    @property
    def supported(self) -> bool: ...

    @property
    def available(self) -> bool: ...

    async def invoke(self) -> None: ...


@dataclass(frozen=True)
class NumericRange:
    """Finite ordered model limits and whether commands require whole numbers."""

    minimum: float
    maximum: float
    integer: bool = False


def validate_numeric_value(value: float, bounds: NumericRange | None) -> NumericRange:
    """Validate a request against declared limits, without deciding permission or freshness."""
    if bounds is None:
        raise FeatureUnavailable("The model does not declare valid numeric limits")
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or (isinstance(value, float) and not isfinite(value))
        or not bounds.minimum <= value <= bounds.maximum
        or (bounds.integer and value != int(value))
    ):
        raise FeatureUnavailable("The value must satisfy the declared numeric limits")
    return bounds


class NumericSetting(Setting[float], Protocol):
    """A numeric setting with model-supplied bounds."""

    @property
    def bounds(self) -> NumericRange | None: ...


@dataclass(frozen=True)
class CachedNumericSetting(CachedSetting[float]):
    """Retain a numeric operation while its prepared source updates declared limits."""

    read_bounds: Callable[[], NumericRange | None]

    @property
    def bounds(self) -> NumericRange | None:
        return self.read_bounds()


class ChoiceSetting(Setting[str], Protocol):
    """An option setting expressed in stable semantic values."""

    @property
    def options(self) -> tuple[str, ...]: ...


def validate_choice_value(value: str, options: tuple[str, ...]) -> None:
    """Use canonical declared choices, never a transport's encoded aliases."""
    if not options:
        raise FeatureUnavailable("The model does not declare usable options")
    if value not in options:
        raise FeatureUnavailable("The model does not declare this option")


@dataclass(frozen=True)
class CachedChoiceSetting(CachedSetting[str]):
    """Retain a choice operation while its prepared source updates model options."""

    read_options: Callable[[], tuple[str, ...]]

    @property
    def options(self) -> tuple[str, ...]:
        return self.read_options()


class Clock(Setting[datetime], Protocol):
    """A stove calendar, with caller-selected local timezone on writes."""

    @property
    def weekday(self) -> int | None: ...

    @property
    def afternoon(self) -> bool | None: ...


type ClockField = Literal[
    "weekday", "year", "month", "day", "hour", "minute", "second", "afternoon"
]


@dataclass(frozen=True)
class ClockCapabilities:
    """Advertised calendar components, independent of their command addresses."""

    fields: tuple[ClockField, ...]


@dataclass(frozen=True)
class CachedClock(CachedSetting[datetime]):
    """Keep clock metadata alongside the selected cached calendar."""

    read_weekday: Callable[[], int | None]
    read_afternoon: Callable[[], bool | None]

    @property
    def weekday(self) -> int | None:
        return self.read_weekday()

    @property
    def afternoon(self) -> bool | None:
        return self.read_afternoon()
