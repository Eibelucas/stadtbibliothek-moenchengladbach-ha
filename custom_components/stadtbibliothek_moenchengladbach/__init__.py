"""Stadtbibliothek Mönchengladbach integration."""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
import logging
from pathlib import Path
from typing import Any

from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME, EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    SupportsResponse,
    callback,
)
from homeassistant.exceptions import (
    ConfigEntryAuthFailed,
    ConfigEntryNotReady,
    HomeAssistantError,
)
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.event import (
    async_track_time_change,
    async_track_time_interval,
)
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
import voluptuous as vol

from .api import LibraryClient, LibraryError
from .const import (
    CONF_DAILY_UPDATE_TIME,
    CONF_EXCLUDED_BRANCHES,
    CONF_NOTIFY_SERVICE,
    CONF_REMINDER_DAYS,
    CONF_UPDATE_MODE,
    DAILY_UPDATE_HOUR,
    DEFAULT_DAILY_UPDATE_TIME,
    DEFAULT_REMINDER_DAYS,
    DEFAULT_UPDATE_MODE,
    DOMAIN,
    EVENT_FEE_CHANGED,
    EVENT_LOAN_DUE,
    EVENT_RESERVATION_READY,
    EVENT_WATCHLIST_NEW_ITEM,
    EVENT_WISHLIST_AVAILABLE,
    FRONTEND_CARD_VERSION,
    FRONTEND_SCRIPT_URL,
    PLATFORMS,
    UPDATE_DAILY,
)
from .coordinator import LibraryCoordinator

_LOGGER = logging.getLogger(__name__)
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


def _parse_daily_time(raw: Any) -> tuple[int, int]:
    """Parse HH:MM or HH:MM:SS daily update time with safe fallback."""
    if isinstance(raw, str):
        parts = raw.strip().split(":")
        if len(parts) >= 2:
            try:
                hour = int(parts[0])
                minute = int(parts[1])
                if 0 <= hour <= 23 and 0 <= minute <= 59:
                    return hour, minute
            except ValueError:
                pass
    return DAILY_UPDATE_HOUR, 0


async def _async_register_lovelace_resource(hass: HomeAssistant) -> None:
    """Safely add or update the bundled card in Lovelace storage resources."""
    target_url = f"{FRONTEND_SCRIPT_URL}?v={FRONTEND_CARD_VERSION}"
    lovelace = hass.data.get("lovelace")
    resources = (
        getattr(lovelace, "resources", None)
        if lovelace is not None and not isinstance(lovelace, dict)
        else (lovelace.get("resources") if isinstance(lovelace, dict) else None)
    )
    if resources is not None and hasattr(resources, "async_create_item"):
        # Critical guard: ResourceStorageCollection is lazy-loaded; always load
        # before reading/mutating so existing user resources are never wiped.
        if hasattr(resources, "loaded") and not resources.loaded:
            await resources.async_load()
        existing_items = list(resources.async_items())
        for item in existing_items:
            url = str(item.get("url", ""))
            if url == target_url:
                return
            if url.startswith(FRONTEND_SCRIPT_URL):
                await resources.async_update_item(
                    item["id"],
                    {"res_type": "module", "url": target_url},
                )
                return
        await resources.async_create_item(
            {"res_type": "module", "url": target_url}
        )
        return

    try:
        from homeassistant.components.frontend import add_extra_js_url
    except ImportError:
        return
    add_extra_js_url(hass, target_url)


async def _async_register_frontend(hass: HomeAssistant) -> None:
    """Serve the bundled Lovelace card and register it cleanly with Lovelace."""
    static_flag = f"{DOMAIN}_static_registered"
    card_path = (
        Path(__file__).parent / "frontend" / "stadtbibliothek-moenchengladbach-card.js"
    )
    if not card_path.is_file():
        return

    if not hass.data.get(static_flag):
        try:
            from homeassistant.components.http import StaticPathConfig
        except ImportError:
            return
        if getattr(hass, "http", None) is not None:
            await hass.http.async_register_static_paths(
                [
                    StaticPathConfig(
                        FRONTEND_SCRIPT_URL,
                        str(card_path),
                        cache_headers=False,
                    )
                ]
            )
            hass.data[static_flag] = True

    resource_flag = f"{DOMAIN}_resource_registered"
    if hass.data.get(resource_flag):
        return
    hass.data[resource_flag] = True

    if getattr(hass, "is_running", True):
        await _async_register_lovelace_resource(hass)
    elif getattr(hass, "bus", None) is not None:

        async def _on_ha_started(_event: Any) -> None:
            await _async_register_lovelace_resource(hass)

        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STARTED, _on_ha_started)


