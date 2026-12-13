"""Config and options flow for Stadtbibliothek Mönchengladbach."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import callback
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_create_clientsession
import voluptuous as vol

from .api import LibraryAuthenticationError, LibraryClient, LibraryConnectionError
from .const import (
    CONF_AUTO_RENEW,
    CONF_AUTO_RENEW_DAYS,
    CONF_DAILY_UPDATE_TIME,
    CONF_DEFAULT_PICKUP_BRANCH,
    CONF_DEMO_MODE,
    CONF_EXCLUDED_BRANCHES,
    CONF_NOTIFY_SERVICE,
    CONF_REMINDER_DAYS,
    CONF_UPDATE_INTERVAL_HOURS,
    CONF_UPDATE_MODE,
    CONF_WATCHLIST_QUERIES,
    DEFAULT_AUTO_RENEW,
    DEFAULT_AUTO_RENEW_DAYS,
    DEFAULT_DAILY_UPDATE_TIME,
    DEFAULT_DEMO_MODE,
    DEFAULT_PICKUP_BRANCH,
    DEFAULT_REMINDER_DAYS,
    DEFAULT_UPDATE_INTERVAL_HOURS,
    DEFAULT_UPDATE_MODE,
    DOMAIN,
    LIBRARY_BRANCHES,
    UPDATE_DAILY,
    UPDATE_HOURLY,
    UPDATE_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)


async def _async_validate_credentials(hass, username: str, password: str) -> None:
    """Validate credentials with an isolated cookie session."""
    session = async_create_clientsession(hass, auto_cleanup=False)
    client = LibraryClient(session, username, password)
    try:
        await client.async_get_account()
    finally:
        await client.async_close()


class LibraryConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle the library configuration flow."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Collect and verify library credentials."""
        errors: dict[str, str] = {}
        if user_input is not None:
            await self.async_set_unique_id(user_input[CONF_USERNAME])
            self._abort_if_unique_id_configured()
            try:
                await _async_validate_credentials(
                    self.hass,
                    user_input[CONF_USERNAME],
                    user_input[CONF_PASSWORD],
                )
            except LibraryAuthenticationError:
                errors["base"] = "invalid_auth"
            except LibraryConnectionError:
                errors["base"] = "cannot_connect"
            except Exception:
                _LOGGER.exception("Unexpected error while validating library credentials")
                errors["base"] = "unknown"
            else:
                return self.async_create_entry(
                    title="Stadtbibliothek Mönchengladbach", data=user_input
                )

        schema = vol.Schema(
            {
                vol.Required(CONF_USERNAME): str,
                vol.Required(CONF_PASSWORD): selector.TextSelector(
                    selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
                ),
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_reauth(
        self, entry_data: dict[str, Any]
    ) -> ConfigFlowResult:
        """Start reauthentication for an existing account."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Validate and store a replacement password."""
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                await _async_validate_credentials(
                    self.hass,
                    entry.data[CONF_USERNAME],
                    user_input[CONF_PASSWORD],
                )
            except LibraryAuthenticationError:
                errors["base"] = "invalid_auth"
            except LibraryConnectionError:
                errors["base"] = "cannot_connect"
            except Exception:
                _LOGGER.exception("Unexpected error while validating library credentials")
                errors["base"] = "unknown"
            else:
                return self.async_update_reload_and_abort(
                    entry,
                    data_updates={CONF_PASSWORD: user_input[CONF_PASSWORD]},
                )

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_PASSWORD): selector.TextSelector(
                        selector.TextSelectorConfig(
                            type=selector.TextSelectorType.PASSWORD
                        )
                    )
                }
            ),
            description_placeholders={"username": entry.data[CONF_USERNAME]},
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Allow changing card number and password from the UI."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                await _async_validate_credentials(
                    self.hass,
                    user_input[CONF_USERNAME],
                    user_input[CONF_PASSWORD],
                )
            except LibraryAuthenticationError:
                errors["base"] = "invalid_auth"
            except LibraryConnectionError:
                errors["base"] = "cannot_connect"
            except Exception:
                _LOGGER.exception("Unexpected error while reconfiguring library account")
                errors["base"] = "unknown"
            else:
                await self.async_set_unique_id(user_input[CONF_USERNAME])
                self._abort_if_unique_id_mismatch(reason="wrong_account")
                return self.async_update_reload_and_abort(
                    entry,
                    data_updates={
                        CONF_USERNAME: user_input[CONF_USERNAME],
                        CONF_PASSWORD: user_input[CONF_PASSWORD],
                    },
                )

        schema = vol.Schema(
            {
                vol.Required(
                    CONF_USERNAME, default=entry.data.get(CONF_USERNAME, "")
                ): str,
                vol.Required(CONF_PASSWORD): selector.TextSelector(
                    selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
                ),
            }
        )
        return self.async_show_form(
            step_id="reconfigure", data_schema=schema, errors=errors
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry) -> OptionsFlow:
        """Return the options flow."""
        return LibraryOptionsFlow()


