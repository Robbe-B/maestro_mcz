"""Join prepared semantic operations without knowing their acquisition or transport."""

from collections.abc import Callable, Sequence

from .features.catalogue import ResolvedFeature
from .features.errors import FeatureUnavailable
from .features.types import (
    CachedReading,
    CachedSetting,
    FeatureDefinition,
    Reading,
    Setting,
)


def compose_reading[T](
    definition: FeatureDefinition, selected: Callable[[], Reading[T] | None]
) -> CachedReading[T]:
    """Adapt only the selected prepared source; unknown never falls through to another."""

    def available() -> bool:
        source = selected()
        return source is not None and source.supported and source.available

    def value() -> T | None:
        source = selected()
        return (
            source.value
            if source is not None and source.supported and source.available
            else None
        )

    return CachedReading(definition, value, available)


def compose_setting[T](
    definition: FeatureDefinition, selected: Callable[[], Setting[T] | None]
) -> CachedSetting[T]:
    """Capture one selected command implementation and never reroute an uncertain write."""
    reading = compose_reading(definition, selected)

    def writable() -> bool:
        source = selected()
        return source is not None and source.supported and source.writable

    async def write(value: T) -> None:
        source = selected()
        if source is None or not source.supported or not source.writable:
            raise FeatureUnavailable("The selected setting is unavailable")
        await source.set_value(value)

    return CachedSetting(
        definition, reading.read, reading.is_available, writable, write
    )


class ConfiguredFeature[Operation: Reading[object]]:
    """Retain one consumer operation over caller-named, already-prepared sources.

    The caller owns selection and catalogue eligibility. Source names have no
    meaning here; construction, freshness and protocol details stay with sources.
    """

    def __init__(
        self,
        entry: ResolvedFeature[Operation],
        active_source: Callable[[], str | None],
        compose: Callable[
            [FeatureDefinition, Callable[[], Operation | None]], Operation
        ],
    ) -> None:
        self.key = (
            entry.operation.definition.key,
            entry.presentation_key,
            entry.identity_suffix,
        )
        self.sources: dict[str, Operation] = {}
        self.eligible = True
        self._active_source = active_source
        self.operation = compose(entry.operation.definition, self._selected)

    def _selected(self) -> Operation | None:
        name = self._active_source()
        return self.sources.get(name) if self.eligible and name is not None else None

    def bind_entry(
        self,
        entry: ResolvedFeature[Operation] | None,
        existing_source: str | None,
        require_existing: bool,
    ) -> None:
        """Refresh catalogue eligibility without replacing a source with our wrapper."""
        self.eligible = not require_existing or entry is not None
        if existing_source is not None:
            if entry is None:
                self.sources.pop(existing_source, None)
            elif entry.operation is not self.operation:
                self.sources[existing_source] = entry.operation
        if entry is not None:
            entry.operation = self.operation


def join_features[Operation: Reading[object]](
    entries: list[ResolvedFeature[Operation]],
    prepared: Sequence[ResolvedFeature[Operation]],
    resources: list[ConfiguredFeature[Operation]],
    *,
    source: str,
    active_source: Callable[[], str | None],
    compose: Callable[[FeatureDefinition, Callable[[], Operation | None]], Operation],
    existing_source: str | None = None,
    require_existing: bool = False,
) -> None:
    """Join semantic instances, preserving opaque presentation and registry identities.

    ``existing_source`` names the owner of unwrapped catalogue operations, when
    integrating into an already-populated catalogue. Passing our own wrapper back
    must not replace that source. Controls require an eligible catalogue entry;
    independently observed readings may supply their own discovery entries.
    Repeated instances are paired in order, never collapsed by semantic key.
    """
    used_resources: set[int] = set()
    used_entries: set[int] = set()

    def find_entry(
        key: tuple[str, str, str | None],
    ) -> ResolvedFeature[Operation] | None:
        return next(
            (
                item
                for item in entries
                if id(item) not in used_entries
                and item.operation.definition.key == key[0]
                and (key[2] is None or item.identity_suffix == key[2])
            ),
            None,
        )

    for candidate in prepared:
        key = (
            candidate.operation.definition.key,
            candidate.presentation_key,
            candidate.identity_suffix,
        )
        configured = next(
            (
                item
                for item in resources
                if item.key == key and id(item) not in used_resources
            ),
            None,
        )
        entry = find_entry(key)
        if configured is None:
            if require_existing and entry is None:
                continue
            configured = ConfiguredFeature(candidate, active_source, compose)
            resources.append(configured)
        used_resources.add(id(configured))
        configured.sources[source] = candidate.operation
        configured.bind_entry(entry, existing_source, require_existing)
        if entry is None:
            if require_existing:
                continue
            entry = ResolvedFeature(
                configured.operation,
                candidate.presentation_key,
                candidate.identity_suffix,
            )
            entries.append(entry)
        used_entries.add(id(entry))
    for configured in resources:
        if id(configured) not in used_resources:
            configured.sources.pop(source, None)
            entry = find_entry(configured.key)
            configured.bind_entry(entry, existing_source, require_existing)
            if entry is not None:
                used_entries.add(id(entry))
