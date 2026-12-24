"""REMOTE_SSH=false: real commands against a temporary folder and a fake rtorrent."""

import json
import subprocess
import sys

import pytest
from rich.console import Console

from conftest import record
from rtc import cli, runner, watch
from rtc.cli import main
from rtc.config import load_config

# Taken before the fake_ssh fixture replaces it.
REAL_RUN = subprocess.run
ONE, TWO = "A" * 40, "B" * 40

# Keeps its torrents in state.json, next to the script.
RTCONTROL = """#!{python}
import json, pathlib, sys
state = pathlib.Path(__file__).with_name("state.json")
items = json.loads(state.read_text())
args = sys.argv[1:]
if "--json" in args:
    print(json.dumps(items))
    sys.exit(0 if items else 44)
assert args[1] == "--yes" and args[2].startswith("hash=")
for item in items:
    if item["hash"] == args[2][5:] and args[0] == "--cull":
        pathlib.Path(item["path"]).unlink()
state.write_text(json.dumps([i for i in items if i["hash"] != args[2][5:]]))
"""
RTXMLRPC = """#!{python}
print("['{one}', '7#']")
"""


class Box:
    """A pretend seedbox in a temporary folder."""

    def __init__(self, root):
        self.bin, self.watch, self.data = root / "my bin", root / "watch dir", root / "data"
        for folder in (self.bin, self.watch, self.data):
            folder.mkdir()
        for name, text in (("rtcontrol", RTCONTROL), ("rtxmlrpc", RTXMLRPC)):
            script = self.bin / name
            script.write_text(text.format(python=sys.executable, one=ONE))
            script.chmod(0o755)
        self.programs = []
        records = []
        for name, info_hash in (("Alpha", ONE), ("Beta", TWO)):
            path = self.data / name
            path.write_text("data")
            records.append(record(name=name, hash=info_hash, path=str(path)))
        self.save(records)

    def save(self, records):
        (self.bin / "state.json").write_text(json.dumps(records))

    def names(self):
        return [r["name"] for r in json.loads((self.bin / "state.json").read_text())]


@pytest.fixture(autouse=True)
def box(tmp_path, env_file, monkeypatch):
    box = Box(tmp_path)
    env_file.write_text(env_file.read_text() + "REMOTE_SSH=false\n"
                        f"RTCONTROL='{box.bin}/rtcontrol'\nWATCH_DIR='{box.watch}'\n")

    def run(argv, **kwargs):
        box.programs.append(argv[0])
        return REAL_RUN(argv, **kwargs)

    monkeypatch.setattr(runner.subprocess, "run", run)
    yield box
    assert not {"ssh", "scp"} & set(box.programs)


def test_list_with_seeds(capsys):
    assert main(["--format", "json"]) == 0
    items = json.loads(capsys.readouterr().out)
    assert {i["name"]: i["seeds"] for i in items} == {"Alpha": 7, "Beta": None}


def test_no_items(box, capsys):
    box.save([])
    assert main(["--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out) == []


def test_add_and_flush(box, tmp_path):
    torrent = tmp_path / "x.torrent"
    torrent.write_bytes(b"d1:ae")
    assert main(["-t", str(torrent)]) == 0
    [added] = box.watch.iterdir()
    assert added.suffix == ".torrent" and added.read_bytes() == b"d1:ae"

    (box.watch / "notes.txt").write_text("keep")
    assert main(["--flush"]) == 0
    assert [p.name for p in box.watch.iterdir()] == ["notes.txt"]


def test_failed_add_leaves_nothing_behind(box, tmp_path, capsys):
    torrent = tmp_path / "x.torrent"
    torrent.write_bytes(b"de")
    box.watch.rmdir()
    assert main(["-t", str(torrent)]) == 1
    assert "Upload failed" in capsys.readouterr().err


@pytest.mark.parametrize("flag,kept", [("-d", True), ("-dd", False)])
def test_delete(flag, kept, box):
    assert main([flag, "-n", "alpha", "-y"]) == 0
    assert box.names() == ["Beta"]
    assert (box.data / "Alpha").exists() is kept
    assert (box.data / "Beta").exists()


def test_watch(monkeypatch):
    def stop(seconds):
        raise KeyboardInterrupt

    real = watch.watch
    console = Console(width=120, force_terminal=True, record=True)
    monkeypatch.setattr("sys.stdout.isatty", lambda: True)
    monkeypatch.setattr(cli, "watch",
                        lambda fetch, interval, **kw: real(fetch, interval, console, stop, **kw))
    assert main(["-w", "-a"]) == 0
    text = console.export_text()
    assert "Alpha" in text and "Beta" in text


def test_get_is_refused_before_running_anything(box, capsys):
    assert main(["--get", "-n", "alpha"]) == 1
    assert "already on this computer" in capsys.readouterr().err
    assert box.programs == []


@pytest.mark.parametrize("argv", [[], ["--flush"], ["-dd", "-n", "alpha", "-y"]])
def test_wrong_machine_is_caught_first(argv, box, capsys):
    (box.bin / "rtcontrol").unlink()
    assert main(argv) == 1
    assert "only works on the seedbox itself" in capsys.readouterr().err
    assert box.programs == []


@pytest.mark.parametrize("value,expected", [
    ("true", True), ("TRUE", True), ("yes", True), ("1", True), ("", True),
    ("false", False), ("False", False), ("no", False), ("0", False),
])
def test_remote_ssh_values(value, expected, env_file):
    env_file.write_text(env_file.read_text().replace("REMOTE_SSH=false", f"REMOTE_SSH={value}"))
    assert load_config().remote_ssh is expected


def test_remote_ssh_is_the_default(env_file):
    env_file.write_text(env_file.read_text().replace("REMOTE_SSH=false\n", ""))
    assert load_config().remote_ssh is True


def test_unclear_remote_ssh_is_an_error(box, env_file, capsys):
    env_file.write_text(env_file.read_text().replace("REMOTE_SSH=false", "REMOTE_SSH=flase"))
    assert main([]) == 1
    assert "must be true or false" in capsys.readouterr().err
    assert box.programs == []
