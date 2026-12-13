"""Buttons for Stadtbibliothek Mönchengladbach."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import LibraryError, LibraryLoan
from .const import DOMAIN
from .coordinator import LibraryCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up refresh, renew-all and per-loan renewal buttons."""
    coordinator: LibraryCoordinator = hass.data[DOMAIN][entry.entry_id]
    known: set[str] = set()
    registry = er.async_get(hass)

    async_add_entities(
        [
            LibraryRefreshButton(coordinator, entry),
            LibraryRenewAllButton(coordinator, entry),
        ]
    )

    @callback
    def add_new_buttons() -> None:
        if coordinator.data is None:
            return
        current = {loan.key for loan in coordinator.data.loans}
        active_unique_ids = {
            f"{entry.entry_id}_renew_{loan_key}" for loan_key in current
        }
        static_unique_ids = {
            f"{entry.entry_id}_renew_all",
        }
        prefix = f"{entry.entry_id}_renew_"
        for entity_entry in er.async_entries_for_config_entry(
            registry, entry.entry_id
        ):
            if (
                entity_entry.domain == "button"
                and entity_entry.unique_id.startswith(prefix)
                and entity_entry.unique_id not in static_unique_ids
                and entity_entry.unique_id not in active_unique_ids
            ):
                registry.async_remove(entity_entry.entity_id)
        known.intersection_update(current)
        new_loans = [loan for loan in coordinator.data.loans if loan.key not in known]
        if new_loans:
            known.update(loan.key for loan in new_loans)
            async_add_entities(
                [LibraryRenewButton(coordinator, entry, loan) for loan in new_loans]
            )

    add_new_buttons()
    entry.async_on_unload(coordinator.async_add_listener(add_new_buttons))


class LibraryRefreshButton(CoordinatorEntity[LibraryCoordinator], ButtonEntity):
    """Manually refresh all library account data."""

    _attr_has_entity_name = True
    _attr_translation_key = "refresh"
    _attr_icon = "mdi:refresh"

    def __init__(self, coordinator: LibraryCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_refresh"
        self._attr_device_info = DeviceInfo(
            entry_type=DeviceEntryType.SERVICE,
            identifiers={(DOMAIN, entry.entry_id)},
            name="Stadtbibliothek Mönchengladbach",
            manufacturer="Axiell",
            configuration_url="https://moenchengladbach.arena.axiell.de/protected/my-account/overview",
        )

    async def async_press(self) -> None:
        """Request an immediate coordinator refresh."""
        await self.coordinator.async_request_refresh()


class LibraryRenewAllButton(CoordinatorEntity[LibraryCoordinator], ButtonEntity):
    """Renew all currently renewable checked-out media at once."""

    _attr_has_entity_name = True
    _attr_translation_key = "renew_all"
    _attr_icon = "mdi:book-refresh-outline"

    def __init__(self, coordinator: LibraryCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_renew_all"
        self._attr_device_info = DeviceInfo(
            entry_type=DeviceEntryType.SERVICE,
            identifiers={(DOMAIN, entry.entry_id)},
            name="Stadtbibliothek Mönchengladbach",
            manufacturer="Axiell",
            configuration_url="https://moenchengladbach.arena.axiell.de/protected/my-account/overview",
        )

    @property
    def available(self) -> bool:
        return super().available and any(
            loan.renewable for loan in self.coordinator.data.loans
        )

    async def async_press(self) -> None:
        """Renew every renewable loan and refresh account data."""
        try:
            result = await self.coordinator.async_renew_all()
        except LibraryError as err:
            raise HomeAssistantError(str(err)) from err
        if result["failed"] and not result["renewed"]:
            errors = ", ".join(item["error"] for item in result["failed"])
            raise HomeAssistantError(f"Verlängerung fehlgeschlagen: {errors}")


class LibraryRenewButton(CoordinatorEntity[LibraryCoordinator], ButtonEntity):
    """Renew one checked-out medium."""

    _attr_has_entity_name = True
    _attr_icon = "mdi:book-refresh"

    def __init__(
        self, coordinator: LibraryCoordinator, entry: ConfigEntry, loan: LibraryLoan
    ) -> None:
        super().__init__(coordinator)
        self._loan_key = loan.key
        self._attr_unique_id = f"{entry.entry_id}_renew_{loan.key}"
        self._attr_name = f"{loan.title} verlängern"
        self._attr_device_info = DeviceInfo(
            entry_type=DeviceEntryType.SERVICE,
            identifiers={(DOMAIN, entry.entry_id)},
            name="Stadtbibliothek Mönchengladbach",
            manufacturer="Axiell",
            configuration_url="https://moenchengladbach.arena.axiell.de/protected/my-account/overview",
        )

    @property
    def available(self) -> bool:
        return super().available and self._loan is not None and self._loan.renewable

    async def async_press(self) -> None:
        """Renew the selected loan and refresh account data."""
        if self._loan is None or not self._loan.renewable:
            raise HomeAssistantError("Dieses Medium kann nicht verlängert werden")
        try:
            await self.coordinator.client.async_renew_loan(self._loan_key)
        except LibraryError as err:
            raise HomeAssistantError(str(err)) from err
        await self.coordinator.async_request_refresh()

    @property
    def _loan(self) -> LibraryLoan | None:
        return next(
            (loan for loan in self.coordinator.data.loans if loan.key == self._loan_key),
            None,
        )
