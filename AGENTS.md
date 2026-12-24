# Instructions for agents

`rtc` is a CLI that manages rtorrent on a seedbox, over SSH or on the seedbox
itself. It works on a real server, so mistakes can delete real data.

## Get context first

1. Read [docs/overview.md](docs/overview.md): architecture, main functions,
   `rtcontrol` pitfalls and the rules for changes.
2. Check `.env` for the server this checkout talks to (`REMOTE_SSH`,
   `HOSTNAME`, `USERNAME`, `USERPATH` and any overrides). Read it with the web password masked:

   ```bash
   sed -E 's/^([[:space:]]*(export[[:space:]]+)?HTTP_[A-Z_]+)[[:space:]]*=.*/\1=<hidden>/' .env
   ```

   If there is no `.env`, see [.env.example](.env.example) for the keys and ask
   the user to fill it in. `rtc` can also load it from `RTC_ENV` or
   `~/.config/rtc/.env`.

## Keep private things private

This repository is public.

- Never print, log or commit the value of `HTTP_PSWD`.
- Never put anything from `.env` into code, tests, docs, commit messages or
  requests to outside services. Tests use the made-up server in
  `tests/conftest.py`.
- Never commit `.env`.
- Tracker URLs and `.torrent` download URLs can contain passkeys. Do not request
  or print them.

## On the real server

- With `REMOTE_SSH=false`, this machine is the real server: commands and file
  changes act on its data directly.
- Listing is read-only and safe.
- Ask the user before anything that changes the server: `-t`, `--flush`, `-d`,
  `-dd`, or any direct command that writes or deletes.
- To check what a removal would match, run `rtcontrol` with `--dry-run`.

## Before you finish

- Run `.venv/bin/pytest`. Tests never contact the server.
- Update `README.md` and `docs/overview.md` when behaviour changes.
