"""Client for the Axiell Arena account used by Stadtbibliothek Mönchengladbach."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import hashlib
import re
from urllib.parse import urljoin

from aiohttp import ClientError, ClientSession
from bs4 import BeautifulSoup, Tag
from yarl import URL

from .const import (
    BASE_URL,
    LIBRARY_BRANCH_MARKERS,
    MAX_WISHLIST_DETAIL_REQUESTS,
)


class LibraryError(Exception):
    """Base library client error."""


class LibraryAuthenticationError(LibraryError):
    """Raised when authentication fails."""


class LibraryConnectionError(LibraryError):
    """Raised when the library cannot be reached."""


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
    """One item saved to an Axiell media list."""

    key: str
    record_id: str | None
    title: str
    author: str | None
    media_type: str | None
    detail_url: str | None
    available: bool | None
    availability_text: str | None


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

    @property
    def next_due_date(self) -> date | None:
        """Return the earliest known due date."""
        dates = [loan.due_date for loan in self.loans if loan.due_date is not None]
        return min(dates, default=None)


class LibraryClient:
    """Read an authenticated Axiell Arena account."""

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

    async def async_get_account(self) -> LibraryAccount:
        """Log in when necessary and return current account data."""
        soup = await self._async_get_overview()
        if self._has_login_form(soup):
            soup = await self._async_login(soup)
        try:
            profile = await self._async_get_page("/protected/my-account/profile")
        except LibraryConnectionError:
            profile = soup
        wishlist = await self._async_get_wishlist(soup)
        fee_items = tuple(self._parse_fee_items(soup))
        return LibraryAccount(
            loans=tuple(self._parse_loans(soup)),
            fees=self._parse_fees(soup, fee_items),
            fee_items=fee_items,
            reservations=tuple(self._parse_reservations(soup)),
            history=tuple(self._parse_history(soup)),
            wishlist=tuple(wishlist),
            membership_expiry=(
                self._parse_membership_expiry(soup)
                or self._parse_membership_expiry(profile)
            ),
        )

    async def _async_get_wishlist(
        self, overview: BeautifulSoup
    ) -> list[LibraryWishlistItem]:
        """Discover and read the signed-in Axiell media list."""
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
            if not any(
                value in page_marker
                for value in ("merkliste", "merkzettel", "medienliste", "media list")
            ) and page.select_one("[class*='media-list']") is None:
                continue
            items = self._parse_wishlist(page)
            if items or self._is_empty_wishlist(page):
                return await self._async_fill_availability(items)
        return []

    async def _async_fill_availability(
        self, items: list[LibraryWishlistItem]
    ) -> list[LibraryWishlistItem]:
        """Read detail pages when a media list has no availability summary."""
        unknown_indices = [
            index
            for index, item in enumerate(items)
            if item.available is None and item.detail_url is not None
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
            try:
                detail = await self._async_get_absolute_url(item.detail_url)
            except LibraryConnectionError:
                result.append(item)
                continue
            available, availability_text = self._parse_availability(detail)
            result.append(
                LibraryWishlistItem(
                    key=item.key,
                    record_id=item.record_id,
                    title=item.title,
                    author=item.author,
                    media_type=item.media_type,
                    detail_url=item.detail_url,
                    available=available,
                    availability_text=availability_text,
                )
            )
        return result

    async def async_renew_loan(self, loan_key: str) -> None:
        """Renew one loan using the current Wicket form."""
        soup = await self._async_get_overview()
        if self._has_login_form(soup):
            soup = await self._async_login(soup)
        rows = self._loan_rows(soup)
        loans = self._parse_loans(soup)
        row = next(
            (candidate for candidate, loan in zip(rows, loans, strict=False) if loan.key == loan_key),
            None,
        )
        if row is None:
            raise LibraryError("Loan not found")
        checkbox = row.select_one("input[type='checkbox'][name]")
        form = row.find_parent("form")
        if checkbox is None or form is None or not form.get("action"):
            raise LibraryError("Loan cannot be renewed")

        data: dict[str, str] = {}
        for field in form.select("input[name]"):
            field_type = str(field.get("type", "text")).lower()
            if field_type in {"submit", "button"}:
                continue
            if field_type in {"checkbox", "radio"} and field is not checkbox:
                continue
            data[str(field["name"])] = str(field.get("value", ""))
        data[str(checkbox["name"])] = str(checkbox.get("value", "on"))

        try:
            async with self._session.post(
                urljoin(BASE_URL, str(form["action"])), data=data
            ) as response:
                response.raise_for_status()
                result = BeautifulSoup(await response.text(), "html.parser")
        except (ClientError, TimeoutError) as err:
            raise LibraryConnectionError from err
        if self._has_login_form(result):
            raise LibraryAuthenticationError
        feedback = result.select_one("div.portlet-myLoans .feedbackPanelERROR")
        if feedback is not None:
            raise LibraryError(feedback.get_text(" ", strip=True))

    async def _async_get_overview(self) -> BeautifulSoup:
        return await self._async_get_page("/protected/my-account/overview")

    async def _async_get_page(self, path: str) -> BeautifulSoup:
        return await self._async_get_absolute_url(f"{BASE_URL}{path}")

    async def _async_get_absolute_url(self, url: str) -> BeautifulSoup:
        try:
            async with self._session.get(url, timeout=10) as response:
                response.raise_for_status()
                text = await response.text()
            if challenge := self._solve_cookie_challenge(text):
                cookie_name, cookie_value = challenge
                self._session.cookie_jar.update_cookies(
                    {cookie_name: cookie_value}, response_url=URL(BASE_URL)
                )
                async with self._session.get(url, timeout=10) as response:
                    response.raise_for_status()
                    text = await response.text()
            return BeautifulSoup(text, "html.parser")
        except (ClientError, TimeoutError) as err:
            raise LibraryConnectionError from err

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
            field.get("name"): field.get("value", "")
            for field in form.select("input[type='hidden'][name]")
        }
        data.update(
            {
                "openTextUsernameContainer:openTextUsername": self._username,
                "textPassword": self._password,
            }
        )
        try:
            async with self._session.post(
                urljoin(BASE_URL, str(form["action"])), data=data
            ) as response:
                response.raise_for_status()
                result = BeautifulSoup(await response.text(), "html.parser")
        except (ClientError, TimeoutError) as err:
            raise LibraryConnectionError from err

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
                "a[href*='recordId'], a[href*='record-id']"
            )
            detail_url = (
                urljoin(BASE_URL, str(detail_link["href"]))
                if detail_link is not None
                else None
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
        nodes = parent.select(
            "[class*='availability'], [class*='available'], "
            "[class*='holding-status'], [class*='item-status']"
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
                for value in ("holding-item", "holding-row", "copy")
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
