import io
import json
import subprocess

import pytest

from conftest import DOWNLOADS, record
from rtc import runner
from rtc.cli import main

ONE, TWO = "A" * 40, "B" * 40


@pytest.fixture
def server(fake_ssh, monkeypatch):
    """A fake rtorrent that forgets items when rtcontrol removes them."""
    fake_ssh.records = [
        record(name="Alpha", hash=ONE, path=f"{DOWNLOADS}/Alpha"),
        record(name="Beta", hash=TWO, path=f"{DOWNLOADS}/Beta"),
    ]
    fake_ssh.removals = []
    fake_ssh.stubborn = set()

    def run(argv, **kwargs):
        command = argv[-1]
        if " --delete " in command or " --cull " in command:
            fake_ssh.removals.append(command)
            gone = command.rsplit("hash=", 1)[1]
            if gone not in fake_ssh.stubborn:
                fake_ssh.records = [r for r in fake_ssh.records if r["hash"] != gone]
            return subprocess.CompletedProcess(argv, 0, "", "")
        return fake_ssh(argv, **kwargs)

    monkeypatch.setattr(runner.subprocess, "run", run)
    return fake_ssh


def answer(monkeypatch, text, tty=True):
    stdin = io.StringIO(text)
    stdin.isatty = lambda: tty
    monkeypatch.setattr("sys.stdin", stdin)


@pytest.mark.parametrize("flag,action", [
    ("-d", "--delete"), ("--delete", "--delete"),
    ("-dd", "--cull"), ("--delete-data", "--cull"),
])
def test_removes_only_the_matched_item(flag, action, server, monkeypatch, capsys):
    answer(monkeypatch, "y\n")
    assert main([flag, "-n", "alpha"]) == 0
    assert len(server.removals) == 1
    assert server.removals[0].endswith(f" {action} --yes hash={ONE}")
    assert [r["name"] for r in server.records] == ["Beta"]
    assert "Alpha" in capsys.readouterr().out


def test_by_id(server, monkeypatch):
    answer(monkeypatch, "yes\n")
    assert main(["-d", "-i", "bbbbbbbb"]) == 0
    assert server.removals[0].endswith(f"hash={TWO}")


@pytest.mark.parametrize("args", [
    [], ["-a"], ["--all", "-n", "alpha"], ["-n", ""], ["-n", "  "],
    ["-n", "a", "-w"], ["-n", "a", "--get"], ["-n", "a", "--flush"],
    ["-n", "a", "-t", "x.torrent"], ["-n", "a", "--format", "json"],
    ["-n", "a", "-d", "--delete-data"],
])
@pytest.mark.parametrize("flag", ["-d", "-dd"])
def test_refused_combinations(flag, args, server):
    if args == ["-n", "a", "-d", "--delete-data"] and flag == "-d":
        args = ["-n", "a", "--delete-data"]
    with pytest.raises(SystemExit) as exc:
        main([flag, *args])
    assert exc.value.code == 2
    assert server.calls == [] and server.removals == []


@pytest.mark.parametrize("reply,tty", [("n\n", True), ("\n", True), ("y\n", False)])
def test_needs_a_yes_even_for_one_item(reply, tty, server, monkeypatch, capsys):
    answer(monkeypatch, reply, tty)
    assert main(["-dd", "-n", "alpha"]) == 1
    assert server.removals == []
    assert "Nothing was deleted" in capsys.readouterr().err


def test_yes_flag_removes_every_match(server, monkeypatch, capsys):
    answer(monkeypatch, "", tty=False)
    assert main(["-d", "-n", "a", "--yes"]) == 0
    assert len(server.removals) == 2
    assert "Alpha" in capsys.readouterr().err  # still listed before acting


def test_no_match(server, capsys):
    assert main(["-dd", "-n", "zzz", "-y"]) == 1
    assert server.removals == []
    assert "No matching" in capsys.readouterr().err


