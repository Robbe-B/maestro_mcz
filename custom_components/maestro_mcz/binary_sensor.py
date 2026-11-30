"""Platform for Binary Sensor integration."""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.const import EntityCategory, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .coordinator import MczAccountCoordinator, MczConfigEntry
from .device import get_device_info
from .entity import prevent_duplicate_unique_ids
from .entity_description import StoveEntityDescription
from .entity_setup import binary_features, connection_status
from .maestro.features.types import Reading
from .maestro.stove import MaestroStove


class MczBinarySensorEntity(
    CoordinatorEntity[MczAccountCoordinator], BinarySensorEntity
):
    """Present a normalized boolean reading without interpreting protocol values."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: MczAccountCoordinator,
        stove_unique_code: str,
        feature: Reading[bool],
        description: StoveEntityDescription,
    ) -> None:
        super().__init__(coordinator)
        self._stove = coordinator.stoves[stove_unique_code]
        self._feature = feature
        self._prop = description.identity_suffix
        self._description = description
        self._attr_unique_id = f"{stove_unique_code}-{description.identity_suffix}"
        self._attr_translation_key = description.translation_key
        if description.translation_key is None:
            self._attr_name = description.name
        self._attr_device_class = description.binary_device_class
        self._attr_device_info = get_device_info(self._stove)
        self._attr_entity_registry_enabled_default = description.enabled_by_default
        self._attr_entity_category = description.category
        self._handle_coordinator_update_internal()

    @property
    def is_on(self) -> bool | None:
        return self._attr_is_on

    @property
    def available(self) -> bool:
        return super().available and self._feature.available

    @callback
    def _handle_coordinator_update(self) -> None:
        self._handle_coordinator_update_internal()
        self.async_write_ha_state()

    def _handle_coordinator_update_internal(self) -> None:
        self._attr_is_on = self._feature.value


class MczConnectionStatusBinarySensorEntity(
    CoordinatorEntity[MczAccountCoordinator], BinarySensorEntity
):
    """Adapt a selected stove connectivity flag to a diagnostic binary sensor.

    Keep connectivity observable during outages without probing the service;
    subclasses select the link and its availability policy.
    """

    _attr_has_entity_name = True
    _attr_is_on = None

    _stove_field: str

    def __init__(
        self,
        coordinator: MczAccountCoordinator,
        unique_id_suffix: str,
        translation_key: str,
        stove_field: str,
        stove_unique_code: str,
    ) -> None:
        """Initialize the cloud status binary sensor entity."""
        super().__init__(coordinator)
        self.coordinator: MczAccountCoordinator = coordinator
        self._stove: MaestroStove = coordinator.stoves[stove_unique_code]
        self._attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
        self._attr_unique_id = f"{stove_unique_code}-{unique_id_suffix}"
        self._stove_field = stove_field
        self._attr_translation_key = translation_key
        self._attr_device_info = get_device_info(self._stove)
        self.entity_registry_enabled_default = True
        self.entity_category = EntityCategory.DIAGNOSTIC
        self._handle_coordinator_update_internal()  # getting the initial update directly without delay

    @property
    def is_on(self) -> bool | None:
        return self._attr_is_on

    @property
    def available(self) -> bool:
        return True  # needs to be always available to reflect the connection status

    @callback
    def _handle_coordinator_update(self) -> None:
        self._handle_coordinator_update_internal()
        self.async_write_ha_state()

    def _handle_coordinator_update_internal(self) -> None:
        if self._stove_field in {
            "is_integration_connected_to_cloud",
            "is_stove_connected_to_cloud",
        }:
            self._attr_is_on = connection_status(
                self.coordinator, self._stove.UniqueCode, self._stove_field
            )
            if (
                self._stove_field == "is_integration_connected_to_cloud"
                and not self.coordinator.last_update_success
            ):
                self._attr_is_on = False


class MczCloudStatusBinarySensorEntity(MczConnectionStatusBinarySensorEntity):
    """Show whether the integration can reach Maestro's cloud service."""

    _attr_has_entity_name = True
    _attr_is_on = None

    def __init__(
        self, coordinator: MczAccountCoordinator, stove_unique_code: str
    ) -> None:
        """Initialize the cloud status binary sensor entity."""
        super().__init__(
            coordinator,
            "Cloud_Connection_Status",
            "cloud_connection",
            "is_integration_connected_to_cloud",
            stove_unique_code,
        )


class MczStoveStatusBinarySensorEntity(MczConnectionStatusBinarySensorEntity):
    """Show the stove-to-cloud link while cloud connectivity is known."""

    _attr_has_entity_name = True
    _attr_is_on = None

    def __init__(
        self, coordinator: MczAccountCoordinator, stove_unique_code: str
    ) -> None:
        """Initialize the cloud status binary sensor entity."""
        super().__init__(
            coordinator,
            "Device_Connection_Status",
            "device_connection",
            "is_stove_connected_to_cloud",
            stove_unique_code,
        )

    @property
    def available(self) -> bool:
        """Check availability based on coordinator and cloud connection."""
        # Check 1: coordinator is available
        if not super().available:
            return False
        # Check 2: is the cloud connected
        return self.coordinator.last_update_success and connection_status(
            self.coordinator,
            self._stove.UniqueCode,
            "is_integration_connected_to_cloud",
        )


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MczConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up binary sensor entities from a config entry."""
    # Model readings and connection diagnostics share this platform's ID space.
    async_add_entities = prevent_duplicate_unique_ids(
        Platform.BINARY_SENSOR, async_add_entities
    )
    coordinator: MczAccountCoordinator = entry.runtime_data.coordinator
    entities = []
    for stove in coordinator.stoves.values():
        entities.extend(_create_stove_entities(coordinator, stove))
    async_add_entities(entities)


def _create_stove_entities(
    coordinator: MczAccountCoordinator,
    stove: MaestroStove,
) -> list[CoordinatorEntity[MczAccountCoordinator]]:
    """Get the binary sensor entities to create for this stove."""
    entities: list[CoordinatorEntity[MczAccountCoordinator]] = []
    entities.extend(
        MczBinarySensorEntity(coordinator, stove.UniqueCode, feature, description)
        for feature, description in binary_features(coordinator, stove)
    )

    if coordinator.has_cloud_stove(stove.UniqueCode):
        entities.append(MczCloudStatusBinarySensorEntity(coordinator, stove.UniqueCode))
        entities.append(MczStoveStatusBinarySensorEntity(coordinator, stove.UniqueCode))
    return entities
