"""Typed BLE register mappings and the currently implemented word decoder."""

from collections.abc import Callable
from dataclasses import dataclass

from ..features.types import FeatureDefinition


@dataclass(frozen=True)
class BleReadingBinding[T]:
    """Map a semantic feature to one register and its decoder, without polling."""

    definition: FeatureDefinition
    address: int
    decode: Callable[[int], T]


def decode_signed_tenths(word: int) -> float:
    """Decode a signed 16-bit word in tenths of its declared unit."""
    return (word - 0x10000 if word & 0x8000 else word) / 10
