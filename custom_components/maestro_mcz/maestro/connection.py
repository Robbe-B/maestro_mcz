"""Transport-scoped connection views without transport creation or lifecycle."""

from collections.abc import Callable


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
