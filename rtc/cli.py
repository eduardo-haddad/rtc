"""Command line parsing."""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

from . import RtcError, remote
from .config import Config, load_config
from .delete import delete_items
from .download import download_items
from .items import make_item, select, sort_items
from .output import render, render_trackers
from .runner import make_runner
from .upload import add_torrents
from .watch import Tracker, watch


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="rtc",
        allow_abbrev=False,
        description="Manage rtorrent on your seedbox over SSH.",
    )
    show = parser.add_argument_group("list")
    show.add_argument("-n", "--name", metavar="STRING",
                      help="items whose name contains STRING (ignores case)")
    show.add_argument("-i", "--id", nargs="+", action="extend", metavar="ID",
                      help="items by ID (the start of the info hash)")
    show.add_argument("-e", "--error", action="store_true",
                      help="items with a message, such as a tracker failure")
    show.add_argument("--tracker", metavar="NAME",
                      help="items from this tracker (full name, ignores case)")
    show.add_argument("--show-trackers", action="store_true",
                      help="list the tracker names, each one once")
    show.add_argument("--active", action="store_true",
                      help="items that are not complete, including stopped and paused")
    show.add_argument("-w", "--watch", action="store_true", dest="watching",
                      help="watch the filtered items until Ctrl+C (default: --active)")
    show.add_argument("-a", "-all", "--all", action="store_true", help="all items (the default)")
    show.add_argument("-s", "--sort", nargs="+", choices=["added", "size", "asc", "desc"],
                      default=[], metavar="WORD",
                      help="sort by 'added' (default) or 'size', optionally followed by "
                           "'asc' or 'desc' (default: newest or largest first)")
    show.add_argument("--format", choices=["table", "pretty", "json"], default="table")

    live = parser.add_argument_group("watch (with -w)")
    live.add_argument("--once", action="store_true",
                      help="print the list once instead of watching")
    live.add_argument("--interval", type=int, metavar="SECONDS",
                      help="time between refreshes (default: 5)")

    add = parser.add_argument_group("add")
    add.add_argument("-t", "--torrent", nargs="+", action="extend", metavar="FILE|URL",
                     help="upload .torrent files or URLs to the watch folder")
    add.add_argument("--flush", action="store_true",
                     help="delete *.torrent files in the watch folder (runs before -t)")

    get = parser.add_argument_group("download")
    get.add_argument("-g", "--get", action="store_true",
                     help="download the items matched by -i or -n over HTTPS")
    get.add_argument("-o", "--output", metavar="DIR",
                     help="where to save them (default: current directory)")
    get.add_argument("-y", "--yes", action="store_true",
                     help="do not ask before downloading several items or deleting")

    remove = parser.add_argument_group("delete (needs -i, -n, -e, --tracker or --active)").add_mutually_exclusive_group()
    remove.add_argument("-d", "--delete", action="store_true",
                        help="remove the matched items from rtorrent, keeping their data")
    remove.add_argument("-dd", "--delete-data", action="store_true",
                        help="remove the matched items AND delete their data files")
    return parser


def sort_order(parser: argparse.ArgumentParser, words: list[str]) -> tuple[str, bool]:
    """Turn the words after -s into (key, ascending)."""
    keys = [w for w in words if w in ("added", "size")]
    directions = [w for w in words if w in ("asc", "desc")]
    if len(keys) > 1 or len(directions) > 1:
        parser.error("-s takes one of added/size and one of asc/desc")
    return (keys or ["added"])[0], directions == ["asc"]


