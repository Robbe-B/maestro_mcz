"""Shared feature values, readings, settings and commands."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import ClassVar, Protocol

type FeatureValue = bool | int | float | str


class ValueKind(StrEnum):
    """Shared value types, not the encodings used in transport messages."""

    BOOLEAN = "boolean"
    INTEGER = "integer"
    NUMBER = "number"
    TEXT = "text"
    DATETIME = "datetime"


@dataclass(frozen=True)
class FeatureDefinition:
    """A feature's stable key, value type and unit across transports."""

    key: str
    value_kind: ValueKind
    unit: str | None = None


class Reading[T](Protocol):
    """A cached reading whose support and live availability are separate."""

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
    supported: ClassVar[bool] = True

    @property
    def available(self) -> bool:
        return self.is_available()

    @property
    def value(self) -> T | None:
        return self.read()

    @property
    def raw_text(self) -> str | None:
        value = self.value
        return value if isinstance(value, str) else None


class Setting[T](Reading[T], Protocol):
    """A reading with independently resolved command support."""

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
    """A supported number range and whether commands require whole numbers."""

    minimum: float
    maximum: float
    integer: bool = False


class NumericSetting(Setting[float], Protocol):
    """A numeric setting with model-supplied bounds."""

    @property
    def bounds(self) -> NumericRange | None: ...


class ChoiceSetting(Setting[str], Protocol):
    """An option setting expressed in stable semantic values."""

    @property
    def options(self) -> tuple[str, ...]: ...


class Clock(Setting[datetime], Protocol):
    """A stove calendar, with caller-selected local timezone on writes."""

    @property
    def weekday(self) -> int | None: ...

    @property
    def afternoon(self) -> bool | None: ...
