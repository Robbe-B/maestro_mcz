"""Typed BLE register mappings and implemented word decoders."""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from ..features.climate import HeatingActivity
from ..features.errors import FeatureUnavailable
from ..features.types import FeatureDefinition, FeatureValue

_LOGGER = logging.getLogger(__name__)
_WARNED_MODE_CODES: set[int] = set()
_WARNED_STATE_CODES: set[tuple[int, int, int]] = set()
_WARNED_INFORMATION: set[str] = set()
_OPERATING_MODES = {0: "manual", 1: "auto", 2: "overnight", 3: "comfort", 4: "turbo"}
_TONES = {0: "silent", 1: "normal", 2: "high"}
_ALARM_CODES = frozenset(
    (1, 2, 3, 4, 5, 7, 8, 9, 11, 12, 13, 14, 17, 18, 19, 20, 21, 22, 23, 24, 99)
)


class BleRegisterWrite(Protocol):
    """Admit an owned word command before checking its observation-dependent permission."""

    async def __call__(
        self,
        address: int,
        value: int | Callable[[], int],
        *,
        validate: Callable[[], None] | None = None,
    ) -> None: ...


class BleRegisterWriteMultiple(Protocol):
    """Submit one contiguous, acknowledged command under the existing ownership lock."""

    async def __call__(
        self,
        address: int,
        values: tuple[int, ...] | Callable[[], tuple[int, ...]],
        *,
        validate: Callable[[], None] | None = None,
    ) -> None: ...


class BleRegisterWriteSequence(Protocol):
    """Prepare a state-dependent word sequence only after lifecycle admission."""

    async def __call__(
        self,
        commands: tuple[tuple[int, int], ...]
        | Callable[[], tuple[tuple[int, int], ...]],
        *,
        validate: Callable[[], None] | None = None,
    ) -> None: ...


@dataclass(frozen=True, kw_only=True)
class BleActionBinding:
    """Map an explicit action to one confirmed word command, without a reading."""

    feature: FeatureDefinition
    write_address: int
    value: int
    presentation_key: str
    identity_suffix: str | None = None


@dataclass(frozen=True, kw_only=True)
class BleReadingBinding[T]:
    """Map a semantic feature to an exact word span and decoder, without polling.

    Keyword-only arguments keep feature, address and count explicit, avoiding
    positional mix-ups. One typed decoder binding serves numeric, text and boolean
    readings because each decoder owns the complete register interpretation.
    ``feature`` is the shared meaning; ``presentation_key`` selects consumer metadata
    and ``identity_suffix`` preserves instance identity, not register selection.
    ``enabled_by`` requires an independently fresh, true cached observation; it
    never schedules another read or grants a write.
    ``offset_by`` selects a record's word offset using another captured binding;
    both captures are required, without manufacturing a contiguous register span.
    """

    feature: FeatureDefinition
    address: int
    word_count: int
    decode: Callable[[tuple[int, ...]], T | None]
    presentation_key: str
    identity_suffix: str | None = None
    requires_supported_declaration: bool = False
    enabled_by: "BleReadingBinding[bool] | None" = None
    offset_by: "BleReadingBinding[int] | None" = None

    def __post_init__(self) -> None:
        if self.word_count < 1:
            raise ValueError("BLE reading word count must be positive")


@dataclass(frozen=True, kw_only=True)
class BleSettingBinding[T](BleReadingBinding[T]):
    """Pair a typed observation with its independently confirmed word-write address."""

    write_address: int
    encode: Callable[[T], int]


@dataclass(frozen=True, kw_only=True)
class BleWaterHeaterBinding(BleSettingBinding[float]):
    """Pair a water target with its independent probe, installation and shared power."""

    temperature: BleReadingBinding[FeatureValue]
    power: BleReadingBinding[tuple[bool, HeatingActivity]]
    installation_address: int
    maximum_temperature: BleReadingBinding[float] | None = None


@dataclass(frozen=True, kw_only=True)
class BleClockBinding(BleReadingBinding[datetime]):
    """A packed calendar and its metadata, committed by one contiguous command."""

    weekday: BleReadingBinding[int]
    afternoon: BleReadingBinding[bool]
    write_address: int
    encode: Callable[[datetime, bool], tuple[int, ...]]


