"""Pawnstorm: a chess bot that reads board state from the DOM and plays via Playwright."""

from .board.base import BoardAdapter
from .board.chessboardjs import ChessboardJsAdapter
from .board.chesscom import ChesscomAdapter
from .browser import BrowserManager
from .config import RunConfig
from .engine.stockfish import StockfishEngine
from .errors import BoardError, EngineError, PawnstormError
from .player.loop import Player
from .runner import run

__all__ = [
    "BoardAdapter",
    "ChessboardJsAdapter",
    "ChesscomAdapter",
    "BrowserManager",
    "RunConfig",
    "StockfishEngine",
    "Player",
    "BoardError",
    "EngineError",
    "PawnstormError",
    "run",
]
