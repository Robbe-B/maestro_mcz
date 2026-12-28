"""Live availability for BLE bindings over an already-collected measurement batch."""

from collections.abc import Callable, Iterable, Sequence
from datetime import UTC, datetime

from ...features.catalogue import (
    ResolvedFeature,
    feature_instance_key,
    match_feature_entry,
    take_retained,
)
from ...features.installation import InstallationFacts, ModelRequirement
from ...features.types import FeatureDefinition, Reading
from ..binding_types import BleReadingBinding
from ..data import OPERATIONAL_SETTINGS_BLOCK, BleData
from ..feature_bindings import INSTALLATION_CONFIGURATION_ADDRESS

READING_MAX_AGE = 30


def is_current_capture(
    data: BleData, address: int, word_count: int, max_age: int | None = READING_MAX_AGE
) -> bool:
    """Require a complete live capture with its original, bounded observation age."""
    block = data.block_for(address, word_count)
    return (
        block is not None
        and block.origin == "live"
        and (age := (datetime.now(UTC) - block.captured_at).total_seconds()) >= 0
        and (max_age is None or age <= max_age)
    )


def installation_facts(
    data: BleData, address: int = INSTALLATION_CONFIGURATION_ADDRESS
) -> InstallationFacts:
    """Normalize only the fresh installation selector, never plausible probe values."""
    block = OPERATIONAL_SETTINGS_BLOCK
    capture = data.block_for(block.address, block.word_count)
    if capture is None or not is_current_capture(data, block.address, block.word_count):
        return InstallationFacts()
    value = capture.values[address - capture.address]
    if value == 0xFFFF:
        return InstallationFacts()
    return InstallationFacts(value, value, value)


class BleReading[T]:
    """Read cached words only; the scheduler and controller own acquisition.

    Invalidation drops live availability, not the controller's retained evidence.
    ``supported`` evaluates model/installation eligibility. ``is_current`` checks
    the owned connection and complete, fresh, interpretable source evidence.
    ``available`` combines both, including any equipment-enable observation;
    none of these checks grants control permission.
    """

    raw_text = None

    def __init__(
        self,
        binding: BleReadingBinding[T],
        connected: Callable[[], bool],
        *,
        max_age: int | None = READING_MAX_AGE,
    ) -> None:
        self.binding = binding
        self._connected = connected
        # Session information is refreshed on reconnect, not each live update.
        self._max_age = max_age
        self.data = BleData()
        self.requirement = ModelRequirement()

    @property
    def supported(self) -> bool:
        """Require affirmative eligibility; unknown installation facts cannot grant it."""
        return self.requirement.evaluate(installation_facts(self.data)) is True

    @property
    def definition(self) -> FeatureDefinition:
        return self.binding.feature

    def invalidate(self, *, new_session: bool = False) -> None:
        """Drop live evidence, with confirmed session changes available to command owners."""
        self.data = BleData()

    @property
    def is_information(self) -> bool:
        """Session-cached readings share independent information acquisition."""
        return self._max_age is None

    @property
    def available(self) -> bool:
        enabled = self.binding.enabled_by
        return (
            self.supported
            and self.is_current(self.binding)
            and (
                enabled is None
                or (self.is_current(enabled) and self.data.read(enabled) is True)
            )
        )

    def is_current[Value](self, binding: BleReadingBinding[Value]) -> bool:
        """Check a decoded observation against its own capture, age and live link.

        A dependent address selector needs current evidence too. Model permission
        is deliberately absent: a read-only control can still report a value.
        """
        address = self.data.address_for(binding)
        return (
            self._connected()
            and address is not None
            and is_current_capture(
                self.data, address, binding.word_count, self._max_age
            )
            and (binding.offset_by is None or self.is_current(binding.offset_by))
            and self.data.read(binding) is not None
        )

    @property
    def value(self) -> T | None:
        if not self.available:
            return None
        return self.data.read(self.binding)


def prepare_readings[T, Operation: Reading[object]](
    bindings: Sequence[BleReadingBinding[T]],
    connected: Callable[[], bool],
    previous: Iterable[Reading[T]],
    *,
    information: bool = False,
    declarations: Sequence[ResolvedFeature[Operation]] = (),
    data: BleData | None = None,
) -> list[BleReading[T]]:
    """Retain BLE cache owners across enumeration; information owns a separate freshness policy."""
    retained = [
        item
        for item in previous
        if isinstance(item, BleReading) and item.is_information is information
    ]
    prepared = []
    consumed: set[int] = set()
    for binding in bindings:
        declaration = None
        if binding.requires_supported_declaration:
            declaration = match_feature_entry(
                declarations,
                feature_instance_key(
                    binding.feature, binding.presentation_key, binding.identity_suffix
                ),
                consumed,
            )
            if declaration is None:
                continue

        def matches_binding(
            item: BleReading[T], expected: BleReadingBinding[T] = binding
        ) -> bool:
            return item.binding == expected

        reading = take_retained(retained, matches_binding)
        known = reading is not None
        if reading is None:
            reading = BleReading(
                binding, connected, max_age=None if information else READING_MAX_AGE
            )
        if declaration is not None:
            reading.requirement = declaration.requirement
        if data is not None:
            reading.data = data
        if (
            declaration is not None
            and not known
            and not declaration.operation.available
            and not reading.available
        ):
            continue
        prepared.append(reading)
    for reading in retained:
        reading.invalidate()
    return prepared
