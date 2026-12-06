"""Typed BLE register mappings and implemented word decoders."""

import logging
from collections.abc import Callable
from dataclasses import dataclass

from ..features.types import FeatureDefinition

_LOGGER = logging.getLogger(__name__)
_WARNED_MODE_CODES: set[int] = set()
_WARNED_STATE_CODES: set[tuple[int, int, int]] = set()


@dataclass(frozen=True)
class BleReadingBinding[T]:
    """Map a semantic feature to an exact word span and decoder, without polling."""

    definition: FeatureDefinition
    address: int
    word_count: int
    decode: Callable[[tuple[int, ...]], T | None]
    presentation_key: str
    identity_suffix: str | None = None
    limitations: str | None = None

    def __post_init__(self) -> None:
        if self.word_count < 1:
            raise ValueError("BLE reading word count must be positive")


def decode_signed_tenths(words: tuple[int, ...]) -> float:
    """Decode a signed 16-bit word in tenths of its declared unit."""
    word = words[0]
    return (word - 0x10000 if word & 0x8000 else word) / 10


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
