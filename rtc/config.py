"""Load settings from .env, never from the shell environment.

A shell usually has its own HOSTNAME variable, so values are read straight
from the file with dotenv_values().
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import dotenv_values

from . import RtcError


@dataclass(frozen=True)
class Config:
    hostname: str
    username: str
    userpath: str
    http_pswd: str = field(default="", repr=False)
    rtcontrol: str = ""
    watch_dir: str = ""

    @property
    def ssh_host(self) -> str:
        return f"{self.username}@{self.hostname}"

    @property
    def web_url(self) -> str:
        # Always https: the password is sent with each download.
        return f"https://{self.hostname}"


def env_candidates() -> list[Path]:
    """Places to look for .env. None of them depend on the current directory."""
    if os.environ.get("RTC_ENV"):
        return [Path(os.environ["RTC_ENV"]).expanduser()]
    return [
        Path(__file__).resolve().parent.parent / ".env",
        Path.home() / ".config" / "rtc" / ".env",
    ]


def load_config() -> Config:
    candidates = env_candidates()
    path = next((p for p in candidates if p.is_file()), None)
    if path is None:
        looked = ", ".join(str(p) for p in candidates)
        raise RtcError(f"No .env file found (looked in: {looked}). See .env.example.")

    # interpolate=False keeps a "$" in a password as it is.
    values = dotenv_values(path, interpolate=False)
    missing = [k for k in ("HOSTNAME", "USERNAME", "USERPATH") if not values.get(k)]
    if missing:
        raise RtcError(f"Missing {', '.join(missing)} in {path} (see .env.example)")
    hostname, username = values["HOSTNAME"], values["USERNAME"]
    # Both go into the ssh target, so neither may look like an option or a path.
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]*", hostname):
        raise RtcError(f"HOSTNAME in {path} must be a bare host name, such as host.example")
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9._-]*", username):
        raise RtcError(f"USERNAME in {path} is not a valid user name")
    if not values["USERPATH"].startswith("/"):
        raise RtcError(f"USERPATH in {path} must be an absolute path")
    # The remote home directory is USERPATH/USERNAME.
    home = f"{values['USERPATH'].rstrip('/')}/{username}"

    return Config(
        hostname=hostname,
        username=username,
        userpath=values["USERPATH"],
        http_pswd=values.get("HTTP_PSWD") or "",
        rtcontrol=values.get("RTCONTROL") or f"{home}/bin/rtcontrol",
        watch_dir=(values.get("WATCH_DIR") or f"{home}/downloads/watch/rtorrent").rstrip("/"),
    )
