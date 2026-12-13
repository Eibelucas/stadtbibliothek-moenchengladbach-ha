"""Client for the Axiell Arena account used by Stadtbibliothek Mönchengladbach."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import hashlib
import html as html_lib
import logging
import re
from typing import Any
from urllib.parse import quote_plus, urljoin

from aiohttp import ClientError, ClientResponseError, ClientSession, ClientTimeout
from bs4 import BeautifulSoup, Tag
from yarl import URL

from .const import (
    AGENCY_NAME,
    ARENA_MEMBER_ID,
    BASE_URL,
    DEFAULT_REQUEST_HEADERS,
    LIBRARY_BRANCH_MARKERS,
    MAX_SEARCH_HOLDINGS_ENRICH,
    MAX_WISHLIST_DETAIL_REQUESTS,
)

_HTTP_TIMEOUT = ClientTimeout(total=45)
_FORM_TIMEOUT = ClientTimeout(total=60)
_LOGGER = logging.getLogger(__name__)


class LibraryError(Exception):
    """Base library client error."""


class LibraryAuthenticationError(LibraryError):
    """Raised when authentication fails."""


class LibraryConnectionError(LibraryError):
    """Raised when the library cannot be reached."""


class LibraryRateLimitError(LibraryConnectionError):
    """Raised when the library portal rate-limits requests."""


@dataclass(frozen=True, slots=True)
class LibraryHolding:
    """Availability and shelf location for one copy or branch holding."""

    branch: str
    department: str | None = None
    shelf_mark: str | None = None
    status: str | None = None
    available: bool | None = None
    note: str | None = None
    due_date: date | None = None
    excluded: bool = False

    def to_dict(self) -> dict[str, Any]:
        """Serialize holding for Home Assistant attributes and WebSocket API."""
        return {
            "branch": self.branch,
            "department": self.department,
            "shelf_mark": self.shelf_mark,
            "status": self.status,
            "available": self.available,
            "note": self.note,
            "due_date": self.due_date.isoformat() if self.due_date else None,
            "excluded": self.excluded,
        }


@dataclass(frozen=True, slots=True)
class LibraryLoan:
    """One checked-out medium."""

    key: str
    record_id: str | None
    title: str
    author: str | None
    media_type: str | None
    year: str | None
    loan_date: date | None
    due_date: date | None
    renewable: bool


@dataclass(frozen=True, slots=True)
class LibraryReservation:
    """One reservation."""

    key: str
    record_id: str | None
    title: str
    author: str | None
    media_type: str | None
    year: str | None
    created_date: date | None
    expiry_date: date | None
    pickup_date: date | None
    pickup_library: str | None
    queue_number: str | None

    @property
    def ready(self) -> bool:
        """Return whether the reservation is ready for pickup."""
        return self.pickup_date is not None


@dataclass(frozen=True, slots=True)
class LibraryFee:
    """One unpaid fee."""

    description: str
    amount: Decimal
    fee_date: date | None


@dataclass(frozen=True, slots=True)
class LibraryHistoryItem:
    """One item in the loan history."""

    title: str
    author: str | None
    loan_date: date | None
    return_date: date | None


@dataclass(frozen=True, slots=True)
class LibraryWishlistItem:
    """One item saved to an Axiell media list or local HA wishlist."""

    key: str
    record_id: str | None
    title: str
    author: str | None
    media_type: str | None
    detail_url: str | None
    available: bool | None
    availability_text: str | None
    holdings: tuple[LibraryHolding, ...] = ()
    cover_url: str | None = None
    source: str = "axiell"


@dataclass(frozen=True, slots=True)
class LibraryCatalogItem:
    """One catalog search hit."""

    record_id: str | None
    title: str
    author: str | None = None
    media_type: str | None = None
    year: str | None = None
    edition: str | None = None
    shelf_mark: str | None = None
    cover_url: str | None = None
    detail_url: str | None = None
    available: bool | None = None
    availability_text: str | None = None
    holdings: tuple[LibraryHolding, ...] = ()

    @property
    def key(self) -> str:
        """Stable key matching wishlist item keys."""
        if self.record_id:
            return self.record_id
        return hashlib.sha256(
            f"{self.title}|{self.detail_url or self.author or ''}".encode()
        ).hexdigest()[:16]

    def to_dict(self) -> dict[str, Any]:
        """Serialize catalog item for HA service responses and WebSocket API."""
        return {
            "key": self.key,
            "record_id": self.record_id,
            "title": self.title,
            "author": self.author,
            "media_type": self.media_type,
            "year": self.year,
            "edition": self.edition,
            "shelf_mark": self.shelf_mark,
            "cover_url": self.cover_url,
            "detail_url": self.detail_url,
            "available": self.available,
            "availability_text": self.availability_text,
            "holdings": [holding.to_dict() for holding in self.holdings],
        }


@dataclass(frozen=True, slots=True)
class LibrarySearchResult:
    """Catalog search response."""

    query: str
    total_hits: int | None
    items: tuple[LibraryCatalogItem, ...]

    def to_dict(self) -> dict[str, Any]:
        """Serialize search result."""
        return {
            "query": self.query,
            "total_hits": self.total_hits,
            "items": [item.to_dict() for item in self.items],
        }


@dataclass(frozen=True, slots=True)
class LibraryWatchlistMatch:
    """One catalog item discovered via a configured search watchlist."""

    query: str
    key: str
    record_id: str | None
    title: str
    author: str | None = None
    media_type: str | None = None
    year: str | None = None
    shelf_mark: str | None = None
    detail_url: str | None = None
    cover_url: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Serialize watchlist match."""
        return {
            "query": self.query,
            "key": self.key,
            "record_id": self.record_id,
            "title": self.title,
            "author": self.author,
            "media_type": self.media_type,
            "year": self.year,
            "shelf_mark": self.shelf_mark,
            "detail_url": self.detail_url,
            "cover_url": self.cover_url,
        }


@dataclass(frozen=True, slots=True)
class LibraryAccount:
    """Current library account data."""

    loans: tuple[LibraryLoan, ...]
    fees: Decimal
    fee_items: tuple[LibraryFee, ...]
    reservations: tuple[LibraryReservation, ...]
    history: tuple[LibraryHistoryItem, ...]
    wishlist: tuple[LibraryWishlistItem, ...]
    membership_expiry: date | None
    watchlist_matches: tuple[LibraryWatchlistMatch, ...] = ()

    @property
    def next_due_date(self) -> date | None:
        """Return the earliest known due date."""
        dates = [loan.due_date for loan in self.loans if loan.due_date is not None]
        return min(dates, default=None)