def _resolve_coordinator(
    hass: HomeAssistant, entry_id: str | None
) -> LibraryCoordinator:
    coordinators: dict[str, LibraryCoordinator] = hass.data.get(DOMAIN, {})
    if not coordinators:
        raise HomeAssistantError("Keine Stadtbibliothek-Integration geladen.")
    if entry_id:
        coordinator = coordinators.get(entry_id)
        if coordinator is None:
            raise HomeAssistantError(
                f"Bibliothekskonto '{entry_id}' wurde nicht gefunden."
            )
        return coordinator
    return next(iter(coordinators.values()))


@callback
def _async_register_services(hass: HomeAssistant) -> None:
    """Register domain services once."""
    services = getattr(hass, "services", None)
    if services is None or services.has_service(DOMAIN, "search_catalog"):
        return

    async def handle_search_catalog(call: ServiceCall) -> dict[str, Any]:
        coordinator = _resolve_coordinator(hass, call.data.get("entry_id"))
        try:
            result = await coordinator.async_search_catalog(
                call.data["query"],
                limit=call.data.get("limit", 10),
                include_holdings=call.data.get("include_holdings", True),
            )
        except LibraryError as err:
            raise HomeAssistantError(str(err)) from err
        return result.to_dict()

    async def handle_get_item_holdings(call: ServiceCall) -> dict[str, Any]:
        coordinator = _resolve_coordinator(hass, call.data.get("entry_id"))
        try:
            (
                available,
                availability_text,
                holdings,
                cover_url,
            ) = await coordinator.client.async_get_item_holdings(
                detail_url=call.data.get("detail_url"),
                record_id=call.data.get("record_id"),
            )
        except LibraryError as err:
            raise HomeAssistantError(str(err)) from err
        return {
            "available": available,
            "availability_text": availability_text,
            "holdings": [holding.to_dict() for holding in holdings],
            "cover_url": cover_url,
        }

    async def handle_renew_loan(call: ServiceCall) -> None:
        coordinator = _resolve_coordinator(hass, call.data.get("entry_id"))
        try:
            await coordinator.async_renew_loan(call.data["loan_key"])
        except LibraryError as err:
            raise HomeAssistantError(str(err)) from err

    async def handle_renew_all(call: ServiceCall) -> dict[str, Any]:
        coordinator = _resolve_coordinator(hass, call.data.get("entry_id"))
        try:
            return await coordinator.async_renew_all()
        except LibraryError as err:
            raise HomeAssistantError(str(err)) from err

    async def handle_add_to_wishlist(call: ServiceCall) -> dict[str, Any]:
        coordinator = _resolve_coordinator(hass, call.data.get("entry_id"))
        try:
            return await coordinator.async_add_wishlist_item(
                title=call.data["title"],
                record_id=call.data.get("record_id"),
                author=call.data.get("author"),
                media_type=call.data.get("media_type"),
                detail_url=call.data.get("detail_url"),
                cover_url=call.data.get("cover_url"),
                sync_axiell=call.data.get("sync_axiell", True),
                resolve_from_catalog=not call.data.get("detail_url")
                and not call.data.get("record_id"),
            )
        except (LibraryError, ValueError) as err:
            raise HomeAssistantError(str(err)) from err

    async def handle_remove_from_wishlist(call: ServiceCall) -> None:
        coordinator = _resolve_coordinator(hass, call.data.get("entry_id"))
        try:
            removed = await coordinator.async_remove_wishlist_item(call.data["key"])
        except LibraryError as err:
            raise HomeAssistantError(str(err)) from err
        if not removed:
            raise HomeAssistantError(
                "Eintrag konnte nicht vom Merkzettel entfernt werden."
            )

    async def handle_reserve_item(call: ServiceCall) -> dict[str, Any]:
        if not call.data.get("confirm", False):
            raise HomeAssistantError(
                "Vorbestellung abgebrochen: 'confirm: true' ist zur Bestätigung erforderlich."
            )
        coordinator = _resolve_coordinator(hass, call.data.get("entry_id"))
        try:
            message = await coordinator.async_reserve_item(
                detail_url=call.data.get("detail_url"),
                record_id=call.data.get("record_id"),
                pickup_branch=call.data.get("pickup_branch"),
            )
        except LibraryError as err:
            raise HomeAssistantError(str(err)) from err
        return {"message": message}

    services.async_register(
        DOMAIN,
        "search_catalog",
        handle_search_catalog,
        schema=vol.Schema(
            {
                vol.Required("query"): str,
                vol.Optional("limit", default=10): vol.All(
                    vol.Coerce(int), vol.Range(min=1, max=25)
                ),
                vol.Optional("include_holdings", default=True): bool,
                vol.Optional("entry_id"): str,
            }
        ),
        supports_response=SupportsResponse.ONLY,
    )
    services.async_register(
        DOMAIN,
        "get_item_holdings",
        handle_get_item_holdings,
        schema=vol.Schema(
            {
                vol.Optional("detail_url"): str,
                vol.Optional("record_id"): str,
                vol.Optional("entry_id"): str,
            }
        ),
        supports_response=SupportsResponse.ONLY,
    )
    services.async_register(
        DOMAIN,
        "renew_loan",
        handle_renew_loan,
        schema=vol.Schema(
            {
                vol.Required("loan_key"): str,
                vol.Optional("entry_id"): str,
            }
        ),
    )
    services.async_register(
        DOMAIN,
        "renew_all",
        handle_renew_all,
        schema=vol.Schema({vol.Optional("entry_id"): str}),
        supports_response=SupportsResponse.OPTIONAL,
    )
    services.async_register(
        DOMAIN,
        "add_to_wishlist",
        handle_add_to_wishlist,
        schema=vol.Schema(
            {
                vol.Required("title"): str,
                vol.Optional("record_id"): str,
                vol.Optional("author"): str,
                vol.Optional("media_type"): str,
                vol.Optional("detail_url"): str,
                vol.Optional("cover_url"): str,
                vol.Optional("sync_axiell", default=True): bool,
                vol.Optional("entry_id"): str,
            }
        ),
        supports_response=SupportsResponse.OPTIONAL,
    )
    services.async_register(
        DOMAIN,
        "remove_from_wishlist",
        handle_remove_from_wishlist,
        schema=vol.Schema(
            {
                vol.Required("key"): str,
                vol.Optional("entry_id"): str,
            }
        ),
    )
    services.async_register(
        DOMAIN,
        "reserve_item",
        handle_reserve_item,
        schema=vol.Schema(
            {
                vol.Required("confirm"): bool,
                vol.Optional("detail_url"): str,
                vol.Optional("record_id"): str,
                vol.Optional("pickup_branch"): str,
                vol.Optional("entry_id"): str,
            }
        ),
        supports_response=SupportsResponse.OPTIONAL,
    )


