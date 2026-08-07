"""Constants for the Stadtbibliothek Mönchengladbach integration."""

from datetime import timedelta

DOMAIN = "stadtbibliothek_moenchengladbach"
BASE_URL = "https://moenchengladbach.arena.axiell.de"

CONF_UPDATE_MODE = "update_mode"
CONF_REMINDER_DAYS = "reminder_days"
UPDATE_HOURLY = "hourly"
UPDATE_DAILY = "daily"
DEFAULT_UPDATE_MODE = UPDATE_HOURLY
DEFAULT_REMINDER_DAYS = 3
HOURLY_INTERVAL = timedelta(hours=1)
DAILY_UPDATE_HOUR = 23

PLATFORMS = ["button", "sensor"]
