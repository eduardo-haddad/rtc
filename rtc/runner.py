"""How commands reach the seedbox: over SSH, or directly when running on it.

Both runners have the same methods, so the rest of the code does not need to
know which one it has.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path

from . import RtcError
from .config import Config

SSH_OPTIONS = ("-o", "ConnectTimeout=15")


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


class SSHRunner:
    """Runs commands on the seedbox over SSH (REMOTE_SSH=true)."""

    def __init__(self, host: str, options: tuple = ()):
        self.host = host
        self.options = (*SSH_OPTIONS, *options)

    def run(self, command: str, timeout: float | None = None,
            prompt: bool = True) -> subprocess.CompletedProcess:
        """Run a shell command. With prompt=False, ssh never asks for a password."""
        extra = () if prompt else ("-o", "BatchMode=yes")
        return _run(["ssh", *self.options, *extra, self.host, command], timeout)

    def put(self, local: Path, dest: str) -> subprocess.CompletedProcess:
        """Copy a file from this computer to a path on the seedbox."""
        return _run(["scp", "-q", *self.options, str(local), f"{self.host}:{dest}"])

    @contextmanager
    def session(self):
        """Yield a runner whose commands all reuse one connection."""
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
            yield SSHRunner(self.host, options)
        finally:
            try:
                _run(["ssh", *options, "-O", "exit", self.host], timeout=5)
            finally:
                shutil.rmtree(folder, ignore_errors=True)


class LocalRunner:
    """Runs commands on this machine, which is the seedbox (REMOTE_SSH=false)."""

    def run(self, command: str, timeout: float | None = None,
            prompt: bool = True) -> subprocess.CompletedProcess:
        return _run(["/bin/sh", "-c", command], timeout)

    def put(self, local: Path, dest: str) -> subprocess.CompletedProcess:
        return _run(["cp", str(local), dest])

    @contextmanager
    def session(self):
        yield self


def make_runner(config: Config) -> SSHRunner | LocalRunner:
    if config.remote_ssh:
        return SSHRunner(config.ssh_host)
    # Stops a wrong setting on another computer before it touches anything.
    if not os.path.isfile(config.rtcontrol):
        raise RtcError(
            f"{config.rtcontrol} was not found on this computer. "
            "REMOTE_SSH=false only works on the seedbox itself."
        )
    return LocalRunner()
