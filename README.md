# Pawnstorm

A chess bot that reads board state from the DOM and plays moves via simulated
clicks with Playwright. Stockfish picks the moves; human-like randomised
timing plays them.

## Install (no cloning required)

Works on Windows, macOS and Linux. You only need Python 3.9+.

```sh
# from a downloaded copy of this folder
python -m pip install .

# or straight from a git URL, without ever cloning it yourself
python -m pip install "git+https://github.com/tanaymetry/pawnstorm.git"
```

> Linux only: some distros ship Tk separately — `sudo apt install python3-tk`
> (Debian/Ubuntu) or `sudo dnf install python3-tkinter` (Fedora).

Then, once, let Playwright install a browser (skip this if Google Chrome is
already installed — Pawnstorm prefers the real Chrome):

```sh
python -m playwright install chromium
```

### Stockfish

| OS | what to do |
| --- | --- |
| **Windows** | nothing — a binary is bundled and found automatically |
| **macOS** | `brew install stockfish` |
| **Linux** | `sudo apt install stockfish` (or `sudo dnf install stockfish`) |

Any Stockfish works: you can also point `STOCKFISH_PATH` at a binary from
https://github.com/official-stockfish/Stockfish/releases. If none is found,
the app tells you the exact command for your OS.

## Run the app

```sh
pawnstorm
```

That opens the window — no commands to type. (`python -m pawnstorm` does the
same if you prefer.)

## Using the GUI

Open the window, pick a **board** (analysis board, play-a-computer, or paste
a live game URL), choose **Play as** (Auto = the side at the bottom of the
board — i.e. you), pick a **pace** (Natural / Quick / Bullet), press
**Start**.

- **Start / Stop** — Stop ends the session cleanly; the browser and engine
  are always cleaned up.
- **LOG** — every move, retry and result, live. Green = game over / done,
  orange = a problem.
- **Advanced** — everything else the bot can do: think/hesitation ranges,
  Stockfish seconds per move, max plies, stall timeout, starting FEN, flip
  board, headless mode, raw cookies, profile folder, and importing/saving a
  portable login file.
- Editing a pace field switches the pace label to **Custom** — what you see
  in the fields is exactly what runs.

**First real game:** log in once in the window that opens. The session is
kept in `~/.pawnstorm-session`, so the next run is already logged in.

### Playing friends (and normal games)

1. Set **Board** to *Live game (paste URL)* and paste your challenge/game
   URL (e.g. `https://www.chess.com/game/live/123456789`).
2. **Play as**: Auto.
3. Start — the bot waits up to five minutes for the board, so you can accept
   the challenge after pressing Start.

What to expect:

- **Starting the game.** On `/play/computer` it clicks **Play** on the setup
  panel itself (that board is only a preview until the game starts).
- **Waiting is normal.** While your opponent thinks the bot just waits — the
  stall guard only counts down on *your* turn.
- **Offers.** A draw/takeback popup blocking the board is declined
  automatically so moves keep landing; answer those yourself in the window
  if you would rather respond.
- **Game over.** Checkmate/stalemate from the position; resignations, flags
  and abandonment from chess.com's game-over modal. Either way it stops and
  shows the result.
- **Fast time controls.** For blitz/bullet pick the **Bullet** pace (or
  Custom) so it doesn't flag.

## Command line (optional)

Everything is scriptable too — the GUI is just a front-end for the same run:

```sh
# self-play on the login-free analysis board
pawnstorm

# start from a position
pawnstorm --fen "7k/P7/8/8/8/8/8/7K w - - 0 1"

# one side, against whatever sits on the other side
pawnstorm --url https://www.chess.com/play/computer --color auto

# a real game
pawnstorm --url https://www.chess.com/game/live/123456789 --color auto
```

| flag | meaning |
| --- | --- |
| `--url` | page to drive (default `https://www.chess.com/analysis`) |
| `--color` | `white`, `black`, `both` (default, self-play) or `auto` (bottom side) |
| `--fen` | load this FEN before playing |
| `--flip` | flip the board first |
| `--think MIN MAX` | random think time before each move (default `0.7 2.6`s) |
| `--hesitation MIN MAX` | extra pause taken now and then (default `1.2 3.5`s) |
| `--time-limit` | Stockfish seconds per move (default `0.8`) |
| `--max-plies` | stop after this many plies (default `200`) |
| `--stall-timeout` | give up if it is our turn and the position stops changing (default `60`s) |
| `--headless` | run without a visible browser window |
| `--session` | persistent profile directory (default `~/.pawnstorm-session`) |
| `--storage-state FILE` | seed the profile from a saved session |
| `--save-session FILE` | write the session out once the board is up |
| `--cookie NAME=VALUE` | set one chess.com cookie before loading the page |

Timing is deliberately randomised — a fixed rhythm is exactly what a bot
looks like. Think times are jittered, one move in eight takes a longer
"hesitation", and the gap between the source and destination clicks varies
too.

The login can travel as a file instead of living in the profile:
`--save-session my-login.json` exports it, `--storage-state my-login.json`
loads it back later, on this machine or another. Keep that file out of
version control — it is a login. (The GUI does the same via *Import
login…* / *Save session as…*.)

You can also log in first and start the bot afterwards — and if you do click
around mid-run (login, a link, anything that reloads the page), the bot does
not crash: it waits for the board to render again and resumes. Sitting on the
login page, it waits up to five minutes for you to finish.

