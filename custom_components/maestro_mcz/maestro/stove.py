"""One physical stove, its configured features and connection information."""

from collections.abc import Callable

from .connection import TransportConnectionStatus
from .features.catalogue import StoveFeatures
from .features.identity import StoveIdentity


class MaestroStove:
    """Own configured features without knowing how a transport implements them."""

    def __init__(
        self,
        identity: Callable[[], StoveIdentity],
        connected: Callable[[], bool],
        *,
        cloud: TransportConnectionStatus | None = None,
        ble: TransportConnectionStatus | None = None,
        features: StoveFeatures | None = None,
    ) -> None:
        self._identity = identity
        self._connected = connected
        self.cloud = cloud
        self.ble = ble
        self.features = features if features is not None else StoveFeatures()

    @property
    def identity(self) -> StoveIdentity:
        return self._identity()

    @property
    def UniqueCode(self) -> str:
        return self.identity.unique_code

    @property
    def Name(self) -> str:
        return self.identity.name

    @property
    def is_connected(self) -> bool:
        return self._connected()
