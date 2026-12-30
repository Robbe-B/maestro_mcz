"""Decide when a stove should change connection, without opening either connection.

Ordinary Cloud-only use bypasses this policy. For explicit BLE modes, composition
executes these decisions and reports what really connected or failed.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from .const import BleConnectionPreference

# Provisional hardware-test policy, not a verified stove/backend contract.
BLE_RETRY_INITIAL = 30
BLE_RETRY_MAX = 300
CLOUD_RECOVERY_CHECK_INTERVAL = 300
CLOUD_RECOVERY_CHECK_WINDOW = 60
CLOUD_STALE_AFTER = 60
CLOUD_RECOVERY_ADVANCES = 2

# A recovery check is temporary work, not a third transport.
type TransportPhase = Literal[
    "cloud", "ble", "connecting", "checking_cloud", "unavailable"
]
type TransportAction = Literal["ble", "check_cloud", "cloud"]


@dataclass
class TransportFailover:
    """Own selection, transitions and recovery/backoff; never perform any I/O.

    Composition supplies cached observations and monotonic time, then executes
    the requested action after draining/releasing the previous physical path.
    No client, Home Assistant lifecycle or feature implementation belongs here.
    """

    mode: BleConnectionPreference = BleConnectionPreference.CLOUD_ONLY
    effective: BleConnectionPreference = BleConnectionPreference.CLOUD_ONLY
    phase: TransportPhase = "cloud"
    reason: str = "cloud_only"
    retry_at: float = 0
    failures: int = 0
    prompt_reconnect_used: bool = False
    blocked: bool = False
    cloud_check_at: float = 0
    cloud_check_deadline: float = 0
    marker: int | None = None
    baseline: int | None = None
    marker_seen_at: float = 0
    advances: int = 0
    changed_at: datetime | None = None

    @staticmethod
    def effective_mode(
        mode: BleConnectionPreference, *, eligible: bool, enabled: bool
    ) -> BleConnectionPreference:
        """Respect saved intent when BLE cannot run; BLE-only never authorizes Cloud."""
        if eligible and enabled:
            return mode
        return (
            mode
            if mode is BleConnectionPreference.BLE_ONLY
            else BleConnectionPreference.CLOUD_ONLY
        )

    def transition(self, phase: TransportPhase, reason: str) -> None:
        self.phase = phase
        self.reason = reason
        self.changed_at = datetime.now(UTC)

    def configure(
        self,
        mode: BleConnectionPreference,
        *,
        eligible: bool,
        enabled: bool,
        now: float,
    ) -> bool:
        """Reset explicit policy changes, returning whether Cloud may be admitted."""
        self.mode = mode
        self.effective = self.effective_mode(mode, eligible=eligible, enabled=enabled)
        self.failures = 0
        self.prompt_reconnect_used = False
        self.retry_at = 0
        self.blocked = False
        self.marker = self.baseline = None
        self.marker_seen_at = now
        self.advances = 0
        cloud = self.effective in (
            BleConnectionPreference.CLOUD_ONLY,
            BleConnectionPreference.CLOUD_WITH_BLE_FAILOVER,
        )
        reason = "policy_changed"
        if mode is BleConnectionPreference.BLE_ONLY:
            if not eligible:
                reason = "association_not_eligible"
            elif not enabled:
                reason = "labs_disabled"
        self.transition("cloud" if cloud else "unavailable", reason)
        return cloud

    def secondary_reason(self, *, cloud_connected: bool) -> str:
        """Explain why BLE is being selected, before Cloud admission is closed."""
        if self.effective is not BleConnectionPreference.CLOUD_WITH_BLE_FAILOVER:
            return "ble_preferred"
        if self.phase == "checking_cloud":
            return "cloud_recovery_check_expired"
        return (
            "cloud_timestamp_stalled" if cloud_connected else "cloud_update_unavailable"
        )

    def cloud_check_started(self, *, now: float, baseline: int | None) -> None:
        """Record a recovery check only after composition has disconnected BLE."""
        self.baseline = self.marker = baseline
        self.advances = 0
        self.cloud_check_deadline = now + CLOUD_RECOVERY_CHECK_WINDOW
        self.transition("checking_cloud", "cloud_recovery_check")

    def secondary_available(self, *, now: float, reason: str) -> None:
        """Record a successful BLE read and clear the transient failure count."""
        if self.phase != "ble":
            self.cloud_check_at = now + CLOUD_RECOVERY_CHECK_INTERVAL
            self.transition("ble", reason)
        self.failures = 0
        self.prompt_reconnect_used = False

    def secondary_failed(
        self,
        *,
        now: float,
        terminal: bool,
        reason: str | None = None,
        previously_healthy: bool = False,
    ) -> bool:
        """Spend one healthy BLE-only recovery before, not instead of, timed backoff."""
        self.blocked = terminal
        self.failures += 1
        prompt = (
            previously_healthy
            and not terminal
            and self.effective is BleConnectionPreference.BLE_ONLY
            and self.failures == 1
            and not self.prompt_reconnect_used
        )
        if prompt:
            self.prompt_reconnect_used = True
        backoff_rung = max(0, self.failures - 1 - int(self.prompt_reconnect_used))
        delay = (
            0
            if prompt
            else min(BLE_RETRY_MAX, BLE_RETRY_INITIAL * 2 ** min(backoff_rung, 4))
        )
        self.retry_at = now + delay
        cloud = self.effective is not BleConnectionPreference.BLE_ONLY
        self.transition(
            "cloud" if cloud else "unavailable",
            reason
            or (
                "ble_protocol_or_identity_rejected" if terminal else "ble_retry_backoff"
            ),
        )
        return cloud

    def cleanup_failed(self) -> None:
        """Keep both paths unavailable until physical cleanup can be confirmed."""
        self.blocked = True
        self.transition("unavailable", "ble_cleanup_failed")

    def next_action(
        self,
        *,
        now: float,
        eligible: bool,
        enabled: bool,
        cloud_connected: bool,
        cloud_observed_connected: bool,
        marker: int | None,
        cloud_admitted: bool,
    ) -> TransportAction | None:
        """Decide from supplied evidence, without assuming HTTP success proves recovery."""
        if self.blocked or self.effective is BleConnectionPreference.CLOUD_ONLY:
            return None
        if self.effective is BleConnectionPreference.BLE_ONLY and not (
            eligible and enabled
        ):
            return None
        if self.phase == "ble":
            if (
                self.effective is BleConnectionPreference.CLOUD_WITH_BLE_FAILOVER
                and now >= self.cloud_check_at
                and cloud_admitted
            ):
                return "check_cloud"
            return "ble"
        if self.phase == "checking_cloud":
            # LastSTDT is provisional evidence, not proof; identical cache cannot recover.
            if cloud_observed_connected and marker is not None:
                if (
                    self.marker is not None
                    and marker > self.marker
                    and (self.baseline is None or marker > self.baseline)
                ):
                    self.advances += 1
                elif marker != self.marker:
                    self.advances = 0
                self.marker = marker
                if self.advances >= CLOUD_RECOVERY_ADVANCES:
                    self.marker_seen_at = now
                    self.transition("cloud", "provisional_timestamp_recovery")
                    return "cloud"
            return "ble" if now >= self.cloud_check_deadline else None
        if now < self.retry_at:
            return None
        if self.effective in (
            BleConnectionPreference.BLE_ONLY,
            BleConnectionPreference.BLE_WITH_CLOUD_FAILOVER,
        ):
            return "ble"
        if marker is not None and (self.marker is None or marker > self.marker):
            self.marker_seen_at = now
            self.marker = marker
        if not cloud_connected or now - self.marker_seen_at >= CLOUD_STALE_AFTER:
            return "ble"
        return None
