"""Sensors for Stadtbibliothek Mönchengladbach."""

from __future__ import annotations

from decimal import Decimal

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CURRENCY_EURO, EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .api import LibraryLoan, LibraryReservation, LibraryWishlistItem
from .const import DOMAIN
from .coordinator import LibraryCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up account and per-medium sensors."""
    coordinator: LibraryCoordinator = hass.data[DOMAIN][entry.entry_id]
    known_loans: set[str] = set()
    known_reservations: set[str] = set()
    known_wishlist: set[str] = set()
    registry = er.async_get(hass)

    @callback
    def add_dynamic_entities() -> None:
        if coordinator.data is None:
            return
        current_loans = {loan.key for loan in coordinator.data.loans}
        current_reservations = {
            reservation.key for reservation in coordinator.data.reservations
        }
        current_wishlist = {item.key for item in coordinator.data.wishlist}
        active_unique_ids = {
            *(f"{entry.entry_id}_loan_{key}" for key in current_loans),
            *(f"{entry.entry_id}_reservation_{key}" for key in current_reservations),
            *(f"{entry.entry_id}_wishlist_{key}" for key in current_wishlist),
        }
        static_unique_ids = {
            f"{entry.entry_id}_loan_count",
            f"{entry.entry_id}_reservation_count",
            f"{entry.entry_id}_wishlist_count",
            f"{entry.entry_id}_wishlist_available_count",
        }
        dynamic_prefixes = (
            f"{entry.entry_id}_loan_",
            f"{entry.entry_id}_reservation_",
            f"{entry.entry_id}_wishlist_",
        )
        for entity_entry in er.async_entries_for_config_entry(
            registry, entry.entry_id
        ):
            if (
                entity_entry.domain == "sensor"
                and entity_entry.unique_id.startswith(dynamic_prefixes)
                and entity_entry.unique_id not in static_unique_ids
                and entity_entry.unique_id not in active_unique_ids
            ):
                registry.async_remove(entity_entry.entity_id)

        known_loans.intersection_update(current_loans)
        known_reservations.intersection_update(current_reservations)
        known_wishlist.intersection_update(current_wishlist)
        new_loans = [
            loan for loan in coordinator.data.loans if loan.key not in known_loans
        ]
        new_reservations = [
            reservation
            for reservation in coordinator.data.reservations
            if reservation.key not in known_reservations
        ]
        new_wishlist = [
            item for item in coordinator.data.wishlist if item.key not in known_wishlist
        ]
        entities = [
            LibraryLoanSensor(coordinator, entry, loan) for loan in new_loans
        ]
        entities.extend(
            LibraryReservationSensor(coordinator, entry, reservation)
            for reservation in new_reservations
        )
        entities.extend(
            LibraryWishlistItemSensor(coordinator, entry, item)
            for item in new_wishlist
        )
        if entities:
            known_loans.update(loan.key for loan in new_loans)
            known_reservations.update(
                reservation.key for reservation in new_reservations
            )
            known_wishlist.update(item.key for item in new_wishlist)
            async_add_entities(entities)

    async_add_entities(
        [
            LibraryLoanCountSensor(coordinator, entry),
            LibraryNextDueSensor(coordinator, entry),
            LibraryDaysUntilDueSensor(coordinator, entry),
            LibraryFeesSensor(coordinator, entry),
            LibraryReservationCountSensor(coordinator, entry),
            LibraryReadyReservationCountSensor(coordinator, entry),
            LibraryMembershipExpirySensor(coordinator, entry),
            LibraryHistorySensor(coordinator, entry),
            LibraryWishlistCountSensor(coordinator, entry),
            LibraryWishlistAvailableCountSensor(coordinator, entry),
            LibraryWatchlistCountSensor(coordinator, entry),
            LibraryLastSuccessfulUpdateSensor(coordinator, entry),
        ]
    )
    add_dynamic_entities()
    entry.async_on_unload(coordinator.async_add_listener(add_dynamic_entities))


class LibraryEntity(CoordinatorEntity[LibraryCoordinator], SensorEntity):
    """Base library sensor."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: LibraryCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._entry = entry
        self._attr_device_info = DeviceInfo(
            entry_type=DeviceEntryType.SERVICE,
            identifiers={(DOMAIN, entry.entry_id)},
            name="Stadtbibliothek Mönchengladbach",
            manufacturer="Axiell",
            configuration_url="https://moenchengladbach.arena.axiell.de/protected/my-account/overview",
        )


