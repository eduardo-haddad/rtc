# rtc overview

For developers and coding agents. For install and everyday commands, see the
[README](../README.md).

## What it is

`rtc` is a Python CLI that manages rtorrent on a seedbox. It runs either on
another computer, over SSH (`REMOTE_SSH=true`, the default), or on the seedbox
itself (`REMOTE_SSH=false`). It lists torrents, adds them through a watch folder,
flushes that folder, removes them, and downloads completed items over HTTPS.

**pyrosimple must already be installed on the seedbox** in both modes: `rtc` runs
its `rtcontrol` and `rtxmlrpc` commands. It is not a dependency in
`pyproject.toml`, because `rtc` never imports it.

## Rules for changes

- **Removal is only `-d` and `-dd`.** They need `-i`, `-n`, `-e`, `--tracker` or `--active`, never `--all`, ask
  before acting, and send one full info hash per command. There is no stop.
- **Do not delete, upload or flush on the real server without the owner's permission.**
  Listing is read-only and safe.
- **Never put user input into a shell command**, over SSH or locally. Filtering
  happens in Python.
- **Keep the two modes behind `runner.py`.** Other modules must not check
  `remote_ssh` or call `ssh`. The one exception is `--get`, which `cli.run`
  refuses in local mode.
- **Never request the `tracker` field or dump all fields.** Tracker URLs can
  contain a private passkey. Use `alias` (the tracker domain).
- **Never print or log download URLs passed to `-t`** beyond the host name, or
  the exception text raised while fetching them.
- **Never put credentials in a URL.** The web password goes only in the
  `Authorization` header, over HTTPS.
- Do not commit `.env`.

## Seedbox environment

`rtc` expects this on the server:

| Item | Value |
|---|---|
| Client | rtorrent, with `custom_addtime` recorded (ruTorrent does this) |
| pyrosimple | `<home>/bin/rtcontrol` (list and delete) and `rtxmlrpc` in the same folder (seed counts) |
| Watch folder | `<home>/downloads/watch/rtorrent` |
| Web server | files under `USERPATH` are served at `https://HOSTNAME`, behind HTTP basic auth |

`rtcontrol` is called by absolute path because `~/bin` may not be on `PATH` in a
non-interactive SSH session.

`<home>` is `USERPATH/user`, with the user being `USERNAME`. In remote mode, SSH connects to
`USERNAME@HOSTNAME`, and the web login uses the same user. `load_config`
builds the paths; `RTCONTROL` and `WATCH_DIR` in `.env` override them. Keep
real host names, user names and paths out of the code, tests and docs.

## Architecture

```
argv -> cli.run -> config.load_config (.env)
          |
          |-- list:  remote.query -> items.make_item -> select -> sort_items
          |                                                |
          |                              output.render <---+---> download.download_items
          |                              (table/pretty/json)     (find + HTTPS)
          |
          |-- remove: delete.delete_items -> remote.remove (rtcontrol), then query again
          |
          '-- change: remote.flush, then upload.add_torrents -> remote.upload (copy + mv)

remote.* -> runner.run / runner.put -> SSHRunner   (ssh, scp)   REMOTE_SSH=true
                                    -> LocalRunner (/bin/sh, cp) REMOTE_SSH=false
```

| Module | Responsibility | Touches network |
|---|---|---|
| `cli.py` | arguments, validation, exit codes | no |
| `config.py` | find and read `.env` | no |
| `runner.py` | run a command or copy a file, over SSH or locally | yes (SSH mode) |
| `remote.py` | the commands run on the seedbox, and parsing their output | no (calls the runner) |
| `items.py` | parse records, status, URL, filter, sort | no |
| `output.py` | table, pretty and JSON rendering | no |
| `upload.py` | fetch and validate `.torrent` files | yes (URLs) |
| `download.py` | HTTPS downloads with resume | yes |
| `delete.py` | list, confirm and remove items | no (calls `remote`) |
| `watch.py` | live view for `-w` | no (calls the fetch function it is given) |

`RtcError` (in `__init__.py`) carries messages that are safe to show the user.
`cli.main` catches it and exits 1.

## Main functions

### cli
- `build_parser()`: the argument definitions.
- `run(argv)`: validates flag combinations, then lists (the default), downloads
  or changes.
- `main(argv)`: entry point; turns errors into exit codes.

