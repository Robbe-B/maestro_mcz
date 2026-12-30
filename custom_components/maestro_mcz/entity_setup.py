"""Attach Home Assistant descriptions and lifecycle policy to resolved features.

The physical stove already owns resolved operations. This layer joins presentation
references and adapts cached HA diagnostics, never constructing transport features.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from dataclasses import replace
from functools import partial
from typing import TYPE_CHECKING

from homeassistant.core import callback

from .entity_description import StoveEntityDescription
from .entity_descriptions import (
    ENTITY_DESCRIPTIONS,
    get_entity_description,
)
from .maestro.features.catalogue import ResolvedFeature
from .maestro.features.climate import ClimateFeature
from .maestro.features.definitions import FEATURES
from .maestro.features.fan import Fan
from .maestro.features.types import (
    Action,
    CachedReading,
    ChoiceSetting,
    Clock,
    NumericSetting,
    Reading,
    SensorReading,
    Setting,
)
from .maestro.features.updates import FirmwareInfo
from .maestro.features.water_heater import WaterHeater
from .maestro.stove import MaestroStove


def _present[T](
    features: Sequence[ResolvedFeature[T]],
) -> Iterator[tuple[T, StoveEntityDescription]]:
    """Join opaque presentation references without inspecting transport metadata."""
    for feature in features:
        yield (
            feature.operation,
            get_entity_description(
                feature.presentation_key, identity_suffix=feature.identity_suffix
            ),
        )


def number_features(
    coordinator: MczAccountCoordinator, stove: MaestroStove
) -> Iterator[tuple[NumericSetting, StoveEntityDescription]]:
    yield from _present(stove.features.numbers)


def switch_features(
    coordinator: MczAccountCoordinator, stove: MaestroStove
) -> Iterator[tuple[Setting[bool], StoveEntityDescription]]:
    yield from _present(stove.features.switches)


def choice_features(
    coordinator: MczAccountCoordinator, stove: MaestroStove
) -> Iterator[tuple[ChoiceSetting, StoveEntityDescription]]:
    yield from _present(stove.features.choices)


def action_features(
    coordinator: MczAccountCoordinator, stove: MaestroStove
) -> Iterator[tuple[Action, StoveEntityDescription]]:
    yield from _present(stove.features.actions)


def clock_features(
    coordinator: MczAccountCoordinator,
    stove: MaestroStove,
    *,
    synchronize: bool = False,
) -> Iterator[tuple[Clock, StoveEntityDescription]]:
    yield from _present(
        stove.features.clock_sync if synchronize else stove.features.clocks
    )


def sensor_features(
    coordinator: MczAccountCoordinator, stove: MaestroStove
) -> Iterator[tuple[SensorReading, StoveEntityDescription]]:
    yield from _present(stove.features.readings)
    if stove.cloud is not None and stove.cloud.configured:
        yield (
            CachedReading(
                FEATURES["cloud_status"],
                read=partial(coordinator.cloud_status, stove.UniqueCode),
                is_available=lambda: True,
            ),
            replace(
                ENTITY_DESCRIPTIONS["cloud_status"],
                state_attributes=partial(
                    coordinator.connection_status_attributes,
                    stove.UniqueCode,
                    source="cloud",
                ),
            ),
        )
    if stove.ble is not None and stove.ble.configured:
        yield (
            CachedReading(
                FEATURES["ble_status"],
                read=partial(coordinator.ble_status, stove.UniqueCode),
                is_available=lambda: True,
            ),
            replace(
                ENTITY_DESCRIPTIONS["ble_status"],
                state_attributes=partial(
                    coordinator.connection_status_attributes,
                    stove.UniqueCode,
                    source="ble",
                ),
            ),
        )


def update_features(
    coordinator: MczAccountCoordinator, stove: MaestroStove
) -> Iterator[tuple[Reading[FirmwareInfo], StoveEntityDescription]]:
    yield from _present(stove.features.updates)


def binary_features(
    coordinator: MczAccountCoordinator, stove: MaestroStove
) -> Iterator[tuple[Reading[bool], StoveEntityDescription]]:
    yield from _present(stove.features.binary_readings)
    yield from connection_features(coordinator, stove)


def connection_features(
    coordinator: MczAccountCoordinator, stove: MaestroStove
) -> Iterator[tuple[Reading[bool], StoveEntityDescription]]:
    """Resolve connection meanings and outage policies before platform presentation."""

    def service_connected() -> bool:
        return stove.cloud is not None and stove.cloud.service_connected is True

    cloud = stove.cloud
    if cloud is not None and cloud.configured:
        yield (
            CachedReading(
                FEATURES["integration_cloud_connection"],
                read=lambda: coordinator.last_update_success and service_connected(),
                is_available=lambda: True,
            ),
            ENTITY_DESCRIPTIONS["integration_cloud_connection"],
        )
        yield (
            CachedReading(
                FEATURES["stove_cloud_connection"],
                read=lambda: (
                    stove.cloud is not None and stove.cloud.stove_connected is True
                ),
                is_available=lambda: (
                    coordinator.last_update_success and service_connected()
                ),
            ),
            ENTITY_DESCRIPTIONS["stove_cloud_connection"],
        )
    ble = stove.ble
    if ble is not None and ble.configured:
        yield (
            CachedReading(
                FEATURES["integration_stove_ble_connection"],
                read=lambda: stove.ble is not None and stove.ble.connected,
                is_available=lambda: True,
            ),
            ENTITY_DESCRIPTIONS["integration_stove_ble_connection"],
        )


def async_watch_binary_features(
    entry: MczConfigEntry,
    async_add_features: Callable[
        [Sequence[tuple[str, Reading[bool], StoveEntityDescription]]], None
    ],
) -> None:
    """Discover binary operations after native publications and association edits."""
    async_watch_features(entry, binary_features, async_add_features)


def async_watch_features[
    T: Reading[object] | Action | Fan | ClimateFeature | WaterHeater
](
    entry: MczConfigEntry,
    features: Callable[
        [MczAccountCoordinator, MaestroStove],
        Iterator[tuple[T, StoveEntityDescription]],
    ],
    async_add_features: Callable[
        [Sequence[tuple[str, T, StoveEntityDescription]]], None
    ],
) -> None:
    """Track later declarations through the platform's existing unique-ID guard.

    Register immediately before emitting the initial entities, without awaiting
    between those steps. The snapshot and listener registration are synchronous,
    so a publication triggered by initial entity addition cannot be missed.
    """
    coordinator = entry.runtime_data.coordinator
    known = {
        (
            stove.UniqueCode,
            feature.definition.key,
            description.identity_suffix,
            description.name,
        )
        for stove in coordinator.stoves.values()
        for feature, description in features(coordinator, stove)
    }

    @callback
    def discover() -> None:
        additions = []
        discovered = set()
        for stove in coordinator.stoves.values():
            for feature, description in features(coordinator, stove):
                identity = (
                    stove.UniqueCode,
                    feature.definition.key,
                    description.identity_suffix,
                    description.name,
                )
                if identity not in known:
                    discovered.add(identity)
                    additions.append((stove.UniqueCode, feature, description))
        # Collisions within one publication must reach the same platform guard.
        known.update(discovered)
        if additions:
            async_add_features(additions)

    async def async_entry_updated(
        hass: HomeAssistant, updated_entry: MczConfigEntry
    ) -> None:
        discover()

    entry.async_on_unload(coordinator.async_add_listener(discover))
    entry.async_on_unload(entry.add_update_listener(async_entry_updated))


def system_info_features(
    coordinator: MczAccountCoordinator, stove: MaestroStove
) -> Iterator[tuple[SensorReading, StoveEntityDescription]]:
    yield from _present(stove.features.system_info)


def climate_features(
    coordinator: MczAccountCoordinator, stove: MaestroStove
) -> Iterator[tuple[ClimateFeature, StoveEntityDescription]]:
    yield from _present(stove.features.climates)


def fan_features(
    coordinator: MczAccountCoordinator, stove: MaestroStove
) -> Iterator[tuple[Fan, StoveEntityDescription]]:
    yield from _present(stove.features.fans)


def water_heater_features(
    coordinator: MczAccountCoordinator, stove: MaestroStove
) -> Iterator[tuple[WaterHeater, StoveEntityDescription]]:
    yield from _present(stove.features.water_heaters)


if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from .coordinator import (
        MczAccountCoordinator,
        MczConfigEntry,
        MczConsumptionCoordinator,
    )


def consumption_feature(
    history: MczConsumptionCoordinator, coordinator: MczAccountCoordinator
) -> tuple[Reading[float], StoveEntityDescription]:
    """Prepare a dated cached estimate with its source's actual availability."""
    stove = coordinator.stoves[history.stove.UniqueCode]

    def value() -> float | None:
        data = history.data
        return (
            data.value if data is not None and data.date == history.yesterday else None
        )

    def available() -> bool:
        cloud = stove.cloud
        return (
            coordinator.last_update_success
            and cloud is not None
            and cloud.service_connected is True
            and history.last_update_success
            and value() is not None
        )

    return (
        CachedReading(
            FEATURES["consumption_yesterday"], read=value, is_available=available
        ),
        ENTITY_DESCRIPTIONS["consumption_yesterday"],
    )
