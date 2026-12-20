"""Present read-only firmware metadata through ordinary physical stove features."""

from homeassistant.components.update import UpdateDeviceClass, UpdateEntity
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .coordinator import MczAccountCoordinator, MczConfigEntry
from .device import get_device_info
from .entity import prevent_duplicate_unique_ids
from .entity_description import StoveEntityDescription
from .entity_setup import update_features
from .maestro.features.types import Reading
from .maestro.features.updates import FirmwareInfo
from .maestro.stove import MaestroStove

PARALLEL_UPDATES = 0


class MczFirmwareUpdateEntity(CoordinatorEntity[MczAccountCoordinator], UpdateEntity):
    """Report versions without offering installation or guessing semantic version order."""

    _attr_has_entity_name = True
    _attr_device_class = UpdateDeviceClass.FIRMWARE

    def __init__(
        self,
        coordinator: MczAccountCoordinator,
        stove_unique_code: str,
        feature: Reading[FirmwareInfo],
        description: StoveEntityDescription,
    ) -> None:
        super().__init__(coordinator)
        self._feature = feature
        self._stove_unique_code = stove_unique_code
        self._description = description
        self._attr_unique_id = f"{stove_unique_code}-{description.identity_suffix}"
        self._attr_translation_key = description.translation_key
        self._attr_device_info = get_device_info(coordinator.stoves[stove_unique_code])
        self._attr_entity_category = description.category

    @property
    def available(self) -> bool:
        return (
            not self._description.requires_coordinator_success or super().available
        ) and self._feature.available

    @property
    def installed_version(self) -> str | None:
        value = self._feature.value
        return value.installed_version if value is not None else None

    @property
    def latest_version(self) -> str | None:
        value = self._feature.value
        return value.effective_latest_version if value is not None else None

    @property
    def release_summary(self) -> str | None:
        value = self._feature.value
        return value.release_summary if value is not None else None

    @property
    def extra_state_attributes(self) -> dict[str, str | int | None] | None:
        value = self._feature.value
        if value is None:
            return None
        return {
            "release_number": value.release_number,
            "last_successful_update": value.captured_at.isoformat(),
        }

    def version_is_newer(self, latest_version: str, installed_version: str) -> bool:
        """The service supplies a latest candidate; only exact version equality is known."""
        return latest_version != installed_version

    async def async_update(self) -> None:
        self.coordinator.request_update_refresh(self._stove_unique_code)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MczConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add first observations and newly eligible metadata with one unique-ID guard."""
    async_add_entities = prevent_duplicate_unique_ids(
        Platform.UPDATE, async_add_entities
    )
    coordinator = entry.runtime_data.coordinator
    seen: set[int] = set()
    initial = True

    @callback
    def add_observed_features() -> None:
        nonlocal initial
        entities = []
        for stove in coordinator.stoves.values():
            for entity in _create_stove_entities(coordinator, stove):
                if id(entity._feature) not in seen:
                    seen.add(id(entity._feature))
                    entities.append(entity)
        if entities or initial:
            async_add_entities(entities)
        initial = False

    add_observed_features()
    entry.async_on_unload(coordinator.async_add_listener(add_observed_features))


def _create_stove_entities(
    coordinator: MczAccountCoordinator, stove: MaestroStove
) -> list[MczFirmwareUpdateEntity]:
    return [
        MczFirmwareUpdateEntity(coordinator, stove.UniqueCode, feature, description)
        for feature, description in update_features(coordinator, stove)
    ]