async def async_setup(hass: HomeAssistant, config: dict[str, Any]) -> bool:
    """Register frontend card, WebSocket API and services at integration load."""
    await _async_register_frontend(hass)
    try:
        from .websocket_api import async_register_websocket_commands
    except ImportError:
        pass
    else:
        async_register_websocket_commands(hass)
    _async_register_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up the integration from a config entry with graceful offline fallback."""
    await _async_register_frontend(hass)
    try:
        from .websocket_api import async_register_websocket_commands
    except ImportError:
        pass
    else:
        async_register_websocket_commands(hass)
    _async_register_services(hass)

    session = async_create_clientsession(hass, auto_cleanup=False)
    client = LibraryClient(
        session,
        entry.data[CONF_USERNAME],
        entry.data[CONF_PASSWORD],
        excluded_branches=set(entry.options.get(CONF_EXCLUDED_BRANCHES, [])),
    )
    coordinator = LibraryCoordinator(hass, entry, client)
    await coordinator.async_load_local_wishlist()
    try:
        await coordinator.async_config_entry_first_refresh()
    except ConfigEntryAuthFailed:
        await client.async_close()
        raise
    except ConfigEntryNotReady as err:
        _LOGGER.warning(
            "Starte Stadtbibliothek im Offline-/Cache-Modus, da der Server "
            "aktuell nicht erreichbar ist: %s",
            err,
        )
        coordinator.async_apply_offline_fallback(str(err))
    except Exception:
        await client.async_close()
        raise

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    entry.async_on_unload(entry.add_update_listener(async_reload_entry))

    store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.notifications")
    stored = await store.async_load() or {}
    notification_ids = set(stored.get("reminder_ids", []))
    wishlist_states: dict[str, bool | None] = dict(stored.get("wishlist_states", {}))
    ready_reservation_keys = set(stored.get("ready_reservation_keys", []))
    watchlist_seen_keys = set(stored.get("watchlist_seen_keys", []))
    last_fees: str | None = stored.get("last_fees")

    @callback
    def fire_event(event_type: str, data: dict[str, Any]) -> None:
        bus = getattr(hass, "bus", None)
        if bus is not None:
            bus.async_fire(event_type, {"entry_id": entry.entry_id, **data})

    @callback
    def send_notify(title: str, message: str) -> None:
        raw_service = str(entry.options.get(CONF_NOTIFY_SERVICE, "") or "").strip()
        if not raw_service:
            return
        services = getattr(hass, "services", None)
        if services is None:
            return
        if "." in raw_service:
            service_domain, service_name = raw_service.split(".", 1)
        else:
            service_domain, service_name = "notify", raw_service
        if not services.has_service(service_domain, service_name):
            _LOGGER.warning(
                "Configured notify service '%s.%s' is not available",
                service_domain,
                service_name,
            )
            return
        entry.async_create_background_task(
            hass,
            services.async_call(
                service_domain,
                service_name,
                {"title": title, "message": message},
                blocking=False,
            ),
            name=f"{DOMAIN}_{entry.entry_id}_notify",
        )

    @callback
    def save_notification_state() -> None:
        """Persist notification state after coordinator updates."""
        store.async_delay_save(
            lambda: {
                "reminder_ids": sorted(notification_ids),
                "wishlist_states": wishlist_states,
                "ready_reservation_keys": sorted(ready_reservation_keys),
                "watchlist_seen_keys": sorted(watchlist_seen_keys),
                "last_fees": last_fees,
            },
            1,
        )

    @callback
    def update_reminders() -> None:
        """Create notifications and events for loans near their due date."""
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
                message = f"{loan.title} ist {timing} ({loan.due_date:%d.%m.%Y})."
                persistent_notification.async_create(
                    hass,
                    message,
                    title="Stadtbibliothek Mönchengladbach",
                    notification_id=notification_id,
                )
                if notification_id not in notification_ids:
                    send_notify("Stadtbibliothek: Fälligkeit", message)
                    fire_event(
                        EVENT_LOAN_DUE,
                        {
                            "loan_key": loan.key,
                            "title": loan.title,
                            "due_date": loan.due_date.isoformat(),
                            "days_left": days_left,
                            "renewable": loan.renewable,
                        },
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
    def update_account_notifications() -> None:
        """Notify on wishlist availability, ready reservations, fees, watchlists & auto-renew."""
        nonlocal last_fees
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
                message = f"{item.title} ist jetzt verfügbar.{detail}"
                persistent_notification.async_create(
                    hass,
                    message,
                    title="Stadtbibliothek: Merkzettel",
                    notification_id=f"{DOMAIN}_wishlist_{entry.entry_id}_{item.key}",
                )
                send_notify("Stadtbibliothek: Merkzettel verfügbar", message)
                fire_event(
                    EVENT_WISHLIST_AVAILABLE,
                    {
                        "key": item.key,
                        "title": item.title,
                        "availability_text": item.availability_text,
                        "url": item.detail_url,
                    },
                )
            wishlist_states[item.key] = item.available
        for removed_key in set(wishlist_states) - current_keys:
            wishlist_states.pop(removed_key, None)

        current_ready = {
            res.key for res in coordinator.data.reservations if res.ready
        }
        for res in coordinator.data.reservations:
            if res.ready and res.key not in ready_reservation_keys:
                deadline = (
                    f" bis {res.pickup_date:%d.%m.%Y}" if res.pickup_date else ""
                )
                branch = f" ({res.pickup_library})" if res.pickup_library else ""
                message = f"{res.title} liegt zur Abholung bereit{deadline}{branch}."
                persistent_notification.async_create(
                    hass,
                    message,
                    title="Stadtbibliothek: Abholbereit",
                    notification_id=f"{DOMAIN}_reservation_{entry.entry_id}_{res.key}",
                )
                send_notify("Stadtbibliothek: Abholbereit", message)
                fire_event(
                    EVENT_RESERVATION_READY,
                    {
                        "key": res.key,
                        "title": res.title,
                        "pickup_date": (
                            res.pickup_date.isoformat() if res.pickup_date else None
                        ),
                        "pickup_library": res.pickup_library,
                    },
                )
        for old_key in ready_reservation_keys - current_ready:
            persistent_notification.async_dismiss(
                hass, notification_id=f"{DOMAIN}_reservation_{entry.entry_id}_{old_key}"
            )
        ready_reservation_keys.clear()
        ready_reservation_keys.update(current_ready)

        current_fees_str = f"{coordinator.data.fees:.2f}"
        if last_fees is not None and current_fees_str != last_fees:
            prev_val = Decimal(last_fees)
            if coordinator.data.fees > prev_val:
                message = (
                    f"Offene Bibliotheksgebühren sind auf {current_fees_str} € gestiegen."
                )
                persistent_notification.async_create(
                    hass,
                    message,
                    title="Stadtbibliothek: Offene Gebühren",
                    notification_id=f"{DOMAIN}_fees_{entry.entry_id}",
                )
                send_notify("Stadtbibliothek: Offene Gebühren", message)
            fire_event(
                EVENT_FEE_CHANGED,
                {
                    "previous_fees": last_fees,
                    "fees": current_fees_str,
                },
            )
        last_fees = current_fees_str

        current_watch_keys = {
            f"{m.query.casefold()}::{m.key}"
            for m in coordinator.data.watchlist_matches
        }
        if watchlist_seen_keys:
            for match in coordinator.data.watchlist_matches:
                watch_key = f"{match.query.casefold()}::{match.key}"
                if watch_key not in watchlist_seen_keys:
                    message = (
                        f"Neuer Treffer für '{match.query}': {match.title}"
                        + (f" ({match.year})" if match.year else "")
                    )
                    persistent_notification.async_create(
                        hass,
                        message,
                        title="Stadtbibliothek: Such-Watchlist",
                        notification_id=f"{DOMAIN}_watch_{entry.entry_id}_{match.key}",
                    )
                    send_notify("Stadtbibliothek: Neuer Katalog-Treffer", message)
                    fire_event(EVENT_WATCHLIST_NEW_ITEM, match.to_dict())
        watchlist_seen_keys.update(current_watch_keys)

        if coordinator.last_auto_renewed:
            titles = ", ".join(item["title"] for item in coordinator.last_auto_renewed)
            message = f"Automatisch verlängert: {titles}"
            persistent_notification.async_create(
                hass,
                message,
                title="Stadtbibliothek: Auto-Verlängerung",
                notification_id=f"{DOMAIN}_autorenew_{entry.entry_id}",
            )
            send_notify("Stadtbibliothek: Auto-Verlängerung", message)

        save_notification_state()

    update_account_notifications()
    entry.async_on_unload(
        coordinator.async_add_listener(update_account_notifications)
    )

    if entry.options.get(CONF_UPDATE_MODE, DEFAULT_UPDATE_MODE) == UPDATE_DAILY:
        daily_hour, daily_minute = _parse_daily_time(
            entry.options.get(CONF_DAILY_UPDATE_TIME, DEFAULT_DAILY_UPDATE_TIME)
        )

        async def async_daily_refresh(_now: datetime) -> None:
            """Refresh library data on the event loop at the scheduled time."""
            await coordinator.async_request_refresh()

        entry.async_on_unload(
            async_track_time_change(
                hass,
                async_daily_refresh,
                hour=daily_hour,
                minute=daily_minute,
                second=0,
            )
        )

    async def async_offline_retry(_now: datetime) -> None:
        """Retry connecting every 10 minutes while in offline cache mode."""
        if coordinator.offline_mode:
            await coordinator.async_request_refresh()

    entry.async_on_unload(
        async_track_time_interval(hass, async_offline_retry, timedelta(minutes=10))
    )

    try:
        from homeassistant.helpers import entity_registry as er

        registry = er.async_get(hass)
        if demo_switch_id := registry.async_get_entity_id(
            "switch", DOMAIN, f"{entry.entry_id}_demo_mode"
        ):
            registry.async_remove(demo_switch_id)
    except Exception:
        pass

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
