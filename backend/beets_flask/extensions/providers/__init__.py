"""Concrete providers.

Each module implements one `ArtSource` and/or `AuthExtension`. This package
holds the hard-coded list of sources; a registry may replace this later.
"""

from .bandcamp import BandcampArtSource
from .discogs import DiscogsArtSource, DiscogsAuth
from .file import FileArtSource
from .musicbrainz import MusicbrainzArtSource
from .plexupdate import PlexAuth
from .spotify import SpotifyArtSource
from .tidal import TidalAuth

# TODO: We should add a proper registry here to simplify this
# Not needed for now but once we add more parts to the extension system
# we should consider a registry to avoid hardcoding the list of providers
# and to remove the import side effect
ART_SOURCES = [
    FileArtSource(),
    SpotifyArtSource(),
    MusicbrainzArtSource(),
    DiscogsArtSource(),
    BandcampArtSource(),
]


type AuthProvider = DiscogsAuth | PlexAuth | TidalAuth

AUTH_EXTENSIONS: list[AuthProvider] = [
    DiscogsAuth(),
    PlexAuth(),
    TidalAuth(),
]

__all__ = [
    "ART_SOURCES",
    "AUTH_EXTENSIONS",
    "AuthProvider",
]
