"""
Tama Engine - Train tab. Everything offline, everything free.

  Today        - a daily training plan built from your own games (Chess DNA)
  Puzzles      - rated puzzles: a starter pack, tactics from your reviewed games, and (optional)
                 the free Lichess puzzle database if you download it
  Woodpecker   - the same puzzle set again and again, faster every cycle, until the patterns stick
  Blunder Fix  - the positions where YOU went wrong, back again on a spaced-repetition schedule
  Openings     - drill opening lines move by move
  Chess DNA    - what all your reviewed games say about your play
"""
import csv
import io
import json
import random
import threading
import time
from pathlib import Path

import chess
from PySide6.QtCore import QObject, QThread, QTimer, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QComboBox, QFileDialog, QGridLayout, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
    QProgressBar, QPushButton, QSizePolicy, QStackedWidget, QVBoxLayout, QWidget,
)

import tama_coach
import tama_openings
from tama_coach import BarRow, CoachBubble, store
from tama_practice import BoardArea, BoardWidget, Marks, make_panel, panel_footer, section
from tama_review import LiveWorker, clear_layout

MODES = [("today", "Today"), ("puzzles", "Puzzles"), ("wood", "Woodpecker"),
         ("blunders", "Blunder Fix"), ("openings", "Openings"), ("dna", "Chess DNA")]
TILE_QSS = ("QPushButton { background:#232733; border:1px solid #2c3140; border-radius:9px; padding:8px 2px;"
            " font-weight:700; } QPushButton:checked { background:#14161b; border:2px solid #f2b544; color:#f2b544; }")
GREEN, RED = QColor(40, 160, 70), QColor(210, 50, 45)
IMPORT_MAX = 4000