### config
- `load_config()`: returns a frozen `Config`. Requires `HOSTNAME`, `USERNAME`
  and `USERPATH`; `HTTP_PSWD` is needed only for `--get`. `Config.ssh_host` and
  `Config.web_url` are derived from them. `REMOTE_SSH` defaults to true; a value
  that is not true/false, yes/no or 1/0 is an error.
- `env_candidates()`: `RTC_ENV` if set, otherwise the project `.env`, then
  `~/.config/rtc/.env`. Never depends on the current directory.

Values come from `dotenv_values(interpolate=False)`, so the shell's own
`HOSTNAME` cannot override the file and `$` in a password survives.

### runner
- `make_runner(config)`: `SSHRunner` or `LocalRunner`. In local mode it stops if
  `rtcontrol` is not on this machine, so a wrong setting touches nothing.
- `run(command, timeout, prompt)`: run a shell command. `prompt=False` means SSH
  must not ask for a password; it has no effect locally.
- `put(local, dest)`: copy a file to the seedbox (`scp` or `cp`).
- `session()`: a runner whose commands share one SSH connection (ControlMaster).
  Locally it is the same runner.

### remote
The first argument of each function that runs something is a runner.

- `query(runner, rtcontrol, timeout, prompt)`: one `rtcontrol` call for all torrents; returns a list of dicts.
- `list_files(runner, path)`: `(relative name, size)` for each file of an item,
  using `find`. The path comes from rtorrent and is shell-quoted.
- `upload(runner, watch_dir, local, name)`: copies to `name.part`, then `mv` to `name`, so
  rtorrent never reads a partial file. On failure it removes that `.part` only.
- `remove(runner, rtcontrol, info_hash, data)`: `rtcontrol --delete` or `--cull`,
  with `--yes hash=...`. Refuses anything but a 40-character hex hash.
- `flush(runner, watch_dir)`: deletes `*.torrent` files directly inside the watch folder.

### delete
- `delete_items(config, runner, items, everything, data, assume_yes)`: shows the items,
  asks, removes them one by one, then queries again and reports any still listed.
- `--cull` deletes only the torrent's own files, then empty folders. It returns
  successfully without removing anything if the item's directory is missing,
  which is why the result is checked by querying.
- `overlaps(one, other)`: the shared-data warning. It compares paths, so it
  cannot see files linked between separate folders.

### items
- `make_item(record, hostname, userpath)`: raw record to `Item`.
- `status_of(record)`: first match of `checking`, `stopped`, `paused`,
  `downloading`, `seeding`.
- `build_url(...)`: strips `USERPATH`, percent-encodes, adds a trailing `/` for
  multi-file items. Returns `None` if the path is empty or outside `USERPATH`.
- `select(items, name, downloading, ids, errors, tracker)`: filters combine (all
  must match). `errors` keeps items with a non-empty `message`; `tracker` is the
  whole `alias`, ignoring case.
  Each ID is a hash prefix of 4 or more characters matching exactly one item.
- `sort_items(items, key, ascending)`: by `added` or `size`, newest or largest
  first by default; items without a value go last in both directions.

`Item.id` is the first 8 characters of the info hash.

### output
- `render(items, fmt)`: dispatches to `build_table`, `to_pretty` or `to_json`.
- `render_trackers(items, fmt)`: unique tracker names for `--show-trackers`
  (JSON is an array of strings).
- `clean(text)`: replaces control characters. Use it for any torrent-supplied
  text shown in a terminal. Table cells use rich `Text`, so `[...]` in a name is
  not read as markup.
- `build_table(items, width)`: drops columns as the terminal narrows. The name
  is a hyperlink to the item's URL; a tracker message sits indented below it.

### watch
- `cli.watch_items(...)`: opens `runner.session()` and passes a fetch function to
  `watch`. Only its first query may prompt for a password; later ones use
  `prompt=False` and a 30s timeout.
- `watch(fetch, interval, ...)`: redraws with rich `Live` until Ctrl+C. The first
  failure is raised; later ones keep the last results on screen.
- `Tracker.pick(items)`: incomplete items, plus ones that finished while watched,
  plus ones added since a `-t` upload started. Used only for `--active`; other
  watched lists show exactly what the filters match.

`-w` watches only when stdout is a terminal, the format is `table` and neither
`--once` nor `--get` is given. With no filter and no `-a` it turns on `--active`.
It and `--active` are the only list options allowed with `-t` and `--flush`
(`--active` only together with `-w`). `Item.down` is bytes per second; `Item.eta` is derived from it.

