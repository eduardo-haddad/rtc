import io
import json
import time
import urllib.error

import pytest
from rich.console import Console

from conftest import DOWNLOADS, HOSTNAME, SSH_HOST, USER, USERPATH, WEB_URL, record
from rtc import cli, download, remote, runner, upload, watch
from rtc.cli import main
from rtc.config import load_config
from rtc.items import make_item


def test_config_ignores_shell_hostname():
    config = load_config()
    assert config.hostname == HOSTNAME
    assert config.http_pswd == "p$w#d"
    assert "p$w#d" not in repr(config)


def test_server_paths_come_from_env():
    config = load_config()
    assert config.ssh_host == SSH_HOST
    assert config.rtcontrol == f"{USERPATH}/{USER}/bin/rtcontrol"
    assert config.watch_dir == f"{DOWNLOADS}/watch/rtorrent"


def test_server_paths_can_be_overridden(env_file):
    env_file.write_text(env_file.read_text() + "RTCONTROL=/opt/rtcontrol\nWATCH_DIR=/srv/watch/\n")
    config = load_config()
    assert (config.rtcontrol, config.watch_dir) == ("/opt/rtcontrol", "/srv/watch")


@pytest.mark.parametrize("key,value", [
    ("USERNAME", "../x"), ("USERNAME", "-oProxyCommand=x"), ("USERNAME", "a@b"),
    ("HOSTNAME", "https://box.example"), ("HOSTNAME", "-box"), ("HOSTNAME", "box.example/x"),
])
def test_host_and_user_must_be_safe(key, value, env_file, fake_ssh):
    old = {"USERNAME": USER, "HOSTNAME": HOSTNAME}[key]
    env_file.write_text(env_file.read_text().replace(f"{key}={old}", f"{key}={value}"))
    assert main(["--flush"]) == 1
    assert fake_ssh.calls == []


def test_web_url_is_always_https():
    assert load_config().web_url == WEB_URL


