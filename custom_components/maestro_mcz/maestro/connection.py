"""Transport connection views and the resource-release guarantee used at handover."""

from collections.abc import Callable, Iterable
from enum import StrEnum
from typing import Protocol

from .features.identity import StoveIdentity


class ConnectionState(StrEnum):
    """Common diagnostic meanings; transports expose only states they can establish."""

    INACTIVE = "inactive"
    QUEUED = "queued"
    CONNECTING = "connecting"
    CONNECTED = "connected"
    RETRY_WAIT = "retry_wait"
    BLOCKED = "blocked"
    DISABLED = "disabled"
    PAUSED = "paused"
    DISCONNECTED = "disconnected"
    AUTHENTICATION_REQUIRED = "authentication_required"
    CHECKING_RECOVERY = "checking_recovery"


class TransportLifecycle(Protocol):
    """Release one stove's source, not a shared account session.

    Readiness is distinct from release: a disconnected source can still hold
    work or physical resources. Implementations retain those details.
    """

    def stop_admission(self) -> None:
        """Prevent new work without cancelling an already admitted command."""
        ...

    async def async_stop(self) -> None:
        """Join owned work and release resources, raising if release is uncertain."""
        ...

    @property
    def release_complete(self) -> bool:
        """Whether admission is closed and the source's owned resources are released."""
        ...


class TransportAcquisition(Protocol):
    """Runtime-owned scheduling which must stop before its source is released."""

    async def async_pause(self) -> None:
        """Stop timers and cancel/join the actual acquisition, not an admitted command."""
        ...


class TransportController(Protocol):
    """Expose the same per-stove release scope for shared and dedicated controllers."""

    def lifecycle_for(self, device: StoveIdentity) -> TransportLifecycle:
        """Return retained resource ownership for this physical stove, without I/O."""
        ...


class TransportReleaseError(RuntimeError):
    """A source returned from stop without confirming its resource release."""


async def async_release_transport(
    source: TransportLifecycle | None,
    acquisitions: Iterable[TransportAcquisition] = (),
) -> None:
    """Close admission, join scheduled acquisitions, then confirm source release.

    Runtime supplies acquisitions because their schedules belong there. Source
    implementations drain requests or close physical links; policy selects what
    may run next only after this call succeeds.
    """
    if source is not None:
        source.stop_admission()
    for acquisition in acquisitions:
        await acquisition.async_pause()
    if source is not None:
        await source.async_stop()
        if not source.release_complete:
            raise TransportReleaseError("Transport resource release is not confirmed")


class TransportConnectionStatus:
    """Expose configuration and the owned end-to-end link for one transport.

    An absent connection source means no runtime connection is owned. Saved
    metadata or discovery must not supply a connected source.
    """

    def __init__(
        self,
        *,
        configured: Callable[[], bool],
        connected: Callable[[], bool] | None = None,
        service_connected: Callable[[], bool] | None = None,
        stove_connected: Callable[[], bool] | None = None,
    ) -> None:
        self._configured = configured
        self._connected = connected
        self._service_connected = service_connected
        self._stove_connected = stove_connected

    @property
    def configured(self) -> bool:
        return self._configured()

    @property
    def connected(self) -> bool:
        return self._connected is not None and self._connected()

    @property
    def service_connected(self) -> bool | None:
        """HA-to-service assessment, or None for a direct transport with no service."""
        return (
            self._service_connected() if self._service_connected is not None else None
        )

    @property
    def stove_connected(self) -> bool | None:
        """Reported stove-to-service leg, or None when no service hop exists."""
        return self._stove_connected() if self._stove_connected is not None else None
