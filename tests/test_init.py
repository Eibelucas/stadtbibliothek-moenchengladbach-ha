"""Lifecycle and scheduler tests that do not require a Home Assistant install."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from decimal import Decimal
import importlib.util
import inspect
from pathlib import Path
import sys
import types
from typing import Generic, TypeVar
import unittest
from unittest.mock import patch


COMPONENT = (
    Path(__file__).parents[1]
    / "custom_components"
    / "stadtbibliothek_moenchengladbach"
)

_T = TypeVar("_T")


def _build_homeassistant_stubs(tracked_calls: list[dict[str, object]]) -> dict[str, types.ModuleType]:
    """Create minimal Home Assistant module stubs for loading __init__.py."""
    ha = types.ModuleType("homeassistant")
    components = types.ModuleType("homeassistant.components")
    persistent_notification = types.ModuleType(
        "homeassistant.components.persistent_notification"
    )
    persistent_notification.async_create = lambda *args, **kwargs: None
    persistent_notification.async_dismiss = lambda *args, **kwargs: None
    components.persistent_notification = persistent_notification

    config_entries = types.ModuleType("homeassistant.config_entries")
    config_entries.ConfigEntry = object

    const = types.ModuleType("homeassistant.const")
    const.CONF_PASSWORD = "password"
    const.CONF_USERNAME = "username"

    core = types.ModuleType("homeassistant.core")
    core.HomeAssistant = object

    def callback(func):
        func._hass_callback = True
        return func

    core.callback = callback

    exceptions = types.ModuleType("homeassistant.exceptions")
    exceptions.ConfigEntryAuthFailed = type("ConfigEntryAuthFailed", (Exception,), {})

    helpers = types.ModuleType("homeassistant.helpers")
    aiohttp_client = types.ModuleType("homeassistant.helpers.aiohttp_client")
    aiohttp_client.async_create_clientsession = lambda hass, auto_cleanup=False: types.SimpleNamespace(
        closed=False, detach=lambda: None
    )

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

    event.async_track_time_change = async_track_time_change

    storage = types.ModuleType("homeassistant.helpers.storage")

    class Store:
        def __init__(self, hass, version, key) -> None:
            self.hass = hass
            self.version = version
            self.key = key

        async def async_load(self):
            return {}

        def async_delay_save(self, data_func, delay) -> None:
            data_func()

    storage.Store = Store

    update_coordinator = types.ModuleType("homeassistant.helpers.update_coordinator")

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
            self.data = await self._async_update_data()

        async def async_request_refresh(self) -> None:
            self.refresh_requests += 1

        def async_add_listener(self, listener):
            self.listeners.append(listener)
            return lambda: None

    update_coordinator.DataUpdateCoordinator = DataUpdateCoordinator
    update_coordinator.UpdateFailed = type("UpdateFailed", (Exception,), {})

    util = types.ModuleType("homeassistant.util")
    dt_mod = types.ModuleType("homeassistant.util.dt")
    dt_mod.now = datetime.now
    dt_mod.utcnow = lambda: datetime.now(UTC)
    util.dt = dt_mod

    return {
        "homeassistant": ha,
        "homeassistant.components": components,
        "homeassistant.components.persistent_notification": persistent_notification,
        "homeassistant.config_entries": config_entries,
        "homeassistant.const": const,
        "homeassistant.core": core,
        "homeassistant.exceptions": exceptions,
        "homeassistant.helpers": helpers,
        "homeassistant.helpers.aiohttp_client": aiohttp_client,
        "homeassistant.helpers.event": event,
        "homeassistant.helpers.storage": storage,
        "homeassistant.helpers.update_coordinator": update_coordinator,
        "homeassistant.util": util,
        "homeassistant.util.dt": dt_mod,
    }


def _load_component_init(package_name: str):
    """Load const, api, coordinator and __init__ under an isolated package."""
    package = types.ModuleType(package_name)
    package.__path__ = [str(COMPONENT)]
    sys.modules[package_name] = package

    for module_name, filename in (
        ("const", "const.py"),
        ("api", "api.py"),
        ("coordinator", "coordinator.py"),
    ):
        spec = importlib.util.spec_from_file_location(
            f"{package_name}.{module_name}", COMPONENT / filename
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


class SetupEntryTests(unittest.TestCase):
    """Verify event-loop safety of scheduled callbacks in async_setup_entry."""

    def _run_setup(self, update_mode: str):
        tracked_calls: list[dict[str, object]] = []
        stubs = _build_homeassistant_stubs(tracked_calls)
        package_name = f"stadtbibliothek_init_test_{update_mode}"

        async def _setup():
            init_mod = _load_component_init(package_name)
            api_mod = sys.modules[f"{package_name}.api"]
            empty_account = api_mod.LibraryAccount(
                loans=(),
                fees=Decimal("0.00"),
                fee_items=(),
                reservations=(),
                history=(),
                wishlist=(),
                membership_expiry=None,
            )

            async def fake_get_account(self):
                return empty_account

            create_task_calls: list[object] = []

            class FakeConfigEntries:
                async def async_forward_entry_setups(self, entry, platforms) -> None:
                    self.forwarded = (entry, list(platforms))

            class FakeHass:
                def __init__(self) -> None:
                    self.data: dict[str, object] = {}
                    self.config_entries = FakeConfigEntries()

                def async_create_task(self, coro):
                    create_task_calls.append(coro)
                    raise AssertionError(
                        "hass.async_create_task should not be called by daily timer"
                    )

            class FakeEntry:
                def __init__(self) -> None:
                    self.entry_id = "entry-1"
                    self.data = {"username": "12345", "password": "secret"}
                    self.options = {"update_mode": update_mode}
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
            return result, coordinator, tracked_calls, create_task_calls

        with patch.dict(sys.modules, stubs):
            try:
                return asyncio.run(_setup())
            finally:
                for key in list(sys.modules):
                    if key == package_name or key.startswith(f"{package_name}."):
                        sys.modules.pop(key, None)

    def test_daily_update_uses_event_loop_safe_coroutine(self) -> None:
        result, coordinator, tracked_calls, create_task_calls = self._run_setup("daily")

        self.assertTrue(result)
        self.assertEqual(len(tracked_calls), 1)
        call = tracked_calls[0]
        self.assertEqual((call["hour"], call["minute"], call["second"]), (23, 0, 0))
        action = call["action"]
        self.assertTrue(
            inspect.iscoroutinefunction(action),
            "Daily refresh action must be a coroutine function so Home Assistant "
            "runs it on the event loop instead of in a worker thread.",
        )

        asyncio.run(action(datetime(2026, 12, 13, 23, 0, 0)))

        self.assertEqual(coordinator.refresh_requests, 1)
        self.assertEqual(create_task_calls, [])
        self.assertTrue(
            all(getattr(listener, "_hass_callback", False) for listener in coordinator.listeners)
        )

    def test_hourly_update_does_not_register_daily_timer(self) -> None:
        result, _coordinator, tracked_calls, _create_task_calls = self._run_setup("hourly")

        self.assertTrue(result)
        self.assertEqual(tracked_calls, [])


if __name__ == "__main__":
    unittest.main()
