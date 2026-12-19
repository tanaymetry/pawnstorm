"""Stockfish engine wrapper around python-chess."""

from __future__ import annotations

import os
import shutil
import sys
from typing import Optional

import chess
import chess.engine

from ..errors import EngineError

#: Per-OS instructions for getting a Stockfish binary, shown when none is found.
INSTALL_HINT = {
    "win32": (
        "Download a Windows build from "
        "https://github.com/official-stockfish/Stockfish/releases and put "
        "stockfish.exe in the pawnstorm/engines folder (or set STOCKFISH_PATH)."
    ),
    "darwin": (
        "Install one with:  brew install stockfish   "
        "(or download from "
        "https://github.com/official-stockfish/Stockfish/releases)"
    ),
}.get(
    sys.platform,
    (
        "Install one with your package manager, e.g. "
        "'sudo apt install stockfish' (Debian/Ubuntu) or "
        "'sudo dnf install stockfish' (Fedora), or download from "
        "https://github.com/official-stockfish/Stockfish/releases"
    ),
)


def _engine_dirs() -> list:
    """Every directory that may contain a bundled Stockfish binary."""
    here = os.path.dirname(os.path.abspath(__file__))  # pawnstorm/engine/
    package_dir = os.path.dirname(here)  # pawnstorm/
    repo_dir = os.path.dirname(package_dir)  # checkout root (dev runs)
    return [
        os.path.join(package_dir, "engines"),  # packaged with the wheel
        os.path.join(repo_dir, "engines"),  # dev checkout
    ]


def find_stockfish(path: Optional[str] = None) -> str:
    """Locate a Stockfish binary.

    Resolution order: explicit path, ``STOCKFISH_PATH`` environment variable,
    a binary shipped inside Pawnstorm's own ``engines/`` folder, then
    ``stockfish`` on PATH and the usual system install locations
    (``/usr/games``, Homebrew, ...).
    """
    candidates = [path, os.environ.get("STOCKFISH_PATH")]

    for engines_dir in _engine_dirs():
        if os.path.isdir(engines_dir):
            for name in sorted(os.listdir(engines_dir)):
                if "stockfish" in name.lower():
                    candidates.append(os.path.join(engines_dir, name))

    candidates.append(shutil.which("stockfish"))
    candidates.extend(
        [
            "/usr/games/stockfish",
            "/usr/local/bin/stockfish",
            "/opt/homebrew/bin/stockfish",
        ]
    )

    for candidate in candidates:
        if candidate and os.path.exists(candidate):
            return candidate
    raise EngineError(f"Stockfish binary not found. {INSTALL_HINT}")


class StockfishEngine:
    def __init__(
        self,
        path: Optional[str] = None,
        time_limit: float = 1.0,
        skill_level: Optional[int] = None,
    ) -> None:
        self.path = find_stockfish(path)
        self.time_limit = time_limit
        self.skill_level = skill_level
        self._engine: Optional[chess.engine.SimpleEngine] = None

    def start(self) -> None:
        self._engine = chess.engine.SimpleEngine.popen_uci(self.path)
        if self.skill_level is not None:
            self._engine.configure({"Skill Level": self.skill_level})

    def play(self, board: chess.Board) -> Optional[chess.Move]:
        if self._engine is None:
            raise EngineError("engine not started; call start()")
        result = self._engine.play(board, chess.engine.Limit(time=self.time_limit))
        return result.move

    def close(self) -> None:
        if self._engine is not None:
            try:
                self._engine.quit()
            except Exception:
                pass
            self._engine = None

    def __enter__(self) -> "StockfishEngine":
        self.start()
        return self

    def __exit__(self, *exc) -> None:
        self.close()
