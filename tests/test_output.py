import io
import json
import time

import pytest
from rich.console import Console

from conftest import DOWNLOADS, HOSTNAME, USERPATH, record
from rtc.items import make_item
from rtc.output import (build_table, format_done, format_size, format_time,
                        to_json, to_pretty)


def item(**overrides):
    return make_item(record(**overrides), HOSTNAME, USERPATH)


@pytest.mark.parametrize("size, expected", [
    (0, "0.0 MB"),
    (5 * 1024**2, "5.0 MB"),
    (1024**3 - 1024**2, "1023.0 MB"),
    (1024**3, "1.00 GB"),
    (1536 * 1024**2, "1.50 GB"),
])
def test_format_size(size, expected):
    assert format_size(size) == expected


@pytest.mark.parametrize("done, expected", [(100, "100%"), (99.99, "99.9%"), (0, "0%")])
def test_format_done(done, expected):
    assert format_done(done) == expected


def test_format_time_is_local(monkeypatch):
    monkeypatch.setenv("TZ", "UTC")
    time.tzset()
    try:
        assert format_time(1700000000) == "2023-11-14 22:13:20"
        assert format_time(None) == "-"
    finally:
        monkeypatch.undo()
        time.tzset()


def test_json_keeps_raw_values():
    data = json.loads(to_json([item(custom_addtime="")]))[0]
    assert data["size"] == 1610612736
    assert data["ratio"] == 0.5
    assert data["created_on"] == 1700000000
    assert data["added"] is None
    assert data["save_path"] == DOWNLOADS


def test_pretty_shows_every_field_in_full():
    long_name = "x" * 300
    text = to_pretty([item(name=long_name, message="Tracker: timeout")])
    for label in ("id", "name", "status", "warning", "size", "done", "uploaded", "seeds",
                  "created on", "added", "save path", "tracker", "url"):
        assert any(line.startswith(label) for line in text.splitlines()), label
    assert long_name in text


def test_pretty_strips_terminal_escapes():
    assert "\x1b" not in to_pretty([item(name="bad\x1b[2Jname")])


@pytest.mark.parametrize("width", [80, 100, 160])
def test_table_fits_width(width):
    console = Console(width=width, record=True, force_terminal=False)
    items = [item(name="[red]" + "long." * 80, message="m" * 300, alias="t" * 80)]
    with console.capture() as capture:
        console.print(build_table(items, width))
    lines = capture.get().splitlines()
    assert max(len(line) for line in lines) <= width
    assert "[red]long." in capture.get()
    assert "2024-03-" in capture.get()


def test_warning_is_indented_under_its_item():
    console = Console(width=120, force_terminal=False)
    with console.capture() as capture:
        console.print(build_table([item(message="Tracker: gone")], 120))
    lines = capture.get().splitlines()
    row = next(n for n, line in enumerate(lines) if "Some.File.mkv" in line)
    assert "seeding" in lines[row]
    assert lines[row + 1].strip() == "└ Tracker: gone"


def test_table_shows_seeds_instead_of_ratio():
    item = make_item(record(seeds=424), HOSTNAME, USERPATH)
    console = Console(width=130, record=True, file=io.StringIO())
    console.print(build_table([item], 130))
    text = console.export_text()
    assert "Seeds" in text and "424" in text and "Ratio" not in text