def test_item_still_there_is_reported(server, capsys):
    server.stubborn = {ONE}
    assert main(["-d", "-n", "a", "-y"]) == 1
    out = capsys.readouterr()
    assert "still listed" in out.err and "Beta" in out.out and "Alpha" not in out.out


def test_warns_when_data_is_shared_with_a_kept_item(server, monkeypatch, capsys):
    server.records[1]["path"] = f"{DOWNLOADS}/Alpha/inner.mkv"
    answer(monkeypatch, "n\n")
    main(["-dd", "-n", "alpha"])
    assert "may share files with BBBBBBBB" in capsys.readouterr().err


def test_odd_hash_is_never_sent(server, capsys):
    server.records = [record(name="Bad", hash="*")]
    assert main(["-d", "-n", "bad", "-y"]) == 1
    assert server.removals == []
    assert "unexpected info hash" in capsys.readouterr().err


def test_error_filter_lists_only_items_with_a_message(server, capsys):
    server.records[0]["message"] = 'Tracker: [Failure reason "Unregistered torrent"]'
    server.records[1]["message"] = "  "
    assert main(["-e", "--format", "json"]) == 0
    assert [i["name"] for i in json.loads(capsys.readouterr().out)] == ["Alpha"]
    assert main(["-e", "-n", "beta", "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out) == []


@pytest.mark.parametrize("flag", ["-d", "-dd"])
def test_delete_by_error_filter(flag, server, monkeypatch, capsys):
    server.records[1]["message"] = "Unregistered torrent"
    answer(monkeypatch, "y\n")
    assert main([flag, "-e"]) == 0
    assert len(server.removals) == 1 and server.removals[0].endswith(TWO)
    assert "Unregistered torrent" in capsys.readouterr().err


@pytest.mark.parametrize("args", [["-e", "-n", ""], ["-e", "--all"]])
def test_error_filter_does_not_widen_delete(args, server):
    with pytest.raises(SystemExit):
        main(["-dd", *args])
    assert server.removals == []


def test_error_filter_cannot_join_an_upload(server):
    with pytest.raises(SystemExit):
        main(["-e", "--flush"])
    assert server.calls == []


def test_tracker_filter_is_the_whole_name(server, capsys):
    server.records[1]["alias"] = "other.net"
    assert main(["--tracker", "OTHER.net", "--format", "json"]) == 0
    assert [i["name"] for i in json.loads(capsys.readouterr().out)] == ["Beta"]
    assert main(["--tracker", "other", "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out) == []


def test_show_trackers_lists_each_once(server, capsys):
    server.records += [record(hash="C" * 40, alias="Another.net"), record(hash="D" * 40, alias="")]
    assert main(["--show-trackers", "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out) == ["Another.net", "example.org"]
    assert main(["--show-trackers"]) == 0
    out = capsys.readouterr().out
    assert out.count("example.org") == 1 and "Tracker" in out and "Alpha" not in out
    assert main(["--show-trackers", "-n", "alpha", "--format", "pretty"]) == 0
    assert capsys.readouterr().out == "example.org\n"


def test_delete_by_tracker(server):
    server.records[1]["alias"] = "other.net"
    assert main(["-d", "--tracker", "other.net", "-y"]) == 0
    assert len(server.removals) == 1 and server.removals[0].endswith(TWO)


@pytest.mark.parametrize("args", [
    ["--tracker", ""], ["-dd", "--tracker", " "], ["--show-trackers", "-w"],
    ["--show-trackers", "-dd", "-n", "a"], ["--show-trackers", "--flush"],
    ["--show-trackers", "-s", "size"], ["--tracker", "x", "--flush"],
])
def test_refused_tracker_combinations(args, server):
    with pytest.raises(SystemExit):
        main(args)
    assert server.calls == [] and server.removals == []


def test_delete_by_active_filter(server):
    server.records[1]["is_complete"] = False
    assert main(["-d", "--active", "-y"]) == 0
    assert len(server.removals) == 1 and server.removals[0].endswith(TWO)
