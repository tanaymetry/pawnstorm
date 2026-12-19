"""Pawnstorm's minimalist desktop app.

Everything the CLI can do, without typing: pick a board, a side and a pace,
press Start, watch the log. Plain Tkinter, so it runs on Windows, macOS and
Linux with no extra dependencies.
"""

from __future__ import annotations

import asyncio
import queue
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from .config import RunConfig
from .engine.stockfish import find_stockfish
from .errors import EngineError, PawnstormError
from .runner import run

# -- look ----------------------------------------------------------------
BG = "#F4F2ED"  # warm paper
INK = "#22211F"
MUTED = "#8B8781"
LINE = "#DCD8D0"
ACCENT = "#2E6B4F"
CONSOLE = "#16171A"
CON_INK = "#D7D5D1"
CON_MUT = "#7E7A74"
CON_ERR = "#E08573"
CON_HI = "#8FC3A6"

if sys.platform == "darwin":
    FONT = ("Helvetica Neue", 13)
    FONT_SM = ("Helvetica Neue", 11)
    MONO = ("Menlo", 12)
else:
    FONT = ("Segoe UI", 10) if sys.platform == "win32" else ("DejaVu Sans", 10)
    FONT_SM = (FONT[0], max(FONT[1] - 1, 8))
    MONO = ("Consolas", 10) if sys.platform == "win32" else ("DejaVu Sans Mono", 10)

BOARDS = [
    ("Analysis board", "https://www.chess.com/analysis"),
    ("Play a computer", "https://www.chess.com/play/computer"),
    ("Live game (paste URL)", "https://www.chess.com/game/live/1"),
]
SIDES = ["Auto (bottom side)", "White", "Black", "Both (self-play)"]
SIDE_VALUE = {
    SIDES[0]: "auto",
    SIDES[1]: "white",
    SIDES[2]: "black",
    SIDES[3]: "both",
}
#: Which side makes sense for each board. The analysis board has no opponent
#: waiting, so "auto" there would play one move and then wait forever; the
#: other two boards are games where you sit at the bottom of the board.
BOARD_SIDE = {
    "Analysis board": SIDES[3],
    "Play a computer": SIDES[0],
    "Live game (paste URL)": SIDES[0],
}
# pace label -> (think min/max, hesitation min/max, seconds for the engine)
PACES = {
    "Natural": ((0.7, 2.6), (1.2, 3.5), 0.8),
    "Quick": ((0.3, 1.0), (0.8, 1.8), 0.4),
    "Bullet": ((0.1, 0.4), (0.3, 0.8), 0.15),
    "Custom": None,
}


