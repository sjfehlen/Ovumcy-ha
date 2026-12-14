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

# How often the change feed is asked what changed (a tiny read).
CHANGES_INTERVAL_SECONDS = 60

# The projected calendar the panel draws: a month back, half a year ahead
# (HearthCycle answers at most 366 days).
PREDICTION_DAYS_BACK = 35
PREDICTION_DAYS_AHEAD = 185

# Mood is a 1-5 scale in HearthCycle; 0 means unset.
MOOD_MIN, MOOD_MAX = 1, 5
CYCLE_FACTORS = ("stress", "illness", "travel", "sleep_disruption", "medication_change")
CERVICAL_MUCUS = ("none", "dry", "moist", "creamy", "eggwhite")
SEX_ACTIVITY = ("none", "protected", "unprotected")
PREGNANCY_TEST = ("none", "negative", "positive")

# Stored in entry.data: the webhook id HearthCycle posts change notices to.
CONF_WEBHOOK_ID = "webhook_id"
