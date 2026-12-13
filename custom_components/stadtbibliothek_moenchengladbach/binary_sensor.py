"""Binary sensors for Stadtbibliothek Mönchengladbach."""

from __future__ import annotations

from decimal import Decimal

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .const import CONF_REMINDER_DAYS, DEFAULT_REMINDER_DAYS, DOMAIN
from .coordinator import LibraryCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up binary status sensors for dashboard badges and automations."""
    coordinator: LibraryCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        [
            LibraryOverdueBinarySensor(coordinator, entry),
            LibraryDueSoonBinarySensor(coordinator, entry),
            LibraryReservationReadyBinarySensor(coordinator, entry),
            LibraryHasFeesBinarySensor(coordinator, entry),
            LibraryWishlistAvailableBinarySensor(coordinator, entry),
        ]
    )


class LibraryBinarySensor(CoordinatorEntity[LibraryCoordinator], BinarySensorEntity):
    """Base binary sensor for the library account."""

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


class LibraryOverdueBinarySensor(LibraryBinarySensor):
    """True when at least one checked-out medium is overdue."""

    _attr_translation_key = "overdue"
    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_icon = "mdi:book-alert"

    def __init__(self, coordinator: LibraryCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_overdue"

    @property
    def is_on(self) -> bool:
        today = dt_util.now().date()
        return any(
            loan.due_date is not None and loan.due_date < today
            for loan in self.coordinator.data.loans
        )


class LibraryDueSoonBinarySensor(LibraryBinarySensor):
    """True when at least one loan is due within reminder_days."""

    _attr_translation_key = "due_soon"
    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_icon = "mdi:calendar-clock"

    def __init__(self, coordinator: LibraryCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_due_soon"

    @property
    def is_on(self) -> bool:
        today = dt_util.now().date()
        reminder_days = int(
            self._entry.options.get(CONF_REMINDER_DAYS, DEFAULT_REMINDER_DAYS)
        )
        return any(
            loan.due_date is not None and (loan.due_date - today).days <= reminder_days
            for loan in self.coordinator.data.loans
        )


class LibraryReservationReadyBinarySensor(LibraryBinarySensor):
    """True when at least one reservation is ready for pickup."""

    _attr_translation_key = "reservation_ready"
    _attr_icon = "mdi:book-check"

    def __init__(self, coordinator: LibraryCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_reservation_ready"

    @property
    def is_on(self) -> bool:
        return any(
            reservation.ready for reservation in self.coordinator.data.reservations
        )


class LibraryHasFeesBinarySensor(LibraryBinarySensor):
    """True when unpaid fees are greater than zero."""

    _attr_translation_key = "has_fees"
    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_icon = "mdi:cash-alert"

    def __init__(self, coordinator: LibraryCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_has_fees"

    @property
    def is_on(self) -> bool:
        return self.coordinator.data.fees > Decimal("0.00")


class LibraryWishlistAvailableBinarySensor(LibraryBinarySensor):
    """True when at least one wishlist item is currently available."""

    _attr_translation_key = "wishlist_available"
    _attr_icon = "mdi:bookmark-check"

    def __init__(self, coordinator: LibraryCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_wishlist_available"

    @property
    def is_on(self) -> bool:
        return any(
            item.available is True for item in self.coordinator.data.wishlist
        )