def test_list_queries_once_and_never_sends_input(fake_ssh, capsys):
    fake_ssh.records = [record(name="Keep me"), record(name="Other")]
    assert main(["-n", "keep; rm -rf /", "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out) == []
    assert len(fake_ssh.calls) == 1
    assert fake_ssh.calls[0][-1] == remote.query_command(load_config().rtcontrol)
    fields = remote.QUERY_FIELDS.split(",")
    assert "tracker" not in fields and "active" not in fields


@pytest.mark.parametrize("flag", ["-a", "-all", "--all"])
def test_all_flags(flag, fake_ssh, capsys):
    fake_ssh.records = [record()]
    assert main([flag, "--format", "json"]) == 0
    assert len(json.loads(capsys.readouterr().out)) == 1


def test_exit_44_means_no_matches(fake_ssh, capsys):
    fake_ssh.returncode = 44
    assert main(["-a", "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out) == []


def test_other_exit_codes_show_the_message(fake_ssh, capsys):
    fake_ssh.returncode = 1
    fake_ssh.stderr = "cannot find socket"
    assert main(["-a"]) == 1
    assert "cannot find socket" in capsys.readouterr().err


def test_warnings_on_stderr_do_not_break_json(fake_ssh, capsys):
    fake_ssh.records = [record()]
    fake_ssh.stderr = "WARNING something"
    assert main(["-a", "--format", "json"]) == 0
    json.loads(capsys.readouterr().out)


def test_upload_renames_after_copy(fake_ssh, tmp_path):
    torrent = tmp_path / "My Show; $(x).torrent"
    torrent.write_bytes(b"d4:infoe")
    assert main(["-t", str(torrent)]) == 0
    scp, mv = fake_ssh.calls
    assert scp[0] == "scp" and scp[-1].endswith(".torrent.part")
    assert mv[-1].startswith("mv -- ") and mv[-1].endswith(".torrent")
    assert "$(" not in mv[-1] and " Show" not in mv[-1]


def test_one_bad_torrent_does_not_stop_others(fake_ssh, tmp_path, capsys):
    html = tmp_path / "page.torrent"
    html.write_bytes(b"<html>login</html>")
    good = tmp_path / "good.torrent"
    good.write_bytes(b"de")
    assert main(["-t", str(html), str(tmp_path / "missing"), str(good)]) == 1
    assert [c[0] for c in fake_ssh.calls] == ["scp", "ssh"]
    assert "not a torrent" in capsys.readouterr().err


def test_failed_copy_removes_partial_file(fake_ssh, tmp_path):
    good = tmp_path / "good.torrent"
    good.write_bytes(b"de")
    fake_ssh.fail = lambda argv: argv[0] == "scp"
    assert main(["-t", str(good)]) == 1
    assert fake_ssh.calls[-1][-1].startswith("rm -f -- ")
    assert not any(c[-1].startswith("mv ") for c in fake_ssh.calls)


@pytest.mark.parametrize("url", [
    "https://tracker.test/dl/SECRET?passkey=SECRET",
    "https://SECRET:SECRET@tracker.test/SECRET",
    "https://tracker.test/SECRET with space\n",
    "htps://tracker.test/SECRET",
])
def test_urls_are_never_printed_in_full(url, monkeypatch, capsys):
    def refuse(request, timeout):
        raise urllib.error.URLError(f"failed for {request.full_url}")

    monkeypatch.setattr(upload.urllib.request, "urlopen", refuse)
    assert main(["-t", url]) == 1
    captured = capsys.readouterr()
    assert "SECRET" not in captured.out + captured.err


def test_url_upload(fake_ssh, monkeypatch, capsys):
    monkeypatch.setattr(upload.urllib.request, "urlopen",
                        lambda request, timeout: io.BytesIO(b"d4:infoe"))
    assert main(["-t", "https://tracker.test/SECRET.torrent"]) == 0
    assert "SECRET" not in capsys.readouterr().out + str(fake_ssh.calls)


def test_flush_runs_before_upload(fake_ssh, tmp_path):
    good = tmp_path / "good.torrent"
    good.write_bytes(b"de")
    assert main(["-t", str(good), "--flush"]) == 0
    assert "-delete" in fake_ssh.calls[0][-1]
    assert fake_ssh.calls[1][0] == "scp"


def test_listing_cannot_be_mixed_with_flush(fake_ssh):
    with pytest.raises(SystemExit):
        main(["-a", "--flush"])
    assert fake_ssh.calls == []


class Response(io.BytesIO):
    status = 200


def test_get_downloads_multi_file_item_with_auth(fake_ssh, monkeypatch, tmp_path):
    seen = []

    def serve(request, timeout):
        seen.append(request)
        return Response(b"hello")

    def ssh(argv, **kwargs):
        fake_ssh.stdout = "5 sub/a b.txt\0" if "find " in argv[-1] else None
        return fake_ssh(argv, **kwargs)

    fake_ssh.records = [record(name="Show", path=f"{DOWNLOADS}/Show", is_multi_file=True)]
    monkeypatch.setattr(runner.subprocess, "run", ssh)
    monkeypatch.setattr(download.urllib.request, "urlopen", serve)

    assert main(["-n", "show", "--get", "-o", str(tmp_path / "out")]) == 0
    assert (tmp_path / "out" / "Show" / "sub" / "a b.txt").read_bytes() == b"hello"
    assert seen[0].full_url == f"{WEB_URL}/{USER}/downloads/Show/sub/a%20b.txt"
    assert seen[0].unredirected_hdrs["Authorization"].startswith("Basic ")


def test_get_resumes_a_partial_file(monkeypatch, tmp_path):
    class Partial(Response):
        status = 206

    (tmp_path / "f.part").write_bytes(b"hel")

    def serve(request, timeout):
        assert request.get_header("Range") == "bytes=3-"
        return Partial(b"lo")

    monkeypatch.setattr(download.urllib.request, "urlopen", serve)
    download.fetch_file("https://x.test/f", tmp_path / "f", 5, "Basic x", lambda n: None)
    assert (tmp_path / "f").read_bytes() == b"hello"


def test_get_refuses_unsafe_names(tmp_path):
    with pytest.raises(download.RtcError):
        download.local_path(tmp_path, "Show", "../../evil")


def test_get_asks_before_several_items(fake_ssh, monkeypatch, tmp_path):
    fake_ssh.records = [record(name="a1"), record(name="a2")]
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    assert main(["-n", "a", "--get", "-o", str(tmp_path)]) == 1
    assert len(fake_ssh.calls) == 1


def test_get_needs_name():
    with pytest.raises(SystemExit):
        main(["-a", "--get"])


def test_get_by_id_picks_one_item(fake_ssh, capsys):
    fake_ssh.records = [record(name="one", hash="ABCD1111" + "0" * 32),
                        record(name="two", hash="ABCD2222" + "0" * 32)]
    assert main(["-i", "abcd2", "--format", "json"]) == 0
    assert [i["name"] for i in json.loads(capsys.readouterr().out)] == ["two"]


@pytest.mark.parametrize("value, message", [
    ("abc", "too short"), ("ffff", "no item"), ("abcd", "matches 2 items"),
])
def test_bad_ids_are_refused_before_any_download(value, message, fake_ssh, capsys):
    fake_ssh.records = [record(hash="ABCD1111"), record(hash="ABCD2222")]
    assert main(["-i", value, "--get"]) == 1
    assert message in capsys.readouterr().err
    assert len(fake_ssh.calls) == 1


@pytest.mark.parametrize("words, expected", [
    ([], ["new-small", "old-big"]),
    (["asc"], ["old-big", "new-small"]),
    (["desc"], ["new-small", "old-big"]),
    (["size"], ["old-big", "new-small"]),
    (["size", "asc"], ["new-small", "old-big"]),
    (["asc", "size"], ["new-small", "old-big"]),
])
def test_sort_words(words, expected, fake_ssh, capsys):
    fake_ssh.records = [record(name="old-big", size=900, custom_addtime="1"),
                        record(name="new-small", size=100, custom_addtime="2")]
    flags = ["-s", *words] if words else []
    assert main(["-a", "--format", "json", *flags]) == 0
    assert [i["name"] for i in json.loads(capsys.readouterr().out)] == expected


@pytest.mark.parametrize("words", [["size", "added"], ["asc", "desc"], ["name"]])
def test_bad_sort_words(words):
    with pytest.raises(SystemExit):
        main(["-a", "-s", *words])


@pytest.mark.parametrize("argv", [[], ["--format", "json"], ["-s", "size"]])
def test_listing_all_is_the_default(argv, fake_ssh, capsys):
    fake_ssh.records = [record(name="one"), record(name="two")]
    assert main(argv) == 0
    out = capsys.readouterr().out
    assert "one" in out and "two" in out


def test_get_without_a_filter_is_refused(fake_ssh):
    with pytest.raises(SystemExit):
        main(["--get"])
    assert fake_ssh.calls == []


def watching(monkeypatch, steps):
    """Pretend stdout is a terminal; run each step between refreshes, then Ctrl+C."""
    steps = iter(steps)

    def sleep(seconds):
        step = next(steps, None)
        if step is None:
            raise KeyboardInterrupt
        step()

    real = watch.watch
    console = Console(width=120, force_terminal=True, record=True)
    monkeypatch.setattr("sys.stdout.isatty", lambda: True)
    monkeypatch.setattr(cli, "watch",
                        lambda fetch, interval, **kw: real(fetch, interval, console, sleep, **kw))
    return console


def queries(fake_ssh):
    return [c for c in fake_ssh.calls if "rtcontrol" in c[-1]]


def test_watch_watches_and_reuses_one_connection(fake_ssh, monkeypatch):
    fake_ssh.records = [record(name="Busy", is_complete=False, done=50.0,
                               size=2 * 1024**2, down=1024)]
    console = watching(monkeypatch, [lambda: None])
    assert main(["-w"]) == 0
    first, second = queries(fake_ssh)
    path = next(a for a in first if a.startswith("ControlPath="))
    assert path in second and "BatchMode=yes" in second and "BatchMode=yes" not in first
    assert fake_ssh.calls[-1][-3:-1] == ["-O", "exit"]
    text = console.export_text()
    assert "Busy" in text and "1 KB/s" in text and "17m 04s" in text


def test_watch_keeps_last_results_when_a_refresh_fails(fake_ssh, monkeypatch):
    fake_ssh.records = [record(name="Busy", is_complete=False)]

    def break_ssh():
        fake_ssh.returncode, fake_ssh.stderr = 255, "connection lost"

    console = watching(monkeypatch, [break_ssh])
    assert main(["-w"]) == 0
    after = console.export_text().split("Refresh failed")[1]
    assert "connection lost" in after and "Busy" in after


def test_first_query_failure_exits_with_the_error(fake_ssh, monkeypatch, capsys):
    fake_ssh.returncode, fake_ssh.stderr = 255, "no route"
    watching(monkeypatch, [])
    assert main(["-w"]) == 1
    assert "no route" in capsys.readouterr().err


def test_upload_then_watch(fake_ssh, monkeypatch, tmp_path):
    torrent = tmp_path / "x.torrent"
    torrent.write_bytes(b"de")
    fake_ssh.records = [record(name="JustAdded", custom_addtime=str(int(time.time()))),
                        record(name="OldDone", hash="B" * 40)]
    console = watching(monkeypatch, [])
    assert main(["-t", str(torrent), "-w"]) == 0
    assert fake_ssh.calls[0][0] == "scp"
    text = console.export_text()
    assert "JustAdded" in text and "OldDone" not in text


def test_finished_items_stay_in_the_watch():
    tracker = watch.Tracker()
    busy = make_item(record(is_complete=False), WEB_URL, USERPATH)
    done = make_item(record(), WEB_URL, USERPATH)
    assert tracker.pick([busy]) == [busy]
    assert tracker.pick([done]) == [done]
    assert watch.Tracker().pick([done]) == []


@pytest.mark.parametrize("flags", [["--once"], ["--format", "json"]])
def test_watch_can_still_print_once(flags, fake_ssh, monkeypatch, capsys):
    fake_ssh.records = [record(name="Busy", is_complete=False), record(name="Done")]
    monkeypatch.setattr("sys.stdout.isatty", lambda: True)
    assert main(["-w", *flags]) == 0
    out = capsys.readouterr().out
    assert "Busy" in out and "Done\"" not in out
    assert len(fake_ssh.calls) == 1


@pytest.mark.parametrize("argv", [["-a", "--once"], ["-w", "--interval", "0"],
                                  ["-t", "x", "-n", "y"]])
def test_bad_watch_arguments(argv):
    with pytest.raises(SystemExit):
        main(argv)


def test_seeds_come_from_the_second_command(fake_ssh, capsys):
    records = [record(hash="A" * 40), record(hash="B" * 40)]
    fake_ssh.stdout = (
        json.dumps(records) + "\n\n" + remote.SEEDS_MARKER + "\n"
        + f"['{'A' * 40}', '5#424#']\n"
    )
    assert main(["--format", "json"]) == 0
    seeds = {i["hash"][0]: i["seeds"] for i in json.loads(capsys.readouterr().out)}
    assert seeds == {"A": 424, "B": None}


def test_a_failed_seed_count_still_lists(fake_ssh, capsys):
    fake_ssh.stdout = json.dumps([record()]) + "\n\n" + remote.SEEDS_MARKER + "\n"
    assert main(["--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out)[0]["seeds"] is None


def mixed():
    return [record(name="Busy", hash="A" * 40, is_complete=False),
            record(name="Finished", hash="B" * 40),
            record(name="Broken", hash="C" * 40, message="Unregistered torrent")]


def names(capsys):
    return sorted(i["name"] for i in json.loads(capsys.readouterr().out))


def test_active_lists_incomplete_items(fake_ssh, capsys):
    fake_ssh.records = mixed()
    assert main(["--active", "--format", "json"]) == 0
    assert names(capsys) == ["Busy"]
    assert main(["--active", "-n", "finished", "--format", "json"]) == 0
    assert names(capsys) == []


@pytest.mark.parametrize("flags,shown", [
    ([], {"Busy"}),
    (["--active"], {"Busy"}),
    (["-s", "size"], {"Busy"}),
    (["-a"], {"Busy", "Finished", "Broken"}),
    (["-e"], {"Broken"}),
    (["-n", "finished"], {"Finished"}),
    (["-i", "bbbbbbbb"], {"Finished"}),
])
def test_watch_shows_the_filtered_list(flags, shown, fake_ssh, monkeypatch):
    fake_ssh.records = mixed()
    console = watching(monkeypatch, [])
    assert main(["-w", *flags]) == 0
    text = console.export_text()
    assert {n for n in ("Busy", "Finished", "Broken") if n in text} == shown
    assert "ETA" in text and f"Items: {len(shown)}." in text


def test_watch_with_no_matches(fake_ssh, monkeypatch):
    fake_ssh.records = mixed()
    console = watching(monkeypatch, [])
    assert main(["-w", "-n", "zzz"]) == 0
    assert "No matching items." in console.export_text()


def test_printing_once_uses_the_same_filters(fake_ssh, capsys):
    fake_ssh.records = mixed()
    assert main(["-w", "-e", "--once", "--format", "json"]) == 0
    assert names(capsys) == ["Broken"]


@pytest.mark.parametrize("argv", [["--active", "-a"], ["--active", "--flush"]])
def test_bad_active_arguments(argv, fake_ssh):
    with pytest.raises(SystemExit):
        main(argv)
    assert fake_ssh.calls == []
