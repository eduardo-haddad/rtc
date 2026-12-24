"""Everything that runs over SSH.

Nothing the user types on the command line is ever put into a remote command.
"""

from __future__ import annotations

import json
import re
import shlex
import shutil
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path

from . import RtcError

# "tracker" is left out on purpose: tracker URLs can contain a private passkey.
QUERY_FIELDS = (
    "name,hash,is_open,is_active,is_complete,d_hashing,message,size,done,uploaded,"
    "ratio,d_creation_date,custom_addtime,directory,path,alias,down,is_multi_file"
)
NO_MATCH_EXIT = 44

SSH_OPTIONS = ["-o", "ConnectTimeout=15"]


def _run(argv: list[str], timeout: float | None = None) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            argv,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except FileNotFoundError:
        raise RtcError(f"'{argv[0]}' was not found on this computer") from None
    except subprocess.TimeoutExpired:
        raise RtcError(f"{argv[0]} timed out after {timeout:.0f}s") from None


def ssh(host: str, command: str, options: tuple = (),
        timeout: float | None = None) -> subprocess.CompletedProcess:
    return _run(["ssh", *SSH_OPTIONS, *options, host, command], timeout)


@contextmanager
def shared_connection(host: str):
    """Yield ssh options that make repeated commands reuse one connection."""
    # A unix socket path must be short, so not the long default temp directory.
    folder = tempfile.mkdtemp(prefix="rtc-", dir="/tmp")
    options = (
        "-o", "ControlMaster=auto",
        "-o", f"ControlPath={folder}/%C",
        "-o", "ControlPersist=60",
        "-o", "ServerAliveInterval=5",
        "-o", "ServerAliveCountMax=3",
    )
    try:
        yield options
    finally:
        try:
            _run(["ssh", *options, "-O", "exit", host], timeout=5)
        finally:
            shutil.rmtree(folder, ignore_errors=True)


def _failure(what: str, result: subprocess.CompletedProcess) -> RtcError:
    detail = result.stderr.strip() or "no error message"
    return RtcError(f"{what} failed (exit {result.returncode}): {detail}")


def query_command(rtcontrol: str) -> str:
    return f"{shlex.quote(rtcontrol)} -q // --json -o {QUERY_FIELDS}"


def query(host: str, rtcontrol: str, options: tuple = (),
          timeout: float | None = None) -> list[dict]:
    result = ssh(host, query_command(rtcontrol), options, timeout)
    if result.returncode == NO_MATCH_EXIT:
        return []
    if result.returncode != 0:
        raise _failure("Query", result)
    try:
        data = json.loads(result.stdout)
    except ValueError:
        raise RtcError(
            "rtcontrol did not return JSON. "
            f"{result.stderr.strip() or 'Does your remote shell print a banner?'}"
        ) from None
    if not isinstance(data, list):
        raise RtcError("rtcontrol returned JSON that is not a list")
    return data


def remove_command(rtcontrol: str, info_hash: str, data: bool) -> str:
    """The rtcontrol call that removes exactly one item, by its full hash."""
    # Anything else could be a pattern that matches other items.
    if not re.fullmatch(r"[0-9A-Fa-f]{40}", info_hash):
        raise RtcError("the server returned an unexpected info hash")
    action = "--cull" if data else "--delete"
    return f"{shlex.quote(rtcontrol)} {action} --yes hash={info_hash}"


def remove(host: str, rtcontrol: str, info_hash: str, data: bool,
           options: tuple = ()) -> None:
    """Remove an item from rtorrent; with data, delete its files too."""
    result = ssh(host, remove_command(rtcontrol, info_hash, data), options)
    if result.returncode != 0:
        raise _failure("Delete", result)


def list_files(host: str, path: str) -> list[tuple[str, int]]:
    """Return (relative name, size) for a file or for every file in a directory.

    A single file has the relative name "". The path comes from rtorrent and is
    shell-quoted.
    """
    result = ssh(host, f"find {shlex.quote(path)} -type f -printf '%s %P\\0'")
    if result.returncode != 0:
        raise _failure("Listing files", result)
    files = []
    for record in result.stdout.split("\0"):
        if record:
            size, _, name = record.partition(" ")
            files.append((name, int(size)))
    return files


def flush(host: str, watch_dir: str) -> None:
    command = f"find {shlex.quote(watch_dir)} -maxdepth 1 -type f -name '*.torrent' -delete"
    result = ssh(host, command)
    if result.returncode != 0:
        raise _failure("Flush", result)


def upload(host: str, watch_dir: str, local: Path, name: str) -> None:
    """Copy to a temporary non-.torrent name, then rename into place.

    rtorrent only picks up *.torrent, so it never reads a partial file.
    """
    partial = f"{watch_dir}/{name}.part"
    final = f"{watch_dir}/{name}"
    try:
        result = _run(["scp", "-q", *SSH_OPTIONS, str(local), f"{host}:{partial}"])
        if result.returncode != 0:
            raise _failure("Upload", result)
        result = ssh(host, f"mv -- {shlex.quote(partial)} {shlex.quote(final)}")
        if result.returncode != 0:
            raise _failure("Rename", result)
    except BaseException:
        # Remove only the partial file that this upload created.
        ssh(host, f"rm -f -- {shlex.quote(partial)}")
        raise
