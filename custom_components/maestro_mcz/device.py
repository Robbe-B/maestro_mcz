"""Map physical stove identity to Home Assistant's device registry."""

from typing import Protocol

from homeassistant.helpers.device_registry import DeviceInfo

from .const import DOMAIN, MANUFACTURER
from .maestro.features.identity import StoveIdentity


class IdentifiedStove(Protocol):
    """The physical identity needed for Home Assistant's device registry."""

    @property
    def identity(self) -> StoveIdentity: ...


def get_device_info(stove: IdentifiedStove) -> DeviceInfo:
    """Preserve existing device identifiers while adapting discovered diagnostics."""
    identity = stove.identity
    result = DeviceInfo(
        identifiers={(DOMAIN, identity.unique_code)},
        name=identity.name,
        manufacturer=MANUFACTURER,
        model=identity.model_name,
    )
    if identity.serial_number is not None:
        result.serial_number = identity.serial_number
    if identity.software_version is not None:
        result.sw_version = identity.software_version
    return result
