"""rtc: manage rtorrent on a remote seedbox over SSH."""

__version__ = "0.1.0"


class RtcError(Exception):
    """An error with a message that is safe to show to the user."""
