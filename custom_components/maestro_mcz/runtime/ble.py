"""Retain BLE operation, controller and acquisition ownership apart from failover policy."""

from typing import TYPE_CHECKING, Literal

from bleak.backends.device import BLEDevice
from homeassistant.core import HomeAssistant, callback

from ..maestro.ble.ble_client import MczBleConnectionError
from ..maestro.ble.controller.controller import MaestroBleController
from ..maestro.ble.features import BleOperations
from ..maestro.features.catalogue import StoveFeatures
from ..maestro.features.identity import StoveIdentity
from .source import SourceAcquisition, SourceRuntime

if TYPE_CHECKING:
    from ..coordinator import MczInformationAcquisitionCoordinator


class BlePathUnavailable(MczBleConnectionError):
    """Report only bounded cached-resource evidence, never backend exception text."""

    def __init__(self, reason: Literal["no_route", "no_ready_backend"]) -> None:
        self.reason = reason
        super().__init__(reason)


@callback
def resolve_connectable_device(hass: HomeAssistant, address: str) -> BLEDevice | None:
    """Check current HA paths without connecting, reserving slots or trusting history alone."""
    from homeassistant.components import bluetooth

    device = bluetooth.async_ble_device_from_address(hass, address, connectable=True)
    if device is None:
        return None
    paths = bluetooth.async_scanner_devices_by_address(hass, address, connectable=True)
    if not paths:
        raise BlePathUnavailable("no_route")
    for path in paths:
        scanner = path.scanner
        if scanner.connector is not None:
            if scanner.connector.can_connect():
                return device
            continue
        allocations = scanner.get_allocations()
        if allocations is None or not allocations.slots or allocations.free > 0:
            return device
    raise BlePathUnavailable("no_ready_backend")


class BleSourceRuntime(SourceRuntime):
    """Retain prepared operations while physical construction remains explicitly lazy."""

    def __init__(self, device: StoveIdentity) -> None:
        super().__init__()
        self._device = device
        self._controller: MaestroBleController | None = None
        self.operations = BleOperations()
        self.information: MczInformationAcquisitionCoordinator | None = None
        # Address admission starts before connect and survives uncertain cleanup.
        self.reserved = False

    @property
    def name(self) -> str:
        return "ble"

    @property
    def device(self) -> StoveIdentity:
        return self._device

    @property
    def controller(self) -> MaestroBleController | None:
        return self._controller

    @controller.setter
    def controller(self, controller: MaestroBleController | None) -> None:
        self._controller = controller

    @property
    def features(self) -> StoveFeatures:
        return self.operations.prepared_features

    @property
    def requires_existing_readings(self) -> bool:
        return False

    @property
    def acquisitions(self) -> tuple[SourceAcquisition, ...]:
        return (self.information,) if self.information is not None else ()

    def withdraw(self) -> None:
        self.operations.invalidate()

    async def async_release(self) -> None:
        await super().async_release()
        self.reserved = False