# ---------------------------------------------------------------- Lichess puzzle import
def import_lichess(path, out_path, progress=None, max_keep=IMPORT_MAX, rng=None):
    """Read lichess_db_puzzle.csv(.zst) and keep an even spread of puzzles over all ratings."""
    rng = rng or random.Random(7)
    path = Path(path)
    if path.suffix == ".zst":
        try:
            import zstandard
        except ImportError as e:
            raise ValueError("To read the .zst file directly, run setup_tama.bat once more "
                             "(it installs 'zstandard'), or unpack it to .csv first.") from e
        fh = io.TextIOWrapper(zstandard.ZstdDecompressor().stream_reader(open(path, "rb")), encoding="utf-8")
    else:
        fh = open(path, encoding="utf-8", newline="")
    buckets = {}                                 # rating band -> reservoir
    per_band = max_keep // 24 + 1
    seen = 0
    with fh:
        reader = csv.reader(fh)
        for row in reader:
            if not row or row[0] == "PuzzleId" or len(row) < 8:
                continue
            seen += 1
            try:
                rating = int(row[3])
                popularity = int(row[5])
            except ValueError:
                continue
            if popularity < 60:
                continue
            band = min(23, max(0, (rating - 400) // 100))
            res = buckets.setdefault(band, [])
            item = {"id": "li-" + row[0], "fen": row[1], "moves": row[2].split(), "rating": rating,
                    "theme": row[7].replace(" ", ", "), "source": "Lichess", "first_is_opponent": True}
            if len(res) < per_band:
                res.append(item)
            else:
                j = rng.randrange(seen)
                if j < per_band:
                    res[j] = item
            if progress and seen % 50000 == 0:
                progress(seen)
    keep = [p for band in sorted(buckets) for p in buckets[band]]
    if not keep:
        raise ValueError("No puzzles found. Is this the Lichess puzzle file (lichess_db_puzzle.csv)?")
    Path(out_path).write_text(json.dumps(keep), encoding="utf-8")
    return len(keep), seen


class Importer(QObject):
    progress = Signal(int)
    done = Signal(str)

    def run(self, path):
        def work():
            try:
                n, seen = import_lichess(path, tama_coach.PUZZLE_FILES[1], progress=self.progress.emit)
                self.done.emit(f"Imported {n} puzzles (read {seen:,}).")
            except Exception as e:  # noqa: BLE001
                self.done.emit(f"Import failed: {e}")
        threading.Thread(target=work, daemon=True).start()


def wl(text):
    """A word-wrapped label that never makes the panel wider."""
    lbl = QLabel(text)
    lbl.setWordWrap(True)
    lbl.setTextFormat(Qt.RichText)
    lbl.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    return lbl


# ---------------------------------------------------------------- the tab
class TrainTab(QWidget):
    req_judge = Signal(str, str)
    req_stop = Signal()
    go_tab = Signal(int)            # ask the app to switch tabs (0 play, 2 review)

    def __init__(self):
        super().__init__()
        self.board = chess.Board()
        self.user = chess.WHITE
        self.accept = False          # does the board take a move right now?
        self.on_move = None          # callback(move) for the current drill
        self.selected = None
        self.drag_from = None
        self.marks = Marks()
        self.mode = "today"
        self.puzzle = None
        self.t0 = 0
        self.pending_judge = None

        self.view = BoardWidget()
        self.view.pressed.connect(self.on_press)
        self.view.released.connect(self.on_release)
        self.board_area = BoardArea(self.view)
        self.panel, side, self.nav_slot = make_panel()
        tiles = QGridLayout()
        tiles.setSpacing(6)
        self.tile_btns = {}
        for i, (key, name) in enumerate(MODES):
            b = QPushButton(name)
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setStyleSheet(TILE_QSS)
            b.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            b.setMinimumWidth(60)
            b.clicked.connect(lambda _=False, k=key: self.show_mode(k))
            tiles.addWidget(b, i // 3, i % 3)
            self.tile_btns[key] = b
        side.addLayout(tiles)
        self.coach = CoachBubble(56)
        self.coach.changed.connect(lambda: tama_coach.refresh_all_coaches(self.window()))
        side.addWidget(self.coach)
        self.pages = QStackedWidget()
        side.addWidget(self.pages, 1)
        side.addWidget(panel_footer())
        self.page = {}
        for key, _ in MODES:
            w = QWidget()
            lay = QVBoxLayout(w)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(8)
            self.pages.addWidget(w)
            self.page[key] = (w, lay)

        root = QHBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(12)
        root.addWidget(self.board_area, 1)
        root.addWidget(self.panel)

        self.thread = QThread()
        self.worker = LiveWorker()
        self.worker.moveToThread(self.thread)
        self.worker.judged.connect(self.on_judged)
        self.req_judge.connect(self.worker.judge)
        self.req_stop.connect(self.worker.stop, Qt.BlockingQueuedConnection)
        self.thread.start()
        self.importer = Importer()
        self.importer.progress.connect(lambda n: self.coach.say(f"Reading the Lichess file... {n:,} puzzles so far"))
        self.importer.done.connect(self.on_imported)
        self.show_mode("today")

    # ---------------------------------------------------------------- board input
    def set_board(self, board, user, accept=True, marks=None):
        self.board = board
        self.user = user
        self.accept = accept
        self.selected = None
        self.marks = marks or Marks()
        self.view.flipped = user == chess.BLACK
        self.redraw()

    def redraw(self):
        last = self.board.peek() if self.board.move_stack else None
        marks = Marks()
        marks.fills, marks.arrows, marks.badges = list(self.marks.fills), list(self.marks.arrows), list(self.marks.badges)
        if self.selected is not None:
            marks.fills.append((self.selected, QColor(60, 120, 220)))
        self.view.draw(self.board, marks, last, None, self.drag_from if self.view.drag_piece else None)
        self.update_bars()

    def update_bars(self, top="", bottom=""):
        names = {"today": "Daily plan", "puzzles": "Puzzle", "wood": "Woodpecker", "blunders": "Blunder Fix",
                 "openings": "Opening Trainer", "dna": "Chess DNA"}
        you = "K" if self.user == chess.WHITE else "k"
        opp = "k" if self.user == chess.WHITE else "K"
        to_move = self.board.turn == self.user and self.accept
        self.board_area.top.set(opp, names.get(self.mode, ""), "", "", False)
        self.board_area.bottom.set(you, "You", f"puzzle rating {store().data['puzzle_rating']}",
                                   "Your move" if to_move else "", to_move)

    def on_press(self, sq):
        if not self.accept or self.board.turn != self.user:
            return
        pc = self.board.piece_at(sq)
        if self.selected is not None and sq != self.selected:
            frm, self.selected = self.selected, None
            if self.try_move(frm, sq):
                return
        if pc and pc.color == self.user:
            self.selected = sq
            self.drag_from = sq
            self.view.start_drag(pc)
        else:
            self.selected = None
        self.redraw()

    def on_release(self, sq):
        self.view.end_drag()
        frm, self.drag_from = self.drag_from, None
        if frm is not None and sq != frm:
            self.selected = None
            if self.try_move(frm, sq):
                return
        self.redraw()

    def try_move(self, frm, to):
        pc = self.board.piece_at(frm)
        move = chess.Move(frm, to)
        if pc and pc.piece_type == chess.PAWN and chess.square_rank(to) in (0, 7):
            move.promotion = chess.QUEEN
        if move not in self.board.legal_moves or not self.on_move:
            return False
        self.accept = False
        self.on_move(move)
        return True

    def play_later(self, move, ms=450, then=None):
        def go():
            if move in self.board.legal_moves:
                self.board.push(move)
            self.redraw()
            if then:
                then()
        QTimer.singleShot(ms, go)

    def on_judged(self, fen, uci, loss, ev):
        cb, self.pending_judge = self.pending_judge, None
        if cb and cb[0] == fen:
            cb[1](uci, loss)

    # ---------------------------------------------------------------- modes
    def show_mode(self, key):
        self.mode = key
        for k, b in self.tile_btns.items():
            b.setChecked(k == key)
        self.pages.setCurrentWidget(self.page[key][0])
        self.accept = False
        self.on_move = None
        self.marks = Marks()
        getattr(self, f"build_{key}")()
        self.redraw()

    # ---- Today
    def plan_counts(self):
        return store().data["plan"].setdefault(tama_coach.today(), {})

    def bump(self, key, n=1):
        c = self.plan_counts()
        c[key] = c.get(key, 0) + n
        store().save()

    def build_today(self):
        _w, lay = self.page["today"]
        clear_layout(lay)
        d = store().data
        dna = dna_summary()
        due = len(store().due_mistakes())
        c = self.plan_counts()
        weak = dna.get("weak_phase")
        focus = f"Focus today: your <b>{weak}</b>." if weak else "Review a few games so I can personalise this."
        self.coach.say(f"Here's your plan for today. {focus}", f"Hi! I'm {tama_coach.coach_name()}")
        my_rating = dna.get("rating") or 1200
        top_line = dna.get("drill_line")
        tasks = []
        if due:
            tasks.append(("fixes", min(5, due), f"Fix {min(5, due)} of your own mistakes", "blunders"))
        tasks.append(("puzzles", 5 if weak != "endgame" else 3, "Solve puzzles", "puzzles"))
        tasks.append(("wood", 10, "Woodpecker: 10 puzzles of your set", "wood"))
        tasks.append(("opening", 1, f"Drill an opening{(': ' + top_line) if top_line else ''}", "openings"))
        tasks.append(("review", 1, "Review one of your games", "review"))
        tasks.append(("play", 1, f"Play a game vs the Maia-3 / human bot at ~{int(my_rating // 100 * 100 + 100)}", "play"))
        done_all = 0
        for key, goal, text, target in tasks:
            have = c.get(key, 0)
            done = have >= goal
            done_all += done
            row = QHBoxLayout()
            tick = QLabel("✅" if done else "⬜")
            row.addWidget(tick)
            lbl = QLabel(f"<b>{text}</b><br><span style='color:#9aa3b2;'>{min(have, goal)} / {goal}</span>")
            lbl.setWordWrap(True)
            lbl.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            row.addWidget(lbl, 1)
            if key == "play" and not done:
                b = QPushButton("Done")
                b.clicked.connect(lambda: (self.bump("play"), self.build_today()))
                row.addWidget(b)
            go = QPushButton("Go")
            go.setStyleSheet("background:#f2b544; color:#14161b; font-weight:800; border:none;")
            go.clicked.connect(lambda _=False, t=target: self.go(t))
            row.addWidget(go)
            lay.addLayout(row)
        bar = QProgressBar()
        bar.setMaximum(len(tasks))
        bar.setValue(done_all)
        bar.setFormat(f"{done_all} / {len(tasks)} done today")
        lay.addWidget(bar)
        streak = plan_streak(d["plan"], len(tasks))
        info = QLabel(f"🔥 Streak: {streak} day{'s' if streak != 1 else ''} &nbsp;·&nbsp; "
                      f"Puzzle rating {d['puzzle_rating']} &nbsp;·&nbsp; {len(d['reviews'])} game"
                      f"{'s' if len(d['reviews']) != 1 else ''} reviewed")
        info.setObjectName("playerDetail")
        info.setTextFormat(Qt.RichText)
        info.setWordWrap(True)
        lay.addWidget(info)
        lay.addStretch()
        self.set_board(chess.Board(), chess.WHITE, accept=False)

    def go(self, target):
        if target == "review":
            self.go_tab.emit(2)
        elif target == "play":
            self.go_tab.emit(0)
        else:
            self.show_mode(target)

    # ---- Puzzles (shared by Woodpecker)
    def build_puzzles(self):
        _w, lay = self.page["puzzles"]
        clear_layout(lay)
        row = QHBoxLayout()
        self.pz_filter = QComboBox()
        self.pz_filter.addItems(["All puzzles", "From my games", "Starter pack", "Lichess (imported)"])
        self.pz_filter.setCurrentIndex(store().data.get("pz_filter", 0))
        self.pz_filter.currentIndexChanged.connect(lambda i: (store().data.__setitem__("pz_filter", i), self.next_puzzle()))
        row.addWidget(self.pz_filter, 1)
        lay.addLayout(row)
        self.pz_info = QLabel()
        self.pz_info.setWordWrap(True)
        self.pz_info.setTextFormat(Qt.RichText)
        lay.addWidget(self.pz_info)
        row = QHBoxLayout()
        hint = QPushButton("Hint")
        hint.clicked.connect(self.puzzle_hint)
        sol = QPushButton("Solution")
        sol.clicked.connect(self.puzzle_solution)
        nxt = QPushButton("Next puzzle ➜")
        nxt.setStyleSheet("background:#f2b544; color:#14161b; font-weight:800; border:none;")
        nxt.clicked.connect(self.next_puzzle)
        row.addWidget(hint)
        row.addWidget(sol)
        row.addWidget(nxt, 2)
        lay.addLayout(row)
        lay.addWidget(section("More puzzles"))
        imp = QPushButton("Import Lichess puzzles...")
        imp.setToolTip("Download lichess_db_puzzle.csv.zst from database.lichess.org (free), then pick it here.")
        imp.clicked.connect(self.import_puzzles)
        lay.addWidget(imp)
        note = QLabel("Free: database.lichess.org → Puzzles → lichess_db_puzzle.csv.zst. "
                      f"Tama keeps {IMPORT_MAX:,} of them, spread over every rating. Your reviewed games add "
                      "their own tactics automatically.")
        note.setObjectName("playerDetail")
        note.setWordWrap(True)
        lay.addWidget(note)
        self.pz_counts = QLabel()
        self.pz_counts.setObjectName("playerDetail")
        lay.addWidget(self.pz_counts)
        lay.addStretch()
        self.next_puzzle()

    def puzzle_pool(self):
        allp = store().all_puzzles()
        f = store().data.get("pz_filter", 0) if self.mode == "puzzles" else 0
        if f == 1:
            allp = [p for p in allp if str(p.get("source", "")).startswith("your game")]
        elif f == 2:
            allp = [p for p in allp if p.get("source") == "starter"]
        elif f == 3:
            allp = [p for p in allp if p.get("source") == "Lichess"]
        return allp

    def next_puzzle(self):
        pool = self.puzzle_pool()
        me = store().data["puzzle_rating"]
        done = {k for k, v in store().data["puzzles"].items() if v.get("solved")}
        fresh = [p for p in pool if p["id"] not in done] or pool
        if not fresh:
            self.coach.say("No puzzles here yet. Review a game (its tactics land here) or import the Lichess set.")
            self.set_board(chess.Board(), chess.WHITE, accept=False)
            return
        fresh.sort(key=lambda p: abs(p.get("rating", 1200) - me))
        self.start_puzzle(random.choice(fresh[:max(1, min(12, len(fresh)))]))
        sources = {}
        for p in store().all_puzzles():
            s = "your games" if str(p.get("source", "")).startswith("your game") else p.get("source", "?")
            sources[s] = sources.get(s, 0) + 1
        if hasattr(self, "pz_counts"):
            try:
                self.pz_counts.setText("Available: " + ", ".join(f"{v} {k}" for k, v in sources.items()))
            except RuntimeError:
                pass

    def start_puzzle(self, p, done_cb=None):
        """done_cb(correct, seconds) - used by Woodpecker; normal puzzles update your rating."""
        self.puzzle = dict(p)
        self.puzzle_done_cb = done_cb
        self.pz_failed = False
        self.pz_step = 0
        board = chess.Board(p["fen"])
        moves = [chess.Move.from_uci(u) for u in p["moves"]]
        if p.get("first_is_opponent"):
            user = not board.turn
            self.pz_moves = moves[1:]
            self.set_board(board, user, accept=False)
            self.play_later(moves[0], 600, then=self.puzzle_ready)
        else:
            self.pz_moves = moves
            self.set_board(board, board.turn, accept=False)
            self.puzzle_ready()
        side = "White" if self.user == chess.WHITE else "Black"
        rating = p.get("rating", "?")
        src = p.get("source", "")
        src = "from your game" if str(src).startswith("your game") else src
        self.coach.say(f"<b>{side} to move.</b> Find the best move."
                       + (" Your opponent missed this in the game!" if p.get("missed") else ""),
                       f"Puzzle · {rating}")
        self.set_pz_info(f"Rating <b>{rating}</b> · {src} &nbsp;|&nbsp; you: <b>{store().data['puzzle_rating']}</b>")

    def set_pz_info(self, text):
        for attr in ("pz_info", "wd_info"):
            lbl = getattr(self, attr, None)
            try:
                if lbl is not None and lbl.isVisible() is not None:
                    lbl.setText(text)
            except RuntimeError:
                pass

    def puzzle_ready(self):
        self.t0 = time.time()
        self.accept = True
        self.on_move = self.puzzle_move
        self.redraw()

    def puzzle_move(self, move):
        expected = self.pz_moves[self.pz_step] if self.pz_step < len(self.pz_moves) else None
        b = self.board.copy()
        b.push(move)
        if move == expected or b.is_checkmate():
            self.board.push(move)
            self.marks = Marks()
            self.marks.fills.append((move.to_square, GREEN))
            self.pz_step += 1
            if self.pz_step >= len(self.pz_moves) or b.is_checkmate():
                self.puzzle_finished(True)
                return
            reply = self.pz_moves[self.pz_step]
            self.pz_step += 1
            self.coach.say("✅ Correct, keep going!", "Puzzle")
            self.redraw()
            self.play_later(reply, 450, then=self.puzzle_ready)
            return
        # single-move puzzles from engines: another move might be just as good - ask Stockfish
        if len(self.pz_moves) == 1 and not self.puzzle.get("first_is_opponent"):
            fen = self.board.fen()
            self.coach.say("Checking your move...", "Puzzle")
            self.pending_judge = (fen, lambda uci, loss: self._judged_puzzle(move, loss))
            self.req_judge.emit(fen, move.uci())
            return
        self.puzzle_wrong(move)

    def _judged_puzzle(self, move, loss):
        if 0 <= loss <= 3:
            self.board.push(move)
            self.puzzle_finished(True, alt=True)
        else:
            self.puzzle_wrong(move)

    def puzzle_wrong(self, move):
        self.pz_failed = True
        self.marks = Marks()
        self.marks.fills.append((move.to_square, RED))
        self.coach.say(f"✗ {self.board.san(move)} isn't it. Try again, or press Solution.", "Not quite")
        self.accept = True
        self.redraw()

    def puzzle_finished(self, correct, alt=False):
        secs = time.time() - self.t0
        p = self.puzzle
        ok = correct and not self.pz_failed
        if self.puzzle_done_cb:
            self.puzzle_done_cb(ok, secs)
        else:
            before = store().data["puzzle_rating"]
            store().puzzle_result(p["id"], p.get("rating", 1200), ok, secs)
            diff = store().data["puzzle_rating"] - before
            self.bump("puzzles")
            theme = p.get("theme", "")
            self.coach.say((f"✅ Solved in {secs:.0f}s{' (another winning move works too)' if alt else ''}! "
                            if ok else "Solved, but not on the first try. ")
                           + f"Rating {store().data['puzzle_rating']} ({diff:+d}). "
                           + (f"<span style='color:#6b7280;'>Theme: {theme}</span>" if theme else ""), "Puzzle")
            self.set_pz_info(f"Rating <b>{p.get('rating', '?')}</b> · you: <b>{store().data['puzzle_rating']}</b>")
        self.accept = False
        line = [chess.Move.from_uci(u) for u in p.get("line", [])]
        if line and not p.get("first_is_opponent"):
            self.marks.arrows = []
        self.redraw()

    def puzzle_hint(self):
        if self.puzzle and self.pz_step < len(self.pz_moves) and self.accept:
            self.pz_failed = True
            m = self.pz_moves[self.pz_step]
            self.marks = Marks()
            self.marks.fills.append((m.from_square, QColor(60, 120, 220)))
            self.coach.say(f"Look at your {chess.piece_name(self.board.piece_at(m.from_square).piece_type)}.", "Hint")
            self.redraw()

    def puzzle_solution(self):
        if not self.puzzle or self.pz_step >= len(self.pz_moves) or not self.accept:
            return
        self.pz_failed = True
        m = self.pz_moves[self.pz_step]
        self.marks = Marks()
        self.marks.arrows.append((m.from_square, m.to_square, GREEN, 0.15))
        self.coach.say(f"The move is <b>{self.board.san(m)}</b>. Play it on the board to continue.", "Solution")
        self.redraw()

    def import_puzzles(self):
        path, _ = QFileDialog.getOpenFileName(self, "Lichess puzzle file", str(Path.home() / "Downloads"),
                                              "Lichess puzzles (*.csv *.zst);;All files (*)")
        if path:
            self.coach.say("Reading the Lichess file. This takes a minute or two...", "Import")
            self.importer.run(path)

    def on_imported(self, msg):
        self.coach.say(msg, "Import")
        if self.mode == "puzzles":
            self.next_puzzle()

    # ---- Woodpecker
    def build_wood(self):
        _w, lay = self.page["wood"]
        clear_layout(lay)
        wd = store().data["woodpecker"]
        if not wd.get("set"):
            self.coach.say("Woodpecker: pick a set of puzzles and solve the <b>same set</b> again and again. "
                           "Each cycle you get faster, until the patterns are automatic.", "Woodpecker")
            row = QHBoxLayout()
            self.wd_size = QComboBox()
            self.wd_size.addItems(["10 puzzles", "20 puzzles", "30 puzzles", "50 puzzles"])
            self.wd_size.setCurrentIndex(1)
            row.addWidget(self.wd_size, 1)
            mk = QPushButton("Create my set")
            mk.setStyleSheet("background:#f2b544; color:#14161b; font-weight:800; border:none;")
            mk.clicked.connect(self.create_wood)
            row.addWidget(mk)
            lay.addLayout(row)
            lay.addStretch()
            self.set_board(chess.Board(), chess.WHITE, accept=False)
            return
        cur = wd.setdefault("current", {"i": 0, "correct": 0, "seconds": 0})
        n = len(wd["set"])
        cycles = wd.get("cycles", [])
        self.wd_info = QLabel()
        self.wd_info.setTextFormat(Qt.RichText)
        lay.addWidget(self.wd_info)
        prog = QProgressBar()
        prog.setMaximum(n)
        prog.setValue(cur["i"])
        prog.setFormat(f"Cycle {len(cycles) + 1}: {cur['i']} / {n}")
        self.wd_prog = prog
        lay.addWidget(prog)
        lay.addWidget(section("Your cycles"))
        if cycles:
            for k, c in enumerate(cycles, 1):
                lay.addWidget(wl(f"Cycle {k}: <b>{c['correct']}/{n}</b> correct in "
                                     f"<b>{tama_coach.fmt_secs(c['seconds'])}</b> &nbsp;<span style='color:#6b7280;'>"
                                     f"{c.get('date', '')}</span>"))
        else:
            lay.addWidget(wl("<span style='color:#6b7280;'>No finished cycle yet.</span>"))
        row = QHBoxLayout()
        reset = QPushButton("New set")
        reset.clicked.connect(self.reset_wood)
        row.addWidget(reset)
        row.addStretch()
        lay.addLayout(row)
        lay.addStretch()
        best = min((c["seconds"] for c in cycles), default=None)
        goal = f" Beat {tama_coach.fmt_secs(best * 0.8)} this cycle!" if best else ""
        self.coach.say(f"Same {n} puzzles every cycle.{goal}", "Woodpecker")
        self.next_wood()

    def create_wood(self):
        n = [10, 20, 30, 50][self.wd_size.currentIndex()]
        me = store().data["puzzle_rating"]
        pool = sorted(store().all_puzzles(), key=lambda p: abs(p.get("rating", 1200) - (me - 100)))
        chosen = pool[:max(n * 2, n)]
        random.shuffle(chosen)
        store().data["woodpecker"] = {"set": [p["id"] for p in chosen[:n]], "cycles": [],
                                      "current": {"i": 0, "correct": 0, "seconds": 0}}
        store().save()
        self.build_wood()

    def reset_wood(self):
        store().data["woodpecker"] = {}
        store().save()
        self.build_wood()

    def next_wood(self):
        wd = store().data["woodpecker"]
        by_id = {p["id"]: p for p in store().all_puzzles()}
        cur = wd["current"]
        ids = [i for i in wd["set"] if i in by_id]
        if not ids:
            self.coach.say("Your set's puzzles are gone. Make a new set.", "Woodpecker")
            return
        if cur["i"] >= len(ids):
            return
        p = by_id[ids[cur["i"]]]
        self.start_puzzle(p, done_cb=self.wood_done)
        self.coach.say(f"Puzzle {cur['i'] + 1} of {len(ids)}. Speed matters, but be accurate.", "Woodpecker")
        self.set_pz_info(f"Cycle {len(wd.get('cycles', [])) + 1} · solved {cur['correct']} so far · "
                         f"time {tama_coach.fmt_secs(cur['seconds'])}")

    def wood_done(self, ok, secs):
        wd = store().data["woodpecker"]
        cur = wd["current"]
        cur["i"] += 1
        cur["correct"] += 1 if ok else 0
        cur["seconds"] += secs
        self.bump("wood")
        n = len(wd["set"])
        if cur["i"] >= n:
            wd.setdefault("cycles", []).append({"correct": cur["correct"], "seconds": round(cur["seconds"]),
                                                "date": tama_coach.today()})
            wd["current"] = {"i": 0, "correct": 0, "seconds": 0}
            store().save()
            self.coach.say(f"🎉 Cycle done: {cur['correct']}/{n} in {tama_coach.fmt_secs(cur['seconds'])}. "
                           "Rest a bit, then go again faster!", "Woodpecker")
            QTimer.singleShot(1500, self.build_wood)
            return
        store().save()
        self.coach.say(("✅ " if ok else "✗ ") + "Next one coming...", "Woodpecker")
        try:
            self.wd_prog.setValue(cur["i"])
            self.wd_prog.setFormat(f"Cycle {len(wd.get('cycles', [])) + 1}: {cur['i']} / {n}")
        except RuntimeError:
            pass
        QTimer.singleShot(900, self.next_wood)

    # ---- Blunder Fix
    def build_blunders(self):
        _w, lay = self.page["blunders"]
        clear_layout(lay)
        all_m = store().data["mistakes"]
        due = store().due_mistakes()
        self.bf_queue = list(due)
        random.shuffle(self.bf_queue)
        self.bf_info = QLabel()
        self.bf_info.setWordWrap(True)
        self.bf_info.setTextFormat(Qt.RichText)
        lay.addWidget(self.bf_info)
        row = QHBoxLayout()
        show = QPushButton("Show answer")
        show.clicked.connect(self.bf_show)
        nxt = QPushButton("Next ➜")
        nxt.setStyleSheet("background:#f2b544; color:#14161b; font-weight:800; border:none;")
        nxt.clicked.connect(self.bf_next)
        row.addWidget(show)
        row.addWidget(nxt, 2)
        lay.addLayout(row)
        lay.addWidget(section("Your mistake bank"))
        boxes = [0] * len(tama_coach.REVIEW_BOXES)
        for m in all_m:
            boxes[m.get("box", 0)] += 1
        learned = sum(boxes[3:])
        stats = QLabel(f"{len(all_m)} positions from your games · <b>{len(due)}</b> due today · "
                       f"<b>{learned}</b> learned (fixed 3+ times in a row)")
        stats.setWordWrap(True)
        lay.addWidget(stats)
        allb = QPushButton("Practice all (not only due)")
        allb.clicked.connect(lambda: (setattr(self, "bf_queue", random.sample(all_m, len(all_m))), self.bf_next()))
        lay.addWidget(allb)
        lay.addStretch()
        if not all_m:
            self.coach.say("No mistakes saved yet. Review your games in <b>Game Review</b>; every mistake and "
                           "blunder you make lands here so you can fix it.", "Blunder Fix")
            self.set_board(chess.Board(), chess.WHITE, accept=False)
            return
        self.bf_next()

    def bf_next(self):
        if not self.bf_queue:
            self.coach.say("All caught up for today! 💪 Come back tomorrow; positions return on a schedule "
                           "(1, 2, 4, 7, 15, 30 days).", "Blunder Fix")
            self.set_board(self.board, self.user, accept=False)
            return
        m = self.bf_queue.pop()
        self.bf = m
        self.bf_tries = 0
        b = chess.Board(m["fen"])
        played = chess.Move.from_uci(m["played"])
        self.set_board(b, b.turn)
        self.on_move = self.bf_move
        self.coach.say(f"In <b>{m['game']}</b> you played <b>{b.san(played)}</b> here ({m['label']}). "
                       "Find a better move!", "Blunder Fix")
        try:
            self.bf_info.setText(f"<span style='color:#9aa3b2;'>{len(self.bf_queue)} more in the queue</span>")
        except RuntimeError:
            pass

    def bf_move(self, move):
        m = self.bf
        if move.uci() == m["best"]:
            self._bf_result(move, 0.0)
            return
        fen = self.board.fen()
        self.coach.say("Checking...", "Blunder Fix")
        self.pending_judge = (fen, lambda uci, loss: self._bf_result(move, loss))
        self.req_judge.emit(fen, move.uci())

    def _bf_result(self, move, loss):
        m = self.bf
        b = self.board
        san = b.san(move)
        best = chess.Move.from_uci(m["best"])
        if 0 <= loss <= 5:
            first = self.bf_tries == 0
            store().grade_mistake(m["id"], first)
            self.bump("fixes")
            self.marks = Marks()
            self.marks.fills.append((move.to_square, GREEN))
            b.push(move)
            self.coach.say(f"✅ <b>{san}</b> fixes it!" + ("" if move == best else f" (The engine's top move was "
                                                                                    f"{chess.Board(m['fen']).san(best)}.)")
                           + (" See you again in a few days." if first else " Next time on the first try!"),
                           "Fixed")
            self.accept = False
            self.redraw()
            return
        self.bf_tries += 1
        self.marks = Marks()
        self.marks.fills.append((move.to_square, RED))
        if move.uci() == m["played"]:
            msg = "That's the same move you played in the game! Try something else."
        else:
            msg = f"✗ {san} isn't good enough. Try again, or Show answer."
        self.coach.say(msg, "Not quite")
        self.accept = True
        self.redraw()

    def bf_show(self):
        m = getattr(self, "bf", None)
        if not m or not self.accept:
            return
        self.bf_tries += 1
        best = chess.Move.from_uci(m["best"])
        b = chess.Board(m["fen"])
        line = [chess.Move.from_uci(u) for u in m.get("line", [])]
        try:
            text = b.variation_san(line[:6])
        except Exception:  # noqa: BLE001
            text = b.san(best)
        self.marks = Marks()
        self.marks.arrows.append((best.from_square, best.to_square, GREEN, 0.15))
        why = m.get("why", "")
        self.coach.say(f"Best was <b>{b.san(best)}</b>: {text}<br><span style='color:#555;'>{why}</span><br>"
                       "Play it on the board.", "Answer")
        self.redraw()

    # ---- Openings
    def build_openings(self):
        _w, lay = self.page["openings"]
        clear_layout(lay)
        self.lines = tama_openings.all_lines()
        prog = store().data["openings"]
        row = QHBoxLayout()
        self.op_side = QComboBox()
        self.op_side.addItems(["All lines", "Lines as White", "Lines as Black"])
        self.op_side.currentIndexChanged.connect(self.fill_lines)
        row.addWidget(self.op_side, 1)
        lay.addLayout(row)
        self.op_list = QListWidget()
        self.op_list.setMinimumHeight(200)
        self.op_list.itemDoubleClicked.connect(lambda _: self.start_line())
        lay.addWidget(self.op_list, 1)
        row = QHBoxLayout()
        go = QPushButton("Drill this line")
        go.setStyleSheet("background:#f2b544; color:#14161b; font-weight:800; border:none;")
        go.clicked.connect(self.start_line)
        row.addWidget(go, 2)
        hint = QPushButton("Hint")
        hint.clicked.connect(self.op_hint)
        row.addWidget(hint)
        lay.addLayout(row)
        self.op_info = QLabel()
        self.op_info.setObjectName("playerDetail")
        self.op_info.setWordWrap(True)
        lay.addWidget(self.op_info)
        self.fill_lines()
        learned = sum(1 for v in prog.values() if v.get("perfect", 0) >= 2)
        self.coach.say(f"Pick a line and play <b>your</b> side; I'll play the other. Play it perfectly twice to "
                       f"mark it learned. Learned: {learned}/{len(self.lines)}.", "Opening Trainer")
        self.set_board(chess.Board(), chess.WHITE, accept=False)

    def fill_lines(self):
        prog = store().data["openings"]
        side = {0: None, 1: "white", 2: "black"}[self.op_side.currentIndex()]
        self.op_list.clear()
        mine = {}
        for r in store().data["reviews"]:
            mine[r.get("opening", "")] = mine.get(r.get("opening", ""), 0) + 1
        for ln in self.lines:
            if side and ln["side"] != side:
                continue
            p = prog.get(ln["id"], {})
            mark = "✅" if p.get("perfect", 0) >= 2 else ("◐" if p.get("runs") else "○")
            played = any(ln["name"].split(":")[0].lower() in k.lower() for k in mine if k)
            it = QListWidgetItem(f"{mark}  {ln['name']}  ·  as {ln['side']}" + ("   ★ you play this" if played else ""))
            it.setData(Qt.UserRole, ln["id"])
            self.op_list.addItem(it)
        if self.op_list.count():
            self.op_list.setCurrentRow(0)

    def start_line(self):
        it = self.op_list.currentItem()
        if not it:
            return
        ln = next(x for x in self.lines if x["id"] == it.data(Qt.UserRole))
        self.op = ln
        self.op_i = 0
        self.op_mistakes = 0
        user = chess.WHITE if ln["side"] == "white" else chess.BLACK
        self.set_board(chess.Board(), user, accept=False)
        self.coach.say(f"<b>{ln['name']}</b>. You play {ln['side']}.", "Opening Trainer")
        self.op_continue()

    def op_continue(self):
        ln = self.op
        if self.op_i >= len(ln["moves"]):
            p = store().data["openings"].setdefault(ln["id"], {"runs": 0, "perfect": 0})
            p["runs"] += 1
            p["perfect"] = p.get("perfect", 0) + 1 if self.op_mistakes == 0 else 0
            p["last"] = tama_coach.today()
            store().save()
            self.bump("opening")
            learned = p["perfect"] >= 2
            self.coach.say(("🎉 Perfect run! " if self.op_mistakes == 0 else f"Line done with {self.op_mistakes} "
                            "slip(s). ") + ("This line is learned ✅" if learned else "Again for a perfect run!"),
                           "Opening Trainer")
            self.accept = False
            self.fill_lines()
            self.redraw()
            return
        m = ln["moves"][self.op_i]
        if self.board.turn == self.user:
            self.accept = True
            self.on_move = self.op_move
            self.redraw()
        else:
            self.op_i += 1
            self.play_later(m, 380, then=self.op_continue)

    def op_move(self, move):
        want = self.op["moves"][self.op_i]
        if move == want:
            self.board.push(move)
            self.op_i += 1
            self.marks = Marks()
            self.op_info.setText(f"Move {self.op_i} / {len(self.op['moves'])}")
            self.redraw()
            self.op_continue()
            return
        self.op_mistakes += 1
        self.marks = Marks()
        self.marks.fills.append((move.to_square, RED))
        self.coach.say(f"✗ {self.board.san(move)} isn't the line. Think about what this opening wants (Hint shows it).",
                       "Opening Trainer")
        self.accept = True
        self.redraw()

    def op_hint(self):
        if getattr(self, "op", None) and self.accept and self.op_i < len(self.op["moves"]):
            m = self.op["moves"][self.op_i]
            self.op_mistakes += 1
            self.marks = Marks()
            self.marks.arrows.append((m.from_square, m.to_square, GREEN, 0.15))
            self.coach.say(f"The book move is <b>{self.board.san(m)}</b>.", "Hint")
            self.redraw()

    # ---- Chess DNA
    def build_dna(self):
        _w, lay = self.page["dna"]
        clear_layout(lay)
        d = dna_summary()
        if not d.get("games"):
            self.coach.say("Your Chess DNA appears after you review some games in Game Review "
                           "(5+ gives a good picture).", "Chess DNA")
            lay.addStretch()
            self.set_board(chess.Board(), chess.WHITE, accept=False)
            return
        self.coach.say(d["coach"], "Chess DNA")
        score = f" · score {d['score']:.0f}%" if d.get("score") is not None else ""
        lay.addWidget(wl(f"<b>{d['games']}</b> game{'s' if d['games'] != 1 else ''} reviewed · avg accuracy "
                         f"<b>{d['accuracy']:.1f}</b> · game rating ≈ <b>{d['rating']}</b>{score}"))
        lay.addWidget(section("By phase"))
        grid = QGridLayout()
        for r, k in enumerate(("opening", "middlegame", "endgame")):
            v = d["phases"].get(k)
            grid.addWidget(QLabel(k.capitalize()), r, 0)
            grid.addWidget(BarRow(v, None, "#7bd88f" if v and v >= d["accuracy"] else "#e6a23c"), r, 1)
            grid.addWidget(QLabel("-" if v is None else f"{v:.0f}%"), r, 2)
        gw = QWidget()
        gw.setLayout(grid)
        lay.addWidget(gw)
        lay.addWidget(section("How you lose points"))
        names = {"hung piece": "Hanging pieces", "missed tactic": "Missed tactics", "allowed mate": "Allowed mates",
                 "missed mate": "Missed mates", "allowed tactic": "Walked into tactics", "positional": "Slow / positional"}
        total = sum(d["themes"].values()) or 1
        for k, v in sorted(d["themes"].items(), key=lambda x: -x[1])[:6]:
            lay.addWidget(wl(f"{names.get(k, k)}: <b>{v}</b> <span style='color:#6b7280;'>"
                                 f"({100 * v / total:.0f}%)</span>"))
        if d["trouble"]:
            lay.addWidget(wl(f"⏱ Blunders with under 30 s on your clock: <b>{d['trouble']}</b>"))
        lay.addWidget(section("Your openings"))
        for name, (n, sc, acc) in d["openings"][:8]:
            lay.addWidget(wl(f"{name}: {n} game{'s' if n != 1 else ''}, score {sc:.0f}%, accuracy {acc:.0f}"))
        lay.addWidget(section("Colours"))
        for col, (n, sc) in d["colors"].items():
            if n:
                lay.addWidget(wl(f"As {col}: {n} games, score {sc:.0f}%"))
        lay.addWidget(section("Training"))
        lay.addWidget(wl(f"Puzzle rating {store().data['puzzle_rating']} · "
                             f"{sum(1 for v in store().data['puzzles'].values() if v.get('solved'))} puzzles solved · "
                             f"{d['learned']} mistakes fixed for good"))
        lay.addStretch()
        self.set_board(chess.Board(), chess.WHITE, accept=False)

    def shutdown(self):
        if self.thread.isRunning():
            self.req_stop.emit()
            self.thread.quit()
            self.thread.wait(3000)


# ---------------------------------------------------------------- Chess DNA numbers
def dna_summary():
    revs = store().data["reviews"]
    out = {"games": len(revs)}
    if not revs:
        return out
    accs = [r["accuracy"] for r in revs if r.get("accuracy") is not None]
    out["accuracy"] = sum(accs) / len(accs) if accs else 0
    phases = {}
    for k in ("opening", "middlegame", "endgame"):
        v = [r["phase_acc"][k] for r in revs if r.get("phase_acc", {}).get(k) is not None]
        phases[k] = sum(v) / len(v) if v else None
    out["phases"] = phases
    known = {k: v for k, v in phases.items() if v is not None}
    out["weak_phase"] = min(known, key=known.get) if len(known) >= 2 else None
    strong = max(known, key=known.get) if len(known) >= 2 else None
    ratings = [r["rating"] for r in revs if r.get("rating")]
    out["rating"] = int(sum(ratings) / len(ratings)) if ratings else None
    scores = [r["score"] for r in revs if r.get("score") is not None]
    out["score"] = 100 * sum(scores) / len(scores) if scores else None
    themes = {}
    for r in revs:
        for k, v in r.get("themes", {}).items():
            themes[k] = themes.get(k, 0) + v
    out["themes"] = themes
    out["trouble"] = sum(r.get("time_trouble_blunders", 0) for r in revs)
    ops = {}
    for r in revs:
        o = ops.setdefault(r.get("opening") or "Unknown", [0, 0.0, 0.0])
        o[0] += 1
        o[1] += r.get("score") or 0
        o[2] += r.get("accuracy") or 0
    out["openings"] = sorted(((k, (n, 100 * s / n, a / n)) for k, (n, s, a) in ops.items()), key=lambda x: -x[1][0])
    colors = {}
    for col in ("white", "black"):
        rs = [r for r in revs if r.get("me") == col and r.get("score") is not None]
        colors[col] = (len(rs), 100 * sum(r["score"] for r in rs) / len(rs) if rs else 0)
    out["colors"] = colors
    out["learned"] = sum(1 for m in store().data["mistakes"] if m.get("box", 0) >= 3)
    top_theme = max(themes, key=themes.get) if themes else None
    tips = {"hung piece": "Before every move, ask: what does my opponent attack after this?",
            "missed tactic": "Look for checks, captures and threats first. Puzzles will train this.",
            "allowed mate": "Watch your king: check the squares around it before attacking.",
            "missed mate": "When the enemy king is exposed, look at every check.",
            "allowed tactic": "Look at your opponent's checks and captures before you move.",
            "positional": "Your mistakes are slow ones: think about plans, not only tactics."}
    parts = []
    if strong and out["weak_phase"] and strong != out["weak_phase"]:
        parts.append(f"Your strongest phase is the <b>{strong}</b>; the <b>{out['weak_phase']}</b> needs work.")
    if top_theme:
        parts.append(tips.get(top_theme, ""))
    if out["trouble"] >= 2:
        parts.append("Several blunders came in time trouble: spend less time early on.")
    out["coach"] = " ".join(p for p in parts if p) or "Review more games to see clear patterns."
    names = [ln[0] for ln in tama_openings.LINES]
    drill = None
    for name, _ in out["openings"]:
        for ln in names:
            if ln.split(":")[0].lower() in name.lower():
                drill = ln
                break
        if drill:
            break
    out["drill_line"] = drill
    return out


def plan_streak(plan, n_tasks):
    """Days in a row (ending today or yesterday) with at least 3 plan items done."""
    from datetime import date, timedelta
    streak = 0
    day = date.today()
    goals = {"fixes": 1, "puzzles": 3, "wood": 10, "opening": 1, "review": 1, "play": 1}
    for k in range(400):
        c = plan.get((day - timedelta(days=k)).isoformat(), {})
        done = sum(1 for key, g in goals.items() if c.get(key, 0) >= g)
        if done >= 3:
            streak += 1
        elif k > 0:
            break
    return streak
