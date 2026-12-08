"""Constants of the native, local Gesundheitsakte bridge."""

DOMAIN = "gesundheitsakte"
CONF_BASE_URL = "base_url"
CONF_TOKEN = "token"
CONF_PERSON_ID = "person_id"
CONF_PERSON_LABEL = "person_label"
CONF_ALLOW_HTTP = "allow_http"
CONF_CATEGORIES = "categories"
CONF_SCAN_INTERVAL = "scan_interval"
CONF_CAPABILITIES = "capabilities"
CONF_PANEL = "panel"
CONF_PANEL_URL = "panel_url"
# Further browser addresses of the panel (e.g. plain HTTP at home); the browser picks the one that fits.
CONF_PANEL_URLS = "panel_urls"
MAX_PANEL_URLS = 5

# Sidebar panel: the whole app in a frame, logged in through one-time links (scope ha.login).
LOGIN_SCOPE = "ha.login"
PANEL_PATH = "gesundheitsakte"
PANEL_ELEMENT = "gesundheitsakte-panel"
PANEL_STATIC = "/gesundheitsakte_static"

DEFAULT_SCAN_INTERVAL = 300
MIN_SCAN_INTERVAL = 30
MAX_SCAN_INTERVAL = 3600

CATEGORY_SCOPES = {
    "vitals": "ha.vitals",
    "labs": "ha.labs",
    "reminders": "ha.reminders",
    "records": "ha.records",
    "journal": "ha.journal",
}

QUESTION_MODULES = (
    "vitals",
    "labs",
    "journal",
    "reminders",
    "allergies",
    "checkups",
    "conditions",
    "ecg",
    "emergency",
    "imaging",
    "immunizations",
    "medications",
    "pharmacy",
    "procedures",
    "profile",
    "notes",
    "documents",
    "episodes",
    "trends",
    "timeline",
)
JOURNAL_KINDS = (
    "sport",
    "sleep",
    "stress",
    "coffee",
    "meal",
    "illness",
    "observation",
    "other",
)

API_ROOT = "/api/v1/home_assistant"
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
API_TIMEOUT = 30
AI_TIMEOUT = 300
