"""Retain source contributions and join their work before releasing device resources."""

import asyncio
from abc import ABC, abstractmethod
from collections.abc import Callable, Sequence
from contextlib import suppress
from typing import Protocol

from ..maestro.connection import (
    TransportAcquisition,
    TransportController,
    TransportLifecycle,
    async_release_transport,
)
from ..maestro.features.catalogue import StoveFeatures
from ..maestro.features.identity import StoveIdentity


class SourceAcquisition(TransportAcquisition, Protocol):
    """A native scheduled acquisition whose actual fetch is joined on pause/shutdown."""

    async def async_shutdown(self) -> None: ...


class SourceRuntime(ABC):
    """Own one configured source's work, not its policy or backend state.

    A dormant source can retain prepared operations without constructing its
    controller. Transport owners keep cache semantics and physical ownership;
    this boundary keeps acquisition tasks/subscriptions and release ordering.
    """

    def __init__(self) -> None:
        self.task: asyncio.Task[None] | None = None
        self._subscriptions: list[Callable[[], None]] = []
        self.retired = False
        self._shutdown_complete = False

    @property
    @abstractmethod
    def name(self) -> str: ...

    @property
    @abstractmethod
    def device(self) -> StoveIdentity: ...

    @property
    @abstractmethod
    def controller(self) -> TransportController | None: ...

    @property
    @abstractmethod
    def features(self) -> StoveFeatures:
        """Return prepared contributions without acquisition or operation construction."""
        ...

    @property
    @abstractmethod
    def acquisitions(self) -> Sequence[SourceAcquisition]: ...

    @property
    @abstractmethod
    def requires_existing_readings(self) -> bool:
        """Whether first-observation discovery already occurred before this contribution."""
        ...

    @property
    def lifecycle(self) -> TransportLifecycle | None:
        controller = self.controller
        return controller.lifecycle_for(self.device) if controller is not None else None

    def retain_subscription(self, unsubscribe: Callable[[], None]) -> None:
        """Keep exactly one publication bridge until the source is removed."""
        self._subscriptions.append(unsubscribe)

    def retire(self) -> None:
        """Close a removed source immediately; keep its owner until async cleanup is joined."""
        self.retired = True
        if (lifecycle := self.lifecycle) is not None:
            lifecycle.stop_admission()
        self.withdraw()
        for unsubscribe in self._subscriptions:
            unsubscribe()
        self._subscriptions.clear()

    async def async_cancel_acquisition(self) -> None:
        """Join scheduled live work before taking command/lifecycle admission."""
        if (task := self.task) is not None and task is not asyncio.current_task():
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    async def async_pause_acquisitions(self) -> None:
        """Join native reads before runtime waits for admission held by those reads."""
        for acquisition in self.acquisitions:
            await acquisition.async_pause()

    @abstractmethod
    def withdraw(self) -> None:
        """Revoke this source's publication without discarding retained operations."""
        ...

    async def async_release(self) -> None:
        """Stop admission, join native acquisitions and require confirmed backend release."""
        lifecycle = self.lifecycle
        if lifecycle is not None:
            lifecycle.stop_admission()
        self.withdraw()
        await async_release_transport(lifecycle, self.acquisitions)

    async def async_shutdown(self) -> None:
        """Release before dropping subscriptions; uncertainty keeps this owner retained."""
        if self._shutdown_complete:
            return
        await self.async_cancel_acquisition()
        await self.async_release()
        for acquisition in self.acquisitions:
            await acquisition.async_shutdown()
        for unsubscribe in self._subscriptions:
            unsubscribe()
        self._subscriptions.clear()
        self._shutdown_complete = True
