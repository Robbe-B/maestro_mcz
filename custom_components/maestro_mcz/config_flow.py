"""Config flow for maestro_mcz integration."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Mapping
from contextlib import suppress
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

import probatio as vol
from bleak.exc import BleakError
from homeassistant.components.labs import (
    EventLabsUpdatedData,
    async_is_preview_feature_enabled,
    async_subscribe_preview_feature,
)
from homeassistant.config_entries import (
    SOURCE_IMPORT,
    ConfigEntry,
    ConfigFlow,
    ConfigFlowContext,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)
from homeassistant.setup import async_setup_component

from .const import (
    CONF_BLE_ASSOCIATIONS,
    CONF_CONNECTION_PREFERENCE,
    DOMAIN,
    MOCKED_FOLDER,
    PREVIEW_BLE_PAIRING,
    BleConnectionPreference,
)
from .coordinator import (
    BlePairingConnection,
    MczRuntimeData,
    async_close_ble_pairing,
    async_reset_ble_connection_preferences,
    ble_address_owned,
    ble_pairing_connections,
)
from .maestro.ble.ble_client import MczBleClient
from .maestro.ble.controller.controller import async_identify_stove
from .maestro.cloud.controller.controller import (
    MaestroAuthenticationException,
    MaestroConnectionException,
    MaestroController,
)
from .maestro.cloud.controller.controller_interface import MaestroControllerInterface
from .maestro.cloud.model_matching import (
    BleModelEligibility,
    get_ble_model_eligibility,
)
from .maestro.cloud.responses.stove_info import Node
from .maestro.cloud.stove import CloudStove

if TYPE_CHECKING:
    from homeassistant.components.bluetooth import BluetoothServiceInfoBleak

_LOGGER = logging.getLogger(__name__)
STEP_USER_DATA_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_USERNAME): str,
        vol.Required(CONF_PASSWORD): str,
    }
)


def _connection_preference_schema(preference: str) -> vol.Schema:
    """Use the same native single-choice control for setup and later changes."""
    return vol.Schema(
        {
            vol.Required(
                CONF_CONNECTION_PREFERENCE, default=preference
            ): SelectSelector(
                SelectSelectorConfig(
                    options=[choice.value for choice in BleConnectionPreference],
                    mode=SelectSelectorMode.LIST,
                    translation_key="ble_connection_preference",
                )
            )
        }
    )


async def validate_input(hass: HomeAssistant, data: dict[str, Any]) -> dict[str, Any]:
    """Validate the user input allows us to connect.

    Data has the keys from STEP_USER_DATA_SCHEMA with values provided by the user.
    """
    session = async_get_clientsession(hass)
    controller: MaestroControllerInterface = MaestroController(
        session, data[CONF_USERNAME], data[CONF_PASSWORD]
    )
    try:
        await controller.retrieve_linked_stove_infos()

    except MaestroAuthenticationException as exc:
        raise InvalidAuth from exc
    except MaestroConnectionException as exc:
        raise CannotConnect from exc

    # Return info that you want to store in the config entry.
    return {"title": data[CONF_USERNAME]}


class MczFlowContext(ConfigFlowContext, total=False):
    """Reserve verified physical identity independently of discovery address."""

    ble_serial: str


class MCZConfigFlow(ConfigFlow, domain=DOMAIN):
    """Own account setup/import forms, entry identity and reauthentication.

    Validate credentials through a temporary controller; integration setup
    creates the long-lived account and polling coordinators.
    """

    VERSION = 1
    context: MczFlowContext

    def __init__(self) -> None:
        self._ble_address = ""
        self._ble_name = ""
        self._ble_entry_id: str | None = None
        self._ble_credentials: dict[str, str] = {}
        self._ble_stoves: dict[str, Node] = {}
        self._ble_stove: Node | None = None
        self._ble_task: asyncio.Task[str | None] | None = None
        self._ble_error: str | None = None
        self._ble_serial: str | None = None
        self._ble_match: tuple[str, str] | None = None
        self._ble_unsubscribe: Callable[[], None] | None = None
        self._ble_connection_preference = BleConnectionPreference.CLOUD_ONLY
        self._ble_connection: BlePairingConnection | None = None

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> MczOptionsFlow:
        """Offer per-stove connection settings through Home Assistant."""
        return MczOptionsFlow()

    @callback
    def async_remove(self) -> None:
        """Release the Labs listener when HA removes this setup flow."""
        if self._ble_unsubscribe is not None:
            self._ble_unsubscribe()
            self._ble_unsubscribe = None
        if self._ble_connection is not None:
            self.hass.async_create_background_task(
                async_close_ble_pairing(
                    self.hass, self._ble_address.casefold(), self._ble_connection
                ),
                "maestro_mcz temporary BLE cleanup",
            )
        super().async_remove()

    async def _async_ble_preview_toggled(
        self, event_data: EventLabsUpdatedData
    ) -> None:
        """Finish temporary-client cleanup before discarding a disabled setup."""
        if event_data["enabled"]:
            return
        if self._ble_unsubscribe is not None:
            self._ble_unsubscribe()
            self._ble_unsubscribe = None
        if self._ble_task is not None and not self._ble_task.done():
            self._ble_task.cancel()
            with suppress(asyncio.CancelledError):
                await self._ble_task
        if any(
            progress["flow_id"] == self.flow_id
            for progress in self.hass.config_entries.flow.async_progress()
        ):
            self.hass.config_entries.flow.async_abort(self.flow_id)
        if (
            async_is_preview_feature_enabled(self.hass, DOMAIN, PREVIEW_BLE_PAIRING)
            and "bluetooth" in self.hass.config.components
        ):
            from homeassistant.components import bluetooth

            bluetooth.async_rediscover_address(self.hass, self._ble_address)

    def _ble_serial_in_progress(self, serial: str) -> bool:
        return any(
            progress["context"].get("ble_serial") == serial
            for progress in self._async_in_progress()
        )

    def _ble_entries(self) -> list[ConfigEntry]:
        return [
            entry
            for entry in self._async_current_entries()
            if entry.source != SOURCE_IMPORT
            and MOCKED_FOLDER not in entry.data
            and isinstance(entry.data.get(CONF_USERNAME), str)
        ]

    def _ble_is_associated(self, *, serial: str | None = None) -> bool:
        for entry in self._async_current_entries():
            for code, association in entry.data.get(CONF_BLE_ASSOCIATIONS, {}).items():
                if (
                    code == serial
                    or association["address"].upper() == self._ble_address
                ):
                    return True
        return False

    def _ble_has_account_conflict(self) -> bool:
        """Check every stove a newly added account would discover during setup."""
        assert self._ble_stove is not None
        registry = dr.async_get(self.hass)
        codes = (
            self._ble_stoves
            if self._ble_entry_id is None
            else (self._ble_stove.unique_code,)
        )
        return any(
            (device := registry.async_get_device(identifiers={(DOMAIN, code)}))
            is not None
            and self._ble_entry_id not in device.config_entries
            for code in codes
            if code is not None
        )

    def _ble_stove_display_name(self, code: str, fallback: str) -> str:
        """Respect the current HA device name without changing physical identity."""
        device = dr.async_get(self.hass).async_get_device(identifiers={(DOMAIN, code)})
        return (device.name_by_user or device.name or fallback) if device else fallback

    def _ble_discovery_match(self) -> tuple[ConfigEntry, CloudStove] | None:
        """Require one cached account/stove match before skipping account selection."""
        matches: list[tuple[ConfigEntry, CloudStove]] = []
        normalized_address = self._ble_address.replace(":", "").casefold()
        for entry in self._ble_entries():
            runtime = getattr(entry, "runtime_data", None)
            if not isinstance(runtime, MczRuntimeData) or runtime.account is None:
                continue
            for stove in runtime.account.stoves.values():
                if (
                    stove.mac_address_ble
                    and stove.mac_address_ble.replace(":", "").casefold()
                    == normalized_address
                ):
                    matches.append((entry, stove))
        return matches[0] if len(matches) == 1 else None

    def _ble_match_is_current(self) -> bool:
        match = self._ble_discovery_match()
        return (
            match is not None
            and (match[0].entry_id, match[1].UniqueCode) == self._ble_match
            and all(
                match[0].data.get(key) == value
                for key, value in self._ble_credentials.items()
            )
        )

    async def async_step_bluetooth(
        self, discovery_info: BluetoothServiceInfoBleak
    ) -> ConfigFlowResult:
        """Gate discovery before any account or hardware activity."""
        if not async_is_preview_feature_enabled(self.hass, DOMAIN, PREVIEW_BLE_PAIRING):
            return self.async_abort(reason="ble_disabled")
        self._ble_unsubscribe = async_subscribe_preview_feature(
            self.hass, DOMAIN, PREVIEW_BLE_PAIRING, self._async_ble_preview_toggled
        )
        if not discovery_info.connectable:
            return self.async_abort(reason="ble_not_connectable")
        self._ble_address = discovery_info.address.upper()
        await self.async_set_unique_id(f"ble:{self._ble_address}")
        self._abort_if_unique_id_configured(error="ble_already_associated")
        if self._ble_is_associated():
            return self.async_abort(reason="ble_already_associated")
        self._ble_name = f"{discovery_info.name} ({discovery_info.address})"
        if (match := self._ble_discovery_match()) is not None:
            entry, stove = match
            self._ble_match = (entry.entry_id, stove.UniqueCode)
            self._ble_entry_id = entry.entry_id
            self._ble_credentials = {
                CONF_USERNAME: entry.data[CONF_USERNAME],
                CONF_PASSWORD: entry.data[CONF_PASSWORD],
            }
            self._ble_name = (
                f"{self._ble_stove_display_name(stove.UniqueCode, stove.Name)}"
                f" ({discovery_info.address})"
            )
        self.context["title_placeholders"] = {"name": self._ble_name}
        if self._ble_match is not None:
            return await self.async_step_bluetooth_existing_confirm()
        return await self.async_step_bluetooth_confirm()

    async def async_step_bluetooth_existing_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Reuse the uniquely matched account only after explicit confirmation."""
        if not async_is_preview_feature_enabled(self.hass, DOMAIN, PREVIEW_BLE_PAIRING):
            return self.async_abort(reason="ble_disabled")
        if not self._ble_match_is_current():
            return self.async_abort(reason="ble_match_changed")
        assert self._ble_match is not None
        entry = self.hass.config_entries.async_get_entry(self._ble_match[0])
        assert entry is not None
        errors: dict[str, str] = {}
        if user_input is not None:
            error = await self._async_ble_load_account()
            if not async_is_preview_feature_enabled(
                self.hass, DOMAIN, PREVIEW_BLE_PAIRING
            ):
                return self.async_abort(reason="ble_disabled")
            if not self._ble_match_is_current():
                return self.async_abort(reason="ble_match_changed")
            if error is None:
                node = self._ble_stoves.get(self._ble_match[1])
                if (
                    node is None
                    or not node.mac_address_ble
                    or node.mac_address_ble.replace(":", "").casefold()
                    != self._ble_address.replace(":", "").casefold()
                ):
                    return self.async_abort(reason="ble_match_changed")
                return await self.async_step_ble_stove({"stove": node.unique_code})
            errors["base"] = error
        return self.async_show_form(
            step_id="bluetooth_existing_confirm",
            data_schema=vol.Schema({}),
            description_placeholders={
                "name": self._ble_name,
                "account": entry.title,
            },
            errors=errors,
        )

    async def async_step_bluetooth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if not async_is_preview_feature_enabled(self.hass, DOMAIN, PREVIEW_BLE_PAIRING):
            return self.async_abort(reason="ble_disabled")
        if user_input is not None:
            return await self.async_step_ble_account()
        return self.async_show_form(
            step_id="bluetooth_confirm",
            data_schema=vol.Schema({}),
            description_placeholders={"name": self._ble_name},
        )

    async def async_step_ble_account(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if not async_is_preview_feature_enabled(self.hass, DOMAIN, PREVIEW_BLE_PAIRING):
            return self.async_abort(reason="ble_disabled")
        if not self._ble_entries():
            return await self.async_step_ble_cloud()
        return self.async_show_menu(
            step_id="ble_account",
            menu_options=["ble_existing_account", "ble_cloud"],
        )

    async def async_step_ble_existing_account(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Use a saved account without replacing its credentials or entry identity."""
        if not async_is_preview_feature_enabled(self.hass, DOMAIN, PREVIEW_BLE_PAIRING):
            return self.async_abort(reason="ble_disabled")
        entries = {entry.entry_id: entry for entry in self._ble_entries()}
        errors: dict[str, str] = {}
        if user_input is not None:
            entry = entries.get(user_input["account"])
            if entry is None:
                return self.async_abort(reason="ble_account_changed")
            self._ble_entry_id = entry.entry_id
            self._ble_credentials = {
                CONF_USERNAME: entry.data[CONF_USERNAME],
                CONF_PASSWORD: entry.data[CONF_PASSWORD],
            }
            error = await self._async_ble_load_account()
            if not async_is_preview_feature_enabled(
                self.hass, DOMAIN, PREVIEW_BLE_PAIRING
            ):
                return self.async_abort(reason="ble_disabled")
            if error is None:
                return await self.async_step_ble_stove()
            errors["base"] = error
        return self.async_show_form(
            step_id="ble_existing_account",
            data_schema=vol.Schema(
                {
                    vol.Required("account"): vol.In(
                        {key: entry.title for key, entry in entries.items()}
                    )
                }
            ),
            errors=errors,
        )

    async def async_step_ble_cloud(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Require initial Cloud onboarding; never create an account before BLE confirmation."""
        if not async_is_preview_feature_enabled(self.hass, DOMAIN, PREVIEW_BLE_PAIRING):
            return self.async_abort(reason="ble_disabled")
        errors: dict[str, str] = {}
        if user_input is not None:
            if any(
                entry.data[CONF_USERNAME] == user_input[CONF_USERNAME]
                for entry in self._ble_entries()
            ):
                errors["base"] = "ble_account_exists"
            else:
                self._ble_entry_id = None
                self._ble_credentials = {
                    CONF_USERNAME: user_input[CONF_USERNAME],
                    CONF_PASSWORD: user_input[CONF_PASSWORD],
                }
                error = await self._async_ble_load_account()
                if not async_is_preview_feature_enabled(
                    self.hass, DOMAIN, PREVIEW_BLE_PAIRING
                ):
                    return self.async_abort(reason="ble_disabled")
                if error is None:
                    return await self.async_step_ble_stove()
                errors["base"] = error
        return self.async_show_form(
            step_id="ble_cloud", data_schema=STEP_USER_DATA_SCHEMA, errors=errors
        )

    def _ble_cloud_controller(self) -> MaestroController:
        return MaestroController(
            async_get_clientsession(self.hass),
            self._ble_credentials[CONF_USERNAME],
            self._ble_credentials[CONF_PASSWORD],
        )

    async def _async_ble_load_account(self) -> str | None:
        try:
            infos = await self._ble_cloud_controller().retrieve_linked_stove_infos(
                require_unique_codes=True
            )
        except MaestroAuthenticationException:
            return "ble_invalid_auth"
        except MaestroConnectionException:
            return "ble_cannot_connect"
        except (KeyError, TypeError, ValueError):
            _LOGGER.warning(
                "Invalid linked-stove metadata during BLE setup", exc_info=True
            )
            return "ble_invalid_metadata"
        self._ble_stoves = {}
        for info in infos:
            node = info.node
            if (
                node is None
                or not node.unique_code
                or node.unique_code in self._ble_stoves
            ):
                return "ble_invalid_metadata"
            self._ble_stoves[node.unique_code] = node
        return None if self._ble_stoves else "ble_no_stoves"

    async def async_step_ble_stove(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show confirmed Cloud stove names rather than guessing from advertisements."""
        if not async_is_preview_feature_enabled(self.hass, DOMAIN, PREVIEW_BLE_PAIRING):
            return self.async_abort(reason="ble_disabled")
        if user_input is not None:
            self._ble_stove = self._ble_stoves[user_input["stove"]]
            if self._ble_is_associated(serial=self._ble_stove.unique_code):
                return self.async_abort(reason="ble_already_associated")
            if self._ble_has_account_conflict():
                return self.async_abort(reason="ble_stove_configured")
            return await self.async_step_ble_pairing_prepare()
        return self.async_show_form(
            step_id="ble_stove",
            data_schema=vol.Schema(
                {
                    vol.Required("stove"): vol.In(
                        {
                            code: node.name or code
                            for code, node in self._ble_stoves.items()
                        }
                    )
                }
            ),
            description_placeholders={"account": self._ble_credentials[CONF_USERNAME]},
        )

    def _ble_placeholders(self) -> dict[str, str]:
        assert self._ble_stove is not None
        account_name = self._ble_credentials[CONF_USERNAME]
        if (
            self._ble_entry_id is not None
            and (entry := self.hass.config_entries.async_get_entry(self._ble_entry_id))
            is not None
            and entry.title != account_name
        ):
            account_name = f"{entry.title} ({account_name})"
        return {
            "name": self._ble_stove_display_name(
                self._ble_stove.unique_code or "",
                self._ble_stove.name or self._ble_stove.unique_code or self._ble_name,
            ),
            "account": account_name,
            "address": self._ble_address,
        }

    async def async_step_ble_pairing_prepare(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if not async_is_preview_feature_enabled(self.hass, DOMAIN, PREVIEW_BLE_PAIRING):
            return self.async_abort(reason="ble_disabled")
        if self._ble_match is not None and not self._ble_match_is_current():
            return self.async_abort(reason="ble_match_changed")
        if user_input is not None:
            self._ble_task = None
            self._ble_error = None
            self._ble_serial = None
            self.context.pop("ble_serial", None)
            return await self.async_step_ble_identify()
        return self.async_show_form(
            step_id="ble_pairing_prepare",
            data_schema=vol.Schema({}),
            description_placeholders=self._ble_placeholders(),
            errors={"base": self._ble_error} if self._ble_error else {},
        )

    async def _async_ble_verify(self) -> str | None:
        """Validate generation before connecting, then compare actual physical identity."""
        assert self._ble_stove is not None
        node = self._ble_stove
        if not node.model_id or not node.sensor_set_type_id:
            return "ble_invalid_metadata"
        try:
            address = self._ble_address.casefold()
            connections = ble_pairing_connections(self.hass)
            if (previous := connections.get(address)) is not None:
                if previous.task is not None and not previous.task.done():
                    return "ble_in_progress"
                if not await async_close_ble_pairing(self.hass, address, previous):
                    return "ble_pairing_failed"
            if ble_address_owned(self.hass, address):
                return "ble_pairing_failed"
            model = await self._ble_cloud_controller().get_stove_model_for_stove(
                node.model_id, node.name or node.unique_code or ""
            )
            eligibility = get_ble_model_eligibility(
                model, node.model_id, node.sensor_set_type_id
            )
            if eligibility is not BleModelEligibility.CONFIRMED:
                return {
                    BleModelEligibility.INVALID_METADATA: "ble_invalid_metadata",
                    BleModelEligibility.M1_UNSUPPORTED: "ble_m1_unsupported",
                    BleModelEligibility.M2_UNCONFIRMED: "ble_m2_unconfirmed",
                }[eligibility]
            if not async_is_preview_feature_enabled(
                self.hass, DOMAIN, PREVIEW_BLE_PAIRING
            ):
                return "ble_disabled"
            if not await async_setup_component(self.hass, "bluetooth_adapters", {}):
                return "ble_not_available"
            if not async_is_preview_feature_enabled(
                self.hass, DOMAIN, PREVIEW_BLE_PAIRING
            ):
                return "ble_disabled"
            from homeassistant.components import bluetooth

            device = bluetooth.async_ble_device_from_address(
                self.hass, self._ble_address, connectable=True
            )
            if device is None:
                return "ble_not_available"
            if ble_address_owned(self.hass, address):
                return "ble_pairing_failed"
            connection = self._ble_connection = BlePairingConnection(
                MczBleClient(), asyncio.current_task()
            )
            connections[address] = connection
            try:
                serial = await async_identify_stove(device, client=connection.client)
            finally:
                if (
                    not connection.client.owns_connection
                    and connections.get(address) is connection
                ):
                    del connections[address]
        except MaestroAuthenticationException:
            return "ble_invalid_auth"
        except MaestroConnectionException:
            return "ble_cannot_connect"
        except (KeyError, TypeError, ValueError):
            _LOGGER.warning(
                "Invalid stove model during BLE identification", exc_info=True
            )
            return "ble_invalid_metadata"
        except (BleakError, TimeoutError):
            _LOGGER.debug("Unable to identify discovered BLE stove", exc_info=True)
            return "ble_pairing_failed"
        if serial != node.unique_code:
            return "ble_stove_mismatch"
        if self._ble_serial_in_progress(serial):
            return "ble_in_progress"
        self._ble_serial = serial
        self.context["ble_serial"] = serial
        return None

    async def async_step_ble_identify(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if not async_is_preview_feature_enabled(
            self.hass, DOMAIN, PREVIEW_BLE_PAIRING
        ) or (self._ble_task is not None and self._ble_task.cancelled()):
            self._ble_error = "ble_disabled"
            return self.async_show_progress_done(next_step_id="ble_pairing_prepare")
        if self._ble_task is None or not self._ble_task.done():
            if self._ble_task is None:
                self._ble_task = self.hass.async_create_task(self._async_ble_verify())
            return self.async_show_progress(
                step_id="ble_identify",
                progress_action="ble_identify",
                progress_task=self._ble_task,
                description_placeholders=self._ble_placeholders(),
            )
        self._ble_error = self._ble_task.result()
        return self.async_show_progress_done(
            next_step_id=(
                "ble_pairing_prepare"
                if self._ble_error
                else "ble_connection_preference"
            )
        )

    async def async_step_ble_connection_preference(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Keep a validated preference in the flow until the separate final save."""
        if not async_is_preview_feature_enabled(self.hass, DOMAIN, PREVIEW_BLE_PAIRING):
            return self.async_abort(reason="ble_disabled")
        assert self._ble_serial is not None
        if user_input is not None:
            self._ble_connection_preference = BleConnectionPreference(
                user_input[CONF_CONNECTION_PREFERENCE]
            )
            return await self.async_step_ble_review()
        return self.async_show_form(
            step_id="ble_connection_preference",
            data_schema=_connection_preference_schema(
                self._ble_connection_preference.value
            ),
            description_placeholders=self._ble_placeholders(),
        )

    async def async_step_ble_review(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Activate the selected mode only after confirming the verified association."""
        if not async_is_preview_feature_enabled(self.hass, DOMAIN, PREVIEW_BLE_PAIRING):
            return self.async_abort(reason="ble_disabled")
        if self._ble_match is not None and not self._ble_match_is_current():
            return self.async_abort(reason="ble_match_changed")
        assert self._ble_stove is not None and self._ble_serial is not None
        if self._ble_has_account_conflict():
            return self.async_abort(reason="ble_stove_configured")
        if self._ble_is_associated(serial=self._ble_serial):
            return self.async_abort(reason="ble_already_associated")
        if self._ble_serial_in_progress(self._ble_serial):
            return self.async_abort(reason="already_in_progress")
        if user_input is None:
            return self.async_show_form(
                step_id="ble_review",
                data_schema=vol.Schema({}),
                description_placeholders=self._ble_placeholders(),
            )
        association = {
            "address": self._ble_address,
            "serial_number": self._ble_serial,
            "model_id": self._ble_stove.model_id,
            "sensor_set_type_id": self._ble_stove.sensor_set_type_id,
            CONF_CONNECTION_PREFERENCE: self._ble_connection_preference.value,
        }
        if self._ble_entry_id is not None:
            entry = self.hass.config_entries.async_get_entry(self._ble_entry_id)
            if entry is None or any(
                entry.data.get(key) != value
                for key, value in self._ble_credentials.items()
            ):
                return self.async_abort(reason="ble_account_changed")
            associations = {
                **entry.data.get(CONF_BLE_ASSOCIATIONS, {}),
                self._ble_serial: association,
            }
            discovery_keys = entry.discovery_keys
            # HA cannot attach this key automatically: the account uses a username,
            # while the Bluetooth flow uses the address as its unique ID.
            if discovery_key := self.context.get("discovery_key"):
                known_keys = discovery_keys.get(discovery_key.domain, ())
                if discovery_key not in known_keys:
                    discovery_keys = MappingProxyType(
                        {
                            **discovery_keys,
                            discovery_key.domain: (*known_keys, discovery_key),
                        }
                    )
            self.hass.config_entries.async_update_entry(
                entry,
                data={**entry.data, CONF_BLE_ASSOCIATIONS: associations},
                discovery_keys=discovery_keys,
            )
            return self.async_abort(
                reason="ble_associated",
                description_placeholders=self._ble_placeholders(),
            )
        await self.async_set_unique_id(self._ble_credentials[CONF_USERNAME])
        if not async_is_preview_feature_enabled(self.hass, DOMAIN, PREVIEW_BLE_PAIRING):
            return self.async_abort(reason="ble_disabled")
        self._abort_if_unique_id_configured()
        return self.async_create_entry(
            title=self._ble_credentials[CONF_USERNAME],
            description="ble_associated",
            description_placeholders=self._ble_placeholders(),
            data={
                **self._ble_credentials,
                CONF_BLE_ASSOCIATIONS: {self._ble_serial: association},
            },
        )

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the initial step."""
        if user_input is None:
            return self.async_show_form(
                step_id="user", data_schema=STEP_USER_DATA_SCHEMA
            )

        errors = {}

        try:
            info = await validate_input(self.hass, user_input)
        except CannotConnect:
            errors["base"] = "cannot_connect"
        except InvalidAuth:
            errors["base"] = "invalid_auth"
        except Exception:  # pylint: disable=broad-except
            _LOGGER.exception("Unexpected exception")
            errors["base"] = "unknown"
        else:
            await self.async_set_unique_id(user_input["username"])
            self._abort_if_unique_id_configured()
            return self.async_create_entry(title=info["title"], data=user_input)

        return self.async_show_form(
            step_id="user", data_schema=STEP_USER_DATA_SCHEMA, errors=errors
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Recover the existing cloud account without changing its identity."""
        entry = self._get_reauth_entry()
        if entry.source == SOURCE_IMPORT or MOCKED_FOLDER in entry.data:
            return self.async_abort(reason="reauth_not_supported")
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Validate a replacement password for the saved Maestro username."""
        entry = self._get_reauth_entry()
        username = entry.data[CONF_USERNAME]
        errors: dict[str, str] = {}

        if user_input is not None:
            credentials = {
                CONF_USERNAME: username,
                CONF_PASSWORD: user_input[CONF_PASSWORD],
            }
            try:
                await validate_input(self.hass, credentials)
            except CannotConnect:
                errors["base"] = "cannot_connect"
            except InvalidAuth:
                errors["base"] = "invalid_auth"
            else:
                await self.async_set_unique_id(username)
                self._abort_if_unique_id_mismatch()
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_PASSWORD: user_input[CONF_PASSWORD]}
                )

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required(CONF_PASSWORD): str}),
            description_placeholders={CONF_USERNAME: username},
            errors=errors,
        )

    async def async_step_import(self, import_data: dict[str, Any]) -> ConfigFlowResult:
        """Handle a flow initiated by the async_setup code."""

        # 1. Set a unique ID based on something static (IP, MAC, or a fixed string)
        await self.async_set_unique_id(import_data[CONF_HOST])

        # 2. This helper immediately stops the flow if the ID is already in HA
        self._abort_if_unique_id_configured()

        # 3. If not already there, create the entry
        return self.async_create_entry(
            title=f"Hub ({import_data[CONF_HOST]})", data=import_data
        )


