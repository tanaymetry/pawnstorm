"""Entry point: the GUI when launched bare, the CLI when given flags.

``pawnstorm``            -> the app
``pawnstorm --url ...``  -> the same run from a terminal, for scripting
"""

from __future__ import annotations

import sys
from typing import Optional, Sequence


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args:
        from .cli import main as cli_main

        return cli_main(args)
    from .gui import main as gui_main

    gui_main()
    return 0