class LibraryLoanCountSensor(LibraryEntity):
    """Number of checked-out media with structured loan list attribute."""

    _attr_translation_key = "loan_count"
    _attr_icon = "mdi:bookshelf"
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator: LibraryCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_loan_count"

    @property
    def native_value(self) -> int:
        return len(self.coordinator.data.loans)

    @property
    def extra_state_attributes(self):
        today = dt_util.now().date()
        return {
            "entry_id": self._entry.entry_id,
            "loans": [
                {
                    "key": loan.key,
                    "title": loan.title,
                    "author": loan.author,
                    "media_type": loan.media_type,
                    "due_date": loan.due_date.isoformat() if loan.due_date else None,
                    "days_left": (
                        (loan.due_date - today).days
                        if loan.due_date is not None
                        else None
                    ),
                    "renewable": loan.renewable,
                    "record_id": loan.record_id,
                }
                for loan in self.coordinator.data.loans
            ],
        }


class LibraryNextDueSensor(LibraryEntity):
    """Earliest due date."""

    _attr_translation_key = "next_due_date"
    _attr_device_class = SensorDeviceClass.DATE
    _attr_icon = "mdi:calendar-alert"

    def __init__(self, coordinator: LibraryCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_next_due_date"

    @property
    def native_value(self):
        return self.coordinator.data.next_due_date


class LibraryDaysUntilDueSensor(LibraryEntity):
    """Days remaining until the earliest loan due date (negative if overdue)."""

    _attr_translation_key = "days_until_due"
    _attr_native_unit_of_measurement = "Tage"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:timer-sand"

    def __init__(self, coordinator: LibraryCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_days_until_due"

    @property
    def native_value(self) -> int | None:
        due = self.coordinator.data.next_due_date
        if due is None:
            return None
        return (due - dt_util.now().date()).days


class LibraryFeesSensor(LibraryEntity):
    """Current unpaid library fees."""

    _attr_translation_key = "fees"
    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_native_unit_of_measurement = CURRENCY_EURO
    _attr_icon = "mdi:cash"

    def __init__(self, coordinator: LibraryCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_fees"

    @property
    def native_value(self) -> Decimal:
        return self.coordinator.data.fees

    @property
    def extra_state_attributes(self):
        return {
            "items": [
                {
                    "description": item.description,
                    "amount": str(item.amount),
                    "date": item.fee_date.isoformat() if item.fee_date else None,
                }
                for item in self.coordinator.data.fee_items
            ]
        }


class LibraryReservationCountSensor(LibraryEntity):
    """Number of active reservations."""

    _attr_translation_key = "reservation_count"
    _attr_icon = "mdi:book-marker"
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator: LibraryCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_reservation_count"

    @property
    def native_value(self) -> int:
        return len(self.coordinator.data.reservations)

    @property
    def extra_state_attributes(self):
        return {
            "reservations": [
                {
                    "key": res.key,
                    "title": res.title,
                    "author": res.author,
                    "ready": res.ready,
                    "pickup_date": (
                        res.pickup_date.isoformat() if res.pickup_date else None
                    ),
                    "pickup_library": res.pickup_library,
                    "queue_number": res.queue_number,
                }
                for res in self.coordinator.data.reservations
            ]
        }


class LibraryReadyReservationCountSensor(LibraryEntity):
    """Number of reservations ready for pickup."""

    _attr_translation_key = "ready_reservation_count"
    _attr_icon = "mdi:book-check"
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator: LibraryCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_ready_reservation_count"

    @property
    def native_value(self) -> int:
        return sum(reservation.ready for reservation in self.coordinator.data.reservations)


class LibraryMembershipExpirySensor(LibraryEntity):
    """Library membership expiry date."""

    _attr_translation_key = "membership_expiry"
    _attr_device_class = SensorDeviceClass.DATE
    _attr_icon = "mdi:card-account-details-clock"

    def __init__(self, coordinator: LibraryCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_membership_expiry"

    @property
    def native_value(self):
        return self.coordinator.data.membership_expiry


class LibraryHistorySensor(LibraryEntity):
    """Summary of the loan history."""

    _attr_translation_key = "history"
    _attr_icon = "mdi:history"

    def __init__(self, coordinator: LibraryCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_history"

    @property
    def native_value(self) -> int:
        return len(self.coordinator.data.history)

    @property
    def extra_state_attributes(self):
        return {
            "recent_items": [
                {
                    "title": item.title,
                    "author": item.author,
                    "loan_date": item.loan_date.isoformat() if item.loan_date else None,
                    "return_date": (
                        item.return_date.isoformat() if item.return_date else None
                    ),
                }
                for item in self.coordinator.data.history[:20]
            ]
        }


class LibraryWishlistCountSensor(LibraryEntity):
    """Number of media saved in the wishlist."""

    _attr_translation_key = "wishlist_count"
    _attr_icon = "mdi:bookmark-multiple"
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator: LibraryCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_wishlist_count"

    @property
    def native_value(self) -> int:
        return len(self.coordinator.data.wishlist)

    @property
    def extra_state_attributes(self):
        return {
            "items": [
                {
                    "key": item.key,
                    "title": item.title,
                    "author": item.author,
                    "media_type": item.media_type,
                    "available": item.available,
                    "availability_text": item.availability_text,
                    "holdings": [h.to_dict() for h in item.holdings],
                    "cover_url": item.cover_url,
                    "url": item.detail_url,
                    "source": item.source,
                }
                for item in self.coordinator.data.wishlist
            ]
        }


class LibraryWishlistAvailableCountSensor(LibraryEntity):
    """Number of available media in the wishlist."""

    _attr_translation_key = "wishlist_available_count"
    _attr_icon = "mdi:bookmark-check"
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator: LibraryCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_wishlist_available_count"

    @property
    def native_value(self) -> int:
        return sum(item.available is True for item in self.coordinator.data.wishlist)


class LibraryWatchlistCountSensor(LibraryEntity):
    """Number of catalog hits across configured search watchlists."""

    _attr_translation_key = "watchlist_count"
    _attr_icon = "mdi:radar"
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator: LibraryCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_watchlist_count"

    @property
    def native_value(self) -> int:
        return len(self.coordinator.data.watchlist_matches)

    @property
    def extra_state_attributes(self):
        return {
            "queries": self.coordinator.watchlist_queries,
            "matches": [
                match.to_dict() for match in self.coordinator.data.watchlist_matches[:25]
            ],
        }


class LibraryLastSuccessfulUpdateSensor(LibraryEntity):
    """Diagnostic timestamp and parser summary for the last successful refresh."""

    _attr_translation_key = "last_successful_update"
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:cloud-check"

    def __init__(self, coordinator: LibraryCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_last_successful_update"

    @property
    def native_value(self):
        return self.coordinator.last_successful_update

    @property
    def extra_state_attributes(self):
        data = self.coordinator.data
        return {
            "loans": len(data.loans),
            "fees": len(data.fee_items),
            "reservations": len(data.reservations),
            "history": len(data.history),
            "wishlist": len(data.wishlist),
            "watchlist_matches": len(data.watchlist_matches),
        }


class LibraryLoanSensor(LibraryEntity):
    """Due-date sensor for one checked-out medium."""

    _attr_device_class = SensorDeviceClass.DATE
    _attr_icon = "mdi:book-clock"

    def __init__(
        self, coordinator: LibraryCoordinator, entry: ConfigEntry, loan: LibraryLoan
    ) -> None:
        super().__init__(coordinator, entry)
        self._loan_key = loan.key
        self._attr_unique_id = f"{entry.entry_id}_loan_{loan.key}"
        self._attr_name = loan.title

    @property
    def available(self) -> bool:
        return super().available and self._loan is not None

    @property
    def native_value(self):
        return self._loan.due_date if self._loan is not None else None

    @property
    def extra_state_attributes(self):
        loan = self._loan
        if loan is None:
            return {}
        return {
            "author": loan.author,
            "media_type": loan.media_type,
            "year": loan.year,
            "loan_date": loan.loan_date,
            "renewable": loan.renewable,
            "record_id": loan.record_id,
        }

    @property
    def _loan(self) -> LibraryLoan | None:
        return next(
            (loan for loan in self.coordinator.data.loans if loan.key == self._loan_key),
            None,
        )


class LibraryReservationSensor(LibraryEntity):
    """Status sensor for one reserved medium."""

    _attr_icon = "mdi:book-marker-outline"

    def __init__(
        self,
        coordinator: LibraryCoordinator,
        entry: ConfigEntry,
        reservation: LibraryReservation,
    ) -> None:
        super().__init__(coordinator, entry)
        self._reservation_key = reservation.key
        self._attr_unique_id = f"{entry.entry_id}_reservation_{reservation.key}"
        self._attr_name = f"Reservierung {reservation.title}"

    @property
    def available(self) -> bool:
        return super().available and self._reservation is not None

    @property
    def native_value(self) -> str | None:
        reservation = self._reservation
        if reservation is None:
            return None
        return "abholbereit" if reservation.ready else "wartend"

    @property
    def extra_state_attributes(self):
        reservation = self._reservation
        if reservation is None:
            return {}
        return {
            "title": reservation.title,
            "author": reservation.author,
            "media_type": reservation.media_type,
            "year": reservation.year,
            "created_date": reservation.created_date,
            "expiry_date": reservation.expiry_date,
            "pickup_date": reservation.pickup_date,
            "pickup_library": reservation.pickup_library,
            "queue_number": reservation.queue_number,
            "record_id": reservation.record_id,
        }

    @property
    def _reservation(self) -> LibraryReservation | None:
        return next(
            (
                reservation
                for reservation in self.coordinator.data.reservations
                if reservation.key == self._reservation_key
            ),
            None,
        )


class LibraryWishlistItemSensor(LibraryEntity):
    """Availability and branch holdings of one item saved in the wishlist."""

    _attr_icon = "mdi:bookmark-outline"

    def __init__(
        self,
        coordinator: LibraryCoordinator,
        entry: ConfigEntry,
        item: LibraryWishlistItem,
    ) -> None:
        super().__init__(coordinator, entry)
        self._wishlist_key = item.key
        self._attr_unique_id = f"{entry.entry_id}_wishlist_{item.key}"
        self._attr_name = f"Merkzettel {item.title}"

    @property
    def available(self) -> bool:
        return super().available and self._item is not None

    @property
    def native_value(self) -> str | None:
        item = self._item
        if item is None:
            return None
        if item.available is True:
            return "verfügbar"
        if item.available is False:
            return "nicht verfügbar"
        return "unbekannt"

    @property
    def extra_state_attributes(self):
        item = self._item
        if item is None:
            return {}
        return {
            "title": item.title,
            "author": item.author,
            "media_type": item.media_type,
            "record_id": item.record_id,
            "availability_text": item.availability_text,
            "holdings": [holding.to_dict() for holding in item.holdings],
            "cover_url": item.cover_url,
            "url": item.detail_url,
            "source": item.source,
        }

    @property
    def _item(self) -> LibraryWishlistItem | None:
        return next(
            (
                item
                for item in self.coordinator.data.wishlist
                if item.key == self._wishlist_key
            ),
            None,
        )
