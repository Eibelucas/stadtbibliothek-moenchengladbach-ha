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

from .const import BASE_URL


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
class LibraryAccount:
    """Current library account data."""

    loans: tuple[LibraryLoan, ...]
    fees: Decimal
    fee_items: tuple[LibraryFee, ...]
    reservations: tuple[LibraryReservation, ...]
    history: tuple[LibraryHistoryItem, ...]
    membership_expiry: date | None

    @property
    def next_due_date(self) -> date | None:
        """Return the earliest known due date."""
        dates = [loan.due_date for loan in self.loans if loan.due_date is not None]
        return min(dates, default=None)


class LibraryClient:
    """Read an authenticated Axiell Arena account."""

    def __init__(self, session: ClientSession, username: str, password: str) -> None:
        self._session = session
        self._username = username
        self._password = password

    async def async_get_account(self) -> LibraryAccount:
        """Log in when necessary and return current account data."""
        soup = await self._async_get_overview()
        if self._has_login_form(soup):
            soup = await self._async_login(soup)
        try:
            profile = await self._async_get_page("/protected/my-account/profile")
        except LibraryConnectionError:
            profile = soup
        fee_items = tuple(self._parse_fee_items(soup))
        return LibraryAccount(
            loans=tuple(self._parse_loans(soup)),
            fees=self._parse_fees(soup, fee_items),
            fee_items=fee_items,
            reservations=tuple(self._parse_reservations(soup)),
            history=tuple(self._parse_history(soup)),
            membership_expiry=(
                self._parse_membership_expiry(soup)
                or self._parse_membership_expiry(profile)
            ),
        )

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
        try:
            async with self._session.get(f"{BASE_URL}{path}") as response:
                response.raise_for_status()
                return BeautifulSoup(await response.text(), "html.parser")
        except (ClientError, TimeoutError) as err:
            raise LibraryConnectionError from err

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

    @classmethod
    def _parse_fee_items(cls, soup: BeautifulSoup) -> list[LibraryFee]:
        charges = soup.select_one("div.portlet-charges")
        if charges is None:
            return []
        items: list[LibraryFee] = []
        for row in charges.select("tr, div.arena-library-record"):
            amounts = cls._amounts(row.get_text(" ", strip=True))
            if not amounts:
                continue
            description = cls._text(
                row, "td.arena-charge-type, .arena-charge-type, .arena-record-title"
            ) or row.get_text(" ", strip=True)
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

        values: list[Decimal] = []
        for node in charges.select("span.arena-value"):
            values.extend(cls._amounts(node.get_text(" ", strip=True)))
        if values:
            return sum(values, Decimal("0.00"))
        if fee_items:
            return sum((item.amount for item in fee_items), Decimal("0.00"))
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
        for match in re.findall(r"(?:\d{1,3}(?:\.\d{3})*|\d+),\d{2}", text):
            try:
                values.append(Decimal(match.replace(".", "").replace(",", ".")))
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
