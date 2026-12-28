"""Retain one stove's Cloud contribution and independent native acquisitions."""

from typing import TYPE_CHECKING

from ..maestro.cloud.controller.controller_interface import MaestroControllerInterface
from ..maestro.cloud.features import prepared_sources
from ..maestro.cloud.stove import CloudStove
from ..maestro.features.catalogue import StoveFeatures
from ..maestro.features.identity import StoveIdentity
from .source import SourceAcquisition, SourceRuntime

if TYPE_CHECKING:
    from ..coordinator import (
        MczConsumptionCoordinator,
        MczCounterAcquisitionCoordinator,
        MczFirmwareAcquisitionCoordinator,
    )


class CloudSourceRuntime(SourceRuntime):
    """Keep request/cache owners and scheduled acquisition handles together per stove."""

    def __init__(self, stove: CloudStove) -> None:
        super().__init__()
        self.stove = stove
        self.counters: MczCounterAcquisitionCoordinator | None = None
        self.firmware: MczFirmwareAcquisitionCoordinator | None = None
        self.history: MczConsumptionCoordinator | None = None

    @property
    def name(self) -> str:
        return "cloud"

    @property
    def device(self) -> StoveIdentity:
        return self.stove.identity

    @property
    def controller(self) -> MaestroControllerInterface:
        return self.stove.controller

    @property
    def features(self) -> StoveFeatures:
        return prepared_sources(self.stove)

    @property
    def requires_existing_readings(self) -> bool:
        return True

    @property
    def acquisitions(self) -> tuple[SourceAcquisition, ...]:
        return tuple(
            item
            for item in (self.counters, self.firmware, self.history)
            if item is not None
        )

    def withdraw(self) -> None:
        self.stove.invalidate_cloud_connection()