class App:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.queue: "queue.Queue" = queue.Queue()
        self.stop = threading.Event()
        self.running = False
        self.adv_open = False
        self._closing = False
        self._close_deadline = 0.0
        self._applying_pace = False

        root.title("Pawnstorm")
        root.configure(bg=BG)
        root.minsize(560, 600)
        root.geometry("620x700")
        root.protocol("WM_DELETE_WINDOW", self._on_close)

        # -- state ------------------------------------------------------
        self.board = tk.StringVar(value=BOARDS[0][0])
        self.url = tk.StringVar(value=BOARDS[0][1])
        self.side = tk.StringVar(value=BOARD_SIDE[BOARDS[0][0]])
        self.pace = tk.StringVar(value="Natural")
        self.think_min = tk.StringVar(value="0.7")
        self.think_max = tk.StringVar(value="2.6")
        self.hes_min = tk.StringVar(value="1.2")
        self.hes_max = tk.StringVar(value="3.5")
        self.time_limit = tk.StringVar(value="0.8")
        self.max_plies = tk.StringVar(value="200")
        self.stall = tk.StringVar(value="60")
        self.fen = tk.StringVar(value="")
        self.cookies = tk.StringVar(value="")
        self.session = tk.StringVar(value="~/.pawnstorm-session")
        self.storage_state = tk.StringVar(value="")
        self.save_session = tk.StringVar(value="")
        self.headless = tk.BooleanVar(value=False)
        self.flip = tk.BooleanVar(value=False)

        self._build()

        for var in (
            self.think_min, self.think_max, self.hes_min, self.hes_max,
            self.time_limit,
        ):
            var.trace_add("write", self._on_pace_edited)

        self.root.after(100, self._poll)

    # -- layout --------------------------------------------------------
    def _build(self) -> None:
        outer = tk.Frame(self.root, bg=BG)
        outer.pack(fill="both", expand=True, padx=22, pady=(18, 14))

        # header: wordmark + status pill
        header = tk.Frame(outer, bg=BG)
        header.pack(fill="x")
        tk.Label(
            header, text="Pawnstorm", font=(FONT[0], FONT[1] + 4, "bold"),
            bg=BG, fg=INK,
        ).pack(side="left")
        self.pill = tk.Label(
            header, text=" idle", font=FONT_SM, bg="#D8D4CC", fg=MUTED,
            padx=8, pady=2,
        )
        self.pill.pack(side="right")

        tk.Frame(outer, bg=LINE, height=1).pack(fill="x", pady=(12, 14))

        # -- form -------------------------------------------------------
        form = tk.Frame(outer, bg=BG)
        form.pack(fill="x")
        form.columnconfigure(1, weight=1)

        def row(r: int, text: str) -> None:
            tk.Label(
                form, text=text, font=FONT_SM, bg=BG, fg=MUTED, anchor="e",
                width=16,
            ).grid(row=r, column=0, sticky="e", padx=(0, 12), pady=4)

        def entry(r: int, var: tk.Variable, placeholder: str = "") -> tk.Entry:
            e = tk.Entry(
                form, textvariable=var, font=FONT, bg="#FFFFFF", fg=INK,
                insertbackground=INK, relief="flat", highlightthickness=1,
                highlightbackground=LINE, highlightcolor=ACCENT,
            )
            e.grid(row=r, column=1, sticky="ew", pady=4)
            if placeholder:
                e.insert(0, placeholder)
            return e

        row(0, "Board")
        self._combo(
            form, 0, self.board, [b[0] for b in BOARDS],
            on_change=self._board_picked,
        )
        row(1, "Game URL")
        entry(1, self.url)
        row(2, "Play as")
        self._combo(form, 2, self.side, SIDES)
        row(3, "Pace")
        self._combo(form, 3, self.pace, list(PACES), on_change=self._pace_picked)

        # advanced drawer
        self.adv_btn = tk.Label(
            outer, text="  Advanced", font=FONT_SM, bg=BG, fg=MUTED,
            anchor="w", cursor="hand2",
        )
        self.adv_btn.pack(fill="x", pady=(14, 0))
        self.adv_btn.bind("<Button-1>", lambda _e: self._toggle_advanced())

        self.adv = tk.Frame(outer, bg=BG)
        self._build_advanced()

        # -- actions ----------------------------------------------------
        actions = tk.Frame(outer, bg=BG)
        actions.pack(fill="x", pady=(18, 0))
        self.start_btn = tk.Button(
            actions, text="Start", font=(FONT[0], FONT[1] + 1, "bold"),
            bg=ACCENT, fg="#FFFFFF", activebackground="#255843",
            activeforeground="#FFFFFF", relief="flat", padx=26, pady=7,
            command=self.start,
        )
        self.start_btn.pack(side="left")
        self.stop_btn = tk.Button(
            actions, text="Stop", font=FONT, bg="#E4E0D8", fg=MUTED,
            activebackground="#DAD5CC", activeforeground=INK, relief="flat",
            padx=18, pady=7, state="disabled", command=self.stop_run,
        )
        self.stop_btn.pack(side="left", padx=(10, 0))
        tk.Label(
            actions,
            text="log in once in the opened window — the session is kept",
            font=FONT_SM, bg=BG, fg=MUTED,
        ).pack(side="right")

        # -- log --------------------------------------------------------
        tk.Label(
            outer, text="LOG", font=(FONT_SM[0], FONT_SM[1], "bold"),
            bg=BG, fg=MUTED, anchor="w",
        ).pack(fill="x", pady=(16, 4))
        self.log = tk.Text(
            outer, font=MONO, bg=CONSOLE, fg=CON_INK, relief="flat",
            padx=12, pady=10, height=14, state="disabled",
            insertbackground=CON_INK, highlightthickness=0,
        )
        self.log.pack(fill="both", expand=True)
        self.log.tag_config("err", foreground=CON_ERR)
        self.log.tag_config("meta", foreground=CON_MUT)
        self.log.tag_config("hi", foreground=CON_HI)
        scroll = tk.Scrollbar(self.log, command=self.log.yview)
        self.log.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")

    def _build_advanced(self) -> None:
        form = tk.Frame(self.adv, bg=BG)
        form.pack(fill="x", pady=(4, 0))
        form.columnconfigure(1, weight=1)

        def row(r: int, text: str) -> None:
            tk.Label(
                form, text=text, font=FONT_SM, bg=BG, fg=MUTED, anchor="e",
                width=16,
            ).grid(row=r, column=0, sticky="e", padx=(0, 12), pady=3)

        def entry(r: int, var: tk.Variable) -> None:
            tk.Entry(
                form, textvariable=var, font=FONT, bg="#FFFFFF", fg=INK,
                insertbackground=INK, relief="flat", highlightthickness=1,
                highlightbackground=LINE, highlightcolor=ACCENT,
            ).grid(row=r, column=1, sticky="ew", pady=3)

        def pair(r: int, text: str, lo: tk.StringVar, hi: tk.StringVar) -> None:
            row(r, text)
            cell = tk.Frame(form, bg=BG)
            cell.grid(row=r, column=1, sticky="ew", pady=3)
            cell.columnconfigure((0, 1), weight=1)
            for i, var in enumerate((lo, hi)):
                tk.Entry(
                    cell, textvariable=var, font=FONT, bg="#FFFFFF", fg=INK,
                    insertbackground=INK, relief="flat", highlightthickness=1,
                    highlightbackground=LINE, highlightcolor=ACCENT,
                ).grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 6, 0))

        pair(0, "Think seconds", self.think_min, self.think_max)
        pair(1, "Hesitation", self.hes_min, self.hes_max)
        row(2, "Engine seconds")
        entry(2, self.time_limit)
        row(3, "Max plies")
        entry(3, self.max_plies)
        row(4, "Stall timeout")
        entry(4, self.stall)
        row(5, "Start FEN")
        entry(5, self.fen)
        row(6, "Cookies")
        entry(6, self.cookies)
        row(7, "Profile folder")
        entry(7, self.session)

        # file pickers + switches
        files = tk.Frame(form, bg=BG)
        files.grid(row=8, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        self._file_button(
            files, "Import login…", self.storage_state,
            filetypes=[("Login files", "*.json"), ("All files", "*.*")],
        ).pack(side="left")
        self._file_button(
            files, "Save session as…", self.save_session, save=True,
            filetypes=[("Login files", "*.json"), ("All files", "*.*")],
        ).pack(side="left", padx=(8, 0))

        switches = tk.Frame(form, bg=BG)
        switches.grid(row=9, column=0, columnspan=2, sticky="ew", pady=(10, 0))
        for text, var in (
            ("Flip board", self.flip),
            ("Headless (no window)", self.headless),
        ):
            tk.Checkbutton(
                switches, text=text, variable=var, font=FONT_SM, bg=BG,
                fg=INK, activebackground=BG, activeforeground=INK,
                highlightthickness=0, relief="flat", selectcolor="#FFFFFF",
            ).pack(side="left", padx=(0, 18))

    # -- small helpers -------------------------------------------------
    def _combo(
        self,
        parent: tk.Frame,
        row: int,
        var: tk.StringVar,
        values,
        on_change=None,
    ) -> tk.Widget:
        # Bound straight to the backing variable so what is shown and what
        # the config reads can never drift apart.
        box = ttk.Combobox(
            parent, textvariable=var, values=list(values),
            state="readonly", font=FONT,
        )
        box.grid(row=row, column=1, sticky="ew", pady=4)

        # A trace (rather than the selection event alone) so programmatic
        # changes behave exactly like user picks.
        if on_change:
            var.trace_add("write", lambda *_: on_change(var.get()))
        return box

    def _file_button(
        self, parent, text, var, save=False, filetypes=None
    ) -> tk.Button:
        def pick():
            if save:
                path = filedialog.asksaveasfilename(
                    parent=self.root, defaultextension=".json",
                    filetypes=filetypes or [],
                )
            else:
                path = filedialog.askopenfilename(
                    parent=self.root, filetypes=filetypes or []
                )
            if path:
                var.set(path)
        return tk.Button(
            parent, text=text, font=FONT_SM, bg="#E4E0D8", fg=INK,
            activebackground="#DAD5CC", activeforeground=INK, relief="flat",
            padx=10, pady=3, command=pick,
        )

    def _toggle_advanced(self) -> None:
        self.adv_open = not self.adv_open
        if self.adv_open:
            self.adv.pack(fill="x", pady=(2, 0))
            self.adv_btn.configure(text="  Advanced  \u25be")
        else:
            self.adv.pack_forget()
            self.adv_btn.configure(text="  Advanced")

    def _board_picked(self, label: str) -> None:
        for name, url in BOARDS:
            if name == label:
                self.url.set(url)
                break
        # Suggest the side that board can actually play (see BOARD_SIDE);
        # picking a board again re-suggests, picking the side yourself sticks.
        suggested = BOARD_SIDE.get(label)
        if suggested:
            self.side.set(suggested)

    def _pace_picked(self, label: str) -> None:
        preset = PACES.get(label)
        if preset is None:
            return
        self._applying_pace = True
        try:
            (t0, t1), (h0, h1), limit = preset
            self.think_min.set(str(t0))
            self.think_max.set(str(t1))
            self.hes_min.set(str(h0))
            self.hes_max.set(str(h1))
            self.time_limit.set(str(limit))
        finally:
            self._applying_pace = False

    def _on_pace_edited(self, *_args) -> None:
        if not self._applying_pace and self.pace.get() != "Custom":
            self.pace.set("Custom")

    # -- run -----------------------------------------------------------
    def _number(self, var: tk.StringVar, cast, label: str):
        try:
            return cast(var.get().strip())
        except ValueError:
            raise ValueError(f"{label} must be a number") from None

    def _collect(self) -> RunConfig:
        url = self.url.get().strip()
        if not url.startswith(("http://", "https://")):
            raise ValueError("Game URL must start with http:// or https://")
        color = SIDE_VALUE.get(self.side.get(), "both")
        cookies = tuple(
            c.strip() for c in self.cookies.get().split(",") if c.strip()
        )
        for c in cookies:
            if "=" not in c:
                raise ValueError(f"cookie must be NAME=VALUE, got {c!r}")
        return RunConfig(
            url=url,
            color=color,
            fen=self.fen.get().strip() or None,
            flip=self.flip.get(),
            max_plies=self._number(self.max_plies, int, "Max plies"),
            stall_timeout=self._number(self.stall, float, "Stall timeout"),
            time_limit=self._number(self.time_limit, float, "Engine seconds"),
            think=(
                self._number(self.think_min, float, "Think min"),
                self._number(self.think_max, float, "Think max"),
            ),
            hesitation=(
                self._number(self.hes_min, float, "Hesitation min"),
                self._number(self.hes_max, float, "Hesitation max"),
            ),
            headless=self.headless.get(),
            session=self.session.get().strip() or "~/.pawnstorm-session",
            storage_state=self.storage_state.get().strip() or None,
            save_session=self.save_session.get().strip() or None,
            cookies=cookies,
        )

    def start(self) -> None:
        if self.running:
            return
        try:
            config = self._collect()
        except ValueError as exc:
            messagebox.showerror("Pawnstorm", str(exc), parent=self.root)
            return
        try:
            find_stockfish()
        except EngineError as exc:
            messagebox.showerror("Stockfish not found", str(exc), parent=self.root)
            return

        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")
        self.stop.clear()
        self._set_running(True)
        threading.Thread(target=self._worker, args=(config,), daemon=True).start()

    def stop_run(self) -> None:
        self.stop.set()
        self._append_log("  .. stopping…", "meta")

    def _on_close(self) -> None:
        """Close the window without leaving a locked browser profile behind.

        A running session is asked to stop and given a moment to clean up;
        only then does the window go away.
        """
        if not self.running:
            self.root.destroy()
            return
        self.stop.set()
        if not self._closing:
            self._closing = True
            self._close_deadline = time.monotonic() + 15.0
            self._pump_close()

    def _pump_close(self) -> None:
        if not self.running:
            self.root.destroy()
        elif time.monotonic() < self._close_deadline:
            self.root.after(200, self._pump_close)
        else:
            self.root.destroy()  # the run refused to stop; leave anyway

    def _worker(self, config: RunConfig) -> None:
        def emit(line: str) -> None:
            self.queue.put(line)

        try:
            asyncio.run(run(config, emit=emit, stop=self.stop))
        except PawnstormError as exc:
            self.queue.put(f"! {exc}")
        except Exception as exc:  # never die silently
            self.queue.put(f"! unexpected error: {type(exc).__name__}: {exc}")
        finally:
            self.queue.put(None)  # run finished

    def _set_running(self, running: bool) -> None:
        self.running = running
        self.start_btn.configure(state="disabled" if running else "normal")
        self.stop_btn.configure(state="normal" if running else "disabled")
        if running:
            self.pill.configure(text=" running", bg="#CFE3D8", fg=ACCENT)
        else:
            self.pill.configure(text=" idle", bg="#D8D4CC", fg=MUTED)

    def _append_log(self, line: str, tag: str = None) -> None:
        self.log.configure(state="normal")
        self.log.insert("end", line + "\n", tag or ())
        self.log.see("end")
        self.log.configure(state="disabled")

    def _poll(self) -> None:
        try:
            while True:
                item = self.queue.get_nowait()
                if item is None:
                    self._set_running(False)
                    continue
                line = str(item)
                if line.lstrip().startswith("!"):
                    tag = "err"
                elif line.startswith("  .."):
                    tag = "meta"
                elif "game over" in line or line.startswith("reached"):
                    tag = "hi"
                else:
                    tag = None
                self._append_log(line, tag)
        except queue.Empty:
            pass
        self.root.after(100, self._poll)


def main() -> None:
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
