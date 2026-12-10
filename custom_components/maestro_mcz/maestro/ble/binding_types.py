"""Typed BLE register mappings and implemented word decoders."""

import logging
from collections.abc import Callable
from dataclasses import dataclass

from ..features.errors import FeatureUnavailable
from ..features.types import FeatureDefinition

_LOGGER = logging.getLogger(__name__)
_WARNED_MODE_CODES: set[int] = set()
_WARNED_STATE_CODES: set[tuple[int, int, int]] = set()
_WARNED_INFORMATION: set[str] = set()


@dataclass(frozen=True, kw_only=True)
class BleReadingBinding[T]:
    """Map a semantic feature to an exact word span and decoder, without polling.

    Keyword-only arguments keep feature, address and count explicit, avoiding
    positional mix-ups. One typed decoder binding serves numeric, text and boolean
    readings because each decoder owns the complete register interpretation.
    ``feature`` is the shared meaning; ``presentation_key`` selects consumer metadata
    and ``identity_suffix`` preserves instance identity, not register selection.
    """

    feature: FeatureDefinition
    address: int
    word_count: int
    decode: Callable[[tuple[int, ...]], T | None]
    presentation_key: str
    identity_suffix: str | None = None

    def __post_init__(self) -> None:
        if self.word_count < 1:
            raise ValueError("BLE reading word count must be positive")


@dataclass(frozen=True, kw_only=True)
class BleSettingBinding[T](BleReadingBinding[T]):
    """Pair a typed observation with its independently confirmed word-write address."""

    write_address: int
    encode: Callable[[T], int]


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


def decode_signed_tenths(words: tuple[int, ...]) -> float:
    """Decode a signed 16-bit word in tenths of its declared unit."""
    word = words[0]
    return (word - 0x10000 if word & 0x8000 else word) / 10


def decode_unsigned_word(words: tuple[int, ...]) -> int:
    """Decode an unscaled unsigned register word."""
    return words[0]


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
    modes = {0: "manual", 1: "auto", 2: "overnight", 3: "comfort", 4: "turbo"}
    mode = modes.get(word)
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


def decode_current_state(words: tuple[int, ...]) -> str | None:
    """Refine known normal states with confirmed phases, retaining independent faults."""
    phase_word = words[0]
    phase = phase_word & 0xFF
    subphase = phase_word >> 8
    stove_state = words[2] & 0xFF
    alarm_code = words[3] & 0xFF
    state: str | None
    if phase == 4:
        state = "cooling-down"
    elif stove_state == 4:
        known_alarm_codes = {
            1,
            2,
            3,
            4,
            5,
            7,
            8,
            9,
            11,
            12,
            13,
            14,
            17,
            18,
            19,
            20,
            21,
            22,
            23,
            24,
            99,
        }
        state = f"alarm-a{alarm_code:02d}" if alarm_code in known_alarm_codes else None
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
        state = {0: "turning-off-1", 1: "turning-off-2"}.get(subphase, "turning-off")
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
