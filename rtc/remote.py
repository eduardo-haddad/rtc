"""Everything that runs on the seedbox.

Each function takes a runner (see runner.py), which decides whether the command
goes over SSH or runs on this machine. Nothing the user types on the command line
is ever put into one of these commands.
"""

from __future__ import annotations

import json
import posixpath
import re
import shlex
import subprocess
from pathlib import Path
from typing import Union

from . import RtcError
from .runner import LocalRunner, SSHRunner

# "tracker" is left out on purpose: tracker URLs can contain a private passkey.
QUERY_FIELDS = (
    "name,hash,is_open,is_active,is_complete,d_hashing,message,size,done,uploaded,"
    "ratio,d_creation_date,custom_addtime,directory,path,alias,down,is_multi_file"
)
NO_MATCH_EXIT = 44

Runner = Union[SSHRunner, LocalRunner]

# rtcontrol has no seed count, so it comes from a second command in the same
# call. Only hashes and numbers are asked for, never tracker URLs.
SEEDS_MARKER = "##rtc-seeds"
SEEDS_CALL = (
    "d.multicall2 '' main d.hash= "
    """'cat="$t.multicall=d.hash=,t.scrape_complete=,cat={#}"'"""
)
SEEDS_ROW = re.compile(r"^\['([0-9A-Fa-f]{40})', '([0-9#]*)'\]$", re.MULTILINE)


def _failure(what: str, result: subprocess.CompletedProcess) -> RtcError:
    detail = result.stderr.strip() or "no error message"
    return RtcError(f"{what} failed (exit {result.returncode}): {detail}")


def query_command(rtcontrol: str) -> str:
    rtxmlrpc = posixpath.join(posixpath.dirname(rtcontrol), "rtxmlrpc")
    # The exit code stays rtcontrol's: a failed seed count only leaves it blank.
    return (
        f"{shlex.quote(rtcontrol)} -q // --json -o {QUERY_FIELDS}; status=$?; "
        f"echo; echo '{SEEDS_MARKER}'; {shlex.quote(rtxmlrpc)} {SEEDS_CALL}; exit $status"
    )


def parse_seeds(text: str) -> dict[str, int]:
    """Seeds per hash, as last reported by the tracker (the best of several)."""
    seeds = {}
    for info_hash, counts in SEEDS_ROW.findall(text):
        numbers = [int(n) for n in counts.split("#") if n]
        if numbers:
            seeds[info_hash] = max(numbers)
    return seeds


def query(runner: Runner, rtcontrol: str, timeout: float | None = None,
          prompt: bool = True) -> list[dict]:
    result = runner.run(query_command(rtcontrol), timeout, prompt)
    if result.returncode == NO_MATCH_EXIT:
        return []
    if result.returncode != 0:
        raise _failure("Query", result)
    listing, _, extra = result.stdout.partition(f"\n{SEEDS_MARKER}\n")
    try:
        data = json.loads(listing)
    except ValueError:
        raise RtcError(
            "rtcontrol did not return JSON. "
            f"{result.stderr.strip() or 'Does your shell on the seedbox print a banner?'}"
        ) from None
    if not isinstance(data, list):
        raise RtcError("rtcontrol returned JSON that is not a list")
    seeds = parse_seeds(extra)
    for record in data:
        record["seeds"] = seeds.get(record.get("hash"))
    return data


def remove_command(rtcontrol: str, info_hash: str, data: bool) -> str:
    """The rtcontrol call that removes exactly one item, by its full hash."""
    # Anything else could be a pattern that matches other items.
    if not re.fullmatch(r"[0-9A-Fa-f]{40}", info_hash):
        raise RtcError("the server returned an unexpected info hash")
    action = "--cull" if data else "--delete"
    return f"{shlex.quote(rtcontrol)} {action} --yes hash={info_hash}"


def remove(runner: Runner, rtcontrol: str, info_hash: str, data: bool) -> None:
    """Remove an item from rtorrent; with data, delete its files too."""
    result = runner.run(remove_command(rtcontrol, info_hash, data))
    if result.returncode != 0:
        raise _failure("Delete", result)


def list_files(runner: Runner, path: str) -> list[tuple[str, int]]:
    """Return (relative name, size) for a file or for every file in a directory.

    A single file has the relative name "". The path comes from rtorrent and is
    shell-quoted.
    """
    result = runner.run(f"find {shlex.quote(path)} -type f -printf '%s %P\\0'")
    if result.returncode != 0:
        raise _failure("Listing files", result)
    files = []
    for record in result.stdout.split("\0"):
        if record:
            size, _, name = record.partition(" ")
            files.append((name, int(size)))
    return files


def flush(runner: Runner, watch_dir: str) -> None:
    command = f"find {shlex.quote(watch_dir)} -maxdepth 1 -type f -name '*.torrent' -delete"
    result = runner.run(command)
    if result.returncode != 0:
        raise _failure("Flush", result)


def upload(runner: Runner, watch_dir: str, local: Path, name: str) -> None:
    """Copy to a temporary non-.torrent name, then rename into place.

    rtorrent only picks up *.torrent, so it never reads a partial file.
    """
    partial = f"{watch_dir}/{name}.part"
    final = f"{watch_dir}/{name}"
    try:
        result = runner.put(local, partial)
        if result.returncode != 0:
            raise _failure("Upload", result)
        result = runner.run(f"mv -- {shlex.quote(partial)} {shlex.quote(final)}")
        if result.returncode != 0:
            raise _failure("Rename", result)
    except BaseException:
        # Remove only the partial file that this upload created.
        runner.run(f"rm -f -- {shlex.quote(partial)}")
        raise
