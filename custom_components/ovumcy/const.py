"""Constants for the Ovumcy integration."""

DOMAIN = "ovumcy"

CONF_BASE_URL = "base_url"
CONF_API_KEY = "api_key"
CONF_IP_OVERRIDE = "ip_override"

# Options
CONF_ADMIN_ONLY = "admin_only"
DEFAULT_ADMIN_ONLY = True

DEFAULT_SCAN_INTERVAL_MINUTES = 60

# How far back the panel's calendar and insights look.
HISTORY_DAYS = 730

FLOWS = ("spotting", "light", "medium", "heavy")

# Every Ovumcy API key starts with this fixed, non-secret prefix.
API_KEY_PREFIX = "ovk_"
