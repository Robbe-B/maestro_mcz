"""Own per-stove Cloud admission and draining independently of the account session."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from ...features.errors import FeatureUnavailable


class CloudDeviceLifecycle:
    """Serialize one stove's work without stopping other account devices.

    Recovery checks may observe the stove while ordinary commands remain closed.
    Runtime still joins independent acquisitions before asking this owner to drain.
    """

    def __init__(self) -> None:
        self.enabled = True
        self.live_enabled = True
        self._operation_lock = asyncio.Lock()

    def set_enabled(self, enabled: bool, *, observations_only: bool = False) -> None:
        """Apply runtime admission, preserving the separate recovery-check permission."""
        self.enabled = enabled
        self.live_enabled = enabled and not observations_only

    @asynccontextmanager
    async def operation(
        self, *, allow_recovery_check: bool = False
    ) -> AsyncIterator[None]:
        """Recheck admission after queuing; never cancel an already admitted command."""
        async with self._operation_lock:
            if not (self.live_enabled or allow_recovery_check and self.enabled):
                raise FeatureUnavailable("Cloud is inactive for this stove")
            yield

    def stop_admission(self) -> None:
        """Close this stove's work, not the account's authentication or HTTP client."""
        self.set_enabled(False)

    async def async_stop(self) -> None:
        """Wait for admitted work to finish after closing admission."""
        self.stop_admission()
        async with self._operation_lock:
            pass

    @property
    def release_complete(self) -> bool:
        """Confirm closed admission and drained work, independently of connection status."""
        return not self.enabled and not self._operation_lock.locked()
