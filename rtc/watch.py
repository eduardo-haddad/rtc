"""The live view behind "rtc -w": refresh in place until Ctrl+C."""

from __future__ import annotations

import time
from datetime import datetime
from typing import Callable

from rich.console import Console, Group
from rich.live import Live
from rich.text import Text

from . import RtcError
from .items import Item
from .output import build_watch_table, clean

# How far the server's clock may be behind this one.
CLOCK_SLACK = 60


class Tracker:
    """Choose which items to show on each refresh.

    Incomplete items, plus any that finished while being watched, plus any
    added since "added_since" (so a torrent that was just uploaded is not missed
    if it completes before the next refresh).
    """

    def __init__(self, added_since: float | None = None):
        self.added_since = None if added_since is None else added_since - CLOCK_SLACK
        self.seen: set[str] = set()

    def pick(self, items: list[Item]) -> list[Item]:
        shown = []
        for item in items:
            new = self.added_since is not None and (item.added or 0) >= self.added_since
            if new or not item.is_complete or item.hash in self.seen:
                self.seen.add(item.hash)
                shown.append(item)
        return shown


def view(items: list[Item], width: int, interval: int, updated: str, error: str,
         empty: str = "No matching items."):
    # The status lines come first, so a long list cannot push them off screen.
    parts = [Text(f"Updated {updated}, every {interval}s. Items: {len(items)}. Ctrl+C to quit.",
                  style="dim")]
    if error:
        parts.append(Text(f"Refresh failed, showing the last results: {clean(error)}",
                          style="red"))
    parts.append(build_watch_table(items, width) if items else Text(empty))
    # Ctrl+C echoes "^C"; an empty last line stops that from shifting the redraw.
    parts.append(Text(""))
    return Group(*parts)


def watch(fetch: Callable[[], list[Item]], interval: int, console: Console | None = None,
          sleep: Callable[[float], None] = time.sleep,
          empty: str = "No matching items.") -> None:
    """Call fetch() every "interval" seconds and redraw, until Ctrl+C.

    A failure on the first call is raised. Later failures keep the last results.
    """
    console = console or Console()
    items = fetch()
    updated = datetime.now().strftime("%H:%M:%S")
    error = ""
    with Live(console=console, auto_refresh=False, vertical_overflow="ellipsis") as live:
        try:
            while True:
                live.update(view(items, console.width, interval, updated, error, empty),
                            refresh=True)
                sleep(interval)
                try:
                    items = fetch()
                except RtcError as exc:
                    error = str(exc)
                else:
                    updated = datetime.now().strftime("%H:%M:%S")
                    error = ""
        except KeyboardInterrupt:
            pass
