"""Everything a Pawnstorm run needs, in one place.

The GUI and the CLI both build a :class:`RunConfig` and hand it to
``pawnstorm.runner.run()``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional, Tuple


@dataclass
class RunConfig:
    #: Page to drive: analysis board, /play/computer, or a live game URL.
    url: str = "https://www.chess.com/analysis"
    #: white | black | both | auto (auto = the side at the bottom of the board)
    color: str = "both"
    #: Optional starting position, loaded through the analysis board.
    fen: Optional[str] = None
    #: Flip the board before playing.
    flip: bool = False
    #: Stop after this many plies.
    max_plies: int = 200
    #: Give up if it is our turn and the position stops changing (seconds).
    stall_timeout: float = 60.0
    #: Stockfish seconds per move.
    time_limit: float = 0.8
    #: Random think time before each move, in seconds (min, max).
    think: Tuple[float, float] = (0.7, 2.6)
    #: Occasional extra pause, in seconds (min, max).
    hesitation: Tuple[float, float] = (1.2, 3.5)
    #: Run without a visible browser window.
    headless: bool = False
    #: Persistent profile directory -- this is what keeps the chess.com login.
    session: str = "~/.pawnstorm-session"
    #: Optional storage-state JSON to seed the profile with on launch.
    storage_state: Optional[str] = None
    #: Write the session out to this file once the board is up.
    save_session: Optional[str] = None
    #: Raw ``NAME=VALUE`` cookies to set before the page loads.
    cookies: Tuple[str, ...] = field(default_factory=tuple)