def decode_calendar(words: tuple[int, ...]) -> datetime | None:
    """Decode civil time without inventing a timezone or replacing invalid dates."""
    try:
        return datetime(
            words[1],
            words[0] >> 8,
            words[0] & 0xFF,
            words[2] & 0xFF,
            words[2] >> 8,
            words[3] & 0xFF,
        )
    except ValueError:
        return None


def decode_weekday(words: tuple[int, ...]) -> int | None:
    value = words[0] >> 8
    return value if value < 7 else None


def decode_clock_format(words: tuple[int, ...]) -> bool | None:
    value = words[0] & 0xFF
    return bool(value) if value in (0, 1) else None


def encode_calendar(value: datetime, afternoon: bool) -> tuple[int, ...]:
    """Commit only 900..904, preserving format and including the calendar-set flag.

    The RTC represents years as two decimal digits relative to 2000. Reject dates
    outside that interval before its conversion can alias a different century.
    Weekday is Monday zero, like the calendar's computed readback.
    """
    if not 2000 <= value.year <= 2099:
        raise FeatureUnavailable("The BLE clock supports years 2000 through 2099")
    return (
        value.day | value.month << 8,
        value.year,
        value.hour | value.minute << 8,
        value.second | value.weekday() << 8,
        int(afternoon) | 1 << 8,
    )


@dataclass(frozen=True, kw_only=True)
class BleFanBinding(BleReadingBinding[str | int]):
    """A requested fan level, its mode and observed global Silent state."""

    mode: BleReadingBinding[FeatureValue]
    silent: BleReadingBinding[bool]
    encode: Callable[[str | int], tuple[tuple[int, int], ...]]


@dataclass(frozen=True, kw_only=True)
class BleClimateBinding(BleReadingBinding[float]):
    """Pair installation temperature with the composite's independent commands."""

    power: BleReadingBinding[tuple[bool, HeatingActivity]]
    power_address: int
    mode: BleSettingBinding[str]
    targets: tuple[BleSettingBinding[float], ...]


def decode_heating_state(words: tuple[int, ...]) -> tuple[bool, HeatingActivity] | None:
    """Use normal heating phases, never service/alarm categories, as power evidence."""
    phase = words[0] & 0xFF
    state = words[2] & 0xFF
    if state in (0, 1, 3) and phase in (3, 4):
        return False, HeatingActivity.IDLE
    if state == 1 and phase == 0:
        return False, HeatingActivity.OFF
    if state == 2:
        return True, HeatingActivity.IDLE
    if state in (0, 3) and phase == 1:
        return True, HeatingActivity.PREHEATING
    if state == 3 or state == 0 and phase == 2:
        return True, HeatingActivity.HEATING
    decode_current_state(words)
    return None


def encode_temperature(value: float) -> int:
    """Encode signed tenths, truncating toward zero like the native command codec."""
    word = int(value * 10)
    if not -0x8000 <= word <= 0x7FFF:
        raise FeatureUnavailable("The temperature does not fit a signed BLE word")
    return word & 0xFFFF


def encode_signed_tenths(value: float) -> int:
    """Reject precision loss instead of silently changing a requested setting."""
    if not -3276.8 <= value <= 3276.7:
        raise FeatureUnavailable("The setting does not fit a signed BLE word")
    word = round(value * 10)
    if word / 10 != value:
        raise FeatureUnavailable("The setting must fit a signed BLE word in tenths")
    return word & 0xFFFF


def decode_tones(words: tuple[int, ...]) -> str | None:
    """Keep tone choices distinct from the unrelated global Silent fan mode."""
    return _TONES.get(words[0])


def encode_tones(value: str) -> int:
    """Encode the existing canonical tone choice as one unscaled word."""
    word = next((word for word, tone in _TONES.items() if tone == value), None)
    if word is None:
        raise FeatureUnavailable("The declared tone has no implemented BLE command")
    return word


def encode_operating_mode(value: str) -> int:
    """Encode the established mode names independently of Cloud model wire aliases."""
    word = next(
        (word for word, mode in _OPERATING_MODES.items() if mode == value), None
    )
    if word is None:
        raise FeatureUnavailable("The declared preset has no implemented BLE command")
    return word


def decode_fan_level(words: tuple[int, ...]) -> str | int:
    """Automatic requested ventilation is level six, not an actual equipment speed."""
    return "auto" if words[0] == 6 else words[0]


def decode_silent_enabled(words: tuple[int, ...]) -> bool:
    """Observe active Silent in the low flags word, not the requested setting."""
    return bool(words[0] & (1 << 5))