class LibraryOptionsFlow(OptionsFlow):
    """Configure polling schedule, notifications, branches, watchlists & auto-renew."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage integration options."""
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        opts = self.config_entry.options
        current = opts.get(CONF_UPDATE_MODE, DEFAULT_UPDATE_MODE)
        interval_hours = int(
            opts.get(CONF_UPDATE_INTERVAL_HOURS, DEFAULT_UPDATE_INTERVAL_HOURS)
        )
        daily_time = str(opts.get(CONF_DAILY_UPDATE_TIME, DEFAULT_DAILY_UPDATE_TIME))
        if len(daily_time) == 5:
            daily_time = f"{daily_time}:00"
        reminder_days = int(opts.get(CONF_REMINDER_DAYS, DEFAULT_REMINDER_DAYS))
        excluded_branches = list(opts.get(CONF_EXCLUDED_BRANCHES, []))
        default_pickup = opts.get(CONF_DEFAULT_PICKUP_BRANCH) or next(
            (b for b in LIBRARY_BRANCHES if b not in excluded_branches),
            DEFAULT_PICKUP_BRANCH,
        )
        notify_service = str(opts.get(CONF_NOTIFY_SERVICE, "") or "")
        auto_renew = bool(opts.get(CONF_AUTO_RENEW, DEFAULT_AUTO_RENEW))
        auto_renew_days = int(opts.get(CONF_AUTO_RENEW_DAYS, DEFAULT_AUTO_RENEW_DAYS))
        demo_mode = bool(opts.get(CONF_DEMO_MODE, DEFAULT_DEMO_MODE))
        raw_watchlist = opts.get(CONF_WATCHLIST_QUERIES, "")
        if isinstance(raw_watchlist, list):
            watchlist_text = "\n".join(str(q) for q in raw_watchlist)
        else:
            watchlist_text = str(raw_watchlist or "")

        schema = vol.Schema(
            {
                vol.Required(CONF_UPDATE_MODE, default=current): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=[UPDATE_HOURLY, UPDATE_INTERVAL, UPDATE_DAILY],
                        translation_key="update_mode",
                    )
                ),
                vol.Required(
                    CONF_UPDATE_INTERVAL_HOURS, default=interval_hours
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=1,
                        max=24,
                        step=1,
                        mode=selector.NumberSelectorMode.BOX,
                        unit_of_measurement="Std.",
                    )
                ),
                vol.Required(
                    CONF_DAILY_UPDATE_TIME, default=daily_time
                ): selector.TimeSelector(),
                vol.Required(
                    CONF_REMINDER_DAYS, default=reminder_days
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0,
                        max=30,
                        step=1,
                        mode=selector.NumberSelectorMode.BOX,
                        unit_of_measurement="Tage",
                    )
                ),
                vol.Required(
                    CONF_EXCLUDED_BRANCHES, default=excluded_branches
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=LIBRARY_BRANCHES,
                        multiple=True,
                    )
                ),
                vol.Required(
                    CONF_DEFAULT_PICKUP_BRANCH, default=default_pickup
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=LIBRARY_BRANCHES,
                    )
                ),
                vol.Optional(
                    CONF_NOTIFY_SERVICE, default=notify_service
                ): selector.TextSelector(),
                vol.Required(
                    CONF_AUTO_RENEW, default=auto_renew
                ): selector.BooleanSelector(),
                vol.Required(
                    CONF_AUTO_RENEW_DAYS, default=auto_renew_days
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0,
                        max=14,
                        step=1,
                        mode=selector.NumberSelectorMode.BOX,
                        unit_of_measurement="Tage",
                    )
                ),
                vol.Optional(
                    CONF_WATCHLIST_QUERIES, default=watchlist_text
                ): selector.TextSelector(
                    selector.TextSelectorConfig(multiline=True)
                ),
                vol.Required(
                    CONF_DEMO_MODE, default=demo_mode
                ): selector.BooleanSelector(),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
