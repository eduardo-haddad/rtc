# rtc

Manage rtorrent on a remote seedbox over SSH.

For architecture and notes for developers, see [docs/overview.md](docs/overview.md).

## Install

Needs Python 3.9 or newer, `ssh` and `scp`. From this folder:

```bash
python3 -m venv .venv
```

```bash
.venv/bin/pip install -e .
```

```bash
mkdir -p ~/.local/bin && ln -sf "$PWD/.venv/bin/rtc" ~/.local/bin/rtc
```

Make sure `~/.local/bin` is on your `PATH`.

```bash
cp -n .env.example .env && chmod 600 .env
```

Then edit `.env`. Set up an SSH key for the seedbox, or `ssh` will ask for your
password on every command (uploading asks twice per torrent).

`rtc` looks for `.env` in this project folder, then in `~/.config/rtc/.env`,
wherever you run it from. `RTC_ENV=/path/to/file` overrides both.

## Use

```bash
rtc
```

| Command | What it does |
|---|---|
| `rtc` | all items (`-a` or `-all` also work) |
| `rtc -n ubuntu` | names containing "ubuntu" (literal, ignores case) |
| `rtc -i 1a2b3c4d` | items by ID (first 4 or more characters of the hash) |
| `rtc -e` | items with a message, such as "Unregistered torrent" |
| `rtc --tracker example.org` | items from that tracker (full name, ignores case) |
| `rtc --show-trackers` | tracker names, each one once |
| `rtc -w` | watch incomplete items (stopped and paused too) until Ctrl+C |
| `rtc -w --interval 2` | refresh every 2 seconds (default: 5) |
| `rtc -w --once` | list incomplete items once |
| `rtc -t file.torrent -w` | add, then watch |
| `rtc -s asc` | oldest added first (default: newest first) |
| `rtc -s size` | largest first |
| `rtc -s size asc` | smallest first |
| `rtc --format pretty` | every field, one block per item |
| `rtc --format json \| jq '.[].name'` | raw values for scripts |
| `rtc -t file.torrent 'https://…'` | add torrents (quote URLs) |
| `rtc --flush` | delete `*.torrent` files in the watch folder |
| `rtc --flush -t file.torrent` | flush, then add |
| `rtc -i 1a2b3c4d --get -o ~/Downloads` | download that item |
| `rtc -n ubuntu --get` | download matching items into this folder |
| `rtc -i 1a2b3c4d -d` | remove from rtorrent, keep the data (`--delete`) |
| `rtc -i 1a2b3c4d -dd` | remove and **delete the data files** (`--delete-data`) |

`-w` redraws one table in place, showing speed and time remaining, over a single
SSH connection. If a refresh fails, the last results stay on screen. Items that
finish while you watch stay listed. When piped, or with `--format json` or
`pretty`, `-w` prints once.

Seeds is the number the tracker last reported, not the peers you are connected
to. `-` means unknown.

The table drops columns on narrow terminals. In terminals that support
hyperlinks, the name links to the item's URL. Use `pretty` to see URLs, save
paths and creation dates.

`--get` downloads over HTTPS using `HTTP_USER` and `HTTP_PSWD`. It lists the
files over SSH, resumes partial downloads (`*.part`), skips incomplete items,
and asks before downloading more than one match (`--yes` skips the question).

`-d` and `-dd` act on every item matched by `-i`, `-n`, `-e` or `--tracker`, and
refuse to run without one of them or with `--all`. They list the matches and ask first, even
for a single item; `--yes` skips the question. Deleted data cannot be recovered.
`-dd` warns when a matched item may share files with one you are keeping.

A message is not always permanent: during a tracker outage, `-e` also matches
healthy torrents. Read the messages before deleting.

## Tests

```bash
.venv/bin/pip install -e '.[test]'
```

```bash
.venv/bin/pytest
```

Tests use mocked SSH and HTTP, so they never contact the seedbox.
