"""Apply one BLE admission/release policy to live and recorded register resources."""

from typing import Protocol


class BleResource(Protocol):
    """Release external connection ownership without deciding register admission."""

    @property
    def owns_connection(self) -> bool:
        """Report a pending or retained physical connection, not observed connectivity."""
        ...

    async def disconnect(self) -> None:
        """Join resource cleanup, preserving unresolved ownership on failure."""
        ...


class BleDeviceLifecycle[Client: BleResource]:
    """Keep register admission and resource release consistent for every BLE controller.

    The resource supplies actual cleanup/ownership evidence. A recording only
    reads immutable words; it never creates a client or claims physical ownership.
    """

    def __init__(self, client: Client) -> None:
        self.client = client
        self.admitted = False

    def stop_admission(self) -> None:
        """Reject new register work without interrupting an already admitted command."""
        self.admitted = False

    async def async_stop(self) -> None:
        """Join resource cleanup; uncertainty keeps its ownership intact."""
        self.stop_admission()
        await self.client.disconnect()

    @property
    def release_complete(self) -> bool:
        """Identity loss alone cannot establish that the physical resource was released."""
        return not self.admitted and not self.client.owns_connection
