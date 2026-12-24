import json
import subprocess

import pytest

from rtc import runner

# A made-up server. Nothing here comes from a real setup.
HOSTNAME = "box.example"
WEB_URL = f"https://{HOSTNAME}"
USERPATH = "/home"
USER = "alice"
SSH_HOST = f"{USER}@{HOSTNAME}"
DOWNLOADS = f"{USERPATH}/{USER}/downloads"


def record(**overrides):
    """One record shaped like rtcontrol's JSON output."""
    base = {
        "name": "Some.File.mkv",
        "hash": "A" * 40,
        "is_open": True,
        "is_active": True,
        "is_complete": True,
        "d_hashing": "0",
        "message": "",
        "size": 1610612736,
        "done": 100.0,
        "uploaded": 5242880,
        "ratio": 0.5,
        "d_creation_date": "1700000000",
        "custom_addtime": "1710000000\n",
        "directory": DOWNLOADS,
        "path": f"{DOWNLOADS}/Some.File.mkv",
        "alias": "example.org",
        "down": 0,
        "is_multi_file": False,
    }
    base.update(overrides)
    return base


class FakeSSH:
    """Stands in for subprocess.run, so no test touches the network."""

    def __init__(self):
        self.calls = []
        self.records = []
        self.returncode = 0
        self.stderr = ""
        self.stdout = None
        self.fail = lambda argv: False

    def __call__(self, argv, **kwargs):
        self.calls.append(argv)
        if self.fail(argv):
            return subprocess.CompletedProcess(argv, 1, "", "boom")
        out = self.stdout if self.stdout is not None else json.dumps(self.records)
        return subprocess.CompletedProcess(argv, self.returncode, out, self.stderr)


@pytest.fixture(autouse=True)
def fake_ssh(monkeypatch):
    fake = FakeSSH()
    monkeypatch.setattr(runner.subprocess, "run", fake)
    return fake


@pytest.fixture(autouse=True)
def env_file(tmp_path, monkeypatch):
    path = tmp_path / "test.env"
    path.write_text(
        f"HOSTNAME={HOSTNAME}\nUSERNAME={USER}\nUSERPATH={USERPATH}\n"
        "HTTP_PSWD='p$w#d'\n"
    )
    monkeypatch.setenv("RTC_ENV", str(path))
    # A shell's own HOSTNAME must not win over the file.
    monkeypatch.setenv("HOSTNAME", "my-laptop.local")
    return path
