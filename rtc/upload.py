"""Send local .torrent files and http(s) URLs to the watch folder."""

from __future__ import annotations

import http.client
import re
import sys
import tempfile
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from urllib.parse import urlsplit

from . import RtcError, remote

MAX_TORRENT_BYTES = 20 * 1024 * 1024


def is_url(source: str) -> bool:
    return source.lower().startswith(("http://", "https://"))


def describe(source: str, number: int) -> str:
    """A label that is safe to print. URLs can contain passkeys."""
    if "://" not in source:
        return source
    try:
        host = urlsplit(source).hostname
    except ValueError:
        host = None
    return f"URL #{number} ({host or 'unknown host'})"


def safe_name(stem: str) -> str:
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._-")[:60]
    return f"{stem or 'torrent'}-{uuid.uuid4().hex[:8]}.torrent"


def fetch(url: str) -> bytes:
    # Error messages here must never include the URL or the exception text.
    try:
        request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (rtc)"})
        with urllib.request.urlopen(request, timeout=60) as response:
            data = response.read(MAX_TORRENT_BYTES + 1)
    except urllib.error.HTTPError as exc:
        raise RtcError(f"download failed: HTTP {exc.code}") from None
    except (OSError, ValueError, http.client.HTTPException) as exc:
        raise RtcError(f"download failed ({type(exc).__name__})") from None
    return data


def read_source(source: str) -> bytes:
    if is_url(source):
        data = fetch(source)
    elif "://" in source:
        raise RtcError("only http and https URLs are supported")
    else:
        try:
            with open(Path(source).expanduser(), "rb") as handle:
                data = handle.read(MAX_TORRENT_BYTES + 1)
        except OSError as exc:
            raise RtcError(f"cannot read file: {exc.strerror}") from None
    if len(data) > MAX_TORRENT_BYTES:
        raise RtcError("too large to be a torrent file")
    if not data.startswith(b"d"):
        raise RtcError("not a torrent file (maybe an HTML error or login page)")
    return data


def add_torrents(runner: remote.Runner, watch_dir: str, sources: list[str]) -> int:
    """Upload each source; return the number that failed."""
    failed = 0
    with tempfile.TemporaryDirectory(prefix="rtc-") as tmp:
        for number, source in enumerate(sources, 1):
            label = describe(source, number)
            try:
                data = read_source(source)
                # A URL's file name may hold a passkey, so it is never reused.
                name = safe_name("url" if is_url(source) else Path(source).stem)
                local = Path(tmp) / name
                local.write_bytes(data)
                remote.upload(runner, watch_dir, local, name)
            except RtcError as exc:
                failed += 1
                print(f"rtc: {label}: {exc}", file=sys.stderr)
            else:
                print(f"Added {label} as {name}")
    return failed