def encode_fan_command(
    silent_address: int, fan_address: int, value: str | int
) -> tuple[tuple[int, int], ...]:
    """Silent is global; ordinary levels clear it before the selected fan command.

    These are separate acknowledged function-06 writes in register order. Silent
    never encodes the Cloud model's -1 alias into an unsigned fan register.
    """
    if value == "silent":
        return ((silent_address, 1),)
    word = 6 if value == "auto" else value
    if type(word) is not int or not 0 <= word <= 0xFFFF:
        raise FeatureUnavailable("The fan command must encode an unsigned BLE word")
    return ((silent_address, 0), (fan_address, word))


def decode_power_level(words: tuple[int, ...]) -> str:
    """Keep the unscaled requested level as the existing dropdown's string value."""
    return str(words[0])


def encode_power_level(value: str) -> int:
    """Encode an unscaled requested power level, never truncate a protocol word."""
    if not value.isascii() or not value.isdecimal():
        raise FeatureUnavailable("The power level must be a whole unsigned number")
    encoded = int(value)
    if not 0 <= encoded <= 0xFFFF:
        raise FeatureUnavailable("The declared power level does not fit a BLE word")
    return encoded


def encode_boolean(value: bool) -> int:
    """Only boolean enable commands may become a 0/1 word."""
    if not isinstance(value, bool):
        raise FeatureUnavailable("The enable command must be a boolean")
    return int(value)


def decode_boolean_word(words: tuple[int, ...]) -> bool:
    """Decode whole-word enable state, preserving a valid disabled zero."""
    return words[0] != 0


def decode_timer_enabled(words: tuple[int, ...]) -> bool:
    """Read schedule enable, not a currently active heating interval."""
    return bool(words[0] & (1 << 6))


def decode_signed_word(words: tuple[int, ...]) -> int:
    """Decode an unscaled signed 16-bit register word."""
    word = words[0]
    return word - 0x10000 if word & 0x8000 else word


def decode_signed_tenths(words: tuple[int, ...]) -> float:
    """Decode a signed 16-bit word in tenths of its declared unit."""
    return decode_signed_word(words) / 10


def decode_water_temperature(words: tuple[int, ...]) -> float | None:
    """Do not turn an absent water probe's all-ones word into minus 0.1 degrees."""
    return None if words[0] == 0xFFFF else decode_signed_tenths(words)


def decode_binary_word(words: tuple[int, ...]) -> bool | None:
    """Accept only an explicitly encoded off/on state, not arbitrary nonzero words."""
    return bool(words[0]) if words[0] in (0, 1) else None


def decode_pellet_level_low(words: tuple[int, ...]) -> bool:
    """The hopper input is active-high for enough pellets, not for the warning."""
    return not bool(words[0] & (1 << 7))


def decode_unsigned_word(words: tuple[int, ...]) -> int:
    """Decode an unscaled unsigned register word."""
    return words[0]


def decode_actual_power_level(words: tuple[int, ...]) -> int:
    """Read the active power byte without including the low-byte alarm type."""
    return words[0] >> 8


def encode_unsigned_word(value: float) -> int:
    """Preserve whole unscaled values without truncation or word overflow."""
    if (
        type(value) not in (int, float)
        or not 0 <= value <= 0xFFFF
        or int(value) != value
    ):
        raise FeatureUnavailable("The setting must fit a whole unsigned BLE word")
    return int(value)


def decode_text(words: tuple[int, ...]) -> str | None:
    """Read low-byte-first, NUL-terminated text without trimming version characters."""
    raw = b"".join(word.to_bytes(2, "little") for word in words).split(b"\0", 1)[0]
    if not raw:
        return None
    try:
        text = raw.decode("ascii")
    except UnicodeDecodeError:
        text = ""
    if not text or not all(character.isprintable() for character in text):
        if "invalid_text" not in _WARNED_INFORMATION:
            _WARNED_INFORMATION.add("invalid_text")
            _LOGGER.warning(
                "Invalid BLE information text; the affected diagnostic is unavailable"
            )
        return None
    return text if text.strip() else None


def decode_motherboard_firmware(words: tuple[int, ...]) -> str | None:
    """Match the reported application-name/version format, preserving the complete version."""
    name = decode_text(words[:8])
    version = decode_text(words[8:])
    if version is None:
        return None
    return f"{name}.{version}" if name is not None else version


