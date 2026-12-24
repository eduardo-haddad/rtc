"""Remove items from rtorrent, optionally with their data files."""

from __future__ import annotations

import sys

from . import RtcError, remote
from .config import Config
from .items import Item
from .output import clean, format_size


def overlaps(one: str, other: str) -> bool:
    """True if the paths are the same or one is inside the other."""
    if not one or not other:
        return False
    one, other = one.rstrip("/") + "/", other.rstrip("/") + "/"
    return one.startswith(other) or other.startswith(one)


def show(items: list[Item], others: list[Item], data: bool) -> None:
    """Print what is about to happen."""
    total = format_size(sum(i.size for i in items))
    what = "and DELETE their data files" if data else "and keep their data on disk"
    print(f"Remove from rtorrent {what}: {len(items)} item(s), {total}", file=sys.stderr)
    for item in items:
        print(f"  {item.id}  {clean(item.name)}  ({format_size(item.size)}, {item.status})",
              file=sys.stderr)
        if item.message:
            print(f"            {clean(item.message)}", file=sys.stderr)
        if not data:
            continue
        print(f"            {clean(item.path)}", file=sys.stderr)
        for other in others:
            if overlaps(item.path, other.path):
                print(f"            WARNING: may share files with {other.id} "
                      f"{clean(other.name)}, which you are keeping", file=sys.stderr)


def confirm(data: bool) -> bool:
    if not sys.stdin.isatty():
        print("rtc: use --yes to delete without a terminal", file=sys.stderr)
        return False
    warning = "This cannot be undone. " if data else ""
    print(f"{warning}Continue? [y/N] ", end="", file=sys.stderr, flush=True)
    return sys.stdin.readline().strip().lower() in ("y", "yes")


def delete_items(config: Config, items: list[Item], everything: list[Item], data: bool,
                 assume_yes: bool, options: tuple = ()) -> int:
    """Remove the items after asking; return the exit code."""
    if not items:
        print("No matching items.", file=sys.stderr)
        return 1
    chosen = {i.hash for i in items}
    show(items, [i for i in everything if i.hash not in chosen], data)
    if not assume_yes and not confirm(data):
        print("Nothing was deleted.", file=sys.stderr)
        return 1

    errors = {}
    for item in items:
        try:
            remote.remove(config.ssh_host, config.rtcontrol, item.hash, data, options)
        except RtcError as exc:
            errors[item.hash] = str(exc)

    # rtcontrol can exit 0 without removing anything, so look again.
    left = {r.get("hash") for r in remote.query(config.ssh_host, config.rtcontrol, options)}
    failed = 0
    for item in items:
        if item.hash in left:
            failed += 1
            reason = errors.get(item.hash, "still listed by rtorrent")
            print(f"rtc: {clean(item.name)}: {reason}", file=sys.stderr)
        else:
            done = "Removed, with its data:" if data else "Removed (data kept):"
            print(f"{done} {clean(item.name)}")
    return 1 if failed else 0