def run(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    sort_key, ascending = sort_order(parser, args.sort)

    # Listing everything is the default, so -a changes nothing.
    narrowed = args.name is not None or bool(args.id) or args.error or args.tracker is not None
    filtered = narrowed or args.active
    if args.active and args.all:
        parser.error("--active does not work with --all")
    changing = args.flush or bool(args.torrent)
    # -w is the one list option that can follow an upload.
    if changing and (narrowed or args.all or args.get or args.format != "table"):
        parser.error("-t/--flush can only be combined with -w")
    if args.tracker is not None and not args.tracker.strip():
        parser.error("--tracker needs a name")
    if args.show_trackers and (changing or args.watching or args.get or args.sort
                               or args.delete or args.delete_data):
        parser.error("--show-trackers only combines with filters and --format")
    if changing and args.active and not args.watching:
        parser.error("-t/--flush can only be combined with -w")
    if (args.once or args.interval is not None) and not args.watching:
        parser.error("--once and --interval only work with -w")
    if args.interval is not None and args.interval < 1:
        parser.error("--interval must be at least 1")
    if args.get and not (args.name or args.id):
        parser.error("--get needs -i ID or -n STRING")
    deleting = args.delete or args.delete_data
    if deleting:
        flag = "--delete-data" if args.delete_data else "--delete"
        if args.all:
            parser.error(f"{flag} does not work with --all")
        if not (args.id or args.error or args.tracker or args.active
                or (args.name or "").strip()):
            parser.error(f"{flag} needs -i ID, -n STRING, --tracker NAME, -e or --active")
        # A blank -n would otherwise widen -e to whatever it matches.
        if args.name is not None and not args.name.strip():
            parser.error(f"{flag} does not accept an empty -n")
        if args.watching or args.get or args.format != "table":
            parser.error(f"{flag} cannot be combined with -w, --get or --format")
    if args.output and not args.get:
        parser.error("-o only works with --get")
    if args.yes and not (args.get or deleting):
        parser.error("-y only works with --get, -d or -dd")

    # With nothing else asked for, -w watches what is still incomplete.
    if args.watching and not (filtered or args.all):
        args.active = True

    config = load_config()
    if args.get and not config.remote_ssh:
        raise RtcError("--get only works with REMOTE_SSH=true. The files are already on this "
                       "computer; --format pretty shows where.")
    runner = make_runner(config)

    status = 0
    started = None
    if changing:
        if args.flush:
            remote.flush(runner, config.watch_dir)
            print("Flushed *.torrent files from the watch folder")
        if args.torrent:
            started = time.time()
            if add_torrents(runner, config.watch_dir, args.torrent):
                status = 1
        if not args.watching:
            return status

    def to_items(records: list[dict]) -> list:
        items = [make_item(r, config.web_url, config.userpath) for r in records]
        return sort_items(select(items, args.name, False, args.id, args.error,
                                 args.tracker), sort_key, ascending)

    if deleting:
        with runner.session() as session:
            records = remote.query(session, config.rtcontrol)
            everything = [make_item(r, config.web_url, config.userpath) for r in records]
            matched = select(to_items(records), downloading=args.active)
            return delete_items(config, session, matched, everything,
                                args.delete_data, args.yes)

    # Watching needs a terminal; pipes and other formats get a single listing.
    if (args.watching and not args.once and not args.get
            and args.format == "table" and sys.stdout.isatty()):
        watch_items(config, runner, to_items, args.interval or 5,
                    Tracker(added_since=started) if args.active else None)
        return status

    items = to_items(remote.query(runner, config.rtcontrol))
    items = select(items, downloading=args.active)

    if args.get:
        dest = Path(args.output or ".").expanduser().resolve()
        return download_items(config, runner, items, dest, args.yes)
    if args.show_trackers:
        render_trackers(items, args.format)
        return status
    render(items, args.format, sort_key)
    return status


def watch_items(config: Config, runner: remote.Runner, to_items, interval: int,
                tracker: Tracker | None) -> None:
    """Watch the filtered items. A tracker narrows them to the incomplete ones."""
    with runner.session() as session:
        first = True

        def fetch() -> list:
            nonlocal first
            # Only the first query may stop to ask for a password.
            records = remote.query(session, config.rtcontrol,
                                   timeout=None if first else 30, prompt=first)
            first = False
            items = to_items(records)
            return items if tracker is None else tracker.pick(items)

        empty = "No matching items." if tracker is None else "No incomplete items."
        watch(fetch, interval, empty=empty)


def main(argv: list[str] | None = None) -> int:
    try:
        return run(argv)
    except RtcError as exc:
        print(f"rtc: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    except BrokenPipeError:
        # For example "rtc -a --format pretty | head".
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 0


if __name__ == "__main__":
    sys.exit(main())
