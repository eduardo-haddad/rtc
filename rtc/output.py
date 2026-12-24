"""The table, pretty and json output formats."""

from __future__ import annotations

import json
import math
import shutil
import sys
from datetime import datetime

from rich import box
from rich.console import Console
from rich.table import Table
from rich.text import Text

from .items import Item

GB = 1024**3
MB = 1024**2

STATUS_STYLES = {
    "seeding": "green",
    "downloading": "cyan",
    "checking": "magenta",
    "paused": "yellow",
    "stopped": "red",
}


def clean(text: str) -> str:
    """Remove control characters so torrent data cannot drive the terminal."""
    return "".join(c if c.isprintable() else " " for c in text)


def format_size(size: int) -> str:
    if size < GB:
        return f"{size / MB:.1f} MB"
    return f"{size / GB:.2f} GB"


def format_done(done: float) -> str:
    # Round down, so 99.99 is not shown as 100.
    value = math.floor(done * 10) / 10
    return f"{value:.0f}%" if value == int(value) else f"{value:.1f}%"


def format_time(seconds: int | None) -> str:
    if seconds is None:
        return "-"
    return datetime.fromtimestamp(seconds).strftime("%Y-%m-%d %H:%M:%S")


def format_seeds(seeds: int | None) -> str:
    return "-" if seeds is None else str(seeds)


def to_json(items: list[Item]) -> str:
    keys = (
        "name", "hash", "status", "message", "size", "done", "uploaded", "ratio", "seeds",
        "created_on", "added", "save_path", "tracker", "url",
    )
    return json.dumps([{k: getattr(i, k) for k in keys} for i in items], indent=2)


def to_pretty(items: list[Item]) -> str:
    blocks = []
    for item in items:
        rows = [("id", item.id), ("name", item.name), ("status", item.status)]
        if item.message:
            rows.append(("warning", item.message))
        rows += [
            ("size", format_size(item.size)),
            ("done", format_done(item.done)),
            ("uploaded", format_size(item.uploaded)),
            ("seeds", format_seeds(item.seeds)),
            ("created on", format_time(item.created_on)),
            ("added", format_time(item.added)),
            ("save path", item.save_path or "-"),
            ("tracker", item.tracker or "-"),
            ("url", item.url or "-"),
        ]
        blocks.append("\n".join(f"{label:<11} {clean(value)}" for label, value in rows))
    return "\n\n".join(blocks)


def format_speed(rate: int) -> str:
    if rate <= 0:
        return "-"
    if rate < MB:
        return f"{rate / 1024:.0f} KB/s"
    return f"{rate / MB:.1f} MB/s"


def format_eta(seconds: int | None) -> str:
    if seconds is None:
        return "-"
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    days, hours = divmod(hours, 24)
    if days:
        return f"{days}d {hours}h"
    if hours:
        return f"{hours}h {minutes:02d}m"
    if minutes:
        return f"{minutes}m {seconds:02d}s"
    return f"{seconds}s"


def name_cell(item: Item) -> Text:
    """The name, linked to its URL, with any tracker message underneath."""
    # Text objects, so "[...]" in a name is not read as rich markup.
    name = Text()
    name.append(clean(item.name), style=f"link {item.url}" if item.url else "")
    if item.message:
        # Indented, so it does not look like a row of its own.
        name.append("\n  └ " + clean(item.message), style="yellow")
    return name


def build_watch_table(items: list[Item], width: int) -> Table:
    """The columns that matter while a transfer is running."""
    show_size = width >= 90
    table = Table(box=box.SIMPLE_HEAD, expand=True, pad_edge=False)
    table.add_column("ID", no_wrap=True)
    table.add_column("Name", ratio=1, min_width=16, no_wrap=True, overflow="ellipsis")
    table.add_column("Status", no_wrap=True)
    if show_size:
        table.add_column("Size", justify="right", no_wrap=True)
    for heading in ("Done", "Speed", "ETA"):
        table.add_column(heading, justify="right", no_wrap=True)
    for item in items:
        row = [item.id, name_cell(item),
               Text(item.status, style=STATUS_STYLES.get(item.status, ""))]
        if show_size:
            row.append(format_size(item.size))
        downloading = item.status == "downloading"
        row += [format_done(item.done),
                format_speed(item.down) if downloading else "-",
                format_eta(item.eta) if downloading else "-"]
        table.add_row(*row)
    return table


def build_table(items: list[Item], width: int, sort_key: str = "added") -> Table:
    """A table that fits the width: names are cut short and extra columns drop."""
    show_tracker = width >= 115
    show_uploaded = width >= 95
    show_seeds = width >= 90
    # The column being sorted on stays visible; "Done" makes room for it.
    show_size = width >= 85 or sort_key == "size"
    show_done = width >= 85 or sort_key != "size"

    table = Table(box=box.SIMPLE_HEAD, expand=True, pad_edge=False)
    table.add_column("ID", no_wrap=True)
    table.add_column("Name", ratio=1, min_width=20, no_wrap=True, overflow="ellipsis")
    table.add_column("Status", no_wrap=True)
    if show_size:
        table.add_column("Size", justify="right", no_wrap=True)
    if show_done:
        table.add_column("Done", justify="right", no_wrap=True)
    if show_uploaded:
        table.add_column("Uploaded", justify="right", no_wrap=True)
    if show_seeds:
        table.add_column("Seeds", justify="right", no_wrap=True)
    table.add_column("Added", no_wrap=True)
    if show_tracker:
        table.add_column("Tracker", max_width=20, no_wrap=True, overflow="ellipsis")

    for item in items:
        row = [item.id, name_cell(item), Text(item.status, style=STATUS_STYLES.get(item.status, ""))]
        if show_size:
            row.append(format_size(item.size))
        if show_done:
            row.append(format_done(item.done))
        if show_uploaded:
            row.append(format_size(item.uploaded))
        if show_seeds:
            row.append(format_seeds(item.seeds))
        row.append(format_time(item.added))
        if show_tracker:
            row.append(Text(clean(item.tracker)))
        table.add_row(*row)
    return table


def render_trackers(items: list[Item], fmt: str) -> None:
    """The unique tracker names of the items, in alphabetical order."""
    names = sorted({i.tracker for i in items if i.tracker}, key=str.casefold)
    if fmt == "json":
        print(json.dumps(names, indent=2))
    elif not names:
        print("No trackers.", file=sys.stderr)
    elif fmt == "pretty":
        print("\n".join(clean(n) for n in names))
    else:
        table = Table(box=box.SIMPLE_HEAD, pad_edge=False)
        table.add_column("Tracker")
        for name in names:
            table.add_row(Text(clean(name)))
        Console().print(table)


def render(items: list[Item], fmt: str, sort_key: str = "added") -> None:
    if fmt == "json":
        print(to_json(items))
        return
    if not items:
        print("No matching items.", file=sys.stderr)
        return
    if fmt == "pretty":
        print(to_pretty(items))
        return
    width = shutil.get_terminal_size((120, 24)).columns
    Console(width=width).print(build_table(items, width, sort_key))
