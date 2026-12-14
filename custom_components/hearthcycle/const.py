"""Constants for the HearthCycle integration."""

DOMAIN = "hearthcycle"

CONF_BASE_URL = "base_url"
CONF_API_KEY = "api_key"
CONF_IP_OVERRIDE = "ip_override"

# Options: the person entities who can see this account in the panel.
# Empty means Home Assistant admins only.
CONF_PEOPLE = "people"

DEFAULT_SCAN_INTERVAL_MINUTES = 60

# How far back the panel's calendar and insights look.
HISTORY_DAYS = 730

FLOWS = ("spotting", "light", "medium", "heavy")

# Every HearthCycle API key starts with this fixed, non-secret prefix.
API_KEY_PREFIX = "ovk_"
