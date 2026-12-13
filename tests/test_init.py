"""Lifecycle, scheduler, offline cache, demo mode, calendar & todo tests."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
import importlib.util
import inspect
from pathlib import Path
import sys
import types
from typing import Any, Generic, TypeVar
import unittest
from unittest.mock import patch


COMPONENT = (
    Path(__file__).parents[1]
    / "custom_components"
    / "stadtbibliothek_moenchengladbach"
)

_T = TypeVar("_T")


def _build_voluptuous_stub() -> types.ModuleType:
    vol = types.ModuleType("voluptuous")
    vol.Schema = lambda schema: schema
    vol.Required = lambda key, default=None: key
    vol.Optional = lambda key, default=None: key
    vol.All = lambda *validators: validators
    vol.Any = lambda *validators: validators
    vol.Coerce = lambda typ: typ
    vol.Range = lambda **kwargs: kwargs
    return vol


def _build_homeassistant_stubs(
    tracked_calls: list[dict[str, object]],
    interval_calls: list[dict[str, object]],
) -> dict[str, types.ModuleType]:
    """Create minimal Home Assistant module stubs for loading the integration."""
    ha = types.ModuleType("homeassistant")
    components = types.ModuleType("homeassistant.components")

    persistent_notification = types.ModuleType(
        "homeassistant.components.persistent_notification"
    )
    persistent_notification.async_create = lambda *args, **kwargs: None
    persistent_notification.async_dismiss = lambda *args, **kwargs: None
    components.persistent_notification = persistent_notification

    calendar_mod = types.ModuleType("homeassistant.components.calendar")

    @dataclass
    class CalendarEvent:
        start: date
        end: date
        summary: str
        description: str | None = None
        location: str | None = None
        uid: str | None = None

    class CalendarEntity:
        pass

    calendar_mod.CalendarEntity = CalendarEntity
    calendar_mod.CalendarEvent = CalendarEvent
    components.calendar = calendar_mod

    todo_mod = types.ModuleType("homeassistant.components.todo")

    class TodoItemStatus:
        NEEDS_ACTION = "needs_action"
        COMPLETED = "completed"

    class TodoListEntityFeature:
        CREATE_TODO_ITEM = 1
        DELETE_TODO_ITEM = 2
        UPDATE_TODO_ITEM = 4
        SET_DESCRIPTION_ON_ITEM = 8

    @dataclass
    class TodoItem:
        summary: str | None = None
        uid: str | None = None
        status: str | None = None
        description: str | None = None

    class TodoListEntity:
        pass

    todo_mod.TodoItem = TodoItem
    todo_mod.TodoItemStatus = TodoItemStatus
    todo_mod.TodoListEntity = TodoListEntity
    todo_mod.TodoListEntityFeature = TodoListEntityFeature
    components.todo = todo_mod

    config_entries = types.ModuleType("homeassistant.config_entries")
    config_entries.ConfigEntry = object

    const = types.ModuleType("homeassistant.const")
    const.CONF_PASSWORD = "password"
    const.CONF_USERNAME = "username"
    const.EVENT_HOMEASSISTANT_STARTED = "homeassistant_started"

    core = types.ModuleType("homeassistant.core")
    core.HomeAssistant = object
    core.ServiceCall = object

    class SupportsResponse:
        NONE = "none"
        OPTIONAL = "optional"
        ONLY = "only"

    core.SupportsResponse = SupportsResponse

    def callback(func):
        func._hass_callback = True
        return func

    core.callback = callback

    exceptions = types.ModuleType("homeassistant.exceptions")
    exceptions.ConfigEntryAuthFailed = type("ConfigEntryAuthFailed", (Exception,), {})
    exceptions.ConfigEntryNotReady = type("ConfigEntryNotReady", (Exception,), {})
    exceptions.HomeAssistantError = type("HomeAssistantError", (Exception,), {})

    helpers = types.ModuleType("homeassistant.helpers")
    config_validation = types.ModuleType("homeassistant.helpers.config_validation")
    config_validation.config_entry_only_config_schema = lambda domain: (
        lambda cfg: cfg
    )
    helpers.config_validation = config_validation
    aiohttp_client = types.ModuleType("homeassistant.helpers.aiohttp_client")
    aiohttp_client.async_create_clientsession = (
        lambda hass, auto_cleanup=False: types.SimpleNamespace(
            closed=False, detach=lambda: None
        )
    )

    device_registry = types.ModuleType("homeassistant.helpers.device_registry")

    class DeviceEntryType:
        SERVICE = "service"

    class DeviceInfo(dict):
        pass

    device_registry.DeviceEntryType = DeviceEntryType
    device_registry.DeviceInfo = DeviceInfo

    entity_platform = types.ModuleType("homeassistant.helpers.entity_platform")
    entity_platform.AddEntitiesCallback = object

    event = types.ModuleType("homeassistant.helpers.event")

    def async_track_time_change(hass, action, *, hour=None, minute=None, second=None):
        tracked_calls.append(
            {
                "hass": hass,
                "action": action,
                "hour": hour,
                "minute": minute,
                "second": second,
            }
        )
        return lambda: None

    def async_track_time_interval(hass, action, interval):
        interval_calls.append({"hass": hass, "action": action, "interval": interval})
        return lambda: None

    event.async_track_time_change = async_track_time_change
    event.async_track_time_interval = async_track_time_interval

    storage = types.ModuleType("homeassistant.helpers.storage")

    class Store(Generic[_T]):
        def __init__(self, hass, version, key) -> None:
            self.hass = hass
            self.version = version
            self.key = key
            self.saved: Any = None

        async def async_load(self):
            return {}

        def async_delay_save(self, data_func, delay) -> None:
            self.saved = data_func()

    storage.Store = Store

    update_coordinator = types.ModuleType("homeassistant.helpers.update_coordinator")
    UpdateFailed = type("UpdateFailed", (Exception,), {})

    class DataUpdateCoordinator(Generic[_T]):
        def __init__(
            self, hass, *, logger, config_entry, name, update_interval=None
        ) -> None:
            self.hass = hass
            self.logger = logger
            self.config_entry = config_entry
            self.name = name
            self.update_interval = update_interval
            self.data = None
            self.listeners: list[object] = []
            self.refresh_requests = 0

        async def async_config_entry_first_refresh(self) -> None:
            try:
                self.data = await self._async_update_data()
            except UpdateFailed as err:
                raise exceptions.ConfigEntryNotReady(str(err)) from err

        async def async_request_refresh(self) -> None:
            self.refresh_requests += 1

        def async_set_updated_data(self, data: _T) -> None:
            self.data = data
            self.async_update_listeners()

        def async_update_listeners(self) -> None:
            for listener in list(self.listeners):
                listener()

        def async_add_listener(self, listener):
            self.listeners.append(listener)
            return lambda: None

    class CoordinatorEntity(Generic[_T]):
        def __init__(self, coordinator: _T) -> None:
            self.coordinator = coordinator

    update_coordinator.DataUpdateCoordinator = DataUpdateCoordinator
    update_coordinator.CoordinatorEntity = CoordinatorEntity
    update_coordinator.UpdateFailed = UpdateFailed

    util = types.ModuleType("homeassistant.util")
    dt_mod = types.ModuleType("homeassistant.util.dt")
    dt_mod.now = datetime.now
    dt_mod.utcnow = lambda: datetime.now(UTC)
    util.dt = dt_mod

    return {
        "voluptuous": _build_voluptuous_stub(),
        "homeassistant": ha,
        "homeassistant.components": components,
        "homeassistant.components.persistent_notification": persistent_notification,
        "homeassistant.components.calendar": calendar_mod,
        "homeassistant.components.todo": todo_mod,
        "homeassistant.config_entries": config_entries,
        "homeassistant.const": const,
        "homeassistant.core": core,
        "homeassistant.exceptions": exceptions,
        "homeassistant.helpers": helpers,
        "homeassistant.helpers.config_validation": config_validation,
        "homeassistant.helpers.aiohttp_client": aiohttp_client,
        "homeassistant.helpers.device_registry": device_registry,
        "homeassistant.helpers.entity_platform": entity_platform,
        "homeassistant.helpers.event": event,
        "homeassistant.helpers.storage": storage,
        "homeassistant.helpers.update_coordinator": update_coordinator,
        "homeassistant.util": util,
        "homeassistant.util.dt": dt_mod,
    }


def _load_component_modules(package_name: str, modules: tuple[str, ...] = ()):
    """Load const, api, coordinator, __init__ and requested submodules."""
    package = types.ModuleType(package_name)
    package.__path__ = [str(COMPONENT)]
    sys.modules[package_name] = package

    for module_name in ("const", "api", "coordinator", *modules):
        spec = importlib.util.spec_from_file_location(
            f"{package_name}.{module_name}", COMPONENT / f"{module_name}.py"
        )
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)

    init_spec = importlib.util.spec_from_file_location(
        package_name, COMPONENT / "__init__.py"
    )
    assert init_spec is not None and init_spec.loader is not None
    init_module = importlib.util.module_from_spec(init_spec)
    init_module.__path__ = [str(COMPONENT)]
    sys.modules[package_name] = init_module
    init_spec.loader.exec_module(init_module)
    return init_module


class FakeServiceRegistry:
    def __init__(self) -> None:
        self.handlers: dict[tuple[str, str], Any] = {}

    def has_service(self, domain: str, service: str) -> bool:
        return (domain, service) in self.handlers

    def async_register(self, domain: str, service: str, handler, **kwargs) -> None:
        self.handlers[(domain, service)] = handler


class SetupEntryTests(unittest.TestCase):
    """Verify event-loop safety, offline fallback, demo mode & Lovelace resources."""

    def _run_setup(
        self,
        options: dict[str, Any],
        *,
        fail_with_connection_error: str | None = None,
    ):
        tracked_calls: list[dict[str, object]] = []
        interval_calls: list[dict[str, object]] = []
        stubs = _build_homeassistant_stubs(tracked_calls, interval_calls)
        package_name = f"stadtbibliothek_init_test_{id(options)}"

        async def _setup():
            init_mod = _load_component_modules(package_name)
            api_mod = sys.modules[f"{package_name}.api"]
            account = api_mod.LibraryAccount(
                loans=(),
                fees=Decimal("0.00"),
                fee_items=(),
                reservations=(),
                history=(),
                wishlist=(),
                membership_expiry=None,
            )

            async def fake_get_account(self, **kwargs):
                if fail_with_connection_error:
                    raise api_mod.LibraryConnectionError(fail_with_connection_error)
                return account

            create_task_calls: list[object] = []

            class FakeConfigEntries:
                async def async_forward_entry_setups(self, entry, platforms) -> None:
                    self.forwarded = (entry, list(platforms))

            class FakeBus:
                def __init__(self) -> None:
                    self.events: list[tuple[str, dict[str, Any]]] = []

                def async_fire(self, event_type: str, data: dict[str, Any]) -> None:
                    self.events.append((event_type, data))

            class FakeHass:
                def __init__(self) -> None:
                    self.data: dict[str, object] = {}
                    self.config_entries = FakeConfigEntries()
                    self.services = FakeServiceRegistry()
                    self.bus = FakeBus()

                def async_create_task(self, coro):
                    create_task_calls.append(coro)
                    raise AssertionError(
                        "hass.async_create_task should not be called by daily timer"
                    )

            class FakeEntry:
                def __init__(self) -> None:
                    self.entry_id = "entry-1"
                    self.title = "Stadtbibliothek Mönchengladbach"
                    self.data = {"username": "12345", "password": "secret"}
                    self.options = dict(options)
                    self.unload_callbacks: list[object] = []

                def add_update_listener(self, listener):
                    return lambda: None

                def async_on_unload(self, cb) -> None:
                    self.unload_callbacks.append(cb)

            hass = FakeHass()
            entry = FakeEntry()
            with patch.object(api_mod.LibraryClient, "async_get_account", fake_get_account):
                result = await init_mod.async_setup_entry(hass, entry)
            coordinator = hass.data["stadtbibliothek_moenchengladbach"][entry.entry_id]
            return (
                result,
                hass,
                entry,
                coordinator,
                tracked_calls,
                interval_calls,
                create_task_calls,
            )

        with patch.dict(sys.modules, stubs):
            try:
                return asyncio.run(_setup())
            finally:
                for key in list(sys.modules):
                    if key == package_name or key.startswith(f"{package_name}."):
                        sys.modules.pop(key, None)

    def test_daily_update_uses_event_loop_safe_coroutine_with_custom_time(self) -> None:
        (
            result,
            _hass,
            _entry,
            coordinator,
            tracked_calls,
            interval_calls,
            create_task_calls,
        ) = self._run_setup({"update_mode": "daily", "daily_update_time": "08:30:00"})

        self.assertTrue(result)
        self.assertEqual(len(tracked_calls), 1)
        call = tracked_calls[0]
        self.assertEqual((call["hour"], call["minute"], call["second"]), (8, 30, 0))
        action = call["action"]
        self.assertTrue(inspect.iscoroutinefunction(action))
        self.assertEqual(len(interval_calls), 1)

        asyncio.run(action(datetime(2026, 12, 13, 8, 30, 0)))

        self.assertEqual(coordinator.refresh_requests, 1)
        self.assertEqual(create_task_calls, [])
        self.assertTrue(
            all(getattr(listener, "_hass_callback", False) for listener in coordinator.listeners)
        )

    def test_offline_startup_falls_back_cleanly_on_504(self) -> None:
        result, hass, _entry, coordinator, _tracked, interval_calls, _ = self._run_setup(
            {"update_mode": "daily"},
            fail_with_connection_error="504 Gateway Timeout",
        )

        self.assertTrue(result)
        self.assertTrue(coordinator.offline_mode)
        self.assertIn("504", coordinator.last_error or "")
        self.assertEqual(
            hass.config_entries.forwarded[1],
            ["binary_sensor", "button", "calendar", "sensor", "todo"],
        )
        self.assertEqual(len(interval_calls), 1)

    def test_hourly_update_does_not_register_daily_timer(self) -> None:
        result, _hass, _entry, _coordinator, tracked_calls, _, _ = self._run_setup(
            {"update_mode": "hourly"}
        )

        self.assertTrue(result)
        self.assertEqual(tracked_calls, [])

    def test_reserve_service_requires_explicit_confirmation(self) -> None:
        _, hass, _, _, _, _, _ = self._run_setup({"update_mode": "hourly"})
        handler = hass.services.handlers[("stadtbibliothek_moenchengladbach", "reserve_item")]
        call = types.SimpleNamespace(data={"confirm": False, "record_id": "abc"})
        with self.assertRaises(Exception) as ctx:
            asyncio.run(handler(call))
        self.assertIn("confirm", str(ctx.exception))

    def test_wishlist_todo_calendar_and_lovelace_resource_guard(self) -> None:
        tracked_calls: list[dict[str, object]] = []
        interval_calls: list[dict[str, object]] = []
        stubs = _build_homeassistant_stubs(tracked_calls, interval_calls)
        package_name = "stadtbibliothek_platform_test"

        async def _run():
            init_mod = _load_component_modules(package_name, ("calendar", "todo"))
            api_mod = sys.modules[f"{package_name}.api"]
            coord_mod = sys.modules[f"{package_name}.coordinator"]
            cal_mod = sys.modules[f"{package_name}.calendar"]
            todo_mod = sys.modules[f"{package_name}.todo"]

            entry = types.SimpleNamespace(
                entry_id="entry-1",
                title="Stadtbibliothek Mönchengladbach",
                options={"update_mode": "hourly"},
            )
            client = api_mod.LibraryClient(
                types.SimpleNamespace(closed=False, detach=lambda: None),
                "u",
                "p",
            )
            coordinator = coord_mod.LibraryCoordinator(None, entry, client)
            coordinator.data = api_mod.LibraryAccount(
                loans=(
                    api_mod.LibraryLoan(
                        key="l1",
                        record_id="r1",
                        title="Dr. Stone 1",
                        author="Inagaki",
                        media_type="Buch",
                        year="2019",
                        loan_date=date(2026, 12, 1),
                        due_date=date(2026, 12, 20),
                        renewable=True,
                    ),
                ),
                fees=Decimal("0.00"),
                fee_items=(),
                reservations=(
                    api_mod.LibraryReservation(
                        key="res1",
                        record_id="r2",
                        title="Mein*Star 17",
                        author="Akasaka",
                        media_type="Buch",
                        year="2026",
                        created_date=date(2026, 12, 1),
                        expiry_date=date(2027, 1, 1),
                        pickup_date=date(2026, 12, 18),
                        pickup_library="Zentralbibliothek",
                        queue_number="1",
                    ),
                ),
                history=(),
                wishlist=(),
                membership_expiry=None,
            )

            cal = cal_mod.LibraryCalendarEntity(coordinator, entry)
            events = await cal.async_get_events(
                None, datetime(2026, 12, 1), datetime(2026, 12, 31)
            )
            self.assertEqual(len(events), 2)
            self.assertEqual(events[0].summary, "Abholung bis: Mein*Star 17")
            self.assertEqual(events[1].summary, "Rückgabe: Dr. Stone 1")

            added = await coordinator.async_add_wishlist_item(
                title="One Piece 109",
                sync_axiell=False,
            )
            todo = todo_mod.LibraryWishlistTodoListEntity(coordinator, entry)
            self.assertEqual(len(todo.todo_items), 1)
            await todo.async_update_todo_item(
                stubs["homeassistant.components.todo"].TodoItem(
                    uid=added["key"], status="completed"
                )
            )
            self.assertTrue(coordinator.is_wishlist_completed(added["key"]))
            await todo.async_delete_todo_items([added["key"]])
            self.assertEqual(todo.todo_items, [])

            # Lovelace resource registration loads lazy storage before mutating
            class FakeResources:
                def __init__(self) -> None:
                    self.loaded = False
                    self.load_called = False
                    self._items: list[dict[str, str]] = [
                        {"id": "existing-1", "url": "/local/mushroom.js", "type": "module"}
                    ]

                async def async_load(self) -> None:
                    self.load_called = True
                    self.loaded = True

                def async_items(self):
                    assert self.loaded, "Must call async_load() before async_items()"
                    return list(self._items)

                async def async_create_item(self, data: dict[str, str]) -> None:
                    assert self.loaded, "Must call async_load() before async_create_item()"
                    self._items.append({"id": "new-1", "url": data["url"], "type": data["res_type"]})

                async def async_update_item(self, item_id: str, data: dict[str, str]) -> None:
                    for item in self._items:
                        if item["id"] == item_id:
                            item["url"] = data["url"]

            fake_res = FakeResources()
            fake_hass = types.SimpleNamespace(
                data={"lovelace": types.SimpleNamespace(resources=fake_res)}
            )
            await init_mod._async_register_lovelace_resource(fake_hass)
            self.assertTrue(fake_res.load_called)
            self.assertEqual(len(fake_res._items), 2)
            self.assertIn("stadtbibliothek-moenchengladbach-card.js?v=0.4.3", fake_res._items[1]["url"])

            await init_mod._async_register_lovelace_resource(fake_hass)
            self.assertEqual(len(fake_res._items), 2)

            self.assertEqual(
                coord_mod.parse_watchlist_queries("Dr. Stone\nMein*Star, dr. stone\nA\nB\nC\nD"),
                ["Dr. Stone", "Mein*Star", "A", "B", "C"],
            )

        with patch.dict(sys.modules, stubs):
            try:
                asyncio.run(_run())
            finally:
                for key in list(sys.modules):
                    if key == package_name or key.startswith(f"{package_name}."):
                        sys.modules.pop(key, None)


if __name__ == "__main__":
    unittest.main()
