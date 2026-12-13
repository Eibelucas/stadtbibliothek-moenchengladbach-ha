"""Calendar platform for Stadtbibliothek Mönchengladbach due & pickup dates."""

from __future__ import annotations

from datetime import date, datetime, timedelta

from homeassistant.components.calendar import CalendarEntity, CalendarEvent
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .coordinator import LibraryCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the library calendar entity."""
    coordinator: LibraryCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([LibraryCalendarEntity(coordinator, entry)])


class LibraryCalendarEntity(CoordinatorEntity[LibraryCoordinator], CalendarEntity):
    """All-day calendar events for loan due dates and reservation pickup deadlines."""

    _attr_has_entity_name = True
    _attr_translation_key = "library_calendar"
    _attr_icon = "mdi:calendar-book"

    def __init__(self, coordinator: LibraryCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_calendar"
        self._attr_device_info = DeviceInfo(
            entry_type=DeviceEntryType.SERVICE,
            identifiers={(DOMAIN, entry.entry_id)},
            name="Stadtbibliothek Mönchengladbach",
            manufacturer="Axiell",
            configuration_url="https://moenchengladbach.arena.axiell.de/protected/my-account/overview",
        )

    def _build_all_events(self) -> list[CalendarEvent]:
        events: list[CalendarEvent] = []
        data = self.coordinator.data
        if data is None:
            return events

        for loan in data.loans:
            if loan.due_date is None:
                continue
            details: list[str] = []
            if loan.author:
                details.append(f"Autor: {loan.author}")
            if loan.media_type:
                details.append(f"Medientyp: {loan.media_type}")
            details.append(
                "Verlängerbar: Ja" if loan.renewable else "Verlängerbar: Nein"
            )
            events.append(
                CalendarEvent(
                    start=loan.due_date,
                    end=loan.due_date + timedelta(days=1),
                    summary=f"Rückgabe: {loan.title}",
                    description="\n".join(details),
                    uid=f"loan_{loan.key}",
                )
            )

        for reservation in data.reservations:
            if reservation.pickup_date is None:
                continue
            details = []
            if reservation.author:
                details.append(f"Autor: {reservation.author}")
            if reservation.pickup_library:
                details.append(f"Abholort: {reservation.pickup_library}")
            events.append(
                CalendarEvent(
                    start=reservation.pickup_date,
                    end=reservation.pickup_date + timedelta(days=1),
                    summary=f"Abholung bis: {reservation.title}",
                    description="\n".join(details) if details else None,
                    location=reservation.pickup_library,
                    uid=f"reservation_{reservation.key}",
                )
            )

        events.sort(key=lambda ev: (ev.start, ev.summary))
        return events

    @property
    def event(self) -> CalendarEvent | None:
        """Return the next upcoming or current all-day library event."""
        today = dt_util.now().date()
        for ev in self._build_all_events():
            if isinstance(ev.end, date) and ev.end > today:
                return ev
        return None

    async def async_get_events(
        self,
        hass: HomeAssistant,
        start_date: datetime,
        end_date: datetime,
    ) -> list[CalendarEvent]:
        """Return calendar events overlapping the requested range."""
        range_start = start_date.date()
        range_end = end_date.date()
        return [
            ev
            for ev in self._build_all_events()
            if isinstance(ev.start, date)
            and isinstance(ev.end, date)
            and ev.start <= range_end
            and ev.end > range_start
        ]
