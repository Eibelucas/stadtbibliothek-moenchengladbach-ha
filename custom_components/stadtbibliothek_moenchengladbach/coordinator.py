"""Data coordinator for Stadtbibliothek Mönchengladbach."""

from __future__ import annotations

import logging
from datetime import datetime

from homeassistant.config_entries import ConfigEntry
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import (
    LibraryAccount,
    LibraryAuthenticationError,
    LibraryClient,
    LibraryConnectionError,
)
from .const import (
    CONF_UPDATE_MODE,
    DEFAULT_UPDATE_MODE,
    DOMAIN,
    HOURLY_INTERVAL,
    UPDATE_HOURLY,
)

_LOGGER = logging.getLogger(__name__)


class LibraryCoordinator(DataUpdateCoordinator[LibraryAccount]):
    """Coordinate updates from the library account."""

    def __init__(self, hass, entry: ConfigEntry, client: LibraryClient) -> None:
        mode = entry.options.get(CONF_UPDATE_MODE, DEFAULT_UPDATE_MODE)
        super().__init__(
            hass,
            logger=_LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=HOURLY_INTERVAL if mode == UPDATE_HOURLY else None,
        )
        self.client = client
        self.last_successful_update: datetime | None = None

    async def _async_update_data(self) -> LibraryAccount:
        try:
            account = await self.client.async_get_account()
        except LibraryAuthenticationError as err:
            raise ConfigEntryAuthFailed("Bibliotheks-Anmeldung fehlgeschlagen") from err
        except LibraryConnectionError as err:
            raise UpdateFailed("Stadtbibliothek ist nicht erreichbar") from err
        self.last_successful_update = dt_util.utcnow()
        return account
