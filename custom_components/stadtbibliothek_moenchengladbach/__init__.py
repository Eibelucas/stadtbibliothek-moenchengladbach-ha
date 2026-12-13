"""Stadtbibliothek Mönchengladbach integration."""

from __future__ import annotations

from datetime import datetime

from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .api import LibraryClient
from .const import (
    CONF_EXCLUDED_BRANCHES,
    CONF_UPDATE_MODE,
    CONF_REMINDER_DAYS,
    DAILY_UPDATE_HOUR,
    DEFAULT_REMINDER_DAYS,
    DEFAULT_UPDATE_MODE,
    DOMAIN,
    PLATFORMS,
    UPDATE_DAILY,
)
from .coordinator import LibraryCoordinator


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up the integration from a config entry."""
    session = async_create_clientsession(hass, auto_cleanup=False)
    client = LibraryClient(
        session,
        entry.data[CONF_USERNAME],
        entry.data[CONF_PASSWORD],
        excluded_branches=set(entry.options.get(CONF_EXCLUDED_BRANCHES, [])),
    )
    coordinator = LibraryCoordinator(hass, entry, client)
    try:
        await coordinator.async_config_entry_first_refresh()
    except Exception:
        await client.async_close()
        raise

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    entry.async_on_unload(entry.add_update_listener(async_reload_entry))

    store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.notifications")
    stored = await store.async_load() or {}
    notification_ids = set(stored.get("reminder_ids", []))
    wishlist_states: dict[str, bool | None] = stored.get("wishlist_states", {})

    @callback
    def save_notification_state() -> None:
        """Persist notification state after coordinator updates."""
        store.async_delay_save(
            lambda: {
                "reminder_ids": sorted(notification_ids),
                "wishlist_states": wishlist_states,
            },
            1,
        )

    @callback
    def update_reminders() -> None:
        """Create one persistent notification per loan near its due date."""
        if coordinator.data is None:
            return
        reminder_days = int(
            entry.options.get(CONF_REMINDER_DAYS, DEFAULT_REMINDER_DAYS)
        )
        today = dt_util.now().date()
        current_ids: set[str] = set()
        for loan in coordinator.data.loans:
            if loan.due_date is None:
                continue
            days_left = (loan.due_date - today).days
            notification_id = f"{DOMAIN}_{entry.entry_id}_{loan.key}"
            if days_left <= reminder_days:
                current_ids.add(notification_id)
                if days_left < 0:
                    timing = f"seit {-days_left} Tagen überfällig"
                elif days_left == 0:
                    timing = "heute fällig"
                elif days_left == 1:
                    timing = "morgen fällig"
                else:
                    timing = f"in {days_left} Tagen fällig"
                persistent_notification.async_create(
                    hass,
                    f"{loan.title} ist {timing} ({loan.due_date:%d.%m.%Y}).",
                    title="Stadtbibliothek Mönchengladbach",
                    notification_id=notification_id,
                )
        for notification_id in notification_ids - current_ids:
            persistent_notification.async_dismiss(
                hass, notification_id=notification_id
            )
        notification_ids.clear()
        notification_ids.update(current_ids)
        save_notification_state()

    update_reminders()
    entry.async_on_unload(coordinator.async_add_listener(update_reminders))

    @callback
    def update_wishlist_notifications() -> None:
        """Notify once when a wishlisted medium becomes available."""
        if coordinator.data is None:
            return
        current_keys: set[str] = set()
        for item in coordinator.data.wishlist:
            current_keys.add(item.key)
            previous = wishlist_states.get(item.key)
            if item.available is True and previous is not True:
                detail = (
                    f"\n\n{item.availability_text}"
                    if item.availability_text
                    else ""
                )
                persistent_notification.async_create(
                    hass,
                    f"{item.title} ist jetzt verfügbar.{detail}",
                    title="Stadtbibliothek: Merkzettel",
                    notification_id=f"{DOMAIN}_wishlist_{entry.entry_id}_{item.key}",
                )
            wishlist_states[item.key] = item.available
        for removed_key in set(wishlist_states) - current_keys:
            wishlist_states.pop(removed_key, None)
        save_notification_state()

    update_wishlist_notifications()
    entry.async_on_unload(
        coordinator.async_add_listener(update_wishlist_notifications)
    )
    if entry.options.get(CONF_UPDATE_MODE, DEFAULT_UPDATE_MODE) == UPDATE_DAILY:

        async def async_daily_refresh(_now: datetime) -> None:
            """Refresh library data on the event loop at the scheduled hour."""
            await coordinator.async_request_refresh()

        entry.async_on_unload(
            async_track_time_change(
                hass,
                async_daily_refresh,
                hour=DAILY_UPDATE_HOUR,
                minute=0,
                second=0,
            )
        )

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload the integration."""
    if unload_ok := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        coordinator = hass.data[DOMAIN].pop(entry.entry_id)
        await coordinator.client.async_close()
    return unload_ok


async def async_reload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload the integration after options change."""
    await hass.config_entries.async_reload(entry.entry_id)
