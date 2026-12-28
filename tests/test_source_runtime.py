"""Verify shared runtime ownership without inventing another transport implementation."""

import asyncio
from copy import deepcopy
from unittest.mock import Mock, patch

import pytest
from bleak.backends.device import BLEDevice
from habluetooth import BaseHaScanner, BluetoothScannerDevice

from custom_components.maestro_mcz.maestro.cloud.responses.stove_info import StoveInfo
from custom_components.maestro_mcz.maestro.cloud.stove import CloudStove
from custom_components.maestro_mcz.maestro.connection import TransportReleaseError
from custom_components.maestro_mcz.maestro.features.catalogue import StoveFeatures
from custom_components.maestro_mcz.maestro.features.identity import StoveIdentity
from custom_components.maestro_mcz.runtime.ble import (
    BlePathUnavailable,
    resolve_connectable_device,
)
from custom_components.maestro_mcz.runtime.source import SourceRuntime


async def test_local_readiness_uses_known_capacity_without_rejecting_untracked_slots(
    hass,
):
    """Local adapters lack remote connectors; only known exhausted capacity should defer them."""
    # 1. HA retains a local device/path whose tracked connection slots are occupied.
    device = BLEDevice("AA:BB:CC:DD:EE:FF", "Example", {})
    scanner = Mock(spec=BaseHaScanner)
    scanner.connector = None
    allocations = Mock(slots=2, free=0)
    scanner.get_allocations.return_value = allocations
    path = Mock(spec=BluetoothScannerDevice, scanner=scanner)
    with (
        patch(
            "homeassistant.components.bluetooth.async_ble_device_from_address",
            return_value=device,
        ),
        patch(
            "homeassistant.components.bluetooth.async_scanner_devices_by_address",
            return_value=[path],
        ),
    ):
        # 2. Exhaustion is explicit; a newly free slot permits the same canonical device.
        with pytest.raises(BlePathUnavailable, match="no_ready_backend"):
            resolve_connectable_device(hass, device.address)
        allocations.free = 1
        assert resolve_connectable_device(hass, device.address) is device
        # 3. HA's untracked capacity must not become an invented zero-capacity rejection.
        allocations.slots = 0
        allocations.free = 0
        assert resolve_connectable_device(hass, device.address) is device


class SampleLifecycle:
    """Keep admission and completion independent so the contract can be tested honestly."""

    def __init__(self):
        self.admitted = True
        self.released = False
        self.allow_release = True
        self.stop_calls = 0

    def stop_admission(self):
        self.admitted = False

    async def async_stop(self):
        self.stop_calls += 1
        self.released = self.allow_release

    @property
    def release_complete(self):
        return not self.admitted and self.released


class SampleController:
    """A source-neutral controller with no Cloud or BLE implementation dependencies."""

    def __init__(self, device):
        self.device = device
        self.lifecycle = SampleLifecycle()

    def lifecycle_for(self, device):
        if device.unique_code != self.device.unique_code:
            raise ValueError("Wrong device")
        return self.lifecycle


class SampleAcquisition:
    """A real pending fetch with native-style pause and idempotent shutdown behavior."""

    def __init__(self):
        self.entered = asyncio.Event()
        self.cancelled = asyncio.Event()
        self.finish_cancellation = asyncio.Event()
        self.task = None
        self.joins = 0

    async def fetch(self):
        self.entered.set()
        try:
            await asyncio.Event().wait()
        finally:
            self.cancelled.set()
            await self.finish_cancellation.wait()

    async def async_pause(self):
        if self.task is not None:
            task, self.task = self.task, None
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            self.joins += 1

    async def async_shutdown(self):
        await self.async_pause()


class SampleSource(SourceRuntime):
    """Exercise the common owner directly, without concrete-source branches or a registry."""

    name = "sample"
    requires_existing_readings = False

    def __init__(self):
        super().__init__()
        self._device = StoveIdentity("SAMPLE-001", "Sample source", None)
        self._controller = SampleController(self._device)
        self._features = StoveFeatures()
        self._acquisitions = (SampleAcquisition(),)
        self.publication_available = True

    @property
    def device(self):
        return self._device

    @property
    def controller(self):
        return self._controller

    @property
    def features(self):
        return self._features

    @property
    def acquisitions(self):
        return self._acquisitions

    def withdraw(self):
        self.publication_available = False


