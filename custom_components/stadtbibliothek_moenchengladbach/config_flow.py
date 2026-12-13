"""Config flow for Stadtbibliothek Mönchengladbach."""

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
    CONF_EXCLUDED_BRANCHES,
    CONF_REMINDER_DAYS,
    CONF_UPDATE_MODE,
    DEFAULT_REMINDER_DAYS,
    DEFAULT_UPDATE_MODE,
    DOMAIN,
    LIBRARY_BRANCHES,
    UPDATE_DAILY,
    UPDATE_HOURLY,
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

    @staticmethod
    @callback
    def async_get_options_flow(config_entry) -> OptionsFlow:
        """Return the options flow."""
        return LibraryOptionsFlow()


class LibraryOptionsFlow(OptionsFlow):
    """Configure the polling schedule."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage integration options."""
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        current = self.config_entry.options.get(CONF_UPDATE_MODE, DEFAULT_UPDATE_MODE)
        reminder_days = self.config_entry.options.get(
            CONF_REMINDER_DAYS, DEFAULT_REMINDER_DAYS
        )
        excluded_branches = self.config_entry.options.get(
            CONF_EXCLUDED_BRANCHES, []
        )
        schema = vol.Schema(
            {
                vol.Required(CONF_UPDATE_MODE, default=current): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=[UPDATE_HOURLY, UPDATE_DAILY],
                        translation_key="update_mode",
                    )
                ),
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
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
