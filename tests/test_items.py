import pytest

from conftest import DOWNLOADS, HOSTNAME, USER, USERPATH, record
from rtc.items import build_url, make_item, select, sort_items, status_of


def item(**overrides):
    return make_item(record(**overrides), HOSTNAME, USERPATH)


@pytest.mark.parametrize("overrides, expected", [
    ({}, "seeding"),
    ({"is_complete": False}, "downloading"),
    ({"is_active": False, "is_complete": False}, "paused"),
    ({"is_open": False, "is_active": False}, "stopped"),
    ({"d_hashing": "1", "is_open": False}, "checking"),
    ({"d_hashing": ""}, "seeding"),
])
def test_status_precedence(overrides, expected):
    assert status_of(record(**overrides)) == expected


@pytest.mark.parametrize("path, multi, expected", [
    (f"{DOWNLOADS}/Some.File.mkv", False,
     f"{HOSTNAME}/{USER}/downloads/Some.File.mkv"),
    (f"{DOWNLOADS}/A Show [1080p] #1?%", True,
     f"{HOSTNAME}/{USER}/downloads/A%20Show%20%5B1080p%5D%20%231%3F%25/"),
    (f"{DOWNLOADS}/Música.flac", False,
     f"{HOSTNAME}/{USER}/downloads/M%C3%BAsica.flac"),
    ("", False, None),
    (f"{USERPATH}0/other/file", False, None),
])
def test_build_url(path, multi, expected):
    assert build_url(HOSTNAME, USERPATH, path, multi) == expected


def test_build_url_uses_exactly_one_slash():
    url = build_url(HOSTNAME + "/", USERPATH + "/", f"{USERPATH}/u/f", False)
    assert url == f"{HOSTNAME}/u/f"


def test_string_fields_are_parsed():
    parsed = item()
    assert parsed.added == 1710000000
    assert parsed.created_on == 1700000000


@pytest.mark.parametrize("value", ["", "0", "0\n", "junk", None])
def test_unknown_timestamps(value):
    assert item(custom_addtime=value).added is None


def test_save_path():
    assert item().save_path == DOWNLOADS
    fallback = item(path="", directory=f"{USERPATH}/{USER}/other")
    assert fallback.save_path == f"{USERPATH}/{USER}/other"
    assert fallback.url is None


def test_name_filter_is_literal_and_ignores_case():
    items = [item(name="Show [1080p]"), item(name="Show 1080p"), item(name="Other*")]
    assert [i.name for i in select(items, name="[1080P]")] == ["Show [1080p]"]
    assert [i.name for i in select(items, name="*")] == ["Other*"]


def test_downloading_includes_stopped_and_paused():
    items = [
        item(name="done"),
        item(name="stopped", is_complete=False, is_open=False),
        item(name="paused", is_complete=False, is_active=False),
        item(name="active", is_complete=False),
    ]
    assert [i.name for i in select(items, downloading=True)] == ["stopped", "paused", "active"]


@pytest.mark.parametrize("order, expected", [
    ("added", ["new", "old", "none"]),
    ("desc", ["new", "old", "none"]),
    ("asc", ["old", "new", "none"]),
])
def test_sort_is_numeric_with_unknown_last(order, expected):
    items = [
        item(name="none", custom_addtime=""),
        item(name="old", custom_addtime="999\n"),
        item(name="new", custom_addtime="1000\n"),
    ]
    assert [i.name for i in sort_items(items, order)] == expected


@pytest.mark.parametrize("value, expected", [(True, True), (False, False), (1, True), (0, False)])
def test_flags_accept_booleans_and_numbers(value, expected):
    parsed = item(is_complete=value, is_multi_file=value)
    assert parsed.is_complete is expected
    assert parsed.is_multi_file is expected
