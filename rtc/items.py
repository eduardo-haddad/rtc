"""Turn raw rtcontrol records into items, then filter and sort them."""

from __future__ import annotations

import posixpath
from dataclasses import dataclass
from urllib.parse import quote

from . import RtcError

ID_LENGTH = 8
MIN_ID_LENGTH = 4


@dataclass(frozen=True)
class Item:
    name: str
    hash: str
    status: str
    message: str
    is_complete: bool
    size: int
    done: float
    uploaded: int
    ratio: float
    created_on: int | None
    added: int | None
    path: str
    save_path: str
    tracker: str
    url: str | None
    is_multi_file: bool
    down: int = 0  # download rate, bytes per second
    seeds: int | None = None  # as reported by the tracker

    @property
    def id(self) -> str:
        """Start of the info hash: short enough to type."""
        return self.hash[:ID_LENGTH]

    @property
    def eta(self) -> int | None:
        """Seconds left at the current rate, or None if that is unknown."""
        if self.is_complete or self.down <= 0:
            return None
        return int(self.size * max(0.0, 100 - self.done) / 100 / self.down)


def _number(value) -> float:
    # rtcontrol sends flags such as is_open as JSON booleans.
    if isinstance(value, bool):
        return float(value)
    try:
        return float(str(value).strip())
    except ValueError:
        return 0.0


def _flag(value) -> bool:
    return _number(value) != 0


def _text(value) -> str:
    return "" if value is None else str(value)


def timestamp(value) -> int | None:
    """Unix seconds from a string or number; None when "0", empty or invalid."""
    seconds = _number(value)
    return int(seconds) if 0 < seconds < 1e11 else None


def status_of(record: dict) -> str:
    if _text(record.get("d_hashing")).strip() not in ("", "0"):
        return "checking"
    if not _flag(record.get("is_open")):
        return "stopped"
    if not _flag(record.get("is_active")):
        return "paused"
    if not _flag(record.get("is_complete")):
        return "downloading"
    return "seeding"


def build_url(hostname: str, userpath: str, path: str, is_multi_file: bool) -> str | None:
    """Web URL for a remote path, or None if the path is not under USERPATH."""
    prefix = userpath.rstrip("/") + "/"
    if not path.startswith(prefix):
        return None
    rest = path[len(prefix):].lstrip("/")
    if not rest:
        return None
    url = hostname.rstrip("/") + "/" + quote(rest, safe="/", errors="replace")
    if is_multi_file and not url.endswith("/"):
        url += "/"
    return url


def make_item(record: dict, hostname: str, userpath: str) -> Item:
    path = _text(record.get("path"))
    multi = _flag(record.get("is_multi_file"))
    if path:
        save_path = posixpath.dirname(path.rstrip("/"))
    else:
        save_path = _text(record.get("directory"))
    return Item(
        name=_text(record.get("name")),
        hash=_text(record.get("hash")),
        status=status_of(record),
        message=_text(record.get("message")).strip(),
        is_complete=_flag(record.get("is_complete")),
        size=int(_number(record.get("size"))),
        done=_number(record.get("done")),
        uploaded=int(_number(record.get("uploaded"))),
        ratio=_number(record.get("ratio")),
        created_on=timestamp(record.get("d_creation_date")),
        added=timestamp(record.get("custom_addtime")),
        path=path,
        save_path=save_path,
        tracker=_text(record.get("alias")),
        url=build_url(hostname, userpath, path, multi),
        is_multi_file=multi,
        down=int(_number(record.get("down"))),
        seeds=record.get("seeds"),
    )


def select(items: list[Item], name: str | None = None, downloading: bool = False,
           ids: list[str] | None = None, errors: bool = False,
           tracker: str | None = None) -> list[Item]:
    """Filter items. Each id is the start of a hash and must match exactly one."""
    if ids:
        wanted = set()
        for value in ids:
            prefix = value.strip().casefold()
            if len(prefix) < MIN_ID_LENGTH:
                raise RtcError(f"ID '{value}' is too short (at least {MIN_ID_LENGTH} characters)")
            found = [i.hash for i in items if i.hash.casefold().startswith(prefix)]
            if not found:
                raise RtcError(f"no item has ID '{value}'")
            if len(found) > 1:
                raise RtcError(f"ID '{value}' matches {len(found)} items; type more characters")
            wanted.add(found[0])
        items = [i for i in items if i.hash in wanted]
    if name is not None:
        needle = name.casefold()
        items = [i for i in items if needle in i.name.casefold()]
    if errors:
        items = [i for i in items if i.message]
    if tracker is not None:
        wanted_tracker = tracker.strip().casefold()
        items = [i for i in items if i.tracker.casefold() == wanted_tracker]
    if downloading:
        items = [i for i in items if not i.is_complete]
    return items


def sort_items(items: list[Item], key: str = "added", ascending: bool = False) -> list[Item]:
    """Sort by "added" time or "size". The default is newest or largest first.

    Items with no value always go last.
    """
    known = [i for i in items if getattr(i, key) is not None]
    unknown = [i for i in items if getattr(i, key) is None]
    known.sort(key=lambda i: getattr(i, key), reverse=not ascending)
    return known + unknown