## How it works

- **Board adapter** (`pawnstorm/board/`): reads pieces from the DOM into a
  FEN string and clicks squares to move. The adapter is intentionally thin —
  concrete adapters only change CSS selectors (and, if needed, where side to
  move is read from).
- **Engine wrapper** (`pawnstorm/engine/stockfish.py`): finds a Stockfish
  binary (bundled folder, `STOCKFISH_PATH`, PATH, system locations) and runs
  it through python-chess's UCI interface.
- **Player loop** (`pawnstorm/player/loop.py`): derives side-to-move from the
  FEN, asks the engine for a move, clicks source then destination with
  randomised, human-like timing, and stops on game over.
- **Runner** (`pawnstorm/runner.py`): the whole session — navigation, login
  resilience, auto-start, offers, stall guard, results. The GUI
  (`pawnstorm/gui.py`) and the CLI (`pawnstorm/cli.py`) both drive it, so
  neither can drift from the other.
- **Browser** (`pawnstorm/browser.py`): launches a *persistent* Playwright
  context (`~/.pawnstorm-session` by default), so cookies/localStorage persist
  and the chess.com adapter can reuse a login session. Uses real Google Chrome
  when available, with the automation tells removed.

## Project layout

```
pawnstorm/
├── README.md
├── pyproject.toml           # install + `pawnstorm` command
├── pawnstorm/
│   ├── __init__.py
│   ├── main.py              # entry: GUI bare, CLI with flags
│   ├── gui.py               # Tkinter app (all options, live log)
│   ├── cli.py               # argparse front-end
│   ├── config.py            # RunConfig: everything a run needs
│   ├── runner.py            # the session loop (shared by GUI + CLI)
│   ├── errors.py
│   ├── browser.py           # persistent Playwright context
│   ├── engines/             # bundled Stockfish (Windows; mac/linux use system)
│   ├── board/
│   │   ├── base.py          # thin base adapter (FEN + clicks)
│   │   ├── chessboardjs.py  # chessboard.js adapter (selectors only)
│   │   └── chesscom.py      # chess.com adapter (square classes, coordinates)
│   ├── engine/
│   │   └── stockfish.py     # Stockfish via python-chess
│   └── player/
│       └── loop.py          # player loop
└── test/
    ├── index.html           # chessboard.js-style page on localhost:8000
    ├── self_play.py         # Pawnstorm vs Pawnstorm self-play test
    ├── test_autostart.py    # auto-start only ever fires on /play/ URLs
    ├── test_nav.py          # DOM reads survive a mid-read navigation
    └── test_turn.py         # side to move agrees with the board after a move
```

## Tests

The unit tests need no browser at all:

```sh
python -m pytest test/
```

The end-to-end regression serves `test/index.html` (a chessboard.js-style
page exposing `window._pawnstorm.fen`) on `localhost:8000`, plays 120 plies
of Pawnstorm vs Pawnstorm, and asserts after every move that the FEN read
from the DOM matches the page's own:

```sh
python test/self_play.py
```

Set `HEADLESS=1` to run it without a visible browser window.

## What the chess.com adapter has to know

chess.com's board is a `<wc-chess-board>` element, so `ChesscomAdapter`
(`pawnstorm/board/chesscom.py`) differs from the chessboard.js adapter in a
few ways:

- **Squares are classes, not attributes**: `.piece.wp.square-42`, where the
  digits are *file* then *rank* (`square-54` is e4), and empty squares have
  no element at all. Moves are clicked at coordinates computed from the board
  rectangle, offset randomly inside the cell so no two clicks are identical.
- **Side to move** comes from the move-list ply count (even = the side that
  started), or from the complete FEN chess.com publishes in a `[fen]`
  attribute whenever it matches the pieces on the board — that also supplies
  castling and en-passant rights, which piece placement alone cannot recover.
  Because chess.com repaints the board *before* the move list and that FEN
  catch up, a read right after a move waits for one of them to agree with the
  placement instead of reporting the previous side to move.
- **Selection has to settle**: after clicking a piece the adapter waits for
  the legal-move hints to render (retrying once) before the destination is
  clicked, otherwise chess.com deselects the piece again.
- **Promotions** open a picker; `after_move()` clicks `.promotion-piece.wq`.
- **Board orientation** (flipped boards) is read from the coordinates
  overlay, so the same code works from either side.
- **Themes do not matter**: pieces are recognised by their class and squares
  by computed coordinates, never by image or square colour, so the wood board
  and the default green/white one both work.

## Adding a new target

1. Subclass `BoardAdapter` in `pawnstorm/board/` and override only what the
   site actually needs — everything else (FEN assembly, turn handling, the
   click protocol) lives in the base class:
   - `PIECE_SELECTOR` / `SQUARE_SELECTOR` when the markup differs,
   - `read_turn` when side to move comes from somewhere else,
   - `click_square` when empty squares cannot be clicked as elements,
   - `select_square` when a selection needs to settle before the next click,
   - `after_move` for follow-up dialogs (promotions, …),
   - `is_game_over` for the site's result UI.
   `ChesscomAdapter` is the worked example; `ChessboardJsAdapter` shows how
   little is usually required.
2. Reuse the same `Player` loop, `runner.run()` and persistent
   `BrowserManager`; the persistent context keeps the login session across
   runs. Both the GUI and the CLI pick the new target up from the shared
   `RunConfig`.
