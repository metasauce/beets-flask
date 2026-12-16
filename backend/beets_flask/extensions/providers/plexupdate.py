"""Auth provider for beets' Plex plugin (plexupdate)."""

from typing import ClassVar
from urllib.parse import urlencode

from beets import plugins as beets_plugins

# Optional beets plugin; ``plex_plugin`` catches the ImportError on access.
lazy from beetsplug.plexupdate import PlexUpdate

from beets_flask.logger import log

from .. import AuthExtension, PinData

# Plex.tv endpoints used by the PIN flow, mirroring beetsplug.plexupdate.
PLEX_API = "https://plex.tv/api/v2"
PLEX_AUTH_URL = "https://app.plex.tv/auth#?"


class PlexAuth(AuthExtension[PinData]):
    """Authenticate with Plex through beets' plexupdate plugin.

    Reuses the plugin's session to run Plex' PIN flow: create a pin, send the
    user to plex.tv, and poll the pin until plex.tv returns the account token.
    """

    name: ClassVar[str] = "plex"
    flow_state_type = PinData

    @classmethod
    def is_enabled(cls) -> bool:
        return cls.plex_plugin() is not None

    @classmethod
    def plex_plugin(cls) -> PlexUpdate | None:
        """Return beets' loaded Plex plugin, if enabled."""
        try:
            plugin_class = PlexUpdate
        except ImportError as err:
            log.debug("Plex plugin is unavailable: %s", err)
            return None

        return next(
            (
                plugin
                for plugin in beets_plugins.find_plugins()
                if isinstance(plugin, plugin_class)
            ),
            None,
        )

    def is_authenticated(self) -> bool:
        """Check if the user is authenticated with Plex."""
        plugin = self.plex_plugin()
        if plugin is None:
            return False

        return bool(plugin.api.session.token)

    def start_authentication(self) -> tuple[PinData, str]:
        """Create a Plex pin and return its id plus the login URL."""
        plugin = self.plex_plugin()
        if plugin is None:
            raise RuntimeError("The Plex plugin is not enabled.")

        session = plugin.api.session
        try:
            pin = session.create_pin()
            auth_url = PLEX_AUTH_URL + urlencode(
                {
                    "clientID": session.client_id,
                    "code": pin["code"],
                    "context[device][product]": "beets",
                }
            )
        except Exception as err:
            raise RuntimeError(f"Plex authentication failed: {err}") from err
        return PinData(pin_id=pin["id"]), auth_url

    def complete_authentication(
        self, flow_state: PinData, redirect_url: str | None = None
    ) -> bool:
        """Poll the Plex pin once; return False until the user grants access."""
        plugin = self.plex_plugin()
        if plugin is None:
            raise RuntimeError("The Plex plugin is not enabled.")

        session = plugin.api.session
        try:
            data = session.request("get", f"{PLEX_API}/pins/{flow_state.pin_id}").json()
        except Exception as err:
            raise RuntimeError(f"Plex authentication failed: {err}") from err

        token = data.get("authToken")
        if not token:
            return False

        session.save_token({"X-Plex-Token": token})
        return True
