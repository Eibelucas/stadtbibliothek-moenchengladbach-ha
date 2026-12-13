"""Data coordinator for Stadtbibliothek Mönchengladbach."""

from __future__ import annotations

from datetime import datetime, timedelta
import hashlib
import logging
import re
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import (
    LibraryAccount,
    LibraryAuthenticationError,
    LibraryClient,
    LibraryConnectionError,
    LibraryHolding,
    LibraryWishlistItem,
)
from .const import (
    CONF_AUTO_RENEW,
    CONF_AUTO_RENEW_DAYS,
    CONF_DEFAULT_PICKUP_BRANCH,
    CONF_EXCLUDED_BRANCHES,
    CONF_REMINDER_DAYS,
    CONF_UPDATE_INTERVAL_HOURS,
    CONF_UPDATE_MODE,
    CONF_WATCHLIST_QUERIES,
    DEFAULT_AUTO_RENEW,
    DEFAULT_AUTO_RENEW_DAYS,
    DEFAULT_PICKUP_BRANCH,
    DEFAULT_REMINDER_DAYS,
    DEFAULT_UPDATE_INTERVAL_HOURS,
    DEFAULT_UPDATE_MODE,
    DOMAIN,
    HOURLY_INTERVAL,
    LIBRARY_BRANCHES,
    MAX_WATCHLIST_QUERIES,
    UPDATE_HOURLY,
    UPDATE_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)


def parse_watchlist_queries(raw: Any) -> list[str]:
    """Normalize watchlist queries from options (list or multiline/comma string)."""
    if not raw:
        return []
    if isinstance(raw, list):
        candidates = [str(item).strip() for item in raw]
    else:
        candidates = [
            part.strip() for part in re.split(r"[\n,;]+", str(raw))
        ]
    queries: list[str] = []
    seen: set[str] = set()
    for candidate in candidates:
        if not candidate:
            continue
        key = candidate.casefold()
        if key in seen:
            continue
        seen.add(key)
        queries.append(candidate)
        if len(queries) >= MAX_WATCHLIST_QUERIES:
            break
    return queries


