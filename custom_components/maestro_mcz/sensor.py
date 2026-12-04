"""Platform for Sensor integration."""

from __future__ import annotations

from homeassistant.components.sensor import SensorEntity
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .coordinator import (
    MczAccountCoordinator,
    MczConfigEntry,
    MczConsumptionCoordinator,
    MczCountersCoordinator,
)
from .device import get_device_info
from .entity import prevent_duplicate_unique_ids
from .entity_description import StoveEntityDescription
from .entity_setup import (
    consumption_feature,
    counter_features,
    sensor_features,
    system_info_features,
)
from .maestro.features.types import FeatureValue, Reading, SensorReading
from .maestro.stove import MaestroStove

PARALLEL_UPDATES = 0


class MczCounterSensor(CoordinatorEntity[MczCountersCoordinator], SensorEntity):
    """Expose declared lifetime counters from the independent statistics cache.

    Apply catalogue unit divisors through the prepared reading. The statistics
    coordinator owns fetching, independently of live stove controls.
    """

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: MczCountersCoordinator,
        feature: Reading[float],
        description: StoveEntityDescription,
        account_coordinator: MczAccountCoordinator,
    ) -> None:
        """Associate each supported counter with its existing stove device."""
        super().__init__(coordinator)
        self._account_coordinator = account_coordinator
        self._feature = feature
        self._description = description
        self._attr_translation_key = description.translation_key
        if description.translation_key is None:
            self._attr_name = description.name
        self._attr_native_unit_of_measurement = description.unit
        self._attr_suggested_display_precision = description.display_precision
        self._attr_device_class = description.sensor_device_class
        self._attr_state_class = description.state_class
        self._attr_entity_category = description.category
        self._attr_entity_registry_enabled_default = description.enabled_by_default
        self._attr_unique_id = (
            f"{coordinator.stove.UniqueCode}-{description.identity_suffix}"
        )
        self._attr_device_info = get_device_info(coordinator.stove)

    async def async_added_to_hass(self) -> None:
        """Track account availability without requesting the hourly counters again."""
        await super().async_added_to_hass()
        self.async_on_remove(
            self._account_coordinator.async_add_listener(
                self._handle_coordinator_update
            )
        )

    @property
    def native_value(self) -> int | float | None:
        """Read the counter using its definition, just like live model readings."""
        return self._feature.value

    @property
    def available(self) -> bool:
        """Counter availability does not require the physical stove to be online."""
        return (
            self._account_coordinator.last_update_success
            and super().available
            and self._feature.available
            and self.native_value is not None
        )


class MczYesterdayConsumptionSensor(
    CoordinatorEntity[MczConsumptionCoordinator], SensorEntity
):
    """Expose the consumption coordinator's exact dated estimate, not a meter.

    Keep older snapshots distinct from yesterday and derive availability from
    existing coordinator data without scheduling additional history requests.
    """

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: MczConsumptionCoordinator,
        account_coordinator: MczAccountCoordinator,
        feature: Reading[float],
        description: StoveEntityDescription,
    ) -> None:
        """Associate history with the same stove as its live controls."""
        super().__init__(coordinator)
        self._account_coordinator = account_coordinator
        self._feature = feature
        self._description = description
        self._attr_unique_id = (
            f"{coordinator.stove.UniqueCode}-{description.identity_suffix}"
        )
        self._attr_translation_key = description.translation_key
        self._attr_device_class = description.sensor_device_class
        self._attr_native_unit_of_measurement = description.unit
        self._attr_suggested_display_precision = description.display_precision
        self._attr_device_info = get_device_info(coordinator.stove)

    async def async_added_to_hass(self) -> None:
        """Track account availability without requesting dated history again."""
        await super().async_added_to_hass()
        self.async_on_remove(
            self._account_coordinator.async_add_listener(
                self._handle_coordinator_update
            )
        )

    @property
    def available(self) -> bool:
        """Require yesterday's history, but not a stove currently online."""
        return super().available and self._feature.available

    @property
    def native_value(self) -> float | None:
        """Never relabel an older day's estimate as yesterday."""
        return self._feature.value

    @property
    def extra_state_attributes(self) -> dict[str, str] | None:
        """Keep the original period and successful retrieval time explicit."""
        data = self.coordinator.data
        if data is None:
            return None
        return {
            "consumption_date": data.date.isoformat(),
            "last_successful_update": data.last_updated.isoformat(),
        }


class MczSensorEntity(CoordinatorEntity[MczAccountCoordinator], SensorEntity):
    """Present normalized readings while leaving raw decoding to their implementation."""

    _attr_has_entity_name = True
    _attr_native_value: FeatureValue | None = None

    def __init__(
        self,
        coordinator: MczAccountCoordinator,
        stove_unique_code: str,
        feature: SensorReading,
        description: StoveEntityDescription,
    ) -> None:
        super().__init__(coordinator)
        self._stove = coordinator.stoves[stove_unique_code]
        self._feature = feature
        self._description = description
        self._prop = description.identity_suffix
        self._attr_unique_id = f"{stove_unique_code}-{description.identity_suffix}"
        self._attr_translation_key = description.translation_key
        if description.translation_key is None:
            self._attr_name = description.name
        self._attr_native_unit_of_measurement = description.unit
        self._attr_suggested_display_precision = description.display_precision
        self._attr_device_class = description.sensor_device_class
        self._attr_state_class = description.state_class
        self._attr_device_info = get_device_info(self._stove)
        self._attr_entity_registry_enabled_default = description.enabled_by_default
        self._attr_entity_category = description.category
        self._handle_coordinator_update_internal()

    @property
    def available(self) -> bool:
        return super().available and self._feature.available

    @property
    def native_value(self) -> FeatureValue | None:
        return self._attr_native_value

    @callback
    def _handle_coordinator_update(self) -> None:
        self._handle_coordinator_update_internal()
        self.async_write_ha_state()

    def _handle_coordinator_update_internal(self) -> None:
        self._attr_native_value = self._feature.value
        attribute = self._description.raw_text_attribute
        if attribute is not None:
            value = self._feature.raw_text
            self._attr_extra_state_attributes = (
                {attribute: value} if value is not None else {}
            )


