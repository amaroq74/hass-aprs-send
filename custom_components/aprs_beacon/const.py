"""Constants for the APRS Beacon integration."""

DOMAIN = "aprs_beacon"

CONF_CALLSIGN = "callsign"
CONF_TOCALL = "tocall"
CONF_COMMENT = "comment"
CONF_IS_HOST = "aprs_is_host"
CONF_IS_PORT = "aprs_is_port"
CONF_AGW_HOST = "agwpe_host"
CONF_AGW_PORT = "agwpe_port"
CONF_RADIO_PORT = "radio_port"
CONF_PATH = "path"
CONF_INTERVAL = "interval"  # seconds
CONF_RF_MODE = "rf_mode"
CONF_RF_PERIOD = "rf_period"  # seconds
CONF_RF_COUNT = "rf_count"

RF_MODE_PERIOD = "period"
RF_MODE_COUNT = "count"

FIELDS = (
    "wind_direction",
    "wind_speed",
    "wind_gust",
    "temperature",
    "rain_hour",
    "rain_24h",
    "rain_midnight",
    "humidity",
    "pressure",
)

DEFAULT_TOCALL = "APZHAB"
DEFAULT_IS_HOST = "rotate.aprs.net"
DEFAULT_IS_PORT = 14580
DEFAULT_AGW_PORT = 8000
DEFAULT_RADIO_PORT = 0
DEFAULT_PATH = "WIDE1-1,WIDE2-1"
DEFAULT_INTERVAL = 300
MIN_INTERVAL = 300
MAX_INTERVAL = 3600
DEFAULT_RF_MODE = RF_MODE_PERIOD
DEFAULT_RF_PERIOD = 1200
DEFAULT_RF_COUNT = 4
MIN_RF_PERIOD = 600
MAX_LOGIN_REJECTIONS = 3