class LibraryCoordinator(DataUpdateCoordinator[LibraryAccount]):
    """Coordinate account data, local wishlist persistence and actions."""

    def __init__(self, hass, entry: ConfigEntry, client: LibraryClient) -> None:
        mode = entry.options.get(CONF_UPDATE_MODE, DEFAULT_UPDATE_MODE)
        if mode == UPDATE_HOURLY:
            interval: timedelta | None = HOURLY_INTERVAL
        elif mode == UPDATE_INTERVAL:
            hours = max(
                1,
                int(
                    entry.options.get(
                        CONF_UPDATE_INTERVAL_HOURS, DEFAULT_UPDATE_INTERVAL_HOURS
                    )
                ),
            )
            interval = timedelta(hours=hours)
        else:
            interval = None

        super().__init__(
            hass,
            logger=_LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=interval,
        )
        self.entry = entry
        self.client = client
        self.last_successful_update: datetime | None = None
        self.last_auto_renewed: list[dict[str, str]] = []
        self._wishlist_store: Store[dict[str, Any]] = Store(
            hass, 1, f"{DOMAIN}.{entry.entry_id}.wishlist"
        )
        self._local_wishlist: dict[str, dict[str, Any]] = {}
        self._completed_wishlist_keys: set[str] = set()

    @property
    def watchlist_queries(self) -> list[str]:
        """Return normalized search watchlist queries."""
        return parse_watchlist_queries(
            self.entry.options.get(CONF_WATCHLIST_QUERIES, "")
        )

    @property
    def default_pickup_branch(self) -> str:
        """Return preferred pickup branch for reservations."""
        configured = self.entry.options.get(CONF_DEFAULT_PICKUP_BRANCH)
        if configured:
            return str(configured)
        excluded = set(self.entry.options.get(CONF_EXCLUDED_BRANCHES, []))
        for branch in LIBRARY_BRANCHES:
            if branch not in excluded:
                return branch
        return DEFAULT_PICKUP_BRANCH

    async def async_load_local_wishlist(self) -> None:
        """Load persisted local wishlist items and todo completion states."""
        stored = await self._wishlist_store.async_load() or {}
        raw_items = stored.get("items", [])
        self._local_wishlist = {
            str(item["key"]): dict(item)
            for item in raw_items
            if isinstance(item, dict) and item.get("key") and item.get("title")
        }
        self._completed_wishlist_keys = {
            str(key) for key in stored.get("completed_keys", [])
        }

    def _schedule_save_wishlist(self) -> None:
        self._wishlist_store.async_delay_save(
            lambda: {
                "items": list(self._local_wishlist.values()),
                "completed_keys": sorted(self._completed_wishlist_keys),
            },
            1,
        )

    def _build_local_wishlist_items(self) -> list[LibraryWishlistItem]:
        return [
            LibraryWishlistItem(
                key=str(item["key"]),
                record_id=item.get("record_id"),
                title=str(item["title"]),
                author=item.get("author"),
                media_type=item.get("media_type"),
                detail_url=item.get("detail_url"),
                available=None,
                availability_text=None,
                cover_url=item.get("cover_url"),
                source="local",
            )
            for item in self._local_wishlist.values()
        ]

    def is_wishlist_completed(self, key: str) -> bool:
        """Return whether a wishlist todo item was checked off locally."""
        return key in self._completed_wishlist_keys

    async def async_set_wishlist_completed(self, key: str, completed: bool) -> None:
        """Update todo completion status for a wishlist item."""
        if completed:
            self._completed_wishlist_keys.add(key)
        else:
            self._completed_wishlist_keys.discard(key)
        self._schedule_save_wishlist()
        self.async_update_listeners()

    async def async_add_wishlist_item(
        self,
        *,
        title: str,
        record_id: str | None = None,
        author: str | None = None,
        media_type: str | None = None,
        detail_url: str | None = None,
        cover_url: str | None = None,
        available: bool | None = None,
        availability_text: str | None = None,
        holdings: tuple[LibraryHolding, ...] = (),
        sync_axiell: bool = True,
        resolve_from_catalog: bool = False,
    ) -> dict[str, Any]:
        """Add an item to the local wishlist/todo list and optionally Axiell."""
        clean_title = title.strip()
        if not clean_title:
            raise ValueError("Titel darf nicht leer sein.")

        if resolve_from_catalog and not record_id and not detail_url:
            try:
                search = await self.client.async_search_catalog(
                    clean_title, limit=3, include_holdings=True, max_holdings_enrich=1
                )
            except LibraryConnectionError:
                search = None
            if search and search.items:
                best = search.items[0]
                record_id = best.record_id
                detail_url = best.detail_url
                author = author or best.author
                media_type = media_type or best.media_type
                cover_url = cover_url or best.cover_url
                available = best.available
                availability_text = best.availability_text
                holdings = best.holdings
                clean_title = best.title

        resolved_url = detail_url or (
            self.client.build_detail_url(record_id) if record_id else None
        )
        key = record_id or hashlib.sha256(
            f"{clean_title}|{resolved_url or ''}".encode()
        ).hexdigest()[:16]

        axiell_synced = False
        if sync_axiell and resolved_url:
            try:
                axiell_synced = await self.client.async_add_to_axiell_wishlist(
                    resolved_url
                )
            except LibraryConnectionError:
                axiell_synced = False

        if resolved_url and available is None and not holdings:
            try:
                (
                    available,
                    availability_text,
                    holdings,
                    fetched_cover,
                ) = await self.client.async_get_item_holdings(detail_url=resolved_url)
                cover_url = cover_url or fetched_cover
            except LibraryConnectionError:
                pass

        self._local_wishlist[key] = {
            "key": key,
            "record_id": record_id,
            "title": clean_title,
            "author": author,
            "media_type": media_type,
            "detail_url": resolved_url,
            "cover_url": cover_url,
        }
        self._completed_wishlist_keys.discard(key)
        self._schedule_save_wishlist()

        new_item = LibraryWishlistItem(
            key=key,
            record_id=record_id,
            title=clean_title,
            author=author,
            media_type=media_type,
            detail_url=resolved_url,
            available=available,
            availability_text=availability_text,
            holdings=holdings,
            cover_url=cover_url,
            source="axiell" if axiell_synced else "local",
        )
        if self.data is not None:
            remaining = [
                item
                for item in self.data.wishlist
                if item.key != key
                and (not record_id or item.record_id != record_id)
            ]
            updated_account = LibraryAccount(
                loans=self.data.loans,
                fees=self.data.fees,
                fee_items=self.data.fee_items,
                reservations=self.data.reservations,
                history=self.data.history,
                wishlist=tuple([*remaining, new_item]),
                membership_expiry=self.data.membership_expiry,
                watchlist_matches=self.data.watchlist_matches,
            )
            self.async_set_updated_data(updated_account)

        return {
            "key": key,
            "title": clean_title,
            "axiell_synced": axiell_synced,
            "available": available,
            "availability_text": availability_text,
        }

    async def async_remove_wishlist_item(self, key: str) -> bool:
        """Remove an item from the local wishlist and best-effort from Axiell."""
        removed_local = self._local_wishlist.pop(key, None) is not None
        self._completed_wishlist_keys.discard(key)
        self._schedule_save_wishlist()

        target = (
            next((item for item in self.data.wishlist if item.key == key), None)
            if self.data is not None
            else None
        )
        removed_axiell = False
        if target is not None and target.source == "axiell":
            try:
                removed_axiell = await self.client.async_remove_from_axiell_wishlist(
                    record_id=target.record_id, title=target.title
                )
            except LibraryConnectionError:
                removed_axiell = False

        if self.data is not None and (removed_local or removed_axiell):
            updated_account = LibraryAccount(
                loans=self.data.loans,
                fees=self.data.fees,
                fee_items=self.data.fee_items,
                reservations=self.data.reservations,
                history=self.data.history,
                wishlist=tuple(
                    item for item in self.data.wishlist if item.key != key
                ),
                membership_expiry=self.data.membership_expiry,
                watchlist_matches=self.data.watchlist_matches,
            )
            self.async_set_updated_data(updated_account)

        return removed_local or removed_axiell

    async def async_renew_all(self) -> dict[str, list[dict[str, str]]]:
        """Renew all renewable loans and refresh account state."""
        result = await self.client.async_renew_all_loans()
        await self.async_request_refresh()
        return result

    async def async_reserve_item(
        self,
        *,
        detail_url: str | None = None,
        record_id: str | None = None,
        pickup_branch: str | None = None,
    ) -> str:
        """Reserve an item and refresh account state."""
        branch = pickup_branch or self.default_pickup_branch
        message = await self.client.async_reserve_item(
            detail_url=detail_url,
            record_id=record_id,
            pickup_branch=branch,
        )
        await self.async_request_refresh()
        return message

    async def _async_update_data(self) -> LibraryAccount:
        self.last_auto_renewed = []
        try:
            account = await self.client.async_get_account(
                local_wishlist=self._build_local_wishlist_items(),
                watchlist_queries=self.watchlist_queries,
            )
            if self.entry.options.get(CONF_AUTO_RENEW, DEFAULT_AUTO_RENEW):
                auto_days = int(
                    self.entry.options.get(CONF_AUTO_RENEW_DAYS, DEFAULT_AUTO_RENEW_DAYS)
                )
                today = dt_util.now().date()
                due_keys = [
                    loan.key
                    for loan in account.loans
                    if loan.renewable
                    and loan.due_date is not None
                    and 0 <= (loan.due_date - today).days <= auto_days
                ]
                if due_keys:
                    renew_result = await self.client.async_renew_all_loans(due_keys)
                    self.last_auto_renewed = renew_result.get("renewed", [])
                    if self.last_auto_renewed:
                        account = await self.client.async_get_account(
                            local_wishlist=self._build_local_wishlist_items(),
                            watchlist_queries=self.watchlist_queries,
                        )
        except LibraryAuthenticationError as err:
            raise ConfigEntryAuthFailed("Bibliotheks-Anmeldung fehlgeschlagen") from err
        except LibraryConnectionError as err:
            detail = f" ({err})" if str(err) else ""
            raise UpdateFailed(
                f"Stadtbibliothek ist nicht erreichbar{detail}"
            ) from err
        self.last_successful_update = dt_util.utcnow()
        return account

    def build_dashboard_payload(self) -> dict[str, Any]:
        """Build a full JSON payload for the custom Lovelace card."""
        today = dt_util.now().date()
        data = self.data
        reminder_days = int(
            self.entry.options.get(CONF_REMINDER_DAYS, DEFAULT_REMINDER_DAYS)
        )
        loans_payload: list[dict[str, Any]] = []
        reservations_payload: list[dict[str, Any]] = []
        wishlist_payload: list[dict[str, Any]] = []
        fee_items_payload: list[dict[str, Any]] = []
        watchlist_payload: list[dict[str, Any]] = []
        fees_str = "0.00"
        next_due: str | None = None
        days_until_due: int | None = None

        if data is not None:
            fees_str = f"{data.fees:.2f}"
            if data.next_due_date is not None:
                next_due = data.next_due_date.isoformat()
                days_until_due = (data.next_due_date - today).days
            for loan in data.loans:
                days_left = (
                    (loan.due_date - today).days if loan.due_date is not None else None
                )
                loans_payload.append(
                    {
                        "key": loan.key,
                        "record_id": loan.record_id,
                        "title": loan.title,
                        "author": loan.author,
                        "media_type": loan.media_type,
                        "year": loan.year,
                        "loan_date": (
                            loan.loan_date.isoformat() if loan.loan_date else None
                        ),
                        "due_date": (
                            loan.due_date.isoformat() if loan.due_date else None
                        ),
                        "days_left": days_left,
                        "overdue": days_left is not None and days_left < 0,
                        "due_soon": (
                            days_left is not None and 0 <= days_left <= reminder_days
                        ),
                        "renewable": loan.renewable,
                    }
                )
            for item in data.fee_items:
                fee_items_payload.append(
                    {
                        "description": item.description,
                        "amount": f"{item.amount:.2f}",
                        "date": item.fee_date.isoformat() if item.fee_date else None,
                    }
                )
            for res in data.reservations:
                reservations_payload.append(
                    {
                        "key": res.key,
                        "record_id": res.record_id,
                        "title": res.title,
                        "author": res.author,
                        "media_type": res.media_type,
                        "year": res.year,
                        "ready": res.ready,
                        "pickup_date": (
                            res.pickup_date.isoformat() if res.pickup_date else None
                        ),
                        "expiry_date": (
                            res.expiry_date.isoformat() if res.expiry_date else None
                        ),
                        "pickup_library": res.pickup_library,
                        "queue_number": res.queue_number,
                    }
                )
            for item in data.wishlist:
                wishlist_payload.append(
                    {
                        "key": item.key,
                        "record_id": item.record_id,
                        "title": item.title,
                        "author": item.author,
                        "media_type": item.media_type,
                        "detail_url": item.detail_url,
                        "cover_url": item.cover_url,
                        "available": item.available,
                        "availability_text": item.availability_text,
                        "holdings": [h.to_dict() for h in item.holdings],
                        "source": item.source,
                        "completed": self.is_wishlist_completed(item.key),
                    }
                )
            watchlist_payload = [m.to_dict() for m in data.watchlist_matches]

        return {
            "entry_id": self.entry.entry_id,
            "title": self.entry.title,
            "last_successful_update": (
                self.last_successful_update.isoformat()
                if self.last_successful_update
                else None
            ),
            "reminder_days": reminder_days,
            "next_due_date": next_due,
            "days_until_due": days_until_due,
            "fees": fees_str,
            "fee_items": fee_items_payload,
            "loans": loans_payload,
            "reservations": reservations_payload,
            "wishlist": wishlist_payload,
            "watchlist_matches": watchlist_payload,
            "branches": list(LIBRARY_BRANCHES),
            "excluded_branches": list(
                self.entry.options.get(CONF_EXCLUDED_BRANCHES, [])
            ),
            "default_pickup_branch": self.default_pickup_branch,
        }