class LibraryClient:
    """Read and interact with an authenticated Axiell Arena account."""

    def __init__(
        self,
        session: ClientSession,
        username: str,
        password: str,
        excluded_branches: set[str] | None = None,
    ) -> None:
        self._session = session
        self._username = username
        self._password = password
        self._excluded_branches = set(excluded_branches or set())
        self._wishlist_offset = 0

    async def async_close(self) -> None:
        """Detach the dedicated session from Home Assistant's connector."""
        if not self._session.closed:
            self._session.detach()

    @staticmethod
    def build_detail_url(record_id: str) -> str:
        """Build a canonical Axiell Arena detail URL from a record UUID."""
        return (
            f"{BASE_URL}/results"
            "?p_p_id=crDetailWicket_WAR_arenaportlet"
            "&p_p_lifecycle=1"
            "&p_p_state=normal"
            f"&p_r_p_arena_urn%3Aarena_search_item_id={quote_plus(record_id)}"
            f"&p_r_p_arena_urn%3Aarena_agency_name={AGENCY_NAME}"
            "&p_r_p_arena_urn%3Aarena_search_item_no=0"
            f"&p_r_p_arena_urn%3Aarena_arena_member_id={ARENA_MEMBER_ID}"
        )

    @staticmethod
    def build_search_url(query: str) -> str:
        """Build an Axiell Arena catalog search URL."""
        return (
            f"{BASE_URL}/suche"
            "?p_p_id=searchResult_WAR_arenaportlet"
            "&p_p_lifecycle=1"
            "&p_p_state=normal"
            "&p_r_p_arena_urn%3Aarena_facet_queries="
            f"&p_r_p_arena_urn%3Aarena_search_query={quote_plus(query.strip())}"
            "&p_r_p_arena_urn%3Aarena_search_type=solr"
            "&p_r_p_arena_urn%3Aarena_sort_advice=field%3DRelevance%26direction%3DDescending"
        )

    async def async_get_account(
        self,
        *,
        local_wishlist: list[LibraryWishlistItem] | None = None,
        watchlist_queries: list[str] | None = None,
    ) -> LibraryAccount:
        """Log in when necessary and return current account data."""
        soup = await self._async_ensure_logged_in()
        try:
            profile = await self._async_get_page("/protected/my-account/profile")
        except LibraryConnectionError:
            profile = soup
        axiell_wishlist = await self._async_get_wishlist(soup)
        merged_wishlist = self._merge_wishlists(axiell_wishlist, local_wishlist or [])
        filled_wishlist = await self._async_fill_availability(merged_wishlist)
        watchlist_matches = await self._async_check_watchlists(watchlist_queries or [])
        fee_items = tuple(self._parse_fee_items(soup))
        return LibraryAccount(
            loans=tuple(self._parse_loans(soup)),
            fees=self._parse_fees(soup, fee_items),
            fee_items=fee_items,
            reservations=tuple(self._parse_reservations(soup)),
            history=tuple(self._parse_history(soup)),
            wishlist=tuple(filled_wishlist),
            membership_expiry=(
                self._parse_membership_expiry(soup)
                or self._parse_membership_expiry(profile)
            ),
            watchlist_matches=tuple(watchlist_matches),
        )

    async def _async_ensure_logged_in(self) -> BeautifulSoup:
        """Return the authenticated account overview page."""
        soup = await self._async_get_overview()
        if self._has_login_form(soup):
            soup = await self._async_login(soup)
        return soup

    @staticmethod
    def _merge_wishlists(
        axiell_items: list[LibraryWishlistItem],
        local_items: list[LibraryWishlistItem],
    ) -> list[LibraryWishlistItem]:
        """Combine Axiell and locally saved wishlist items without duplicates."""
        merged: list[LibraryWishlistItem] = list(axiell_items)
        seen_keys = {item.key for item in merged}
        seen_record_ids = {item.record_id for item in merged if item.record_id}
        seen_titles = {item.title.casefold() for item in merged}
        for item in local_items:
            if item.key in seen_keys:
                continue
            if item.record_id and item.record_id in seen_record_ids:
                continue
            if not item.record_id and item.title.casefold() in seen_titles:
                continue
            merged.append(item)
            seen_keys.add(item.key)
            if item.record_id:
                seen_record_ids.add(item.record_id)
            seen_titles.add(item.title.casefold())
        return merged

    async def _async_check_watchlists(
        self, queries: list[str]
    ) -> list[LibraryWatchlistMatch]:
        """Run configured search watchlists without fetching per-item holdings."""
        matches: list[LibraryWatchlistMatch] = []
        seen: set[tuple[str, str]] = set()
        for raw_query in queries:
            query = raw_query.strip()
            if not query:
                continue
            try:
                result = await self.async_search_catalog(
                    query, limit=10, include_holdings=False
                )
            except LibraryConnectionError:
                continue
            for item in result.items:
                pair = (query.casefold(), item.key)
                if pair in seen:
                    continue
                seen.add(pair)
                matches.append(
                    LibraryWatchlistMatch(
                        query=query,
                        key=item.key,
                        record_id=item.record_id,
                        title=item.title,
                        author=item.author,
                        media_type=item.media_type,
                        year=item.year,
                        shelf_mark=item.shelf_mark,
                        detail_url=item.detail_url,
                        cover_url=item.cover_url,
                    )
                )
        return matches

    async def async_search_catalog(
        self,
        query: str,
        *,
        limit: int = 10,
        include_holdings: bool = True,
        max_holdings_enrich: int = MAX_SEARCH_HOLDINGS_ENRICH,
    ) -> LibrarySearchResult:
        """Search the public Stadtbibliothek Mönchengladbach catalog."""
        cleaned_query = query.strip()
        if not cleaned_query:
            return LibrarySearchResult(query="", total_hits=0, items=())

        soup = await self._async_get_absolute_url(self.build_search_url(cleaned_query))
        total_hits = self._parse_total_hits(soup)
        parsed = self._parse_search_results(soup)[: max(1, limit)]

        if not include_holdings or max_holdings_enrich <= 0:
            return LibrarySearchResult(
                query=cleaned_query, total_hits=total_hits, items=tuple(parsed)
            )

        enriched: list[LibraryCatalogItem] = []
        enriched_count = 0
        for item in parsed:
            if enriched_count < max_holdings_enrich and item.detail_url:
                try:
                    (
                        available,
                        availability_text,
                        holdings,
                        detail_cover,
                    ) = await self.async_get_item_holdings(
                        detail_url=item.detail_url
                    )
                except LibraryRateLimitError:
                    enriched.append(item)
                    enriched_count = max_holdings_enrich
                    continue
                except LibraryConnectionError:
                    enriched.append(item)
                    continue
                enriched_count += 1
                best_shelf = item.shelf_mark or next(
                    (
                        holding.shelf_mark
                        for holding in holdings
                        if not holding.excluded and holding.shelf_mark
                    ),
                    next(
                        (
                            holding.shelf_mark
                            for holding in holdings
                            if holding.shelf_mark
                        ),
                        None,
                    ),
                )
                enriched.append(
                    LibraryCatalogItem(
                        record_id=item.record_id,
                        title=item.title,
                        author=item.author,
                        media_type=item.media_type,
                        year=item.year,
                        edition=item.edition,
                        shelf_mark=best_shelf,
                        cover_url=item.cover_url or detail_cover,
                        detail_url=item.detail_url,
                        available=available,
                        availability_text=availability_text,
                        holdings=holdings,
                    )
                )
            else:
                enriched.append(item)

        return LibrarySearchResult(
            query=cleaned_query, total_hits=total_hits, items=tuple(enriched)
        )

    async def async_get_item_holdings(
        self,
        *,
        detail_url: str | None = None,
        record_id: str | None = None,
    ) -> tuple[bool | None, str | None, tuple[LibraryHolding, ...], str | None]:
        """Fetch live per-branch availability and shelf marks for one catalog item."""
        url = detail_url or (self.build_detail_url(record_id) if record_id else None)
        if not url:
            return None, None, (), None
        raw_html = await self._async_get_raw_html(url)
        soup = BeautifulSoup(raw_html, "html.parser")
        cover_url = self._parse_cover_url(soup)

        holdings: list[LibraryHolding] = []
        ajax_url = self._extract_holdings_ajax_url(raw_html)
        if ajax_url:
            try:
                ajax_xml = await self._async_get_wicket_ajax(ajax_url)
                holdings = await self._async_parse_holdings_ajax(ajax_xml)
            except LibraryConnectionError:
                holdings = []

        if not holdings:
            holdings = self._parse_holdings_from_soup(soup)

        if holdings:
            available, availability_text = self._summarize_holdings(holdings)
            return available, availability_text, tuple(holdings), cover_url

        available, availability_text = self._parse_availability(soup)
        return available, availability_text, (), cover_url

    async def async_add_to_axiell_wishlist(self, detail_url: str) -> bool:
        """Best-effort add of an item to the authenticated Axiell media list."""
        await self._async_ensure_logged_in()
        raw_html = await self._async_get_raw_html(detail_url)
        soup = BeautifulSoup(raw_html, "html.parser")
        save_link = soup.select_one(
            "a.arena-add-basket, div.arena-detail-save a, "
            "a[href*='addToMyMedia'], a[onclick*='addToMyMedia']"
        )
        if save_link is None:
            return False

        onclick = str(save_link.get("onclick", ""))
        ajax_urls = self._extract_wicket_ajax_urls(onclick)
        if ajax_urls:
            ajax_xml = await self._async_get_wicket_ajax(ajax_urls[0])
            response_soup = self._parse_wicket_ajax_components(ajax_xml)
            feedback = response_soup.select_one(".feedbackPanelERROR")
            return feedback is None

        href = str(save_link.get("href", ""))
        if not href:
            return False
        result_soup = await self._async_get_absolute_url(urljoin(BASE_URL, href))
        feedback = result_soup.select_one(".feedbackPanelERROR")
        return feedback is None

    @staticmethod
    def _is_delete_control(el: Tag) -> bool:
        """Return whether an HTML link/button looks like a delete/remove action."""
        classes = " ".join(el.get("class", [])).casefold()
        if any(
            token in classes
            for token in (
                "medialistlink-toolbar-remove",
                "arena-delete",
                "delete-link",
                "remove",
            )
        ):
            return True
        attrs = " ".join(
            str(el.get(attr, ""))
            for attr in ("href", "onclick", "title", "aria-label", "value", "name")
        ).casefold()
        label = el.get_text(" ", strip=True).casefold()
        combined = f"{label} {attrs}"
        if any(skip in combined for skip in ("addtomymedia", "arena-add-basket", "reserv")):
            return False
        return any(
            word in combined
            for word in ("lösch", "loesch", "entfern", "delete", "remove")
        )

    @classmethod
    def _find_delete_control(cls, root: Tag) -> Tag | None:
        """Find a delete/remove link or button inside a container."""
        for selector in (
            "a.arena-delete",
            "a.arena-delete-link",
            "a.mediaListLink-toolbar-remove",
            "div.mediaList-action a",
            "a[href*='delete']",
            "a[onclick*='delete']",
            "a[href*='remove']",
            "a[onclick*='remove']",
            "input[name*='delete']",
            "input[name*='remove']",
        ):
            for el in root.select(selector):
                if cls._is_delete_control(el):
                    return el
        for el in root.select("a, button, input[type='submit'], input[type='button']"):
            if cls._is_delete_control(el):
                return el
        return None

    async def _async_invoke_remove_control(
        self,
        control: Tag,
        *,
        form: Tag | None = None,
        checkbox: Tag | None = None,
    ) -> BeautifulSoup:
        """Execute a Wicket AJAX link, AjaxSubmitLink, form POST or regular link."""
        onclick = str(control.get("onclick", ""))
        form_data: dict[str, str] = {}
        if form is not None:
            for field in form.select("input[name]"):
                field_type = str(field.get("type", "text")).lower()
                if field_type in {"submit", "button", "image", "reset"}:
                    continue
                if field_type in {"checkbox", "radio"} and field is not checkbox:
                    continue
                form_data[str(field["name"])] = str(field.get("value", ""))
            if checkbox is not None and checkbox.get("name"):
                form_data[str(checkbox["name"])] = str(checkbox.get("value", "on"))

        submit_call = self._extract_wicket_submit_call(onclick)
        if submit_call is not None:
            submit_url, submit_name = submit_call
            payload = dict(form_data)
            if submit_name:
                payload[submit_name] = "1"
            elif control.get("name"):
                payload[str(control["name"])] = str(control.get("value", "1"))
            ajax_xml = await self._async_post_wicket_ajax(submit_url, payload)
            return self._parse_wicket_ajax_components(ajax_xml)

        post_urls = self._extract_wicket_post_urls(onclick)
        if post_urls:
            payload = dict(form_data)
            if control.get("name"):
                payload[str(control["name"])] = str(control.get("value", "1"))
            ajax_xml = await self._async_post_wicket_ajax(post_urls[0], payload)
            return self._parse_wicket_ajax_components(ajax_xml)

        ajax_urls = self._extract_wicket_ajax_urls(onclick)
        if ajax_urls:
            ajax_xml = await self._async_get_wicket_ajax(ajax_urls[0])
            return self._parse_wicket_ajax_components(ajax_xml)

        if form is not None and form.get("action") and (
            checkbox is not None or control.name != "a"
        ):
            payload = dict(form_data)
            if control.get("name"):
                payload[str(control["name"])] = str(control.get("value", "1"))
            return await self._async_post_form(str(form["action"]), payload)

        href = str(control.get("href", ""))
        if href and href != "#":
            return await self._async_get_absolute_url(urljoin(BASE_URL, href))

        raise LibraryError("Lösch-Aktion konnte auf der Merkliste nicht ausgelöst werden.")

    async def _async_maybe_confirm_delete(
        self, response_soup: BeautifulSoup
    ) -> BeautifulSoup:
        """If Axiell returns a confirmation prompt after delete, confirm it."""
        self._raise_if_feedback_error(response_soup)
        for btn in response_soup.select(
            "a, button, input[type='submit'], input[type='button']"
        ):
            label = (
                btn.get_text(" ", strip=True) or str(btn.get("value", ""))
            ).casefold()
            classes = " ".join(btn.get("class", [])).casefold()
            if any(cancel in label for cancel in ("abbrech", "nein", "cancel")):
                continue
            if label in {"ja", "ok", "bestätigen", "löschen", "entfernen", "confirm"} or (
                "confirm" in classes
            ):
                parent_form = btn.find_parent("form")
                return await self._async_invoke_remove_control(
                    btn, form=parent_form
                )
        return response_soup

    async def async_remove_from_axiell_wishlist(
        self, *, record_id: str | None = None, title: str | None = None
    ) -> bool:
        """Remove an item from the Axiell media list via item action or toolbar form."""
        overview = await self._async_ensure_logged_in()
        page = await self._async_find_wishlist_page(overview)
        if page is None:
            _LOGGER.debug("Axiell wishlist page could not be located for removal")
            return False
        containers = page.select(
            "div.arena-library-record, article.arena-library-record, "
            "div[class*='media-list'] div[class*='record'], "
            "div[class*='mediaList'] div.arena-record"
        )
        for item in containers:
            item_record_id = self._text(item, "span.arena-record-id")
            title_node = item.select_one(
                "div.arena-record-title span, div.arena-record-title a, .arena-record-title"
            )
            item_title = title_node.get_text(" ", strip=True) if title_node else None
            matched = (record_id and item_record_id == record_id) or (
                title and item_title and item_title.casefold() == title.casefold()
            )
            if not matched:
                continue

            row_scope = item.find_parent(["tr", "li"]) or item.find_parent(
                "div", class_=re.compile(r"arena-record-container|arena-record")
            ) or item

            # Strategy 1: direct per-item delete/remove link or button
            direct_control = self._find_delete_control(item)
            if direct_control is None and row_scope is not item:
                direct_control = self._find_delete_control(row_scope)
            if direct_control is not None:
                res_soup = await self._async_invoke_remove_control(
                    direct_control, form=direct_control.find_parent("form")
                )
                await self._async_maybe_confirm_delete(res_soup)
                return True

            # Strategy 2: item checkbox/select toggle + toolbar remove button in form/portlet
            checkbox = (
                item.select_one("input[type='checkbox'][name]")
                or row_scope.select_one("input[type='checkbox'][name]")
            )
            select_toggle = (
                item.select_one("a.arena-check, a.arena-fallback-checkbox")
                or row_scope.select_one("a.arena-check, a.arena-fallback-checkbox")
            )
            form = (
                checkbox.find_parent("form")
                if checkbox is not None
                else (
                    item.find_parent("form")
                    or page.select_one(
                        "div[class*='mediaList'] form, div[class*='media-list'] form"
                    )
                )
            )

            # Trigger server-side AJAX selection if the checkbox/toggle uses Wicket AJAX
            if checkbox is not None:
                cb_js = f"{checkbox.get('onclick', '')} {checkbox.get('onchange', '')}"
                cb_post = self._extract_wicket_post_urls(cb_js)
                cb_get = self._extract_wicket_ajax_urls(cb_js)
                if cb_post and checkbox.get("name"):
                    await self._async_post_wicket_ajax(
                        cb_post[0],
                        {str(checkbox["name"]): str(checkbox.get("value", "on"))},
                    )
                elif cb_get:
                    await self._async_get_wicket_ajax(cb_get[0])
            elif select_toggle is not None:
                toggle_urls = self._extract_wicket_ajax_urls(
                    str(select_toggle.get("onclick", ""))
                )
                if toggle_urls:
                    await self._async_get_wicket_ajax(toggle_urls[0])
                elif select_toggle.get("href"):
                    await self._async_get_absolute_url(
                        urljoin(BASE_URL, str(select_toggle["href"]))
                    )

            toolbar_scope = (
                form
                or item.find_parent(
                    "div", class_=re.compile(r"mediaList|media-list|portlet")
                )
                or page
            )
            toolbar_control = self._find_delete_control(toolbar_scope)
            if toolbar_control is not None:
                res_soup = await self._async_invoke_remove_control(
                    toolbar_control, form=form, checkbox=checkbox
                )
                await self._async_maybe_confirm_delete(res_soup)
                return True

            if _LOGGER.isEnabledFor(logging.DEBUG):
                controls = [
                    (
                        el.name,
                        el.get("class"),
                        el.get("title") or el.get("aria-label") or el.get_text(" ", strip=True)[:40],
                    )
                    for el in toolbar_scope.select("a, button, input")[:25]
                ]
                _LOGGER.debug(
                    "No Axiell wishlist delete control matched; visible controls: %s",
                    controls,
                )
            return False
        return False

    async def async_reserve_item(
        self,
        *,
        detail_url: str | None = None,
        record_id: str | None = None,
        pickup_branch: str | None = None,
    ) -> str:
        """Submit a reservation for one catalog item via the Axiell detail page."""
        url = detail_url or (self.build_detail_url(record_id) if record_id else None)
        if not url:
            raise LibraryError("Kein Medium zum Vorbestellen angegeben.")

        await self._async_ensure_logged_in()
        raw_html = await self._async_get_raw_html(url)
        soup = BeautifulSoup(raw_html, "html.parser")
        if self._has_login_form(soup):
            soup = await self._async_login(soup)
            raw_html = await self._async_get_raw_html(url)
            soup = BeautifulSoup(raw_html, "html.parser")

        reserve_box = soup.select_one("div.arena-detail-reserve")
        if reserve_box is None:
            raise LibraryError(
                "Auf der Detailseite wurde keine Vorbestell-Funktion gefunden."
            )
        if (
            reserve_box.select_one("span.arena-reservation-button-login") is not None
            and reserve_box.select_one("a, input[type='submit'], input[type='button']")
            is None
        ):
            raise LibraryAuthenticationError(
                "Anmeldung abgelaufen – Vorbestellung erfordert eine aktive Anmeldung."
            )

        trigger = reserve_box.select_one(
            "a[href*='reserve'], a[onclick*='reserve'], "
            "input.arena-input-submit, input.arena-input-button, "
            "div.arena-detail-reserve > a"
        )
        # Skip the wishlist button if it sits inside the same wrapper
        if trigger is not None and "arena-add-basket" in set(trigger.get("class", [])):
            trigger = None
        if trigger is None:
            for candidate in reserve_box.select("a, input[type='submit'], input[type='button'], button"):
                classes = set(candidate.get("class", []))
                if "arena-add-basket" in classes:
                    continue
                label = (
                    candidate.get_text(" ", strip=True)
                    or str(candidate.get("value", ""))
                ).casefold()
                if any(word in label for word in ("reservier", "vorbestell", "vormerk")):
                    trigger = candidate
                    break

        if trigger is None:
            raise LibraryError(
                "Dieses Medium kann aktuell nicht online vorbestellt werden."
            )

        step_soup = await self._async_trigger_wicket_control(trigger, soup)
        self._raise_if_feedback_error(step_soup)

        form = self._find_reservation_form(step_soup)
        if form is not None:
            result_soup = await self._async_submit_reservation_form(
                form, pickup_branch=pickup_branch
            )
            self._raise_if_feedback_error(result_soup)
            info = result_soup.select_one(
                ".feedbackPanelINFO, .arena-feedback, .arena-reservation-status"
            )
            if info and (msg := info.get_text(" ", strip=True)):
                return msg
            return "Vorbestellung wurde erfolgreich an die Stadtbibliothek übermittelt."

        info = step_soup.select_one(".feedbackPanelINFO, .arena-feedback")
        if info and (msg := info.get_text(" ", strip=True)):
            return msg
        return "Vorbestellung wurde übermittelt."

    async def _async_trigger_wicket_control(
        self, control: Tag, page_soup: BeautifulSoup
    ) -> BeautifulSoup:
        """Invoke a Wicket AJAX link, regular link, or submit input."""
        onclick = str(control.get("onclick", ""))
        ajax_urls = self._extract_wicket_ajax_urls(onclick)
        if ajax_urls:
            ajax_xml = await self._async_get_wicket_ajax(ajax_urls[0])
            return self._parse_wicket_ajax_components(ajax_xml)

        if control.name == "a" and control.get("href"):
            return await self._async_get_absolute_url(
                urljoin(BASE_URL, str(control["href"]))
            )

        form = control.find_parent("form") or page_soup.select_one(
            "div.arena-detail-reserve form"
        )
        if form is not None and form.get("action"):
            data = self._collect_form_inputs(form)
            if control.get("name"):
                data[str(control["name"])] = str(control.get("value", "1"))
            return await self._async_post_form(str(form["action"]), data)

        raise LibraryError("Vorbestell-Aktion konnte nicht ausgelöst werden.")

    @staticmethod
    def _find_reservation_form(soup: BeautifulSoup) -> Tag | None:
        """Locate the reservation confirmation form in a page or AJAX fragment."""
        for selector in (
            "div.arena-reservation-panel form",
            "div.arena-create-reservation form",
            "div.arena-reservation-branch",
            "form[action*='reservation']",
            "form[action*='reserve']",
        ):
            node = soup.select_one(selector)
            if node is None:
                continue
            if node.name == "form":
                return node
            if parent_form := node.find_parent("form"):
                return parent_form
        for form in soup.select("form"):
            if form.select_one("select.arena-select, select[name*='branch'], select[name*='Branch']"):
                return form
        return None

    async def _async_submit_reservation_form(
        self, form: Tag, *, pickup_branch: str | None
    ) -> BeautifulSoup:
        """Fill pickup branch if available and submit the reservation form."""
        data = self._collect_form_inputs(form)

        branch_select = form.select_one(
            "div.arena-reservation-branch select, select.arena-select, select[name]"
        )
        if branch_select is not None and branch_select.get("name"):
            chosen_value = self._select_branch_option(branch_select, pickup_branch)
            if chosen_value is not None:
                data[str(branch_select["name"])] = chosen_value

        submit = None
        for btn in form.select("input[type='submit'], button[type='submit'], input[type='button']"):
            classes = " ".join(btn.get("class", [])).casefold()
            label = (
                btn.get_text(" ", strip=True) or str(btn.get("value", ""))
            ).casefold()
            if "cancel" in classes or "abbrech" in label or "dont-reserve" in classes:
                continue
            submit = btn
            break

        if submit is not None and submit.get("name"):
            data[str(submit["name"])] = str(submit.get("value", "1"))

        if submit is not None:
            ajax_urls = self._extract_wicket_ajax_urls(str(submit.get("onclick", "")))
            if ajax_urls:
                ajax_xml = await self._async_post_wicket_ajax(ajax_urls[0], data)
                return self._parse_wicket_ajax_components(ajax_xml)

        action = str(form.get("action", ""))
        if not action:
            raise LibraryError("Vorbestell-Formular enthält keine Zieladresse.")
        return await self._async_post_form(action, data)

    @classmethod
    def _select_branch_option(
        cls, select_el: Tag, pickup_branch: str | None
    ) -> str | None:
        """Match desired pickup branch against an HTML <select>."""
        options = select_el.select("option")
        if not options:
            return None
        if pickup_branch:
            target = pickup_branch.casefold()
            markers = LIBRARY_BRANCH_MARKERS.get(pickup_branch, (target,))
            for option in options:
                label = option.get_text(" ", strip=True).casefold()
                if target in label or any(marker in label for marker in markers):
                    return str(option.get("value", ""))
        selected = select_el.select_one("option[selected]")
        if selected is not None:
            return str(selected.get("value", ""))
        for option in options:
            val = str(option.get("value", ""))
            if val:
                return val
        return None

    @staticmethod
    def _collect_form_inputs(form: Tag) -> dict[str, str]:
        """Collect non-button form fields with their current values."""
        data: dict[str, str] = {}
        for field in form.select("input[name], select[name], textarea[name]"):
            name = str(field["name"])
            if field.name == "select":
                selected = field.select_one("option[selected]") or field.select_one("option")
                if selected is not None:
                    data[name] = str(selected.get("value", ""))
                continue
            if field.name == "textarea":
                data[name] = field.get_text()
                continue
            field_type = str(field.get("type", "text")).lower()
            if field_type in {"submit", "button", "image", "reset"}:
                continue
            if field_type in {"checkbox", "radio"} and not field.has_attr("checked"):
                continue
            data[name] = str(field.get("value", ""))
        return data

    @staticmethod
    def _raise_if_feedback_error(soup: BeautifulSoup) -> None:
        feedback = soup.select_one(".feedbackPanelERROR")
        if feedback is not None and (msg := feedback.get_text(" ", strip=True)):
            raise LibraryError(msg)

    async def _async_find_wishlist_page(
        self, overview: BeautifulSoup
    ) -> BeautifulSoup | None:
        """Discover the signed-in Axiell media list page."""
        paths: list[str] = []
        for link in overview.select("a[href]"):
            href = str(link.get("href", ""))
            text = link.get_text(" ", strip=True).lower()
            marker = f"{text} {href.lower()}"
            if any(
                value in marker
                for value in ("merkliste", "merkzettel", "medienliste", "media-list")
            ):
                paths.append(href)
        paths.extend(
            [
                "/protected/my-account/media-lists",
                "/protected/my-account/my-media-lists",
                "/protected/my-account/media-list",
                "/my-media-lists",
                "/media-list",
            ]
        )

        checked: set[str] = set()
        for path in paths:
            url = urljoin(BASE_URL, path)
            if url in checked:
                continue
            checked.add(url)
            try:
                page = await self._async_get_absolute_url(url)
            except LibraryConnectionError:
                continue
            if self._has_login_form(page):
                continue
            page_marker = page.get_text(" ", strip=True).lower()
            if (
                not any(
                    value in page_marker
                    for value in ("merkliste", "merkzettel", "medienliste", "media list")
                )
                and page.select_one("[class*='media-list']") is None
            ):
                continue
            if self._parse_wishlist(page) or self._is_empty_wishlist(page):
                return page
        return None

    async def _async_get_wishlist(
        self, overview: BeautifulSoup
    ) -> list[LibraryWishlistItem]:
        """Discover and read the signed-in Axiell media list."""
        page = await self._async_find_wishlist_page(overview)
        if page is None:
            return []
        return self._parse_wishlist(page)

    async def _async_fill_availability(
        self, items: list[LibraryWishlistItem]
    ) -> list[LibraryWishlistItem]:
        """Read detail pages & Wicket AJAX holdings when a media list lacks details."""
        unknown_indices = [
            index
            for index, item in enumerate(items)
            if (item.available is None or not item.holdings)
            and (item.detail_url is not None or item.record_id is not None)
        ]
        selected_indices: set[int] = set()
        if unknown_indices:
            start = self._wishlist_offset % len(unknown_indices)
            rotated = unknown_indices[start:] + unknown_indices[:start]
            selected_indices.update(rotated[:MAX_WISHLIST_DETAIL_REQUESTS])
            self._wishlist_offset = (
                start + MAX_WISHLIST_DETAIL_REQUESTS
            ) % len(unknown_indices)
        result: list[LibraryWishlistItem] = []
        for index, item in enumerate(items):
            if index not in selected_indices:
                result.append(item)
                continue
            detail_url = item.detail_url or (
                self.build_detail_url(item.record_id) if item.record_id else None
            )
            if not detail_url:
                result.append(item)
                continue
            try:
                (
                    available,
                    availability_text,
                    holdings,
                    cover_url,
                ) = await self._async_resolve_detail_availability(detail_url)
            except LibraryConnectionError:
                result.append(item)
                continue
            result.append(
                LibraryWishlistItem(
                    key=item.key,
                    record_id=item.record_id,
                    title=item.title,
                    author=item.author,
                    media_type=item.media_type,
                    detail_url=detail_url,
                    available=available if available is not None else item.available,
                    availability_text=availability_text or item.availability_text,
                    holdings=holdings or item.holdings,
                    cover_url=item.cover_url or cover_url,
                    source=item.source,
                )
            )
        return result

    async def _async_resolve_detail_availability(
        self, detail_url: str
    ) -> tuple[bool | None, str | None, tuple[LibraryHolding, ...], str | None]:
        """Resolve detail availability via _async_get_absolute_url + Wicket AJAX."""
        detail = await self._async_get_absolute_url(detail_url)
        raw_html = str(detail)
        cover_url = self._parse_cover_url(detail)

        holdings: list[LibraryHolding] = []
        ajax_url = self._extract_holdings_ajax_url(raw_html)
        if ajax_url:
            try:
                ajax_xml = await self._async_get_wicket_ajax(ajax_url)
                holdings = await self._async_parse_holdings_ajax(ajax_xml)
            except LibraryConnectionError:
                holdings = []

        if not holdings:
            holdings = self._parse_holdings_from_soup(detail)

        if holdings:
            available, availability_text = self._summarize_holdings(holdings)
            return available, availability_text, tuple(holdings), cover_url

        available, availability_text = self._parse_availability(detail)
        return available, availability_text, (), cover_url

    async def async_renew_loan(self, loan_key: str) -> None:
        """Renew one loan using the current Wicket form."""
        soup = await self._async_ensure_logged_in()
        rows = self._loan_rows(soup)
        loans = self._parse_loans(soup)
        row = next(
            (
                candidate
                for candidate, loan in zip(rows, loans, strict=False)
                if loan.key == loan_key
            ),
            None,
        )
        if row is None:
            raise LibraryError("Ausleihe wurde nicht gefunden.")
        checkbox = row.select_one("input[type='checkbox'][name]")
        form = row.find_parent("form")
        if checkbox is None or form is None or not form.get("action"):
            raise LibraryError("Dieses Medium kann nicht verlängert werden.")

        data: dict[str, str] = {}
        for field in form.select("input[name]"):
            field_type = str(field.get("type", "text")).lower()
            if field_type in {"submit", "button"}:
                continue
            if field_type in {"checkbox", "radio"} and field is not checkbox:
                continue
            data[str(field["name"])] = str(field.get("value", ""))
        data[str(checkbox["name"])] = str(checkbox.get("value", "on"))

        result = await self._async_post_form(str(form["action"]), data)
        if self._has_login_form(result):
            raise LibraryAuthenticationError
        feedback = result.select_one("div.portlet-myLoans .feedbackPanelERROR")
        if feedback is not None:
            raise LibraryError(feedback.get_text(" ", strip=True))

    async def async_renew_all_loans(
        self, loan_keys: list[str] | None = None
    ) -> dict[str, list[dict[str, str]]]:
        """Renew all renewable loans (or a subset) sequentially."""
        soup = await self._async_ensure_logged_in()
        loans = self._parse_loans(soup)
        target_keys = set(loan_keys) if loan_keys is not None else None
        renewed: list[dict[str, str]] = []
        failed: list[dict[str, str]] = []
        for loan in loans:
            if not loan.renewable:
                continue
            if target_keys is not None and loan.key not in target_keys:
                continue
            try:
                await self.async_renew_loan(loan.key)
            except LibraryError as err:
                failed.append({"key": loan.key, "title": loan.title, "error": str(err)})
            else:
                renewed.append({"key": loan.key, "title": loan.title})
        return {"renewed": renewed, "failed": failed}

    async def _async_get_overview(self) -> BeautifulSoup:
        return await self._async_get_page("/protected/my-account/overview")

    async def _async_get_page(self, path: str) -> BeautifulSoup:
        return await self._async_get_absolute_url(f"{BASE_URL}{path}")

    async def _async_get_raw_html(self, url: str) -> str:
        try:
            async with self._session.get(
                url, headers=DEFAULT_REQUEST_HEADERS, timeout=_HTTP_TIMEOUT
            ) as response:
                if response.status == 429:
                    raise LibraryRateLimitError(
                        "Stadtbibliothek begrenzt gerade Anfragen (HTTP 429). Bitte kurz warten."
                    )
                response.raise_for_status()
                text = await response.text()
            if challenge := self._solve_cookie_challenge(text):
                cookie_name, cookie_value = challenge
                self._session.cookie_jar.update_cookies(
                    {cookie_name: cookie_value}, response_url=URL(BASE_URL)
                )
                async with self._session.get(
                    url, headers=DEFAULT_REQUEST_HEADERS, timeout=_HTTP_TIMEOUT
                ) as response:
                    if response.status == 429:
                        raise LibraryRateLimitError(
                            "Stadtbibliothek begrenzt gerade Anfragen (HTTP 429)."
                        )
                    response.raise_for_status()
                    text = await response.text()
            return text
        except LibraryConnectionError:
            raise
        except ClientResponseError as err:
            if err.status == 429:
                raise LibraryRateLimitError(
                    "Stadtbibliothek begrenzt gerade Anfragen (HTTP 429)."
                ) from err
            raise LibraryConnectionError from err
        except TimeoutError as err:
            raise LibraryConnectionError(
                "Zeitüberschreitung beim Abrufen der Stadtbibliothek"
            ) from err
        except ClientError as err:
            raise LibraryConnectionError(str(err)) from err

    async def _async_get_absolute_url(self, url: str) -> BeautifulSoup:
        text = await self._async_get_raw_html(url)
        return BeautifulSoup(text, "html.parser")

    async def _async_get_wicket_ajax(self, url: str) -> str:
        headers = {
            **DEFAULT_REQUEST_HEADERS,
            "Wicket-Ajax": "true",
            "X-Requested-With": "XMLHttpRequest",
            "Accept": "text/xml, application/xml, text/html;q=0.9, */*;q=0.8",
        }
        try:
            async with self._session.get(
                url, headers=headers, timeout=_HTTP_TIMEOUT
            ) as response:
                if response.status == 429:
                    raise LibraryRateLimitError(
                        "Stadtbibliothek begrenzt gerade Anfragen (HTTP 429)."
                    )
                response.raise_for_status()
                return await response.text()
        except LibraryConnectionError:
            raise
        except TimeoutError as err:
            raise LibraryConnectionError(
                "Zeitüberschreitung beim Abrufen der Stadtbibliothek"
            ) from err
        except ClientError as err:
            raise LibraryConnectionError(str(err)) from err

    async def _async_post_wicket_ajax(self, url: str, data: dict[str, str]) -> str:
        headers = {
            **DEFAULT_REQUEST_HEADERS,
            "Wicket-Ajax": "true",
            "X-Requested-With": "XMLHttpRequest",
            "Accept": "text/xml, application/xml, text/html;q=0.9, */*;q=0.8",
        }
        try:
            async with self._session.post(
                urljoin(BASE_URL, url),
                data=data,
                headers=headers,
                timeout=_HTTP_TIMEOUT,
            ) as response:
                if response.status == 429:
                    raise LibraryRateLimitError(
                        "Stadtbibliothek begrenzt gerade Anfragen (HTTP 429)."
                    )
                response.raise_for_status()
                return await response.text()
        except LibraryConnectionError:
            raise
        except TimeoutError as err:
            raise LibraryConnectionError(
                "Zeitüberschreitung beim Abrufen der Stadtbibliothek"
            ) from err
        except ClientError as err:
            raise LibraryConnectionError(str(err)) from err

    async def _async_post_form(
        self, action: str, data: dict[str, str]
    ) -> BeautifulSoup:
        try:
            async with self._session.post(
                urljoin(BASE_URL, action),
                data=data,
                headers=DEFAULT_REQUEST_HEADERS,
                timeout=_FORM_TIMEOUT,
            ) as response:
                if response.status == 429:
                    raise LibraryRateLimitError(
                        "Stadtbibliothek begrenzt gerade Anfragen (HTTP 429)."
                    )
                response.raise_for_status()
                return BeautifulSoup(await response.text(), "html.parser")
        except LibraryConnectionError:
            raise
        except TimeoutError as err:
            raise LibraryConnectionError(
                "Zeitüberschreitung beim Abrufen der Stadtbibliothek"
            ) from err
        except ClientError as err:
            raise LibraryConnectionError(str(err)) from err

    @classmethod
    def _decode_wicket_url(cls, raw_url: str) -> str:
        decoded = (
            raw_url.replace(r"\x3d", "=")
            .replace(r"\x26", "&")
            .replace(r"\x2f", "/")
            .replace(r"\/", "/")
        )
        return urljoin(BASE_URL, html_lib.unescape(decoded))

    @classmethod
    def _extract_wicket_ajax_urls(cls, text: str) -> list[str]:
        return [
            cls._decode_wicket_url(match.group(1))
            for match in re.finditer(r"""wicketAjaxGet\(\s*["']([^"']+)["']""", text)
        ]

    @classmethod
    def _extract_wicket_post_urls(cls, text: str) -> list[str]:
        return [
            cls._decode_wicket_url(match.group(1))
            for match in re.finditer(r"""wicketAjaxPost\(\s*["']([^"']+)["']""", text)
        ]

    @classmethod
    def _extract_wicket_submit_call(cls, text: str) -> tuple[str, str | None] | None:
        match = re.search(
            r"""wicketSubmitFormById\(\s*["'][^"']*["']\s*,\s*["']([^"']+)["'](?:\s*,\s*["']([^"']*)["'])?""",
            text,
        )
        if match is None:
            return None
        return cls._decode_wicket_url(match.group(1)), match.group(2) or None

    @classmethod
    def _extract_holdings_ajax_url(cls, html: str) -> str | None:
        for url in cls._extract_wicket_ajax_urls(html):
            if "holdingspanel" in url.casefold():
                return url
        return None

    @staticmethod
    def _parse_wicket_ajax_components(xml_text: str) -> BeautifulSoup:
        """Extract all CDATA HTML chunks from a Wicket <ajax-response>."""
        chunks = re.findall(
            r"<component[^>]*>\s*<!\[CDATA\[(.*?)\]\]>\s*</component>",
            xml_text,
            flags=re.DOTALL,
        )
        if chunks:
            return BeautifulSoup("\n".join(chunks), "html.parser")
        return BeautifulSoup(xml_text, "html.parser")

    async def _async_parse_holdings_ajax(self, ajax_xml: str) -> list[LibraryHolding]:
        """Parse Wicket holdingsPanel XML and expand collapsed non-excluded branches."""
        soup = self._parse_wicket_ajax_components(ajax_xml)
        holdings: list[LibraryHolding] = []
        for container in soup.select("div.arena-holding-hyper-container"):
            branch_label = (
                self._text(container, "span.arena-holding-link")
                or self._text(container, "div.arena-holding-department span.arena-value")
                or "Unbekannte Filiale"
            )
            excluded = self._is_branch_excluded(branch_label)
            rows = container.select("div.arena-holding-child-container div.arena-row")

            if not rows and not excluded:
                toggle = container.select_one(
                    "div.arena-holding-container a[onclick*='wicketAjaxGet']"
                )
                if toggle is not None:
                    toggle_urls = self._extract_wicket_ajax_urls(
                        str(toggle.get("onclick", ""))
                    )
                    if toggle_urls:
                        try:
                            expanded_xml = await self._async_get_wicket_ajax(
                                toggle_urls[0]
                            )
                            expanded_soup = self._parse_wicket_ajax_components(
                                expanded_xml
                            )
                            rows = expanded_soup.select(
                                "div.arena-holding-child-container div.arena-row, div.arena-row"
                            )
                        except LibraryConnectionError:
                            rows = []

            if rows:
                for row in rows:
                    holdings.append(
                        self._parse_holding_row(row, fallback_branch=branch_label)
                    )
            else:
                status_node = container.select_one(
                    "div.arena-holding-container div.arena-availability-right span"
                )
                status_text = (
                    status_node.get_text(" ", strip=True)
                    if status_node is not None
                    else None
                )
                available = self._classify_status_node(status_node, status_text)
                holdings.append(
                    LibraryHolding(
                        branch=branch_label,
                        department=branch_label,
                        shelf_mark=None,
                        status=status_text,
                        available=available,
                        note=None,
                        due_date=self._parse_date(status_text),
                        excluded=excluded,
                    )
                )
        return holdings

    def _parse_holdings_from_soup(self, soup: BeautifulSoup) -> list[LibraryHolding]:
        """Parse already-rendered holdings containers from HTML without extra requests."""
        holdings: list[LibraryHolding] = []
        for container in soup.select("div.arena-holding-hyper-container"):
            branch_label = (
                self._text(container, "span.arena-holding-link")
                or self._text(container, "div.arena-holding-department span.arena-value")
                or "Unbekannte Filiale"
            )
            rows = container.select("div.arena-holding-child-container div.arena-row")
            if rows:
                for row in rows:
                    holdings.append(
                        self._parse_holding_row(row, fallback_branch=branch_label)
                    )
            else:
                status_node = container.select_one(
                    "div.arena-holding-container div.arena-availability-right span"
                )
                status_text = (
                    status_node.get_text(" ", strip=True)
                    if status_node is not None
                    else None
                )
                holdings.append(
                    LibraryHolding(
                        branch=branch_label,
                        department=branch_label,
                        status=status_text,
                        available=self._classify_status_node(status_node, status_text),
                        due_date=self._parse_date(status_text),
                        excluded=self._is_branch_excluded(branch_label),
                    )
                )
        return holdings

    def _parse_holding_row(
        self, row: Tag, *, fallback_branch: str
    ) -> LibraryHolding:
        department = self._value(row, "div.arena-holding-department")
        shelf_mark = self._value(row, "div.arena-holding-shelf-mark")
        branch = fallback_branch or department or "Unbekannte Filiale"
        note = self._text(row, "div.arena-availability-note") or None
        info_text = self._text(row, "div.arena-availability-info") or ""
        status_node = row.select_one(
            "div.arena-availability-right span, span.arena-availability-status, "
            "span.availableForLoan, span.notAvailable, span.nonAvailableForLoan, span.onLoan"
        )
        status_text = (
            status_node.get_text(" ", strip=True) if status_node is not None else None
        )
        if not status_text and info_text:
            status_text = info_text
        available = self._classify_status_node(
            status_node, f"{status_text or ''} {info_text}".strip()
        )
        due_date = self._parse_date(f"{info_text} {status_text or ''} {note or ''}")
        combined_branch_context = f"{branch} {department or ''}"
        return LibraryHolding(
            branch=branch,
            department=department,
            shelf_mark=shelf_mark,
            status=status_text,
            available=available,
            note=note,
            due_date=due_date,
            excluded=self._is_branch_excluded(combined_branch_context),
        )

    def _is_branch_excluded(self, branch_text: str) -> bool:
        if not self._excluded_branches:
            return False
        lowered = re.sub(r"\s+", " ", branch_text).casefold()
        detected = {
            branch
            for branch, markers in LIBRARY_BRANCH_MARKERS.items()
            if any(marker in lowered for marker in markers)
        }
        return bool(detected and (detected & self._excluded_branches))

    @staticmethod
    def _classify_status_node(
        node: Tag | None, text: str | None
    ) -> bool | None:
        if node is not None:
            classes = {c.casefold() for c in node.get("class", [])}
            if classes & {"availableforloan", "arena-available"}:
                return True
            if classes & {
                "notavailable",
                "nonavailableforloan",
                "onloan",
                "arena-notavailable",
            }:
                return False
        if not text:
            return None
        lowered = re.sub(r"\s+", " ", text).casefold()
        negative = (
            "nicht verfügbar",
            "nicht ausleihbar",
            "entliehen",
            "ausgeliehen",
            "not available",
            "0 verfügbar",
            "bestellt",
            "vorgemerkt",
        )
        positive = ("verfügbar", "ausleihbar", "im regal", "available")
        cleaned = lowered
        for neg in negative:
            cleaned = cleaned.replace(neg, "")
        if any(pos in cleaned for pos in positive):
            return True
        if any(neg in lowered for neg in negative):
            return False
        return None

    def _summarize_holdings(
        self, holdings: list[LibraryHolding]
    ) -> tuple[bool | None, str | None]:
        """Compute overall availability and human-readable summary respecting filters."""
        relevant = [h for h in holdings if not h.excluded]
        if not relevant:
            return None, None
        parts: list[str] = []
        for holding in relevant:
            segment = holding.branch
            if holding.status:
                segment = f"{segment}: {holding.status}"
            if holding.shelf_mark:
                segment = f"{segment} ({holding.shelf_mark})"
            if holding.due_date and holding.available is False:
                segment = f"{segment} [bis {holding.due_date:%d.%m.%Y}]"
            parts.append(segment)
        summary = " · ".join(parts)[:500]
        if any(h.available is True for h in relevant):
            return True, summary
        if any(h.available is False for h in relevant):
            return False, summary
        return None, summary

    @classmethod
    def _parse_total_hits(cls, soup: BeautifulSoup) -> int | None:
        hits = soup.select_one(
            ".arena-results-hits, .arena-record-counter, [class*='results-hits']"
        )
        if hits is None:
            return None
        text = hits.get_text(" ", strip=True)
        match = re.search(r"von\s+(\d[\d.]*)", text, re.IGNORECASE)
        if match:
            return int(match.group(1).replace(".", ""))
        numbers = re.findall(r"\d+", text)
        return int(numbers[-1]) if numbers else None

    @classmethod
    def _parse_cover_url(cls, parent: Tag | BeautifulSoup) -> str | None:
        img = parent.select_one(
            "div.arena-record-cover img[src], div.arena-detail-cover img[src], "
            "div.arena-book-jacket img[src]"
        )
        if img is None:
            return None
        src = str(img.get("src", "")).strip()
        if not src or "indicator.gif" in src:
            return None
        return urljoin(BASE_URL, src)

    @classmethod
    def _parse_search_results(cls, soup: BeautifulSoup) -> list[LibraryCatalogItem]:
        items: list[LibraryCatalogItem] = []
        seen: set[str] = set()
        for record in soup.select("div.arena-record"):
            title_link = record.select_one("div.arena-record-title a[href]")
            title_node = title_link or record.select_one(
                "div.arena-record-title span, div.arena-record-title"
            )
            if title_node is None:
                continue
            title = title_node.get_text(" ", strip=True)
            if not title:
                continue
            record_id = cls._text(record, "span.arena-record-id")
            detail_url = (
                urljoin(BASE_URL, str(title_link["href"]))
                if title_link is not None and title_link.get("href")
                else (cls.build_detail_url(record_id) if record_id else None)
            )
            dedup_key = record_id or title.casefold()
            if dedup_key in seen:
                continue
            seen.add(dedup_key)
            media_type = cls._value(record, "div.arena-record-media") or cls._text(
                record, "span.mediaclass-label"
            )
            items.append(
                LibraryCatalogItem(
                    record_id=record_id,
                    title=title,
                    author=cls._value(record, "div.arena-record-author"),
                    media_type=media_type,
                    year=cls._value(record, "div.arena-record-year"),
                    edition=cls._value(record, "div.arena-record-edition"),
                    shelf_mark=cls._value(record, "div.arena-record-shelf"),
                    cover_url=cls._parse_cover_url(record),
                    detail_url=detail_url,
                )
            )
        return items

    @classmethod
    def _solve_cookie_challenge(cls, html: str) -> tuple[str, str] | None:
        """Solve the arithmetic anti-bot cookie used by Axiell detail pages."""
        if "leastFactor" not in html or 'document.cookie="' not in html:
            return None
        script = re.sub(r"/\*.*?\*/", "", html, flags=re.DOTALL)
        initial = re.search(
            r"var\s+p\s*=\s*(\d+)\s*;\s*var\s+s\s*=\s*(\d+)\s*;", script
        )
        cookie = re.search(
            r'document\.cookie="([A-Za-z0-9_]+)="\+n\+"\*"\+p/n\+":"\+s\+":(\d+):(\d+)',
            script,
        )
        if initial is None or cookie is None:
            return None

        value = int(initial.group(1))
        seed = int(initial.group(2))
        branch_pattern = re.compile(
            r"if\s*\(\(s\s*>>\s*(\d+)\)\s*&\s*1\)\s*"
            r"p\s*([+-])=\s*(\d+)\s*\*\s*(\d+)\s*;\s*"
            r"else\s*p\s*([+-])=\s*(\d+)\s*\*\s*(\d+)\s*;"
        )

        def apply_branch(match: re.Match[str]) -> str:
            nonlocal value
            if (seed >> int(match.group(1))) & 1:
                amount = int(match.group(3)) * int(match.group(4))
                value = value + amount if match.group(2) == "+" else value - amount
            else:
                amount = int(match.group(6)) * int(match.group(7))
                value = value + amount if match.group(5) == "+" else value - amount
            return ""

        remainder = branch_pattern.sub(apply_branch, script)
        for operation in re.finditer(
            r"p\s*([+-])=\s*(\d+)(?:\s*\*\s*(\d+))?\s*;", remainder
        ):
            amount = int(operation.group(2)) * int(operation.group(3) or 1)
            value = value + amount if operation.group(1) == "+" else value - amount
        if value <= 0:
            return None
        factor = cls._least_factor(value)
        cookie_value = (
            f"{factor}*{value // factor}:{seed}:{cookie.group(2)}:{cookie.group(3)}"
        )
        return cookie.group(1), cookie_value

    @staticmethod
    def _least_factor(value: int) -> int:
        """Return the least factor using the same algorithm as the challenge."""
        for factor in (2, 3, 5):
            if value % factor == 0:
                return factor
        factor = 7
        offsets = (0, 4, 6, 10, 12, 16, 22, 24)
        while factor * factor <= value:
            for offset in offsets:
                candidate = factor + offset
                if value % candidate == 0:
                    return candidate
            factor += 30
        return value

    async def _async_login(self, soup: BeautifulSoup) -> BeautifulSoup:
        form = soup.select_one("div.portlet-patronLogin form")
        if form is None or not form.get("action"):
            raise LibraryConnectionError("Login form not found")

        data = {
            str(field.get("name")): str(field.get("value", ""))
            for field in form.select("input[type='hidden'][name]")
        }
        data.update(
            {
                "openTextUsernameContainer:openTextUsername": self._username,
                "textPassword": self._password,
            }
        )
        result = await self._async_post_form(str(form["action"]), data)
        if self._has_login_form(result):
            raise LibraryAuthenticationError
        return result

    @staticmethod
    def _has_login_form(soup: BeautifulSoup) -> bool:
        return soup.select_one("div.portlet-patronLogin .arena-patron-form") is not None

    @classmethod
    def _parse_loans(cls, soup: BeautifulSoup) -> list[LibraryLoan]:
        loans: list[LibraryLoan] = []
        seen_keys: dict[str, int] = {}
        for row in cls._loan_rows(soup):
            title_node = row.select_one("div.arena-record-title span")
            if title_node is None:
                continue
            title = title_node.get_text(" ", strip=True)
            record_id = cls._text(row, "span.arena-record-id")
            due_date = cls._parse_date(cls._text(row, "span.arena-renewal-date-value"))
            branch_text = cls._text(row, "div.arena-renewal-branch")
            loan_date = cls._parse_date(branch_text)
            base_key = record_id or hashlib.sha256(
                f"{title}|{cls._text(row, 'div.arena-record-author')}".encode()
            ).hexdigest()[:16]
            duplicate = seen_keys.get(base_key, 0)
            seen_keys[base_key] = duplicate + 1
            key = base_key if duplicate == 0 else f"{base_key}_{duplicate + 1}"
            classes = set(row.get("class", []))
            loans.append(
                LibraryLoan(
                    key=key,
                    record_id=record_id,
                    title=title,
                    author=cls._value(row, "div.arena-record-author"),
                    media_type=cls._value(row, "div.arena-record-media"),
                    year=cls._value(row, "div.arena-record-year"),
                    loan_date=loan_date,
                    due_date=due_date,
                    renewable="arena-renewal-true" in classes,
                )
            )
        return loans

    @staticmethod
    def _loan_rows(soup: BeautifulSoup) -> list[Tag]:
        table = soup.select_one("table#loansTable")
        if table is None:
            return []
        return [
            row
            for row in table.select("tr")
            if row.select_one("div.arena-record-title span") is not None
        ]

    @classmethod
    def _parse_reservations(cls, soup: BeautifulSoup) -> list[LibraryReservation]:
        container = soup.select_one("div.portlet-myReservations")
        if container is None:
            return []
        reservations: list[LibraryReservation] = []
        for index, item in enumerate(container.select("div.arena-library-record")):
            title = cls._text(item, "div.arena-record-title span")
            if not title:
                continue
            record_id = cls._text(item, "span.arena-record-id")
            key = record_id or hashlib.sha256(f"{title}|{index}".encode()).hexdigest()[:16]
            pickup_text = cls._value(item, "td.arena-record-pickup")
            reservations.append(
                LibraryReservation(
                    key=key,
                    record_id=record_id,
                    title=title,
                    author=cls._value(item, "div.arena-record-author"),
                    media_type=cls._value(item, "div.arena-record-media"),
                    year=cls._value(item, "div.arena-record-year"),
                    created_date=cls._parse_date(
                        cls._value(item, "td.arena-reservation-from-container")
                    ),
                    expiry_date=cls._parse_date(
                        cls._value(item, "td.arena-reservation-to-container")
                    ),
                    pickup_date=cls._parse_date(
                        cls._value(item, "td.arena-record-expire") or pickup_text
                    ),
                    pickup_library=cls._value(item, "td.arena-record-branch"),
                    queue_number=cls._first_number(
                        cls._value(item, "td.arena-record-queue")
                    ),
                )
            )
        return reservations

    @classmethod
    def _parse_history(cls, soup: BeautifulSoup) -> list[LibraryHistoryItem]:
        container = soup.select_one("div.portlet-myLoansHistory")
        if container is None:
            return []
        items: list[LibraryHistoryItem] = []
        records = container.select("div.arena-library-record") or container.select("tr")
        for record in records:
            title = cls._text(record, "div.arena-record-title span")
            if not title:
                continue
            dates = [
                cls._parse_date(node.get_text(" ", strip=True))
                for node in record.select("span.arena-value, td")
            ]
            parsed_dates = [value for value in dates if value is not None]
            items.append(
                LibraryHistoryItem(
                    title=title,
                    author=cls._value(record, "div.arena-record-author"),
                    loan_date=parsed_dates[0] if parsed_dates else None,
                    return_date=parsed_dates[-1] if len(parsed_dates) > 1 else None,
                )
            )
        return items

    def _parse_wishlist(self, soup: BeautifulSoup) -> list[LibraryWishlistItem]:
        containers = soup.select(
            "div.arena-library-record, article.arena-library-record, "
            "div[class*='media-list'] div[class*='record']"
        )
        items: list[LibraryWishlistItem] = []
        seen: set[str] = set()
        for index, item in enumerate(containers):
            title_node = item.select_one(
                "div.arena-record-title span, div.arena-record-title a, "
                ".arena-record-title, [class*='record-title'] a"
            )
            if title_node is None:
                continue
            title = title_node.get_text(" ", strip=True)
            record_id = self._text(item, "span.arena-record-id")
            detail_link = item.select_one(
                "div.arena-record-title a[href], a.arena-record-title[href], "
                "a[href*='recordId'], a[href*='record-id'], a[href*='crDetailWicket']"
            )
            detail_url = (
                urljoin(BASE_URL, str(detail_link["href"]))
                if detail_link is not None
                else (self.build_detail_url(record_id) if record_id else None)
            )
            key = record_id or hashlib.sha256(
                f"{title}|{detail_url or index}".encode()
            ).hexdigest()[:16]
            if key in seen:
                continue
            seen.add(key)
            available, availability_text = self._parse_availability(item)
            items.append(
                LibraryWishlistItem(
                    key=key,
                    record_id=record_id,
                    title=title,
                    author=self._value(item, "div.arena-record-author"),
                    media_type=self._value(item, "div.arena-record-media"),
                    detail_url=detail_url,
                    available=available,
                    availability_text=availability_text,
                    cover_url=self._parse_cover_url(item),
                    source="axiell",
                )
            )
        return items

    @staticmethod
    def _is_empty_wishlist(soup: BeautifulSoup) -> bool:
        text = soup.get_text(" ", strip=True).lower()
        return any(
            value in text
            for value in (
                "merkliste ist leer",
                "keine medien in dieser liste",
                "medienliste ist leer",
                "no items in this list",
            )
        )

    def _parse_availability(
        self, parent: Tag | BeautifulSoup
    ) -> tuple[bool | None, str | None]:
        holdings = self._parse_holdings_from_soup(parent)
        if holdings:
            return self._summarize_holdings(holdings)
        nodes = parent.select(
            "[class*='availability'], [class*='available'], "
            "[class*='holding-status'], [class*='item-status'], "
            "span.availableForLoan, span.notAvailable, span.nonAvailableForLoan, span.onLoan"
        )
        if self._excluded_branches:
            filtered_nodes: list[Tag] = []
            for node in nodes:
                context = self._availability_context(node)
                context_text = re.sub(
                    r"\s+", " ", context.get_text(" ", strip=True)
                ).casefold()
                detected = {
                    branch
                    for branch, markers in LIBRARY_BRANCH_MARKERS.items()
                    if any(marker in context_text for marker in markers)
                }
                if not detected or detected & self._excluded_branches:
                    continue
                filtered_nodes.append(node)
            nodes = filtered_nodes
        text = " ".join(node.get_text(" ", strip=True) for node in nodes).strip()
        if not text:
            return None, None
        negative = (
            "nicht verfügbar",
            "nicht ausleihbar",
            "entliehen",
            "ausgeliehen",
            "not available",
            "0 verfügbar",
        )
        positive = (
            "verfügbar",
            "ausleihbar",
            "im regal",
            "available",
        )
        normalized_nodes = [
            re.sub(r"\s+", " ", node.get_text(" ", strip=True)).lower()
            for node in nodes
        ]
        cleaned_nodes = normalized_nodes.copy()
        for index, node_text in enumerate(cleaned_nodes):
            for value in negative:
                node_text = node_text.replace(value, "")
            cleaned_nodes[index] = node_text
        if any(
            any(value in node_text for value in positive)
            for node_text in cleaned_nodes
        ):
            return True, text[:500]
        if any(
            value in node_text
            for node_text in normalized_nodes
            for value in negative
        ):
            return False, text[:500]
        return None, text[:500]

    @staticmethod
    def _availability_context(node: Tag) -> Tag:
        """Return the closest branch-specific holding container."""
        if row := node.find_parent(["tr", "li"]):
            return row
        for parent in node.parents:
            if not isinstance(parent, Tag):
                continue
            classes = " ".join(parent.get("class", [])).casefold()
            if any(
                value in classes
                for value in (
                    "arena-holding-hyper-container",
                    "arena-holding-child-container",
                    "arena-row",
                    "holding-item",
                    "holding-row",
                    "copy",
                )
            ):
                return parent
        return node

    @classmethod
    def _parse_fee_items(cls, soup: BeautifulSoup) -> list[LibraryFee]:
        charges = soup.select_one("div.portlet-charges")
        if charges is None:
            return []
        items: list[LibraryFee] = []
        seen: set[tuple[str, Decimal]] = set()
        rows = charges.select(
            "tr, li, div.arena-library-record, [class*='charge-item'], "
            "[class*='charge-row'], [class*='fee-item'], [class*='debt-item']"
        )
        for row in rows:
            row_text = row.get_text(" ", strip=True)
            if re.search(r"\b(?:gesamt|summe|total)\b", row_text, re.IGNORECASE):
                continue
            amounts = cls._amounts(row_text)
            if not amounts:
                continue
            description = cls._text(
                row,
                "td.arena-charge-type, .arena-charge-type, .arena-fee-type, "
                ".arena-debt-type, .arena-record-title, [class*='description']",
            ) or row_text
            item_key = (description, amounts[-1])
            if item_key in seen:
                continue
            seen.add(item_key)
            items.append(
                LibraryFee(
                    description=description,
                    amount=amounts[-1],
                    fee_date=cls._parse_date(row.get_text(" ", strip=True)),
                )
            )
        return items

    @classmethod
    def _parse_fees(
        cls, soup: BeautifulSoup, fee_items: tuple[LibraryFee, ...]
    ) -> Decimal:
        charges = soup.select_one("div.portlet-charges")
        if charges is None:
            return Decimal("0.00")
        text = charges.get_text(" ", strip=True)
        if re.search(r"keine\s+(offenen\s+)?gebühr", text, re.IGNORECASE):
            return Decimal("0.00")

        total_label = charges.find(string=re.compile(r"gesamt|summe", re.IGNORECASE))
        if total_label is not None and isinstance(total_label.parent, Tag):
            for parent in (total_label.parent, total_label.parent.parent):
                if isinstance(parent, Tag) and (amounts := cls._amounts(parent.get_text(" "))):
                    return amounts[-1]

        for node in charges.select(
            "[class*='total'], [class*='sum'], [class*='balance']"
        ):
            if amounts := cls._amounts(node.get_text(" ", strip=True)):
                return amounts[-1]
        if fee_items:
            return sum((item.amount for item in fee_items), Decimal("0.00"))
        if values := cls._amounts(text):
            return sum(values, Decimal("0.00"))
        return Decimal("0.00")

    @classmethod
    def _parse_membership_expiry(cls, soup: BeautifulSoup) -> date | None:
        text = soup.get_text(" ", strip=True)
        match = re.search(
            r"(?:Ausweis|Mitgliedschaft|Konto)[^.!?]{0,80}?(?:gültig\s+bis|Gültigkeit)[^0-9]{0,20}"
            r"(\d{1,2}[./]\d{1,2}[./]\d{4}|\d{4}-\d{2}-\d{2})",
            text,
            re.IGNORECASE,
        )
        return cls._parse_date(match.group(1)) if match else None

    @staticmethod
    def _first_number(value: str | None) -> str | None:
        if not value:
            return None
        match = re.search(r"\d+", value)
        return match.group(0) if match else None

    @staticmethod
    def _amounts(text: str) -> list[Decimal]:
        values: list[Decimal] = []
        for match in re.findall(
            r"(?<!\d)(?:\d{1,3}(?:\.\d{3})*,\d{2}|\d+,\d{2}|\d+\.\d{2})(?!\d)",
            text,
        ):
            try:
                normalized = (
                    match.replace(".", "").replace(",", ".")
                    if "," in match
                    else match
                )
                values.append(Decimal(normalized))
            except InvalidOperation:
                continue
        return values

    @staticmethod
    def _text(parent: Tag, selector: str) -> str | None:
        node = parent.select_one(selector)
        return node.get_text(" ", strip=True) if node is not None else None

    @classmethod
    def _value(cls, parent: Tag, selector: str) -> str | None:
        return cls._text(parent, f"{selector} span.arena-value")

    @staticmethod
    def _parse_date(value: str | None) -> date | None:
        if not value:
            return None
        match = re.search(r"\b(\d{1,2}[./]\d{1,2}[./]\d{4}|\d{4}-\d{2}-\d{2})\b", value)
        if match is None:
            return None
        for date_format in ("%d.%m.%Y", "%d/%m/%Y", "%Y-%m-%d"):
            try:
                return datetime.strptime(match.group(1), date_format).date()
            except ValueError:
                continue
        return None
