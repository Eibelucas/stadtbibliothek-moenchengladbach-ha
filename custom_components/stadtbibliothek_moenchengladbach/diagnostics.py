"""Diagnostics support for Stadtbibliothek Mönchengladbach."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant

from .const import DOMAIN
from .coordinator import LibraryCoordinator

TO_REDACT = {CONF_USERNAME, CONF_PASSWORD, "unique_id"}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    """Return redacted diagnostics for a config entry."""
    coordinator: LibraryCoordinator | None = hass.data.get(DOMAIN, {}).get(
        entry.entry_id
    )
    payload: dict[str, Any] = {
        "entry": async_redact_data(
            {
                "entry_id": entry.entry_id,
                "title": entry.title,
                "unique_id": entry.unique_id,
                "data": dict(entry.data),
                "options": dict(entry.options),
            },
            TO_REDACT,
        ),
    }
    if coordinator is not None:
        payload["dashboard_snapshot"] = coordinator.build_dashboard_payload()
    return payload