### upload
- `add_torrents(runner, watch_dir, sources)`: handles each source on its own and returns the
  number that failed.
- `read_source(source)`: local file or http(s) URL, at most 20 MB, and it must
  start with `b"d"`.
- `safe_name(stem)`: generated remote file name. URL file names are not reused.

### download
- `download_items(config, runner, items, dest, assume_yes)`: needs `HTTP_PSWD`;
  asks before downloading more than one item.
- `download_item(...)`: skips incomplete items; lists files, then fetches each.
- `fetch_file(url, target, size, auth, advance)`: writes `target.part`, resumes
  with a `Range` request, and renames once the size matches. The auth header is
  not forwarded on redirects.
- `local_path(dest, root_name, relative)`: refuses names that would leave `dest`.

## The rtcontrol query

```
<home>/bin/rtcontrol -q // --json -o name,hash,is_open,is_active,is_complete,d_hashing,message,size,done,uploaded,ratio,d_creation_date,custom_addtime,directory,path,alias,down,is_multi_file
```

The same shell command then asks `rtxmlrpc` (next to `rtcontrol`) for seed counts,
after a `##rtc-seeds` marker line:

```
d.multicall2 '' main d.hash= 'cat="$t.multicall=d.hash=,t.scrape_complete=,cat={#}"'
```

Things that are easy to get wrong:

- `Item.seeds` is the tracker's last scrape count. Connected seeds
  (`d.peers_complete`) read 0 for every complete item, so they are not used.
- `rtcontrol` has no seed field. If the second call fails, seeds are blank.

- `//` matches everything.
- stdout is a JSON array; warnings go to stderr.
- **Exit code 44 means no matches**, not failure.
- **`is_open`, `is_active`, `is_complete` and `is_multi_file` are JSON
  booleans.** An early version read `true` as false.
- `d_creation_date`, `d_hashing` and `custom_addtime` are strings, and
  `custom_addtime` ends in a newline. `"0"` or empty means unknown.
- `size` and `uploaded` are bytes, `done` is 0-100, `ratio` 1.0 means 1:1.
- Do not request `active` or `last_xfer` (the query fails), or `completed`,
  `started` or `loaded` (not recorded).
- A `message` is usually from the tracker. "Unregistered torrent" items can
  still report as seeding.

## Output contract

JSON keys: `name`, `hash`, `status`, `message`, `size`, `done`, `uploaded`,
`ratio`, `seeds`, `created_on`, `added`, `save_path`, `tracker`, `url`. Sizes are bytes,
timestamps are Unix seconds or `null`. stdout holds only JSON, so it pipes into
`jq`. Scripts may depend on these names.

Table and pretty formats show MB below 1 GB and GB above (1024-based), and local
time as `YYYY-MM-DD HH:MM:SS`.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | success, including an empty list |
| 1 | error, any failed upload or download, or a download or deletion not confirmed |
| 2 | bad arguments |
| 130 | interrupted |

## Testing

```bash
.venv/bin/pytest
```

Tests never contact the seedbox. In `tests/conftest.py`, `FakeSSH` replaces
`subprocess.run`, `record()` builds a record with the real field types, and a
temporary `.env` is set through `RTC_ENV`. HTTP is mocked per test. `tests/test_local.py`
runs local mode for real, against a fake `rtcontrol` in a temporary folder. Keep
`record()` in step with what `rtcontrol` really returns.

For a live check, `rtc` with no arguments is read-only.

## Status and limits

As of 2026-12-24:

- Tried on the real server: listing; `--get` by name for a single file,
  including resume; and fetching one file from a multi-file item.
- `-e`, `-d` and `-dd`: reported working by the owner. Automated tests use a
  fake server.
- Local mode (`REMOTE_SSH=false`): listing, `-e` and `-w` tried on the real
  seedbox. Adding, flushing and deleting in this mode are only tested with a fake
  rtorrent.
- Tested with mocks only: upload, flush, `--get` of a whole folder, and `--get`
  by ID.
- Clicking a name opens the URL in a browser, which may play a video instead of
  saving it. That depends on the web server; use `--get` to download.
- Hyperlinks need terminal support. In tmux, enable the `hyperlinks` terminal
  feature.
