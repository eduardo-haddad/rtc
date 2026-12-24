"""Command line parsing."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from . import RtcError, remote
from .config import load_config
from .download import download_items
from .items import make_item, select, sort_items
from .output import render
from .upload import add_torrents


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
    show.add_argument("-d", "--downloading", action="store_true",
                      help="items that are not complete")
    show.add_argument("-a", "-all", "--all", action="store_true", help="all items (the default)")
    show.add_argument("-s", "--sort", nargs="+", choices=["added", "size", "asc", "desc"],
                      default=[], metavar="WORD",
                      help="sort by 'added' (default) or 'size', optionally followed by "
                           "'asc' or 'desc' (default: newest or largest first)")
    show.add_argument("--format", choices=["table", "pretty", "json"], default="table")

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
                     help="do not ask before downloading several items")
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
    filtered = args.downloading or args.name is not None or bool(args.id)
    changing = args.flush or bool(args.torrent)
    if changing and (filtered or args.all or args.get):
        parser.error("use -t/--flush separately from listing and --get")
    if args.get and not (args.name or args.id):
        parser.error("--get needs -i ID or -n STRING")
    if not args.get and (args.output or args.yes):
        parser.error("-o and -y only work with --get")

    config = load_config()

    if changing:
        if args.flush:
            remote.flush(config.ssh_host, config.watch_dir)
            print("Flushed *.torrent files from the watch folder")
        if args.torrent:
            return 1 if add_torrents(config.ssh_host, config.watch_dir, args.torrent) else 0
        return 0

    items = [make_item(r, config.hostname, config.userpath)
             for r in remote.query(config.ssh_host, config.rtcontrol)]
    items = sort_items(select(items, args.name, args.downloading, args.id),
                       sort_key, ascending)

    if args.get:
        dest = Path(args.output or ".").expanduser().resolve()
        return download_items(config, items, dest, args.yes)
    render(items, args.format, sort_key)
    return 0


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
