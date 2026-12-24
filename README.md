# rtc

Manage rtorrent on a seedbox: from your own computer over SSH, or on the seedbox
itself.

For architecture and notes for developers, see [docs/overview.md](docs/overview.md).

## Requirements on the seedbox

You need two programs on the seedbox. `rtc` installs neither:

1. **rtorrent**, the torrent client.
2. **[pyrosimple](https://kannibalox.github.io/pyrosimple/)**, a package of
   command line tools for rtorrent.

`rtcontrol` and `rtxmlrpc` are **not separate installs**. They are two of the
commands that come with pyrosimple:

| Command | `rtc` uses it to | If it is missing |
|---|---|---|
| `rtcontrol` | list and delete torrents | listing and deleting fail |
| `rtxmlrpc` | get seed counts | Seeds shows `-` |

`rtc` looks for both in `USERPATH/USERNAME/bin`.

pyrosimple is not in `pyproject.toml` because `rtc` only runs its commands and
never imports it.
To check the seedbox, with your own login in place of `user@host`:

```bash
ssh user@host '~/bin/rtcontrol --version; ls ~/bin/rtxmlrpc'
```

If `rtcontrol` is somewhere else, set `RTCONTROL` in `.env`; `rtxmlrpc` is
expected in the same folder.

## Install

These steps are for your own computer. To run `rtc` on the seedbox instead, see
[Run it on the seedbox](#run-it-on-the-seedbox).

You need Python 3.9 or newer, `ssh` and `scp`. From this folder:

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

Then edit `.env`.

### SSH keys (strongly recommended)

Set up an SSH key so that logins need no password. Without one, `ssh` asks for
your seedbox password every time you run `rtc`, and some commands ask more than
once:

| Command | Password prompts |
|---|---|
| listing, `-w`, `-d`, `-dd`, `--flush` | 1 |
| `-t` | 2 per torrent |
| `--get` | 1, plus 1 per item |

Options used together add up. To create a key and copy it to the seedbox, run
these, with `USERNAME` and `HOSTNAME` from your `.env` in place of `user@host`:

```bash
ssh-keygen -t ed25519
```

```bash
ssh-copy-id user@host
```

If you give the key a passphrase, `ssh-agent` can remember it for you.

### Where `.env` is read from

`rtc` looks for `.env` in this project folder, then in `~/.config/rtc/.env`,
wherever you run it from. `RTC_ENV=/path/to/file` overrides both.

## Run it on the seedbox

`REMOTE_SSH` in `.env` decides where `rtc` runs:

| `REMOTE_SSH` | `rtc` runs on | Reaches rtorrent |
|---|---|---|
| `true` (default) | your computer | over SSH |
| `false` | the seedbox | directly |

To install it there, log in to the seedbox and run:

```bash
git clone https://github.com/eduardo-haddad/rtc.git ~/rtc
```

```bash
cd ~/rtc && python3 -m venv .venv && .venv/bin/pip install -e .
```

```bash
cp -n .env.example .env && chmod 600 .env
```

Edit `.env`: set `REMOTE_SSH=false` and fill in `HOSTNAME`, `USERNAME` and
`USERPATH`, which are still used for server paths and web links. Leave
`HTTP_PSWD` empty. Then put `rtc` next to `rtcontrol`:

```bash
ln -s ~/rtc/.venv/bin/rtc ~/bin/rtc
```

Everything works the same, except that `--get` is refused: the files are already
on that machine, and `--format pretty` shows where. `-t` reads `.torrent` files
from the seedbox's disk.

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
| `rtc --active` | incomplete items (stopped and paused too) |
| `rtc -w` | watch incomplete items until Ctrl+C |
| `rtc -e -w` | watch any filtered list (`-a -w` for everything) |
| `rtc -w --interval 2` | refresh every 2 seconds (default: 5) |
| `rtc -w --once` | print the watched list once |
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

`-w` watches whatever the filters match. With no filter it watches `--active`,
and items that finish while you watch stay listed. It redraws one table in
place, showing speed and time remaining, over a single connection. If a
refresh fails, the last results stay on screen. A list longer than the terminal
is cut off at the bottom. When piped, or with `--format json` or `pretty`, `-w`
prints once.

Seeds is the number the tracker last reported, not the peers you are connected
to. `-` means unknown.

The table drops columns on narrow terminals. In terminals that support
hyperlinks, the name links to the item's URL. Use `pretty` to see URLs, save
paths and creation dates.

`--get` (only with `REMOTE_SSH=true`) downloads over HTTPS using `USERNAME` and `HTTP_PSWD`. It lists the
files over SSH, resumes partial downloads (`*.part`), skips incomplete items,
and asks before downloading more than one match (`--yes` skips the question).

`-d` and `-dd` act on every item matched by `-i`, `-n`, `-e`, `--tracker` or `--active`, and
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

Tests use mocked SSH and HTTP and a pretend rtorrent in a temporary folder, so
they never contact the seedbox.
