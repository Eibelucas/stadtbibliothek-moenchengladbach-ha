"""Data coordinator for Stadtbibliothek Mönchengladbach."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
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
    LibraryError,
    LibraryFee,
    LibraryHistoryItem,
    LibraryHolding,
    LibraryLoan,
    LibraryReservation,
    LibrarySearchResult,
    LibraryWishlistItem,
)
from .const import (
    CONF_AUTO_RENEW,
    CONF_AUTO_RENEW_DAYS,
    CONF_DEFAULT_PICKUP_BRANCH,
    CONF_DEMO_MODE,
    CONF_EXCLUDED_BRANCHES,
    CONF_REMINDER_DAYS,
    CONF_UPDATE_INTERVAL_HOURS,
    CONF_UPDATE_MODE,
    CONF_WATCHLIST_QUERIES,
    DEFAULT_AUTO_RENEW,
    DEFAULT_AUTO_RENEW_DAYS,
    DEFAULT_DEMO_MODE,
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
from .demo import build_demo_account, build_demo_search_result

_LOGGER = logging.getLogger(__name__)


def parse_watchlist_queries(raw: Any) -> list[str]:
    """Normalize watchlist queries from options (list or multiline/comma string)."""
    if not raw:
        return []
    if isinstance(raw, list):
        candidates = [str(item).strip() for item in raw]
    else:
        candidates = [part.strip() for part in re.split(r"[\n,;]+", str(raw))]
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


def _parse_iso_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _serialize_account(account: LibraryAccount) -> dict[str, Any]:
    return {
        "loans": [
            {
                "key": loan.key,
                "record_id": loan.record_id,
                "title": loan.title,
                "author": loan.author,
                "media_type": loan.media_type,
                "year": loan.year,
                "loan_date": loan.loan_date.isoformat() if loan.loan_date else None,
                "due_date": loan.due_date.isoformat() if loan.due_date else None,
                "renewable": loan.renewable,
            }
            for loan in account.loans
        ],
        "fees": f"{account.fees:.2f}",
        "fee_items": [
            {
                "description": item.description,
                "amount": f"{item.amount:.2f}",
                "fee_date": item.fee_date.isoformat() if item.fee_date else None,
            }
            for item in account.fee_items
        ],
        "reservations": [
            {
                "key": res.key,
                "record_id": res.record_id,
                "title": res.title,
                "author": res.author,
                "media_type": res.media_type,
                "year": res.year,
                "created_date": (
                    res.created_date.isoformat() if res.created_date else None
                ),
                "expiry_date": (
                    res.expiry_date.isoformat() if res.expiry_date else None
                ),
                "pickup_date": (
                    res.pickup_date.isoformat() if res.pickup_date else None
                ),
                "pickup_library": res.pickup_library,
                "queue_number": res.queue_number,
            }
            for res in account.reservations
        ],
        "history": [
            {
                "title": item.title,
                "author": item.author,
                "loan_date": item.loan_date.isoformat() if item.loan_date else None,
                "return_date": (
                    item.return_date.isoformat() if item.return_date else None
                ),
            }
            for item in account.history[:25]
        ],
        "wishlist": [
            {
                "key": item.key,
                "record_id": item.record_id,
                "title": item.title,
                "author": item.author,
                "media_type": item.media_type,
                "detail_url": item.detail_url,
                "available": item.available,
                "availability_text": item.availability_text,
                "holdings": [h.to_dict() for h in item.holdings],
                "cover_url": item.cover_url,
                "source": item.source,
            }
            for item in account.wishlist
        ],
        "membership_expiry": (
            account.membership_expiry.isoformat()
            if account.membership_expiry
            else None
        ),
    }


def _deserialize_account(payload: dict[str, Any]) -> LibraryAccount:
    loans = tuple(
        LibraryLoan(
            key=str(item["key"]),
            record_id=item.get("record_id"),
            title=str(item["title"]),
            author=item.get("author"),
            media_type=item.get("media_type"),
            year=item.get("year"),
            loan_date=_parse_iso_date(item.get("loan_date")),
            due_date=_parse_iso_date(item.get("due_date")),
            renewable=bool(item.get("renewable", False)),
        )
        for item in payload.get("loans", [])
        if isinstance(item, dict) and item.get("key") and item.get("title")
    )
    fee_items = tuple(
        LibraryFee(
            description=str(item["description"]),
            amount=Decimal(str(item.get("amount", "0.00"))),
            fee_date=_parse_iso_date(item.get("fee_date")),
        )
        for item in payload.get("fee_items", [])
        if isinstance(item, dict) and item.get("description")
    )
    reservations = tuple(
        LibraryReservation(
            key=str(item["key"]),
            record_id=item.get("record_id"),
            title=str(item["title"]),
            author=item.get("author"),
            media_type=item.get("media_type"),
            year=item.get("year"),
            created_date=_parse_iso_date(item.get("created_date")),
            expiry_date=_parse_iso_date(item.get("expiry_date")),
            pickup_date=_parse_iso_date(item.get("pickup_date")),
            pickup_library=item.get("pickup_library"),
            queue_number=item.get("queue_number"),
        )
        for item in payload.get("reservations", [])
        if isinstance(item, dict) and item.get("key") and item.get("title")
    )
    history = tuple(
        LibraryHistoryItem(
            title=str(item["title"]),
            author=item.get("author"),
            loan_date=_parse_iso_date(item.get("loan_date")),
            return_date=_parse_iso_date(item.get("return_date")),
        )
        for item in payload.get("history", [])
        if isinstance(item, dict) and item.get("title")
    )
    wishlist = tuple(
        LibraryWishlistItem(
            key=str(item["key"]),
            record_id=item.get("record_id"),
            title=str(item["title"]),
            author=item.get("author"),
            media_type=item.get("media_type"),
            detail_url=item.get("detail_url"),
            available=item.get("available"),
            availability_text=item.get("availability_text"),
            holdings=tuple(
                LibraryHolding(
                    branch=str(h["branch"]),
                    department=h.get("department"),
                    shelf_mark=h.get("shelf_mark"),
                    status=h.get("status"),
                    available=h.get("available"),
                    note=h.get("note"),
                    due_date=_parse_iso_date(h.get("due_date")),
                    excluded=bool(h.get("excluded", False)),
                )
                for h in item.get("holdings", [])
                if isinstance(h, dict) and h.get("branch")
            ),
            cover_url=item.get("cover_url"),
            source=str(item.get("source", "axiell")),
        )
        for item in payload.get("wishlist", [])
        if isinstance(item, dict) and item.get("key") and item.get("title")
    )
    return LibraryAccount(
        loans=loans,
        fees=Decimal(str(payload.get("fees", "0.00"))),
        fee_items=fee_items,
        reservations=reservations,
        history=history,
        wishlist=wishlist,
        membership_expiry=_parse_iso_date(payload.get("membership_expiry")),
    )


class LibraryCoordinator(DataUpdateCoordinator[LibraryAccount]):
    """Coordinate account data, offline cache, demo mode and user actions."""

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
        self.offline_mode: bool = False
        self.last_error: str | None = None
        self.demo_mode: bool = bool(entry.options.get(CONF_DEMO_MODE, DEFAULT_DEMO_MODE))
        self._demo_account: LibraryAccount | None = None
        self._cached_account: LibraryAccount | None = None

        self._wishlist_store: Store[dict[str, Any]] = Store(
            hass, 1, f"{DOMAIN}.{entry.entry_id}.wishlist"
        )
        self._cache_store: Store[dict[str, Any]] = Store(
            hass, 1, f"{DOMAIN}.{entry.entry_id}.cache"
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
        """Load persisted local wishlist items, todo state and cached account."""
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
        cached = await self._cache_store.async_load() or {}
        if isinstance(cached.get("account"), dict):
            try:
                self._cached_account = _deserialize_account(cached["account"])
            except Exception:
                self._cached_account = None
        if cached.get("last_successful_update"):
            try:
                self.last_successful_update = datetime.fromisoformat(
                    str(cached["last_successful_update"])
                )
            except ValueError:
                pass

    def _schedule_save_wishlist(self) -> None:
        self._wishlist_store.async_delay_save(
            lambda: {
                "items": list(self._local_wishlist.values()),
                "completed_keys": sorted(self._completed_wishlist_keys),
            },
            1,
        )

    def _schedule_save_cache(self, account: LibraryAccount) -> None:
        self._cached_account = account
        serialized = _serialize_account(account)
        updated_iso = (
            self.last_successful_update.isoformat()
            if self.last_successful_update
            else None
        )
        self._cache_store.async_delay_save(
            lambda: {
                "account": serialized,
                "last_successful_update": updated_iso,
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

    def _build_offline_account(self) -> LibraryAccount:
        """Return cached account or empty account with local wishlist."""
        local_items = self._build_local_wishlist_items()
        if self._cached_account is not None:
            merged = self.client._merge_wishlists(
                list(self._cached_account.wishlist), local_items
            )
            return LibraryAccount(
                loans=self._cached_account.loans,
                fees=self._cached_account.fees,
                fee_items=self._cached_account.fee_items,
                reservations=self._cached_account.reservations,
                history=self._cached_account.history,
                wishlist=tuple(merged),
                membership_expiry=self._cached_account.membership_expiry,
                watchlist_matches=self._cached_account.watchlist_matches,
            )
        return LibraryAccount(
            loans=(),
            fees=Decimal("0.00"),
            fee_items=(),
            reservations=(),
            history=(),
            wishlist=tuple(local_items),
            membership_expiry=None,
            watchlist_matches=(),
        )

    def async_apply_offline_fallback(self, error_message: str) -> None:
        """Populate coordinator with cached/local data so startup succeeds offline."""
        self.offline_mode = True
        self.last_error = error_message
        self.async_set_updated_data(self._build_offline_account())

    def _ensure_demo_account(self) -> LibraryAccount:
        if self._demo_account is None:
            self._demo_account = build_demo_account(dt_util.now().date())
        return self._demo_account

    async def async_set_demo_mode(self, enabled: bool) -> None:
        """Toggle interactive offline demo mode without restarting HA."""
        self.demo_mode = bool(enabled)
        if self.demo_mode:
            self._demo_account = build_demo_account(dt_util.now().date())
            self.async_set_updated_data(self._demo_account)
            return
        self.async_set_updated_data(self._build_offline_account())
        await self.async_request_refresh()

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

    async def async_search_catalog(
        self,
        query: str,
        *,
        limit: int = 10,
        include_holdings: bool = True,
    ) -> LibrarySearchResult:
        """Search the public catalog, falling back to demo hits in demo mode."""
        try:
            return await self.client.async_search_catalog(
                query, limit=limit, include_holdings=include_holdings
            )
        except LibraryConnectionError:
            if self.demo_mode:
                return build_demo_search_result(query, dt_util.now().date())
            raise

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
        """Add an item to the wishlist/todo list (or demo wishlist in demo mode)."""
        clean_title = title.strip()
        if not clean_title:
            raise ValueError("Titel darf nicht leer sein.")

        if resolve_from_catalog and not record_id and not detail_url:
            try:
                search = await self.async_search_catalog(
                    clean_title, limit=3, include_holdings=True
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
            self.client.build_detail_url(record_id)
            if record_id and not record_id.startswith("demo-")
            else None
        )
        key = record_id or hashlib.sha256(
            f"{clean_title}|{resolved_url or ''}".encode()
        ).hexdigest()[:16]

        if self.demo_mode:
            demo = self._ensure_demo_account()
            new_item = LibraryWishlistItem(
                key=key,
                record_id=record_id,
                title=clean_title,
                author=author,
                media_type=media_type,
                detail_url=resolved_url,
                available=available if available is not None else True,
                availability_text=(
                    availability_text
                    or "Zentralbibliothek: ausleihbar (Demo-Standort)"
                ),
                holdings=holdings,
                cover_url=cover_url,
                source="demo",
            )
            remaining = [item for item in demo.wishlist if item.key != key]
            self._demo_account = LibraryAccount(
                loans=demo.loans,
                fees=demo.fees,
                fee_items=demo.fee_items,
                reservations=demo.reservations,
                history=demo.history,
                wishlist=tuple([*remaining, new_item]),
                membership_expiry=demo.membership_expiry,
                watchlist_matches=demo.watchlist_matches,
            )
            self.async_set_updated_data(self._demo_account)
            return {
                "key": key,
                "title": clean_title,
                "axiell_synced": False,
                "demo": True,
                "available": new_item.available,
                "availability_text": new_item.availability_text,
            }

        axiell_synced = False
        if sync_axiell and resolved_url and not self.offline_mode:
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
        """Remove an item from the wishlist (or demo wishlist)."""
        if self.demo_mode:
            demo = self._ensure_demo_account()
            remaining = tuple(item for item in demo.wishlist if item.key != key)
            if len(remaining) == len(demo.wishlist):
                return False
            self._demo_account = LibraryAccount(
                loans=demo.loans,
                fees=demo.fees,
                fee_items=demo.fee_items,
                reservations=demo.reservations,
                history=demo.history,
                wishlist=remaining,
                membership_expiry=demo.membership_expiry,
                watchlist_matches=demo.watchlist_matches,
            )
            self.async_set_updated_data(self._demo_account)
            return True

        removed_local = self._local_wishlist.pop(key, None) is not None
        self._completed_wishlist_keys.discard(key)
        self._schedule_save_wishlist()

        target = (
            next((item for item in self.data.wishlist if item.key == key), None)
            if self.data is not None
            else None
        )
        removed_axiell = False
        if target is not None and target.source == "axiell" and not self.offline_mode:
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

    async def async_renew_loan(self, loan_key: str) -> None:
        """Renew one loan (or simulate renewal in demo mode)."""
        if self.demo_mode:
            demo = self._ensure_demo_account()
            updated_loans: list[LibraryLoan] = []
            found = False
            for loan in demo.loans:
                if loan.key == loan_key:
                    if not loan.renewable:
                        raise LibraryError("Dieses Demo-Medium kann nicht verlängert werden.")
                    found = True
                    new_due = (loan.due_date or dt_util.now().date()) + timedelta(days=28)
                    updated_loans.append(
                        LibraryLoan(
                            key=loan.key,
                            record_id=loan.record_id,
                            title=loan.title,
                            author=loan.author,
                            media_type=loan.media_type,
                            year=loan.year,
                            loan_date=loan.loan_date,
                            due_date=new_due,
                            renewable=False,
                        )
                    )
                else:
                    updated_loans.append(loan)
            if not found:
                raise LibraryError("Demo-Ausleihe wurde nicht gefunden.")
            self._demo_account = LibraryAccount(
                loans=tuple(updated_loans),
                fees=demo.fees,
                fee_items=demo.fee_items,
                reservations=demo.reservations,
                history=demo.history,
                wishlist=demo.wishlist,
                membership_expiry=demo.membership_expiry,
                watchlist_matches=demo.watchlist_matches,
            )
            self.async_set_updated_data(self._demo_account)
            return

        await self.client.async_renew_loan(loan_key)
        await self.async_request_refresh()

    async def async_renew_all(self) -> dict[str, list[dict[str, str]]]:
        """Renew all renewable loans (or simulate in demo mode)."""
        if self.demo_mode:
            demo = self._ensure_demo_account()
            renewed: list[dict[str, str]] = []
            updated_loans: list[LibraryLoan] = []
            for loan in demo.loans:
                if loan.renewable:
                    renewed.append({"key": loan.key, "title": loan.title})
                    new_due = (loan.due_date or dt_util.now().date()) + timedelta(days=28)
                    updated_loans.append(
                        LibraryLoan(
                            key=loan.key,
                            record_id=loan.record_id,
                            title=loan.title,
                            author=loan.author,
                            media_type=loan.media_type,
                            year=loan.year,
                            loan_date=loan.loan_date,
                            due_date=new_due,
                            renewable=False,
                        )
                    )
                else:
                    updated_loans.append(loan)
            self._demo_account = LibraryAccount(
                loans=tuple(updated_loans),
                fees=demo.fees,
                fee_items=demo.fee_items,
                reservations=demo.reservations,
                history=demo.history,
                wishlist=demo.wishlist,
                membership_expiry=demo.membership_expiry,
                watchlist_matches=demo.watchlist_matches,
            )
            self.async_set_updated_data(self._demo_account)
            return {"renewed": renewed, "failed": []}

        result = await self.client.async_renew_all_loans()
        await self.async_request_refresh()
        return result

    async def async_reserve_item(
        self,
        *,
        detail_url: str | None = None,
        record_id: str | None = None,
        pickup_branch: str | None = None,
        title: str | None = None,
    ) -> str:
        """Reserve an item (or simulate reservation in demo mode)."""
        branch = pickup_branch or self.default_pickup_branch
        if self.demo_mode:
            demo = self._ensure_demo_account()
            today = dt_util.now().date()
            label = title or record_id or "Demo-Medium"
            new_key = f"demo-res-{len(demo.reservations) + 1}"
            new_res = LibraryReservation(
                key=new_key,
                record_id=record_id,
                title=label,
                author=None,
                media_type=None,
                year=None,
                created_date=today,
                expiry_date=today + timedelta(days=90),
                pickup_date=None,
                pickup_library=branch,
                queue_number="1",
            )
            self._demo_account = LibraryAccount(
                loans=demo.loans,
                fees=demo.fees,
                fee_items=demo.fee_items,
                reservations=tuple([*demo.reservations, new_res]),
                history=demo.history,
                wishlist=demo.wishlist,
                membership_expiry=demo.membership_expiry,
                watchlist_matches=demo.watchlist_matches,
            )
            self.async_set_updated_data(self._demo_account)
            return f"[Demo] Vorbestellung für „{label}“ ({branch}) simuliert – keine echte Buchung."

        message = await self.client.async_reserve_item(
            detail_url=detail_url,
            record_id=record_id,
            pickup_branch=branch,
        )
        await self.async_request_refresh()
        return message

    async def _async_update_data(self) -> LibraryAccount:
        self.last_auto_renewed = []
        if self.demo_mode:
            self.offline_mode = False
            self.last_error = None
            return self._ensure_demo_account()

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
            message = f"Stadtbibliothek ist nicht erreichbar{detail}"
            self.offline_mode = True
            self.last_error = message
            if self._cached_account is not None or self.data is not None:
                _LOGGER.warning(
                    "Stadtbibliothek vorübergehend nicht erreichbar, nutze Cache: %s",
                    message,
                )
                return self._build_offline_account()
            raise UpdateFailed(message) from err

        self.offline_mode = False
        self.last_error = None
        self.last_successful_update = dt_util.utcnow()
        self._schedule_save_cache(account)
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
            "demo_mode": self.demo_mode,
            "offline_mode": self.offline_mode,
            "last_error": self.last_error,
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