class MczSystemInfoSensor(MczSensorEntity):
    """Present prepared identity diagnostics through the ordinary reading lifecycle."""


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MczConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up sensor entities from a config entry."""
    # Reuse one guard for live readings and diagnostics/history discovered later.
    async_add_entities = prevent_duplicate_unique_ids(
        Platform.SENSOR, async_add_entities
    )
    coordinator: MczAccountCoordinator = entry.runtime_data.coordinator
    discovered_system_info: set[tuple[str, str]] = set()
    entities = []
    discovered_readings: set[tuple[str, str]] = set()
    for stove in coordinator.stoves.values():
        entities.extend(_create_stove_entities(coordinator, stove))
        discovered_readings.update(
            (stove.UniqueCode, description.identity_suffix)
            for _, description in sensor_features(coordinator, stove)
        )
    entities.extend(_get_new_system_info_entities(coordinator, discovered_system_info))
    async_add_entities(entities)

    @callback
    def async_discover_system_info() -> None:
        """Add each text diagnostic once when the stove first reports its value."""
        new_entities: list[SensorEntity] = list(
            _get_new_system_info_entities(coordinator, discovered_system_info)
        )
        for stove in coordinator.stoves.values():
            for feature, description in sensor_features(coordinator, stove):
                identity = (stove.UniqueCode, description.identity_suffix)
                if identity not in discovered_readings:
                    discovered_readings.add(identity)
                    new_entities.append(
                        MczSensorEntity(
                            coordinator, stove.UniqueCode, feature, description
                        )
                    )
        if new_entities:
            async_add_entities(new_entities)

    entry.async_on_unload(coordinator.async_add_listener(async_discover_system_info))

    discovered: set[str] = set()

    @callback
    def async_discover_consumption() -> None:
        """Add a sensor when a stove first provides a valid yesterday reading."""
        new_entities = []
        for unique_code, history in coordinator.consumption_coordinators.items():
            feature, description = consumption_feature(history, coordinator)
            if (
                unique_code not in discovered
                and history.last_update_success
                and feature.value is not None
            ):
                discovered.add(unique_code)
                new_entities.append(
                    MczYesterdayConsumptionSensor(
                        history, coordinator, feature, description
                    )
                )
        if new_entities:
            async_add_entities(new_entities)

    for history in coordinator.consumption_coordinators.values():
        entry.async_on_unload(history.async_add_listener(async_discover_consumption))
        entry.async_create_background_task(
            hass,
            history.async_refresh(),
            name=f"{history.name} initial refresh",
        )

    discovered_counters: set[tuple[str, str]] = set()

    @callback
    def async_discover_counters() -> None:
        """Discover individual counters when they first provide a usable value."""
        new_entities = []
        for unique_code, counters in coordinator.counters_coordinators.items():
            if not counters.last_update_success or counters.data is None:
                continue
            for feature, description in counter_features(counters):
                identity = (unique_code, description.identity_suffix)
                if identity in discovered_counters or feature.value is None:
                    continue
                discovered_counters.add(identity)
                new_entities.append(
                    MczCounterSensor(counters, feature, description, coordinator)
                )
        if new_entities:
            async_add_entities(new_entities)

    for counters in coordinator.counters_coordinators.values():
        entry.async_on_unload(counters.async_add_listener(async_discover_counters))
        entry.async_create_background_task(
            hass,
            counters.async_refresh(),
            name=f"{counters.name} initial refresh",
        )


def _get_new_system_info_entities(
    coordinator: MczAccountCoordinator,
    discovered: set[tuple[str, str]],
) -> list[MczSystemInfoSensor]:
    """Discover text diagnostics without duplicating existing stove entities."""
    entities = []
    for stove in coordinator.stoves.values():
        for feature, description in system_info_features(coordinator, stove):
            identity = (stove.UniqueCode, description.identity_suffix)
            if identity in discovered:
                continue
            discovered.add(identity)
            entities.append(
                MczSystemInfoSensor(coordinator, stove.UniqueCode, feature, description)
            )
    return entities


def _create_stove_entities(
    coordinator: MczAccountCoordinator,
    stove: MaestroStove,
) -> list[CoordinatorEntity[MczAccountCoordinator]]:
    """Get the sensor entities to create for this stove."""
    entities: list[CoordinatorEntity[MczAccountCoordinator]] = []
    entities.extend(
        MczSensorEntity(coordinator, stove.UniqueCode, feature, description)
        for feature, description in sensor_features(coordinator, stove)
    )
    return entities
