"""To-Do list platform backed by the library wishlist."""

from __future__ import annotations

from homeassistant.components.todo import (
    TodoItem,
    TodoItemStatus,
    TodoListEntity,
    TodoListEntityFeature,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import LibraryError, LibraryWishlistItem
from .const import DOMAIN
from .coordinator import LibraryCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the wishlist as a Home Assistant To-Do list."""
    coordinator: LibraryCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([LibraryWishlistTodoListEntity(coordinator, entry)])


class LibraryWishlistTodoListEntity(
    CoordinatorEntity[LibraryCoordinator], TodoListEntity
):
    """Expose the library wishlist as a native Home Assistant To-Do list."""

    _attr_has_entity_name = True
    _attr_translation_key = "wishlist_todo"
    _attr_icon = "mdi:bookmark-box-multiple"
    _attr_supported_features = (
        TodoListEntityFeature.CREATE_TODO_ITEM
        | TodoListEntityFeature.DELETE_TODO_ITEM
        | TodoListEntityFeature.UPDATE_TODO_ITEM
        | TodoListEntityFeature.SET_DESCRIPTION_ON_ITEM
    )

    def __init__(self, coordinator: LibraryCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_wishlist_todo"
        self._attr_device_info = DeviceInfo(
            entry_type=DeviceEntryType.SERVICE,
            identifiers={(DOMAIN, entry.entry_id)},
            name="Stadtbibliothek Mönchengladbach",
            manufacturer="Axiell",
            configuration_url="https://moenchengladbach.arena.axiell.de/protected/my-account/overview",
        )

    @staticmethod
    def _format_description(item: LibraryWishlistItem) -> str:
        lines: list[str] = []
        if item.available is True:
            status = "Verfügbar"
        elif item.available is False:
            status = "Nicht verfügbar"
        else:
            status = "Status unbekannt"
        lines.append(status)
        if item.availability_text:
            lines.append(item.availability_text)
        if item.author:
            lines.append(f"Autor: {item.author}")
        if item.media_type:
            lines.append(f"Typ: {item.media_type}")
        if item.detail_url:
            lines.append(item.detail_url)
        return "\n".join(lines)

    @property
    def todo_items(self) -> list[TodoItem]:
        """Return all wishlist items formatted as To-Do entries."""
        if self.coordinator.data is None:
            return []
        items: list[TodoItem] = []
        for item in self.coordinator.data.wishlist:
            status = (
                TodoItemStatus.COMPLETED
                if self.coordinator.is_wishlist_completed(item.key)
                else TodoItemStatus.NEEDS_ACTION
            )
            items.append(
                TodoItem(
                    uid=item.key,
                    summary=item.title,
                    status=status,
                    description=self._format_description(item),
                )
            )
        return items

    async def async_create_todo_item(self, item: TodoItem) -> None:
        """Add a new wishlist item and try resolving it in the library catalog."""
        if not item.summary:
            return
        await self.coordinator.async_add_wishlist_item(
            title=item.summary,
            sync_axiell=True,
            resolve_from_catalog=True,
        )

    async def async_update_todo_item(self, item: TodoItem) -> None:
        """Toggle completion status on an existing wishlist item."""
        if not item.uid:
            return
        completed = item.status == TodoItemStatus.COMPLETED
        await self.coordinator.async_set_wishlist_completed(item.uid, completed)

    async def async_delete_todo_items(self, uids: list[str]) -> None:
        """Remove items from the wishlist."""
        for uid in uids:
            try:
                removed = await self.coordinator.async_remove_wishlist_item(uid)
            except LibraryError as err:
                raise HomeAssistantError(str(err)) from err
            if not removed:
                raise HomeAssistantError(
                    "Eintrag konnte nicht vom Merkzettel entfernt werden."
                )
