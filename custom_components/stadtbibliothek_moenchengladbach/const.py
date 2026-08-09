"""Constants for the Stadtbibliothek Mönchengladbach integration."""

from datetime import timedelta

DOMAIN = "stadtbibliothek_moenchengladbach"
BASE_URL = "https://moenchengladbach.arena.axiell.de"

CONF_UPDATE_MODE = "update_mode"
CONF_REMINDER_DAYS = "reminder_days"
CONF_EXCLUDED_BRANCHES = "excluded_branches"
UPDATE_HOURLY = "hourly"
UPDATE_DAILY = "daily"
DEFAULT_UPDATE_MODE = UPDATE_HOURLY
DEFAULT_REMINDER_DAYS = 3
HOURLY_INTERVAL = timedelta(hours=1)
DAILY_UPDATE_HOUR = 23
MAX_WISHLIST_DETAIL_REQUESTS = 5

LIBRARY_BRANCHES = [
    "Zentralbibliothek Carl Brandts Haus",
    "Stadtteilbibliothek Rheydt",
    "Schul- und Stadtteilbibliothek Rheindahlen",
    "Schul- und Stadtteilbibliothek Giesenkirchen",
]
LIBRARY_BRANCH_MARKERS = {
    "Zentralbibliothek Carl Brandts Haus": ("zentralbibliothek", "carl brandts haus"),
    "Stadtteilbibliothek Rheydt": ("rheydt",),
    "Schul- und Stadtteilbibliothek Rheindahlen": ("rheindahlen",),
    "Schul- und Stadtteilbibliothek Giesenkirchen": ("giesenkirchen",),
}

PLATFORMS = ["button", "sensor"]