async def test_common_source_joins_fetch_before_releasing_its_controller():
    """A third source must get the same admission/join/release order without source-specific orchestration."""
    # 1. This source owns a live native fetch and one retained publication subscription.
    source = SampleSource()
    acquisition = source.acquisitions[0]
    acquisition.task = asyncio.create_task(acquisition.fetch())
    await acquisition.entered.wait()
    unsubscribe = Mock()
    source.retain_subscription(unsubscribe)
    releasing = asyncio.create_task(source.async_release())
    try:
        # 2. Cancellation must finish before the backend can report release.
        await acquisition.cancelled.wait()
        assert not source.controller.lifecycle.admitted
        assert source.controller.lifecycle.stop_calls == 0
        assert not source.publication_available
        assert not releasing.done()
        unsubscribe.assert_not_called()
    finally:
        acquisition.finish_cancellation.set()
        await releasing
    # 3. Repeated shutdown never joins the same fetch or removes a subscription twice.
    await source.async_shutdown()
    await source.async_shutdown()
    assert acquisition.joins == 1
    assert source.controller.lifecycle.release_complete
    unsubscribe.assert_called_once_with()


async def test_uncertain_source_release_retains_owner_and_subscription_for_retry():
    """A source returning before confirmed release must not become a successful handover or disposal."""
    # 1. The backend cannot establish release, although its stop call returns.
    source = SampleSource()
    source.controller.lifecycle.allow_release = False
    unsubscribe = Mock()
    source.retain_subscription(unsubscribe)
    # 2. The same shared owner rejects both handover and shutdown.
    with pytest.raises(TransportReleaseError):
        await source.async_release()
    with pytest.raises(TransportReleaseError):
        await source.async_shutdown()
    unsubscribe.assert_not_called()
    # 3. A later real confirmation permits cleanup without replacing the owner.
    source.controller.lifecycle.allow_release = True
    await source.async_shutdown()
    unsubscribe.assert_called_once_with()


async def test_removing_cloud_source_joins_only_its_fetch_and_withdraws_publication(
    hass, coordinator, controller, stove, stove_info_payload
):
    """Retiring one source must cancel its native work without late listeners or disabling its neighbor."""
    # 1. Both stoves have independent native acquisitions on the same account controller.
    payload = deepcopy(stove_info_payload)
    payload["Node"].update(Id="device-2", UniqueCode="SERIAL-002", Name="Other stove")
    neighbor = CloudStove(controller, StoveInfo(payload))
    await neighbor.async_init()
    coordinator._account._stoves[neighbor.UniqueCode] = neighbor
    coordinator.reconcile_features()
    with patch.object(coordinator, "_publish_cloud_readings") as publish:
        coordinator._prepare_counter_acquisitions()
        await hass.async_block_till_done(wait_background_tasks=True)
        source = coordinator.cloud_sources[stove.UniqueCode]
        acquisition = source.counters
        entered = asyncio.Event()

        async def fetch(now):
            entered.set()
            await asyncio.Event().wait()

        acquisition._refresh = fetch
        fetching = asyncio.create_task(acquisition.async_refresh())
        await entered.wait()
        publish.reset_mock()
        # 2. Retire synchronously, then join actual cleanup through ordinary reconciliation.
        del coordinator._account._stoves[stove.UniqueCode]
        coordinator.reconcile_features()
        await coordinator.async_reconcile_transports()
        with pytest.raises(asyncio.CancelledError):
            await fetching
        await coordinator.async_reconcile_transports()
        # 3. Only this source is gone; its listener cannot publish after removal.
        publish.assert_not_called()
        assert stove.UniqueCode not in coordinator.cloud_sources
        assert neighbor.cloud_enabled
        async with neighbor.cloud_operation():
            assert coordinator.cloud_sources[neighbor.UniqueCode].counters is not None
