from .logger import log

# ------------------------------------------------------------------------------------ #
#                                         Misc                                         #
# ------------------------------------------------------------------------------------ #

# audio formats supported by beets
# https://github.com/beetbox/beets/discussions/3964
AUDIO_EXTENSIONS = (
    "mp3",
    "aac",
    "alac",
    "ogg",
    "opus",
    "flac",
    "ape",
    "wv",
    "mpc",
    "asf",
    "aiff",
    "dsf",
    "m4a",
)


# -------------------------------- Deprecation ------------------------------- #


def deprecation_warning(msg: str, alt_text: str | None = None):
    """Raises a deprecation warning in the logs."""

    msg = msg + " is deprecated and will not be supported from the v2.0.0 release."
    if alt_text:
        msg += " " + alt_text
    log.warning(msg)