class MczOptionsFlow(OptionsFlow):
    """Edit one verified stove without replacing unrelated account settings."""

    def __init__(self) -> None:
        self._entry: ConfigEntry | None = None
        self._credentials: dict[str, Any] = {}
        self._unique_id: str | None = None
        self._stove_code: str | None = None
        self._association: dict[str, Any] | None = None
        self._unsubscribe: Callable[[], None] | None = None

    @callback
    def async_remove(self) -> None:
        """Release the preview subscription when either options screen closes."""
        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None
        super().async_remove()

    async def _async_preview_toggled(self, event: EventLabsUpdatedData) -> None:
        if not event["enabled"]:
            self.hass.config_entries.options.async_abort(self.flow_id)

    @staticmethod
    def _verified_associations(entry: ConfigEntry) -> dict[str, dict[str, Any]]:
        """Accept saved physical-identity records without needing an online stove."""
        if entry.source == SOURCE_IMPORT or MOCKED_FOLDER in entry.data:
            return {}
        associations = entry.data.get(CONF_BLE_ASSOCIATIONS)
        if not isinstance(associations, Mapping):
            return {}
        return {
            code: dict(association)
            for code, association in associations.items()
            if isinstance(code, str)
            and code
            and isinstance(association, Mapping)
            and association.get("serial_number") == code
            and all(
                isinstance(association.get(key), str) and association[key].strip()
                for key in ("address", "model_id", "sensor_set_type_id")
            )
        }

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Offer connection choices only while the Bluetooth preview is enabled."""
        entry = self.hass.config_entries.async_get_entry(self._config_entry_id)
        if entry is None:
            return self.async_abort(reason="ble_account_changed")
        if not async_is_preview_feature_enabled(self.hass, DOMAIN, PREVIEW_BLE_PAIRING):
            async_reset_ble_connection_preferences(self.hass, entry)
            return self.async_abort(reason="ble_disabled")
        if self._unsubscribe is None:
            self._unsubscribe = async_subscribe_preview_feature(
                self.hass, DOMAIN, PREVIEW_BLE_PAIRING, self._async_preview_toggled
            )
        associations = self._verified_associations(entry)
        if not associations:
            return self.async_abort(reason="ble_no_associations")
        if user_input is not None:
            code = user_input["stove"]
            if code not in associations:
                return self.async_abort(reason="ble_association_changed")
            self._entry = entry
            self._unique_id = entry.unique_id
            self._credentials = {
                key: entry.data.get(key) for key in (CONF_USERNAME, CONF_PASSWORD)
            }
            self._stove_code = code
            self._association = associations[code]
            return await self.async_step_connection_preference()
        registry = dr.async_get(self.hass)
        choices: list[SelectOptionDict] = []
        for code in associations:
            device = registry.async_get_device_by_identifier(
                (DOMAIN, code), entry.entry_id
            )
            name = (device.name_by_user or device.name) if device else None
            choices.append(
                {"value": code, "label": f"{name} ({code})" if name else code}
            )
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required("stove"): SelectSelector(
                        SelectSelectorConfig(
                            options=choices, mode=SelectSelectorMode.LIST
                        )
                    )
                }
            ),
        )

    async def async_step_connection_preference(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Revalidate and atomically change only the selected saved association."""
        if not async_is_preview_feature_enabled(self.hass, DOMAIN, PREVIEW_BLE_PAIRING):
            return self.async_abort(reason="ble_disabled")
        entry = self.hass.config_entries.async_get_entry(self._config_entry_id)
        if (
            entry is None
            or entry is not self._entry
            or entry.unique_id != self._unique_id
            or any(
                entry.data.get(key) != value for key, value in self._credentials.items()
            )
        ):
            return self.async_abort(reason="ble_account_changed")
        assert self._stove_code is not None and self._association is not None
        current = self._verified_associations(entry).get(self._stove_code)
        if current is None or current != self._association:
            return self.async_abort(reason="ble_association_changed")
        if user_input is not None:
            preference = BleConnectionPreference(user_input[CONF_CONNECTION_PREFERENCE])
            associations = {
                **entry.data[CONF_BLE_ASSOCIATIONS],
                self._stove_code: {
                    **current,
                    CONF_CONNECTION_PREFERENCE: preference.value,
                },
            }
            self.hass.config_entries.async_update_entry(
                entry, data={**entry.data, CONF_BLE_ASSOCIATIONS: associations}
            )
            return self.async_create_entry(title="", data=dict(entry.options))
        preference = current.get(
            CONF_CONNECTION_PREFERENCE, BleConnectionPreference.CLOUD_ONLY.value
        )
        return self.async_show_form(
            step_id="connection_preference",
            data_schema=_connection_preference_schema(preference),
        )


class CannotConnect(HomeAssistantError):
    """Represent a service connection failure as a config-flow form error."""


class InvalidAuth(HomeAssistantError):
    """Represent rejected credentials as a config-flow form error."""
