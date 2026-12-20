"""Config flow placeholder; the real flow arrives in a later task."""

from homeassistant.config_entries import ConfigFlow

from .const import DOMAIN


class AprsBeaconConfigFlow(ConfigFlow, domain=DOMAIN):
    """Placeholder so the integration can load."""

    VERSION = 1
