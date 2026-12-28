"""Read and control one stove through the cloud, without choosing HA entities."""

import asyncio
import logging
from collections.abc import Callable
from datetime import datetime
from urllib.parse import quote

from ..features.errors import FeatureUnavailable
from ..features.identity import StoveIdentity
from ..features.updates import FirmwareInfo
from .const import (
    CURRENT_FIRMWARE_URL,
    FIRMWARE_DETAIL_URL,
    FIRMWARE_LABELS_URL,
    FIRMWARE_LANGUAGES,
    LATEST_FIRMWARE_URL,
)
from .controller.controller import (
    MaestroAuthenticationException,
    MaestroConnectionException,
)
from .controller.controller_interface import MaestroControllerInterface
from .requests.activate_program import ProgramCommand
from .responses.counters import Counters
from .responses.firmware import (
    FirmwareDetail,
    FirmwareVersion,
    parse_firmware_labels,
    parse_firmware_versions,
)
from .responses.model import SensorConfiguration
from .responses.state import State
from .responses.status import Status

_LOGGER = logging.getLogger(__name__)


class CloudStoveProvider:
    """Handle the cloud conversation for one physical stove.

    CloudStove decides which model controls apply and what readings mean.
    This provider asks the cloud for updates, retains the returned replies,
    and sends commands to the correct stove. It does not load models, discover
    account devices, or decide which Home Assistant entities to create.
    The existing controller still handles login, request retries, and server
    instructions to wait before trying again.
    """

    def __init__(
        self,
        controller: MaestroControllerInterface,
        *,
        identity: StoveIdentity,
        device_id: str,
        name: str,
        model_id: str,
        sensor_set_type_id: str,
    ) -> None:
        """Remember how to address this stove using the account's existing client.

        Construction makes no requests. Each stove has its own cached replies
        and connection flags, while sharing the account's login and HTTP client.
        """
        self._controller = controller
        self.lifecycle = controller.lifecycle_for(identity)
        self._device_id = device_id
        self._name = name
        self._model_id = model_id
        self._sensor_set_type_id = sensor_set_type_id
        self._state: State | None = None
        self._status: Status | None = None
        self._is_cloud_connected = False
        self._is_stove_connected = False
        self.counters: Counters | None = None
        self.counters_updated_at: datetime | None = None
        self.counters_update_success = False
        self.firmware: dict[str, FirmwareInfo] = {}
        self.firmware_updated_at: datetime | None = None
        self.firmware_update_success = False
        self.firmware_attempted_at: datetime | None = None
        self.firmware_result: str | None = None
        self.firmware_failed_request: str | None = None
        self.firmware_current_groups: tuple[str, ...] = ()
        self.firmware_latest_groups: tuple[str, ...] = ()
        self.firmware_latest_observations: tuple[FirmwareVersion, ...] = ()
        self.firmware_latest_observation_count: int | None = None

    @property
    def supports_firmware_metadata(self) -> bool:
        return self._controller.supports_firmware_metadata

    async def async_refresh_firmware(
        self, now: Callable[[], datetime], *, language: str = "en-us"
    ) -> None:
        """Publish one complete read-only snapshot, preserving its original capture time.

        Each request is admitted separately: a disabled Cloud path cannot continue
        to the next endpoint. Descriptions are translation keys, never raw notes.
        No installation or confirmation endpoint is part of this acquisition.
        """
        completed = False
        self.firmware_attempted_at = now()
        self.firmware_result = "in_progress"
        self.firmware_failed_request = "current"

        async def get(url: str) -> object:
            if not self.live_enabled or not self.supports_firmware_metadata:
                raise FeatureUnavailable("Cloud firmware information is inactive")
            reply = await self._controller.make_request("GET", url)
            if not self.live_enabled:
                raise FeatureUnavailable("Cloud firmware information is inactive")
            return reply

        try:
            language = FIRMWARE_LANGUAGES.get(
                language.lower().replace("_", "-").split("-")[0], "en-us"
            )
            device_id = quote(self._device_id, safe="")
            current = parse_firmware_versions(
                await get(f"{CURRENT_FIRMWARE_URL}/{device_id}")
            )
            self.firmware_failed_request = "latest"
            latest = parse_firmware_versions(
                await get(f"{LATEST_FIRMWARE_URL}/{device_id}")
            )
            versions = {item.group: item for item in latest}
            installed = {item.group: item for item in current}
            details: dict[str, FirmwareDetail] = {}
            for group in ("board", "panel"):
                candidate = versions.get(group)
                if candidate is not None and candidate.firmware_name is not None:
                    self.firmware_failed_request = f"{group}_detail"
                    detail = FirmwareDetail.parse(
                        await get(
                            f"{FIRMWARE_DETAIL_URL}/"
                            f"{quote(self._sensor_set_type_id, safe='')}/"
                            f"{quote(candidate.firmware_name, safe='')}"
                        )
                    )
                    details[group] = detail
            self.firmware_failed_request = "translations"
            labels = (
                parse_firmware_labels(
                    await get(
                        f"{FIRMWARE_LABELS_URL}/{quote(language, safe='')}"
                        "?fallbacklang=en-us"
                    )
                )
                if any(
                    detail.description_key is not None for detail in details.values()
                )
                else {}
            )
            captured_at = now()
            # Only a complete, recognized candidate list can establish an omitted update.
            complete_candidates = all(
                item.group in ("board", "panel") and item.version is not None
                for item in latest
            )
            snapshot: dict[str, FirmwareInfo] = {}
            for group in ("board", "panel"):
                current_version = installed.get(group)
                candidate = versions.get(group)
                if current_version is None and candidate is None:
                    continue
                release_detail = details.get(group)
                summary = (
                    labels.get(release_detail.description_key)
                    if release_detail is not None
                    and release_detail.description_key is not None
                    else None
                )
                snapshot[group] = FirmwareInfo(
                    current_version.version if current_version is not None else None,
                    candidate.version if candidate is not None else None,
                    summary if summary and summary.strip() else None,
                    release_detail.release if release_detail is not None else None,
                    captured_at,
                    no_applicable_update=(
                        complete_candidates
                        and candidate is None
                        and current_version is not None
                        and current_version.version is not None
                    ),
                )
            self.firmware = snapshot
            # Keep bounded parsed evidence; diagnostics reports omitted records explicitly.
            self.firmware_latest_observations = latest[:32]
            self.firmware_latest_observation_count = len(latest)
            self.firmware_current_groups = tuple(
                group for group in ("board", "panel") if group in installed
            )
            self.firmware_latest_groups = tuple(
                group for group in ("board", "panel") if group in versions
            )
            self.firmware_updated_at = captured_at
            self.firmware_update_success = True
            self.firmware_result = "success"
            self.firmware_failed_request = None
            completed = True
        except asyncio.CancelledError:
            self.firmware_result = "cancelled"
            raise
        except FeatureUnavailable:
            self.firmware_result = "inactive"
            raise
        except MaestroAuthenticationException:
            self.firmware_result = "authentication_failed"
            raise
        except MaestroConnectionException:
            self.firmware_result = "connection_failed"
            raise
        except (TypeError, ValueError):
            self.firmware_result = "invalid_response"
            raise
        finally:
            if not completed:
                self.firmware_update_success = False

    async def async_refresh_counters(self, now: Callable[[], datetime]) -> None:
        """Fetch the independent endpoint without occupying the live command lock.

        The main coordinator owns timing and cancels this read before BLE takeover.
        Retain original values and their successful capture time after a failure.
        """
        completed = False
        try:
            if not self.live_enabled:
                raise FeatureUnavailable("Cloud statistics are inactive for this stove")
            values = await self._controller.get_counters_for_stove(
                self._device_id, self._name
            )
            if not self.live_enabled:
                raise FeatureUnavailable("Cloud statistics are inactive for this stove")
            self.counters = values
            self.counters_updated_at = now()
            self.counters_update_success = True
            completed = True
        finally:
            if not completed:
                self.counters_update_success = False

    def set_enabled(self, enabled: bool, *, observations_only: bool = False) -> None:
        """Gate this stove only; a resumed path must obtain a new successful reply."""
        if enabled != self.enabled:
            self._is_cloud_connected = False
            self._is_stove_connected = False
            self.firmware_update_success = False
        self.lifecycle.set_enabled(enabled, observations_only=observations_only)

    @property
    def enabled(self) -> bool:
        return self.lifecycle.enabled

    @property
    def live_enabled(self) -> bool:
        return self.lifecycle.live_enabled

    def invalidate_connection(self) -> None:
        """Invalidate account-wide failed observations without changing request policy."""
        self._is_cloud_connected = False
        self._is_stove_connected = False

    @property
    def observed_connected(self) -> bool:
        """Last complete service/stove observation, including a Cloud recovery check."""
        return self._is_cloud_connected and self._is_stove_connected

    @property
    def state(self) -> State | None:
        """Return the last state reply without fetching anything.

        A successful state request replaces this reply even if the status
        request fails. A retained reply alone does not mean the stove is online.
        """
        return self._state

    @property
    def status(self) -> Status | None:
        """Return the last status reply exactly as the controller supplied it.

        Interpreting settings and device details belongs to the shared stove.
        """
        return self._status

    @property
    def is_cloud_connected(self) -> bool:
        """Return the cloud connection flag maintained during live refreshes."""
        return self.live_enabled and self._is_cloud_connected

    @property
    def is_stove_connected(self) -> bool:
        """Return whether the last usable status said the stove was online.

        This is separate from reaching the cloud: the service can respond while
        the physical stove is disconnected.
        """
        return self.live_enabled and self._is_stove_connected

    async def async_ping(self, m1_ping: SensorConfiguration | None) -> None:
        """Ask the cloud to refresh the stove's readings before fetching them.

        M1 needs two model-defined read requests. Without that M1 binding,
        use the dedicated cloud ping and do not send a configuration command.
        """
        if not self.enabled:
            raise FeatureUnavailable("Cloud is inactive for this stove")
        if m1_ping is not None:
            try:
                await self.async_ping_m1_configuration(m1_ping)
            except MaestroConnectionException as err:
                raise type(err)(
                    f"Ping for '{self._name}': {err}", retry_after=err.retry_after
                ) from err
            return
        await self._controller.do_ping_for_stove(self._device_id, self._name)

    async def async_ping_m1_configuration(self, ping: SensorConfiguration) -> None:
        """Ask an M1 stove for parameters first, then device information.

        These are read requests carried through the command endpoint, not user
        setting changes. Reject incomplete or unexpected bindings rather than
        guessing a command address or value.
        """
        configuration = ping.configuration
        mappings = configuration.mappings
        if (
            not ping.configuration_id
            or not configuration.sensor_id
            or not configuration.enabled
            or configuration.type != "int"
            or not isinstance(mappings, dict)
            or type(mappings.get("C|RecuperoParametri")) is not int
            or mappings.get("C|RecuperoParametri") != 0
            or type(mappings.get("C|RecuperoInfo")) is not int
            or mappings.get("C|RecuperoInfo") != 1
        ):
            raise MaestroConnectionException(
                f"Invalid M1 PING STOVE configuration for device '{self._name}'"
            )

        # Keep the established order and pause after each request, including the last.
        for command in ("C|RecuperoParametri", "C|RecuperoInfo"):
            await self.async_activate_program(
                ping.configuration_id,
                [ProgramCommand(configuration.sensor_id, mappings[command])],
            )
            await asyncio.sleep(1)

    async def async_ping_configuration(self, ping: SensorConfiguration) -> None:
        """Send a model-defined M2+ ping only when explicitly requested.

        Normal refresh never calls this helper: configuration pings can cause
        issues on some models. A connection failure is reported as a warning,
        but rejected authentication still reaches the caller.
        """
        try:
            configuration = ping.configuration
            mappings = configuration.mappings
            if (
                not ping.configuration_id
                or not configuration.sensor_id
                or not configuration.enabled
                or configuration.type != "int"
                or not isinstance(mappings, dict)
                or type(mappings.get("Ping")) is not int
            ):
                raise MaestroConnectionException(
                    f"Invalid M2+ ping configuration for device '{self._name}'"
                )

            await self.async_activate_program(
                ping.configuration_id,
                [ProgramCommand(configuration.sensor_id, mappings["Ping"])],
            )
        except MaestroConnectionException as err:
            _LOGGER.warning(
                "M2+ configuration ping failed for '%s'; continuing with cloud refresh: %s",
                self._name,
                err,
            )

    async def _async_read_status(
        self, on_status_received: Callable[[Status | None], None] | None
    ) -> None:
        """Fetch status and let the shared stove process the received device details.

        A failed request leaves the previous reply intact. Notify the caller
        immediately after a successful request, even if the state read later
        fails, so useful serial and firmware details are not lost.
        """
        self._status = await self._controller.get_stove_status_for_stove(
            self._device_id, self._name
        )
        if on_status_received is not None:
            on_status_received(self._status)

    async def _async_read_state(self) -> None:
        """Fetch and retain state, leaving the previous reply intact on request failure."""
        self._state = await self._controller.get_stove_state_for_stove(
            self._device_id, self._name
        )

    async def async_refresh(
        self,
        m1_ping: SensorConfiguration | None,
        *,
        on_status_received: Callable[[Status | None], None] | None = None,
    ) -> None:
        """Ping the stove, then request its status and state together.

        Keep each successful reply even when the other request fails, but report
        the failed cycle to the caller. Login failures take priority, followed
        by server-requested waiting periods, then ordinary reading failures.
        This lets account recovery act on the most important problem.
        """
        try:
            await self.async_ping(m1_ping)
            self._is_cloud_connected = self._controller.is_authenticated
            # Wait for both outcomes so a quick reading failure cannot hide a login error.
            results = await asyncio.gather(
                self._async_read_status(on_status_received),
                self._async_read_state(),
                return_exceptions=True,
            )
            # These errors affect the entire account, not just one missing reading.
            for result in results:
                if isinstance(result, MaestroAuthenticationException):
                    raise result
            for result in results:
                if (
                    isinstance(result, MaestroConnectionException)
                    and result.retry_after is not None
                ):
                    raise result
            for result in results:
                if isinstance(result, BaseException):
                    raise result

            # Reaching the service does not prove the stove itself is connected.
            if self._status is not None and self._status.is_connected is not None:
                self._is_stove_connected = self._status.is_connected
        except MaestroAuthenticationException, MaestroConnectionException:
            # Retain replies for diagnostics, but do not present a failed cycle as online.
            self._is_cloud_connected = False
            raise

    async def async_activate_program(
        self,
        configuration_id: str | None,
        commands: list[ProgramCommand],
        callback_on_success: Callable[[], None] | None = None,
    ) -> None:
        """Send the supplied command batch to this stove through the existing client.

        Preserve the model addresses, values, and success callback unchanged.
        The controller owns retries and calls the callback after acceptance;
        this provider adds no retry loop or alternative connection.
        """
        if not self.live_enabled:
            raise FeatureUnavailable("Cloud commands are inactive for this stove")
        await self._controller.activate_program_with_commands_for_stove(
            self._device_id,
            self._model_id,
            configuration_id,
            self._sensor_set_type_id,
            commands,
            callback_on_success,
        )
