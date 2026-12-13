"""WebSocket API commands for the Stadtbibliothek Mönchengladbach Lovelace card."""

from __future__ import annotations

from typing import Any

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
import voluptuous as vol

from .api import LibraryError
from .const import DOMAIN
from .coordinator import LibraryCoordinator


def _resolve_coordinator(
    hass: HomeAssistant, entry_id: str | None
) -> LibraryCoordinator | None:
    coordinators: dict[str, LibraryCoordinator] = hass.data.get(DOMAIN, {})
    if not coordinators:
        return None
    if entry_id:
        return coordinators.get(entry_id)
    return next(iter(coordinators.values()))


@callback
def async_register_websocket_commands(hass: HomeAssistant) -> None:
    """Register WebSocket commands once per Home Assistant instance."""
    flag = f"{DOMAIN}_ws_registered"
    if hass.data.get(flag):
        return
    websocket_api.async_register_command(hass, ws_dashboard_data)
    websocket_api.async_register_command(hass, ws_search_catalog)
    websocket_api.async_register_command(hass, ws_item_holdings)
    websocket_api.async_register_command(hass, ws_add_wishlist)
    websocket_api.async_register_command(hass, ws_remove_wishlist)
    websocket_api.async_register_command(hass, ws_reserve_item)
    websocket_api.async_register_command(hass, ws_renew_loan)
    websocket_api.async_register_command(hass, ws_renew_all)
    websocket_api.async_register_command(hass, ws_refresh)
    websocket_api.async_register_command(hass, ws_set_demo_mode)
    hass.data[flag] = True


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/dashboard_data",
        vol.Optional("entry_id"): str,
    }
)
@callback
def ws_dashboard_data(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Return full account data for the Lovelace card."""
    coordinator = _resolve_coordinator(hass, msg.get("entry_id"))
    if coordinator is None:
        connection.send_error(
            msg["id"], "not_found", "Keine Stadtbibliothek-Integration geladen."
        )
        return
    connection.send_result(msg["id"], coordinator.build_dashboard_payload())


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/search",
        vol.Required("query"): str,
        vol.Optional("limit", default=10): vol.All(
            vol.Coerce(int), vol.Range(min=1, max=25)
        ),
        vol.Optional("include_holdings", default=True): bool,
        vol.Optional("entry_id"): str,
    }
)
@websocket_api.async_response
async def ws_search_catalog(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Search the public Mönchengladbach catalog and return live locations."""
    coordinator = _resolve_coordinator(hass, msg.get("entry_id"))
    if coordinator is None:
        connection.send_error(
            msg["id"], "not_found", "Keine Stadtbibliothek-Integration geladen."
        )
        return
    try:
        result = await coordinator.async_search_catalog(
            msg["query"],
            limit=msg["limit"],
            include_holdings=msg["include_holdings"],
        )
    except LibraryError as err:
        connection.send_error(msg["id"], "search_failed", str(err))
        return
    connection.send_result(msg["id"], result.to_dict())


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/holdings",
        vol.Optional("detail_url"): str,
        vol.Optional("record_id"): str,
        vol.Optional("entry_id"): str,
    }
)
@websocket_api.async_response
async def ws_item_holdings(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Fetch live branch holdings and shelf marks for one catalog item."""
    coordinator = _resolve_coordinator(hass, msg.get("entry_id"))
    if coordinator is None:
        connection.send_error(
            msg["id"], "not_found", "Keine Stadtbibliothek-Integration geladen."
        )
        return
    try:
        (
            available,
            availability_text,
            holdings,
            cover_url,
        ) = await coordinator.client.async_get_item_holdings(
            detail_url=msg.get("detail_url"),
            record_id=msg.get("record_id"),
        )
    except LibraryError as err:
        connection.send_error(msg["id"], "holdings_failed", str(err))
        return
    connection.send_result(
        msg["id"],
        {
            "available": available,
            "availability_text": availability_text,
            "holdings": [h.to_dict() for h in holdings],
            "cover_url": cover_url,
        },
    )


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/add_wishlist",
        vol.Required("title"): str,
        vol.Optional("record_id"): vol.Any(str, None),
        vol.Optional("author"): vol.Any(str, None),
        vol.Optional("media_type"): vol.Any(str, None),
        vol.Optional("detail_url"): vol.Any(str, None),
        vol.Optional("cover_url"): vol.Any(str, None),
        vol.Optional("sync_axiell", default=True): bool,
        vol.Optional("entry_id"): str,
    }
)
@websocket_api.async_response
async def ws_add_wishlist(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Add a search hit directly to the wishlist and To-Do list."""
    coordinator = _resolve_coordinator(hass, msg.get("entry_id"))
    if coordinator is None:
        connection.send_error(
            msg["id"], "not_found", "Keine Stadtbibliothek-Integration geladen."
        )
        return
    try:
        added = await coordinator.async_add_wishlist_item(
            title=msg["title"],
            record_id=msg.get("record_id"),
            author=msg.get("author"),
            media_type=msg.get("media_type"),
            detail_url=msg.get("detail_url"),
            cover_url=msg.get("cover_url"),
            sync_axiell=msg["sync_axiell"],
        )
    except (LibraryError, ValueError) as err:
        connection.send_error(msg["id"], "wishlist_failed", str(err))
        return
    connection.send_result(
        msg["id"],
        {"added": added, "dashboard": coordinator.build_dashboard_payload()},
    )


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/remove_wishlist",
        vol.Required("key"): str,
        vol.Optional("entry_id"): str,
    }
)
@websocket_api.async_response
async def ws_remove_wishlist(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Remove an item from the wishlist and To-Do list."""
    coordinator = _resolve_coordinator(hass, msg.get("entry_id"))
    if coordinator is None:
        connection.send_error(
            msg["id"], "not_found", "Keine Stadtbibliothek-Integration geladen."
        )
        return
    removed = await coordinator.async_remove_wishlist_item(msg["key"])
    connection.send_result(
        msg["id"],
        {"removed": removed, "dashboard": coordinator.build_dashboard_payload()},
    )


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/reserve",
        vol.Required("confirm"): bool,
        vol.Optional("title"): vol.Any(str, None),
        vol.Optional("detail_url"): vol.Any(str, None),
        vol.Optional("record_id"): vol.Any(str, None),
        vol.Optional("pickup_branch"): vol.Any(str, None),
        vol.Optional("entry_id"): str,
    }
)
@websocket_api.async_response
async def ws_reserve_item(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Submit a confirmed reservation."""
    if not msg["confirm"]:
        connection.send_error(
            msg["id"],
            "confirmation_required",
            "Vorbestellung erfordert eine explizite Bestätigung.",
        )
        return
    coordinator = _resolve_coordinator(hass, msg.get("entry_id"))
    if coordinator is None:
        connection.send_error(
            msg["id"], "not_found", "Keine Stadtbibliothek-Integration geladen."
        )
        return
    try:
        message = await coordinator.async_reserve_item(
            detail_url=msg.get("detail_url"),
            record_id=msg.get("record_id"),
            pickup_branch=msg.get("pickup_branch"),
            title=msg.get("title"),
        )
    except LibraryError as err:
        connection.send_error(msg["id"], "reserve_failed", str(err))
        return
    connection.send_result(
        msg["id"],
        {"message": message, "dashboard": coordinator.build_dashboard_payload()},
    )


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/renew",
        vol.Required("loan_key"): str,
        vol.Optional("entry_id"): str,
    }
)
@websocket_api.async_response
async def ws_renew_loan(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Renew one checked-out medium from the card."""
    coordinator = _resolve_coordinator(hass, msg.get("entry_id"))
    if coordinator is None:
        connection.send_error(
            msg["id"], "not_found", "Keine Stadtbibliothek-Integration geladen."
        )
        return
    try:
        await coordinator.async_renew_loan(msg["loan_key"])
    except LibraryError as err:
        connection.send_error(msg["id"], "renew_failed", str(err))
        return
    connection.send_result(msg["id"], coordinator.build_dashboard_payload())


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/renew_all",
        vol.Optional("entry_id"): str,
    }
)
@websocket_api.async_response
async def ws_renew_all(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Renew all renewable loans from the card."""
    coordinator = _resolve_coordinator(hass, msg.get("entry_id"))
    if coordinator is None:
        connection.send_error(
            msg["id"], "not_found", "Keine Stadtbibliothek-Integration geladen."
        )
        return
    try:
        result = await coordinator.async_renew_all()
    except LibraryError as err:
        connection.send_error(msg["id"], "renew_failed", str(err))
        return
    connection.send_result(
        msg["id"],
        {"result": result, "dashboard": coordinator.build_dashboard_payload()},
    )


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/refresh",
        vol.Optional("entry_id"): str,
    }
)
@websocket_api.async_response
async def ws_refresh(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Trigger an immediate account refresh from the card."""
    coordinator = _resolve_coordinator(hass, msg.get("entry_id"))
    if coordinator is None:
        connection.send_error(
            msg["id"], "not_found", "Keine Stadtbibliothek-Integration geladen."
        )
        return
    await coordinator.async_request_refresh()
    connection.send_result(msg["id"], coordinator.build_dashboard_payload())


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/set_demo_mode",
        vol.Required("enabled"): bool,
        vol.Optional("entry_id"): str,
    }
)
@websocket_api.async_response
async def ws_set_demo_mode(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Toggle offline demo mode directly from the card."""
    coordinator = _resolve_coordinator(hass, msg.get("entry_id"))
    if coordinator is None:
        connection.send_error(
            msg["id"], "not_found", "Keine Stadtbibliothek-Integration geladen."
        )
        return
    await coordinator.async_set_demo_mode(msg["enabled"])
    connection.send_result(msg["id"], coordinator.build_dashboard_payload())
