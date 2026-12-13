"""Switch platform for toggling the offline demo mode."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import LibraryCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the Demo Mode toggle switch."""
    coordinator: LibraryCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([LibraryDemoModeSwitch(coordinator, entry)])


class LibraryDemoModeSwitch(CoordinatorEntity[LibraryCoordinator], SwitchEntity):
    """Switch to toggle interactive offline demo data on and off."""

    _attr_has_entity_name = True
    _attr_translation_key = "demo_mode"
    _attr_icon = "mdi:flask-outline"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: LibraryCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_demo_mode"
        self._attr_device_info = DeviceInfo(
            entry_type=DeviceEntryType.SERVICE,
            identifiers={(DOMAIN, entry.entry_id)},
            name="Stadtbibliothek Mönchengladbach",
            manufacturer="Axiell",
            configuration_url="https://moenchengladbach.arena.axiell.de/protected/my-account/overview",
        )

    @property
    def is_on(self) -> bool:
        return self.coordinator.demo_mode

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_demo_mode(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_demo_mode(False)
