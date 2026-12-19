"""Command-line interface: the same run the GUI does, driven by flags.

Kept for scripting and for people who like terminals; the GUI is the
primary entry point (``pawnstorm`` with no arguments).
"""

from __future__ import annotations

import argparse
import asyncio
from typing import Optional, Sequence

from .config import RunConfig
from .errors import PawnstormError
from .runner import run


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pawnstorm", description="Pawnstorm on chess.com"
    )
    parser.add_argument("--url", default=RunConfig.url)
    parser.add_argument(
        "--color",
        choices=("white", "black", "both", "auto"),
        default=RunConfig.color,
        help=(
            "which side(s) Pawnstorm plays: white, black, both (default, "
            "self-play), or auto (the side at the bottom of the board)"
        ),
    )
    parser.add_argument(
        "--fen", default=None, help="load this FEN before playing"
    )
    parser.add_argument(
        "--flip",
        action="store_true",
        help="flip the board first, to play from the other side of the screen",
    )
    parser.add_argument("--max-plies", type=int, default=RunConfig.max_plies)
    parser.add_argument(
        "--stall-timeout",
        type=float,
        default=RunConfig.stall_timeout,
        help="give up if it is our turn and the position stops changing",
    )
    parser.add_argument(
        "--time-limit", type=float, default=RunConfig.time_limit
    )
    parser.add_argument(
        "--think",
        nargs=2,
        type=float,
        default=list(RunConfig.think),
        metavar=("MIN", "MAX"),
        help="random think time before each move, in seconds",
    )
    parser.add_argument(
        "--hesitation",
        nargs=2,
        type=float,
        default=list(RunConfig.hesitation),
        metavar=("MIN", "MAX"),
        help="extra pause taken occasionally, in seconds",
    )
    parser.add_argument("--headless", action="store_true")
    parser.add_argument(
        "--session",
        default=RunConfig.session,
        help="persistent profile directory (keeps the chess.com login)",
    )
    parser.add_argument(
        "--storage-state",
        default=None,
        metavar="FILE",
        help="seed the profile from a Playwright storage-state JSON",
    )
    parser.add_argument(
        "--save-session",
        default=None,
        metavar="FILE",
        help="write the session out to FILE once the board is up (portable login)",
    )
    parser.add_argument(
        "--cookie",
        action="append",
        default=[],
        metavar="NAME=VALUE",
        help="set one chess.com cookie before loading the page (repeatable)",
    )
    return parser


def config_from_args(args: argparse.Namespace) -> RunConfig:
    return RunConfig(
        url=args.url,
        color=args.color,
        fen=args.fen,
        flip=args.flip,
        max_plies=args.max_plies,
        stall_timeout=args.stall_timeout,
        time_limit=args.time_limit,
        think=tuple(args.think),
        hesitation=tuple(args.hesitation),
        headless=args.headless,
        session=args.session,
        storage_state=args.storage_state,
        save_session=args.save_session,
        cookies=tuple(args.cookie),
    )


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        asyncio.run(run(config_from_args(args)))
    except PawnstormError as exc:
        print(f"pawnstorm: {exc}")
        return 1
    except KeyboardInterrupt:
        print("pawnstorm: interrupted")
        return 130
    return 0