def decode_database_name(words: tuple[int, ...]) -> str | None:
    """Expose a reported name, not an untranslated numeric database identifier."""
    name = decode_text(words)
    return name if name is not None and not name.strip().isdecimal() else None


def decode_unsigned_dword(words: tuple[int, ...]) -> int:
    """Decode two unsigned words with the low word first."""
    return words[0] | words[1] << 16


def decode_operating_hours(words: tuple[int, ...]) -> int:
    """Convert lifetime minutes to the reported whole-hour total, retaining zero."""
    return decode_unsigned_dword(words) // 60


def decode_service_hours(words: tuple[int, ...]) -> int:
    """Convert signed remaining minutes to hours, truncating toward zero.

    Negative hours mean overdue maintenance. Integer floor division would make
    partial overdue hours disagree with the reported whole-hour countdown.
    """
    value = decode_unsigned_dword(words)
    minutes = value - 0x100000000 if value & 0x80000000 else value
    return int(minutes / 60)


def decode_current_mode(words: tuple[int, ...]) -> str | None:
    """Decode the unsigned mode word; unrecognized codes are not valid readings."""
    word = words[0]
    mode = _OPERATING_MODES.get(word)
    if mode is None and word not in _WARNED_MODE_CODES:
        _WARNED_MODE_CODES.add(word)
        _LOGGER.warning(
            "Unknown BLE current mode code %s at word 814; current mode is unavailable",
            word,
        )
    return mode


def decode_alarm(words: tuple[int, ...]) -> bool:
    """Read the alarm state without confusing the adjacent high byte with it."""
    return words[0] & 0xFF == 4


def decode_alarm_history_offset(words: tuple[int, ...]) -> int | None:
    """Select the newest insertion in the 100-slot ring, not the greatest timestamp."""
    count, next_slot = words[0] & 0xFF, words[0] >> 8
    if count > 100 or next_slot >= 100 or (count < 100 and next_slot != count):
        key = f"alarm-history-header-{words[0]}"
        if key not in _WARNED_INFORMATION:
            _WARNED_INFORMATION.add(key)
            _LOGGER.warning(
                "Unsupported BLE alarm-history header; last alarm is unavailable"
            )
        return None
    return 4 * ((next_slot - 1) % 100) if count else None


def decode_stored_alarm(words: tuple[int, ...]) -> str | None:
    """Keep historical code 100 without extending Current state's translated vocabulary."""
    code = words[2]
    if decode_unsigned_dword(words[:2]) == 0:
        return None
    if code not in _ALARM_CODES and code != 100:
        key = f"stored-alarm-{code}"
        if key not in _WARNED_INFORMATION:
            _WARNED_INFORMATION.add(key)
            _LOGGER.warning(
                "Unsupported BLE stored alarm code %s; last alarm is unavailable", code
            )
        return None
    return f"A{code:02d}"


def decode_current_state(words: tuple[int, ...]) -> str | None:
    """Decode state without promoting separate shutdown display detail into its value."""
    phase_word = words[0]
    phase = phase_word & 0xFF
    subphase = phase_word >> 8
    stove_state = words[2] & 0xFF
    alarm_code = words[3] & 0xFF
    state: str | None
    if phase == 4:
        state = "cooling-down"
    elif stove_state == 4:
        state = f"alarm-a{alarm_code:02d}" if alarm_code in _ALARM_CODES else None
    elif stove_state in (0, 3) and phase == 1:
        state = {
            0: "check",
            1: "cleaning",
            2: "loading",
            3: "start-1",
            4: "start-2",
            5: "stabilization",
            6: "anti-condensation",
        }.get(subphase, "turning-on")
    elif stove_state in (0, 1, 3) and phase == 3:
        state = "turning-off"
    elif stove_state in (0, 3) and phase == 2:
        state = "on"
    else:
        state = {
            0: "power-on",
            1: "off",
            2: "standby",
            3: "working",
            5: "cold-test",
            6: "feed-screw-loading",
        }.get(stove_state)
    codes = (phase_word, stove_state, alarm_code)
    if state is None and codes not in _WARNED_STATE_CODES:
        _WARNED_STATE_CODES.add(codes)
        _LOGGER.warning(
            "Unmapped BLE current state: phase %s, subphase %s, stove state %s, alarm code %s; "
            "current state is unavailable",
            phase,
            subphase,
            codes[1],
            alarm_code,
        )
    return state
