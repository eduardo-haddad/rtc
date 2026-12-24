"""Download completed items from the seedbox web server with HTTP basic auth."""

from __future__ import annotations

import base64
import http.client
import sys
import urllib.error
import urllib.request
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

from rich.console import Console
from rich.progress import (BarColumn, DownloadColumn, Progress, TextColumn,
                           TimeRemainingColumn, TransferSpeedColumn)

from . import RtcError, remote
from .config import Config
from .items import Item, build_url
from .output import clean, format_size

CHUNK = 1024 * 1024


def local_path(dest: Path, root_name: str, relative: str) -> Path:
    """Where a remote file goes. Refuses names that would leave dest."""
    parts = [root_name, *PurePosixPath(relative).parts]
    if any(p in ("", ".", "..") or "/" in p for p in parts):
        raise RtcError("unsafe file name on the server")
    return dest.joinpath(*parts)


def fetch_file(url: str, target: Path, size: int, auth: str, advance) -> None:
    """Download to target.part, resuming if it exists, then rename."""
    if target.exists():
        if target.stat().st_size == size:
            advance(size)
            return
        raise RtcError(f"{target} already exists with a different size")

    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    offset = part.stat().st_size if part.exists() else 0
    if offset > size:
        offset = 0

    if offset < size or size == 0:
        request = urllib.request.Request(url)
        # "unredirected" means the password is never passed on to a redirect.
        request.add_unredirected_header("Authorization", auth)
        if offset:
            request.add_header("Range", f"bytes={offset}-")
        with urllib.request.urlopen(request, timeout=60) as response:
            if response.status != 206:
                offset = 0
            advance(offset)
            with open(part, "ab" if offset else "wb") as handle:
                while chunk := response.read(CHUNK):
                    handle.write(chunk)
                    advance(len(chunk))
    else:
        advance(offset)

    if part.stat().st_size != size:
        raise RtcError(f"incomplete download of {target.name}; run again to resume")
    part.replace(target)


def download_item(config: Config, item: Item, dest: Path, progress: Progress) -> None:
    if not item.is_complete:
        raise RtcError("not complete on the server yet")
    if item.url is None:
        raise RtcError("has no web URL (path is empty or outside USERPATH)")

    files = remote.list_files(config.ssh_host, item.path)
    if not files:
        raise RtcError("no files found on the server")

    token = base64.b64encode(f"{config.http_user}:{config.http_pswd}".encode()).decode()
    root_name = PurePosixPath(item.path).name
    task = progress.add_task(clean(item.name), total=sum(size for _, size in files))

    for relative, size in files:
        remote_path = f"{item.path.rstrip('/')}/{relative}" if relative else item.path
        url = build_url(config.hostname, config.userpath, remote_path, False)
        target = local_path(dest, root_name, relative)
        try:
            fetch_file(url, target, size, f"Basic {token}",
                       lambda n: progress.advance(task, n))
        except urllib.error.HTTPError as exc:
            if exc.code == 401:
                raise RtcError("web login rejected; check HTTP_USER and HTTP_PSWD") from None
            raise RtcError(f"HTTP {exc.code} for {target.name}") from None
        except (OSError, http.client.HTTPException) as exc:
            raise RtcError(f"download of {target.name} failed: {exc}") from None


def confirm(items: list[Item]) -> bool:
    total = format_size(sum(i.size for i in items))
    print(f"{len(items)} items match ({total}):", file=sys.stderr)
    for item in items:
        print(f"  {clean(item.name)}  ({format_size(item.size)})", file=sys.stderr)
    if not sys.stdin.isatty():
        print("rtc: use --yes to download more than one item", file=sys.stderr)
        return False
    print("Download all of them? [y/N] ", end="", file=sys.stderr, flush=True)
    return sys.stdin.readline().strip().lower() in ("y", "yes")


def download_items(config: Config, items: list[Item], dest: Path, assume_yes: bool) -> int:
    """Download every item; return the exit code."""
    if not config.http_user or not config.http_pswd:
        raise RtcError("Set HTTP_USER and HTTP_PSWD in .env to download")
    if urlsplit(config.hostname).scheme != "https":
        raise RtcError("HOSTNAME must use https, so the password is not sent in clear text")
    if not items:
        print("No matching items.", file=sys.stderr)
        return 1
    if len(items) > 1 and not assume_yes and not confirm(items):
        return 1

    failed = 0
    console = Console(stderr=True)
    columns = (
        TextColumn("{task.description}", markup=False),
        BarColumn(), DownloadColumn(binary_units=True),
        TransferSpeedColumn(), TimeRemainingColumn(),
    )
    with Progress(*columns, console=console) as progress:
        for item in items:
            try:
                download_item(config, item, dest, progress)
            except RtcError as exc:
                failed += 1
                console.print(f"rtc: {clean(item.name)}: {exc}", markup=False,
                              soft_wrap=True)
            else:
                console.print(f"Saved {clean(item.name)} to {dest}", markup=False,
                              soft_wrap=True)
    return 1 if failed else 0
