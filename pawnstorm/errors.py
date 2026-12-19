"""Pawnstorm exceptions."""


class PawnstormError(Exception):
    """Base error for Pawnstorm."""


class BoardError(PawnstormError):
    """Raised by a board adapter when the DOM cannot be read or clicked."""


class EngineError(PawnstormError):
    """Raised by the engine wrapper (missing binary, bad move, ...)."""
