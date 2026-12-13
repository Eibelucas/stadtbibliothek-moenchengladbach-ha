"""Constants for the Stadtbibliothek Mönchengladbach integration."""

from datetime import timedelta

DOMAIN = "stadtbibliothek_moenchengladbach"
BASE_URL = "https://moenchengladbach.arena.axiell.de"
AGENCY_NAME = "ADEMGLADBACH"
ARENA_MEMBER_ID = "496566166"

CONF_UPDATE_MODE = "update_mode"
CONF_UPDATE_INTERVAL_HOURS = "update_interval_hours"
CONF_DAILY_UPDATE_TIME = "daily_update_time"
CONF_REMINDER_DAYS = "reminder_days"
CONF_EXCLUDED_BRANCHES = "excluded_branches"
CONF_DEFAULT_PICKUP_BRANCH = "default_pickup_branch"
CONF_NOTIFY_SERVICE = "notify_service"
CONF_AUTO_RENEW = "auto_renew"
CONF_AUTO_RENEW_DAYS = "auto_renew_days"
CONF_WATCHLIST_QUERIES = "watchlist_queries"
CONF_DEMO_MODE = "demo_mode"

UPDATE_HOURLY = "hourly"
UPDATE_INTERVAL = "interval"
UPDATE_DAILY = "daily"

DEFAULT_UPDATE_MODE = UPDATE_HOURLY
DEFAULT_UPDATE_INTERVAL_HOURS = 1
DEFAULT_DAILY_UPDATE_TIME = "23:00"
DEFAULT_REMINDER_DAYS = 3
DEFAULT_AUTO_RENEW = False
DEFAULT_AUTO_RENEW_DAYS = 1
DEFAULT_DEMO_MODE = False
DEFAULT_PICKUP_BRANCH = "Zentralbibliothek Carl Brandts Haus"

HOURLY_INTERVAL = timedelta(hours=1)
DAILY_UPDATE_HOUR = 23
MAX_WISHLIST_DETAIL_REQUESTS = 5
MAX_SEARCH_HOLDINGS_ENRICH = 5
MAX_WATCHLIST_QUERIES = 5

EVENT_LOAN_DUE = f"{DOMAIN}_loan_due"
EVENT_WISHLIST_AVAILABLE = f"{DOMAIN}_wishlist_available"
EVENT_RESERVATION_READY = f"{DOMAIN}_reservation_ready"
EVENT_FEE_CHANGED = f"{DOMAIN}_fee_changed"
EVENT_WATCHLIST_NEW_ITEM = f"{DOMAIN}_watchlist_new_item"

FRONTEND_SCRIPT_URL = f"/{DOMAIN}/stadtbibliothek-moenchengladbach-card.js"
FRONTEND_CARD_VERSION = "0.4.2"

DEFAULT_REQUEST_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "de-DE,de;q=0.9,en;q=0.8",
}

LIBRARY_BRANCHES = [
    "Zentralbibliothek Carl Brandts Haus",
    "Stadtteilbibliothek Rheydt",
    "Schul- und Stadtteilbibliothek Rheindahlen",
    "Schul- und Stadtteilbibliothek Giesenkirchen",
]
LIBRARY_BRANCH_MARKERS = {
    "Zentralbibliothek Carl Brandts Haus": (
        "zentralbibliothek",
        "carl brandts haus",
        "cbh",
        "hauptstelle",
    ),
    "Stadtteilbibliothek Rheydt": ("rheydt",),
    "Schul- und Stadtteilbibliothek Rheindahlen": ("rheindahlen",),
    "Schul- und Stadtteilbibliothek Giesenkirchen": ("giesenkirchen",),
}

PLATFORMS = ["binary_sensor", "button", "calendar", "sensor", "switch", "todo"]
