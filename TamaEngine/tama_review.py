"""
Tama Engine - Game Review.

Load a game (your Chess.com username, a pasted PGN, or a .pgn file), let Stockfish go through every
move on your own PC, then read it like a coach would:

  Report    - accuracy, move labels, game rating, principles (develop, castle, rooks on open files...)
  Analysis  - step through the moves; the coach explains each one, live engine lines, "Human moves"
              (what players of a chosen rating would play here), Show best and Retry
  Insights  - opening / middlegame / endgame vs your level, accuracy per move, time per move

Every review also feeds the Train tab: your mistakes go to Blunder Fix, tactics from the game become
puzzles, and the numbers build your Chess DNA.

Chess.com games come from Chess.com's free public API (https://api.chess.com/pub/...): it only reads
public game data, needs no login or subscription. Everything else runs offline.
"""
import hashlib
import io
import json
import os
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

import chess
import chess.engine
import chess.pgn
from PySide6.QtCore import QObject, QPointF, QRectF, Qt, QThread, Signal, Slot
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QPlainTextEdit, QProgressBar, QPushButton, QSlider,
    QStackedWidget, QVBoxLayout, QWidget,
)

import tama_coach
import tama_practice
from tama_coach import BarRow, CoachBubble, LineChart, TimeBars
from tama_practice import (
    ACCENT, LABEL_COLORS, BoardArea, BoardWidget, Marks, classify, human_distribution, make_panel,
    move_accuracy, open_engine, panel_footer, section, win_pct,
)

SETTINGS = Path(__file__).resolve().with_name("review_settings.json")
USER_AGENT = "TamaEngine/1.0 (personal offline chess trainer)"
API = "https://api.chess.com/pub/player/{user}/games/archives"
DEPTHS = [("Fast  (0.3 s per move)", 0.3), ("Normal  (1 s per move)", 1.0), ("Deep  (3 s per move)", 3.0),
          ("Deepest  (8 s per move)", 8.0)]
LABELS = ["brilliant", "great", "best", "good", "inaccuracy", "mistake", "blunder"]
SYMBOLS = {"brilliant": "!!", "great": "!", "best": "★", "good": "✓",
           "inaccuracy": "?!", "mistake": "?", "blunder": "??"}
LIVE_TIME = 0.7          # seconds of live analysis for the position on screen
TABS_QSS = ("QPushButton { background:#232733; border:1px solid #2c3140; border-radius:9px; padding:9px 6px;"
            " font-weight:800; font-size:10.5pt; }"
            "QPushButton:checked { background:#14161b; border:2px solid #f2b544; color:#f2b544; }")


def load_settings():
    try:
        return json.loads(SETTINGS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_settings(data):
    try:
        SETTINGS.write_text(json.dumps(data), encoding="utf-8")
    except OSError:
        pass


# ---------------------------------------------------------------- Chess.com public API
def http_json(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_recent_games(username, limit=40, getter=None):
    """Newest first: [{'pgn', 'white', 'black', 'white_rating', 'black_rating', 'result', 'time_class',
    'end_time', 'url', 'accuracies'}]. Raises ValueError with a readable message."""
    getter = getter or http_json
    user = username.strip().lower()
    if not user:
        raise ValueError("Type your Chess.com username first.")
    try:
        archives = getter(API.format(user=user)).get("archives", [])
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise ValueError(f"Chess.com has no player called '{username}'.") from e
        raise ValueError(f"Chess.com answered with an error ({e.code}). Try again in a minute.") from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise ValueError("Couldn't reach Chess.com. Check your internet connection "
                         "(only this step needs internet).") from e
    games = []
    for month_url in reversed(archives):                     # newest month first, one request at a time
        try:
            month = getter(month_url).get("games", [])
        except (urllib.error.URLError, TimeoutError, OSError, ValueError):
            continue
        for g in month:
            if g.get("rules", "chess") != "chess" or not g.get("pgn"):
                continue
            w, b = g.get("white", {}), g.get("black", {})
            games.append({
                "pgn": g["pgn"], "url": g.get("url", ""),
                "white": w.get("username", "White"), "black": b.get("username", "Black"),
                "white_rating": w.get("rating"), "black_rating": b.get("rating"),
                "white_result": w.get("result", ""), "black_result": b.get("result", ""),
                "time_class": g.get("time_class", ""), "end_time": g.get("end_time", 0),
                "accuracies": g.get("accuracies") or {},
            })
        if len(games) >= limit:
            break
    games.sort(key=lambda g: -g["end_time"])
    if not games and archives:
        raise ValueError("No standard chess games found for this player.")
    if not archives:
        raise ValueError("This player has no public games yet.")
    return games[:limit]


def game_title(g, me=""):
    me = me.strip().lower()
    white_me = g["white"].lower() == me
    opp, opp_r = (g["black"], g["black_rating"]) if white_me else (g["white"], g["white_rating"])
    mine = g["white_result"] if white_me else g["black_result"]
    outcome = "Won" if mine == "win" else ("Draw" if mine in ("agreed", "repetition", "stalemate",
                                                               "insufficient", "50move", "timevsinsufficient")
                                           else ("Lost" if me in (g["white"].lower(), g["black"].lower()) else ""))
    when = datetime.fromtimestamp(g["end_time"]).strftime("%d %b %H:%M") if g["end_time"] else ""
    color = "○" if white_me else "●"
    return f"{color} {outcome:4s} vs {opp} ({opp_r})  · {g['time_class']} · {when}"


class Fetcher(QObject):
    done = Signal(list, str)     # games, error message ("" if ok)

    @Slot(str)
    def fetch(self, username):
        try:
            self.done.emit(fetch_recent_games(username), "")
        except ValueError as e:
            self.done.emit([], str(e))
        except Exception as e:  # noqa: BLE001
            self.done.emit([], f"Unexpected problem: {e}")


# ---------------------------------------------------------------- analysis
def read_game(pgn_text):
    game = chess.pgn.read_game(io.StringIO(pgn_text))
    if game is None or game.errors:
        raise ValueError("That doesn't look like a valid PGN.")
    moves = list(game.mainline_moves())
    if not moves:
        raise ValueError("The game has no moves.")
    return game, moves


def white_wp(info):
    return win_pct(info["score"].white().score(mate_score=10000))


def white_eval(info):
    s = info["score"].white()
    if s.is_mate():
        return f"{'+' if s.mate() > 0 else '-'}M{abs(s.mate())}"
    return f"{s.score() / 100:+.1f}"


def analyse_game(engine, game, moves, seconds, progress=None, cancelled=lambda: False):
    """Analyse every position. Returns (plies, summary) - summary also holds boards and infos."""
    board = game.board()
    boards = [board.copy()]
    for m in moves:
        board.push(m)
        boards.append(board.copy())
    infos = []
    for i, b in enumerate(boards):
        if cancelled():
            return None, None
        if b.is_game_over():
            infos.append([])
        else:
            infos.append(engine.analyse(b, chess.engine.Limit(time=seconds), multipv=2))
        if progress:
            progress(i + 1, len(boards))
    clocks = [node.clock() for node in game.mainline()]
    times = tama_coach.move_times(game)
    plies = []
    acc = {chess.WHITE: [], chess.BLACK: []}
    counts = {chess.WHITE: dict.fromkeys(LABELS, 0), chess.BLACK: dict.fromkeys(LABELS, 0)}
    for i, move in enumerate(moves):
        before, after = boards[i], boards[i + 1]
        mover = before.turn
        kind, loss = classify(infos[i], infos[i + 1], before, move, mover)
        if after.is_checkmate():
            wp = 100.0 if mover == chess.WHITE else 0.0
        elif after.is_game_over():
            wp = 50.0
        else:
            wp = white_wp(infos[i + 1][0])
        best = infos[i][0]["pv"][0] if infos[i] and infos[i][0].get("pv") else None
        line = ""
        if infos[i] and infos[i][0].get("pv"):
            try:
                line = before.variation_san(infos[i][0]["pv"][:6])
            except Exception:  # noqa: BLE001
                line = ""
        score = infos[i + 1][0]["score"].white() if infos[i + 1] else None
        if after.is_checkmate():
            ev = "#"
        elif score is None:
            ev = "0.00"
        elif score.is_mate():
            ev = f"#{score.mate()}"
        else:
            ev = f"{score.score() / 100:+.2f}"
        try:
            head, why, theme = tama_coach.explain(before, move, kind, infos[i], infos[i + 1])
        except Exception:  # noqa: BLE001  an explanation must never break a review
            head, why, theme = f"{before.san(move)} is {kind}", "", "positional"
        plies.append({
            "move": move, "san": before.san(move), "color": mover, "label": kind, "loss": loss,
            "wp": wp, "eval": ev, "best": best, "best_san": before.san(best) if best else "",
            "line": line, "number": before.fullmove_number, "head": head, "why": why, "theme": theme,
            "clock": clocks[i] if i < len(clocks) else None, "time": times[i] if i < len(times) else None,
        })
        acc[mover].append(move_accuracy(loss))
        counts[mover][kind] += 1
    accuracy = {c: (sum(v) / len(v) if v else None) for c, v in acc.items()}
    h = game.headers
    rating = {
        chess.WHITE: tama_coach.game_rating(accuracy[chess.WHITE], accuracy[chess.BLACK], h.get("BlackElo"), len(moves) / 2),
        chess.BLACK: tama_coach.game_rating(accuracy[chess.BLACK], accuracy[chess.WHITE], h.get("WhiteElo"), len(moves) / 2),
    }
    summary = {
        "accuracy": accuracy, "counts": counts, "rating": rating,
        "start_wp": white_wp(infos[0][0]) if infos[0] else 50.0,
        "move_acc": {c: v for c, v in acc.items()},
        "boards": boards, "infos": infos,
        "principles": {c: tama_coach.principles(boards, plies, c) for c in (chess.WHITE, chess.BLACK)},
    }
    return plies, summary


class ReviewWorker(QObject):
    progress = Signal(int, int)
    finished = Signal(list, dict, str)    # plies, summary, error

    def __init__(self):
        super().__init__()
        self.engine = None
        self.cancel = False

    @Slot(str, float)
    def run(self, pgn_text, seconds):
        self.cancel = False
        try:
            game, moves = read_game(pgn_text)
            if self.engine is None:
                self.engine = open_engine(tama_practice.STOCKFISH_PATH)
                try:
                    self.engine.configure({"Threads": max(1, (os.cpu_count() or 2) - 1), "Hash": 256})
                except Exception:  # noqa: BLE001
                    pass
            plies, summary = analyse_game(self.engine, game, moves, seconds,
                                          progress=lambda i, n: self.progress.emit(i, n),
                                          cancelled=lambda: self.cancel)
            if plies is None:
                self.finished.emit([], {}, "cancelled")
                return
            self.finished.emit(plies, summary, "")
        except ValueError as e:
            self.finished.emit([], {}, str(e))
        except Exception as e:  # noqa: BLE001
            try:
                if self.engine:
                    self.engine.quit()
            except Exception:  # noqa: BLE001
                pass
            self.engine = None
            self.finished.emit([], {}, f"Stockfish problem: {e}")

    @Slot()
    def stop(self):
        if self.engine:
            try:
                self.engine.quit()
            except Exception:  # noqa: BLE001
                pass
            self.engine = None


class LiveWorker(QObject):
    """Live lines + human moves for the position on screen, and judging Retry moves. Own Stockfish."""
    lines_ready = Signal(str, list, int, list, str)   # fen, [(eval, text)], depth, [(san, %)], human source
    judged = Signal(str, str, float, str)             # fen, uci, win% lost, eval text

    def __init__(self):
        super().__init__()
        self.engine = None
        self.latest = ""

    def _engine(self):
        if self.engine is None:
            self.engine = open_engine(tama_practice.STOCKFISH_PATH)
            try:
                self.engine.configure({"Threads": max(1, (os.cpu_count() or 2) // 2), "Hash": 64})
            except Exception:  # noqa: BLE001
                pass
        return self.engine

    @Slot(str, str, bool, int)
    def analyse(self, fen, history, human, elo):
        if fen != self.latest:           # the user already moved on
            return
        board = chess.Board()
        try:
            for u in history.split():
                board.push(chess.Move.from_uci(u))
            if board.fen() != fen:
                board = chess.Board(fen)
        except ValueError:
            board = chess.Board(fen)
        if board.is_game_over():
            self.lines_ready.emit(fen, [], 0, [], "")
            return
        try:
            infos = self._engine().analyse(board, chess.engine.Limit(time=LIVE_TIME),
                                           multipv=min(12, board.legal_moves.count()) if human else 3)
        except Exception:  # noqa: BLE001
            self.stop()
            self.lines_ready.emit(fen, [], 0, [], "")
            return
        lines = []
        for info in infos[:3]:
            if info.get("pv"):
                try:
                    lines.append((white_eval(info), board.variation_san(info["pv"][:7])))
                except Exception:  # noqa: BLE001
                    pass
        depth = infos[0].get("depth", 0) if infos else 0
        hum, source = [], ""
        if human:
            try:
                if tama_practice.maia3_installed():
                    _m, probs = tama_practice.MAIA3.ask(board, elo)
                    hum, source = [(board.san(m), p) for m, p in probs[:3]], "Maia-3"
            except Exception:  # noqa: BLE001
                hum = []
            if not hum:
                hum = [(board.san(m), p) for m, p in human_distribution(board, infos, elo)[:3]]
                source = "built-in human model"
        self.lines_ready.emit(fen, lines, depth, hum, source)

    @Slot(str, str)
    def judge(self, fen, uci):
        board = chess.Board(fen)
        move = chess.Move.from_uci(uci)
        try:
            eng = self._engine()
            best = eng.analyse(board, chess.engine.Limit(time=LIVE_TIME))
            board.push(move)
            if board.is_checkmate():
                self.judged.emit(fen, uci, 0.0, "#")
                return
            after = eng.analyse(board, chess.engine.Limit(time=LIVE_TIME))
        except Exception:  # noqa: BLE001
            self.stop()
            self.judged.emit(fen, uci, -1.0, "")
            return
        mover = not board.turn
        loss = max(0.0, tama_coach.wp_of(best, mover) - tama_coach.wp_of(after, mover))
        self.judged.emit(fen, uci, loss, white_eval(after))

    @Slot()
    def stop(self):
        if self.engine:
            try:
                self.engine.quit()
            except Exception:  # noqa: BLE001
                pass
            self.engine = None


# ---------------------------------------------------------------- widgets
def label_icon(kind, size=20):
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(LABEL_COLORS[kind]))
    p.drawEllipse(QRectF(1, 1, size - 2, size - 2))
    f = QFont()
    f.setBold(True)
    f.setPixelSize(int(size * (0.5 if len(SYMBOLS[kind]) > 1 else 0.6)))
    p.setFont(f)
    p.setPen(QColor("white"))
    p.drawText(QRectF(0, 0, size, size), Qt.AlignCenter, SYMBOLS[kind])
    p.end()
    return pm


class EvalGraph(QWidget):
    """White's winning chances over the game; click to jump to a move."""
    clicked = Signal(int)

    def __init__(self, height=80):
        super().__init__()
        self.setMinimumHeight(height)
        self.setMaximumHeight(height + 10)
        self.values = []        # win% for white after each ply (index 0 = start position)
        self.labels = []
        self.current = 0

    def set_data(self, start, plies):
        self.values = [start] + [p["wp"] for p in plies]
        self.labels = [None] + [p["label"] for p in plies]
        self.update()

    def set_current(self, i):
        self.current = i
        self.update()

    def _x(self, i):
        n = max(1, len(self.values) - 1)
        return 4 + (self.width() - 8) * i / n

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#3a3d45"))
        p.drawRoundedRect(QRectF(0, 0, w, h), 8, 8)
        if len(self.values) < 2:
            p.end()
            return
        path = QPainterPath(QPointF(self._x(0), h))
        for i, v in enumerate(self.values):
            path.lineTo(QPointF(self._x(i), h - h * v / 100))
        path.lineTo(QPointF(self._x(len(self.values) - 1), h))
        path.closeSubpath()
        p.fillPath(path, QColor("#a5a7ad"))
        p.setPen(QPen(QColor("#6b7280"), 1))
        p.drawLine(0, h // 2, w, h // 2)
        f = QFont()
        f.setBold(True)
        f.setPixelSize(8)
        p.setFont(f)
        for i, lab in enumerate(self.labels):
            if lab in ("blunder", "mistake", "brilliant", "great"):
                c = QColor(LABEL_COLORS[lab])
                c.setAlpha(210)
                p.setPen(Qt.NoPen)
                p.setBrush(c)
                pt = QPointF(self._x(i), h - h * self.values[i] / 100)
                p.drawEllipse(pt, 6, 6)
                p.setPen(QColor("white"))
                p.drawText(QRectF(pt.x() - 6, pt.y() - 6, 12, 12), Qt.AlignCenter, SYMBOLS[lab])
        p.setPen(QPen(QColor(ACCENT), 2))
        x = self._x(self.current)
        p.drawLine(QPointF(x, 0), QPointF(x, h))
        p.end()

    def mousePressEvent(self, e):
        if len(self.values) > 1:
            n = len(self.values) - 1
            i = round((e.position().x() - 4) / max(1, self.width() - 8) * n)
            self.clicked.emit(max(0, min(n, i)))


class PasteDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Paste a game (PGN)")
        self.resize(520, 420)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("On Chess.com: open the game → Share → PGN → Copy. Paste it here:"))
        self.text = QPlainTextEdit()
        lay.addWidget(self.text)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)


def big_box(text, gold=False):
    lbl = QLabel(text)
    lbl.setAlignment(Qt.AlignCenter)
    lbl.setMinimumHeight(46)
    lbl.setStyleSheet(f"background:#101217; border-radius:9px; font-size:16pt; font-weight:800; "
                      f"font-family:Consolas, 'Courier New', monospace; color:{'#f2b544' if gold else '#e7e9ee'};")
    return lbl


def clear_layout(lay):
    while lay.count():
        item = lay.takeAt(0)
        w = item.widget()
        if w is not None:
            w.hide()
            w.setParent(None)
            w.deleteLater()
        elif item.layout():
            clear_layout(item.layout())


# ---------------------------------------------------------------- the review tab
class ReviewTab(QWidget):
    req_run = Signal(str, float)
    req_fetch = Signal(str)
    req_stop = Signal()
    req_live = Signal(str, str, bool, int)
    req_judge = Signal(str, str)
    req_live_stop = Signal()
    open_train = Signal(str)        # "puzzles" / "blunders": jump to the Train tab

    def __init__(self):
        super().__init__()
        self.settings = load_settings()
        self.games = []
        self.plies = []
        self.summary = {}
        self.game = None
        self.meta = {}
        self.index = 0             # 0 = start position, k = after the k-th move
        self.running = False
        self.show_best = False
        self.retry = None          # fen of the position being retried
        self.retry_from = None
        self.live = {}             # fen -> (lines, depth, human, source)
        self.me = chess.WHITE
        self.tactics_found = 0
        self.setFocusPolicy(Qt.StrongFocus)

        self.view = BoardWidget()
        self.view.pressed.connect(self.on_press)
        self.view.released.connect(self.on_release)
        self.board_area = BoardArea(self.view)
        self.panel, side, self.nav_slot = make_panel()
        self.pages = QStackedWidget()
        side.addWidget(self.pages, 1)
        side.addWidget(panel_footer())

        # ---- page 1: load a game
        load = QWidget()
        lay = QVBoxLayout(load)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.load_coach = CoachBubble(56)
        self.load_coach.say("Pick a game and I'll go through every move with you. I leave a short note on "
                            "every game you review.")
        lay.addWidget(self.load_coach)
        lay.addWidget(section("Your Chess.com games"))
        row = QHBoxLayout()
        self.user = QLineEdit(self.settings.get("username", ""))
        self.user.setPlaceholderText("Chess.com username")
        self.user.returnPressed.connect(self.fetch)
        self.fetch_btn = QPushButton("Get games")
        self.fetch_btn.clicked.connect(self.fetch)
        row.addWidget(self.user, 1)
        row.addWidget(self.fetch_btn)
        lay.addLayout(row)
        self.game_list = QListWidget()
        self.game_list.setMinimumHeight(150)
        self.game_list.itemDoubleClicked.connect(lambda _: self.review_selected())
        lay.addWidget(self.game_list, 1)
        row = QHBoxLayout()
        paste = QPushButton("Paste PGN")
        paste.clicked.connect(self.paste_pgn)
        openf = QPushButton("Open PGN file")
        openf.clicked.connect(self.open_pgn)
        row.addWidget(paste)
        row.addWidget(openf)
        lay.addLayout(row)
        lay.addWidget(section("Analysis depth"))
        self.depth = QComboBox()
        for name, _ in DEPTHS:
            self.depth.addItem(name)
        self.depth.setCurrentIndex(min(len(DEPTHS) - 1, int(self.settings.get("depth", 1))))
        lay.addWidget(self.depth)
        self.review_btn = QPushButton("Review Game")
        self.review_btn.setObjectName("primary")
        self.review_btn.setCursor(Qt.PointingHandCursor)
        self.review_btn.clicked.connect(self.review_selected)
        lay.addWidget(self.review_btn)
        self.progress = QProgressBar()
        self.progress.setTextVisible(True)
        self.progress.hide()
        lay.addWidget(self.progress)
        self.load_status = QLabel("Type your username and press Get games - or paste / open a PGN.")
        self.load_status.setObjectName("playerDetail")
        self.load_status.setWordWrap(True)
        lay.addWidget(self.load_status)
        self.pages.addWidget(load)

        # ---- page 2: the review, with Report / Analysis / Insights
        rev = QWidget()
        lay = QVBoxLayout(rev)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        tabs = QHBoxLayout()
        tabs.setSpacing(6)
        self.tab_btns = []
        for i, name in enumerate(("Report", "Analysis", "Insights")):
            b = QPushButton(name)
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setStyleSheet(TABS_QSS)
            b.clicked.connect(lambda _=False, i=i: self.show_sub(i))
            tabs.addWidget(b)
            self.tab_btns.append(b)
        lay.addLayout(tabs)
        self.sub = QStackedWidget()
        lay.addWidget(self.sub, 1)
        self.pages.addWidget(rev)

        # Report
        self.report = QWidget()
        self.report_lay = QVBoxLayout(self.report)
        self.report_lay.setContentsMargins(0, 0, 0, 0)
        self.report_lay.setSpacing(8)
        self.sub.addWidget(self.report)

        # Analysis
        ana = QWidget()
        al = QVBoxLayout(ana)
        al.setContentsMargins(0, 0, 0, 0)
        al.setSpacing(8)
        self.coach = CoachBubble(56)
        self.best_btn = self.coach.add_button("Show best")
        self.best_btn.clicked.connect(self.toggle_best)
        self.retry_btn = self.coach.add_button("Retry", gold=True)
        self.retry_btn.clicked.connect(self.start_retry)
        al.addWidget(self.coach)
        self.lines_lbl = QLabel()
        self.lines_lbl.setWordWrap(True)
        self.lines_lbl.setTextFormat(Qt.RichText)
        self.lines_lbl.setMinimumHeight(60)
        al.addWidget(self.lines_lbl)
        hb = QFrame()
        hb.setStyleSheet("QFrame#hum { background:#101217; border-radius:9px; }")
        hb.setObjectName("hum")
        hl = QVBoxLayout(hb)
        hl.setContentsMargins(10, 8, 10, 8)
        row = QHBoxLayout()
        self.human_cb = QCheckBox("Human moves")
        self.human_cb.setChecked(bool(self.settings.get("human", False)))
        self.human_cb.toggled.connect(self.on_human_toggle)
        self.human_elo_lbl = QLabel()
        self.human_elo_lbl.setStyleSheet("font-weight:800; font-size:11pt;")
        row.addWidget(self.human_cb)
        row.addStretch()
        row.addWidget(self.human_elo_lbl)
        hl.addLayout(row)
        self.human_elo = QSlider(Qt.Horizontal)
        self.human_elo.setRange(6, 26)          # x100
        self.human_elo.setValue(int(self.settings.get("human_elo", 1400)) // 100)
        self.human_elo.valueChanged.connect(self.on_human_elo)
        hl.addWidget(self.human_elo)
        self.human_lbl = QLabel()
        self.human_lbl.setTextFormat(Qt.RichText)
        self.human_lbl.setWordWrap(True)
        hl.addWidget(self.human_lbl)
        al.addWidget(hb)
        self.move_list = QListWidget()
        self.move_list.setMinimumHeight(120)
        self.move_list.currentRowChanged.connect(lambda r: self.goto(r + 1) if r >= 0 else None)
        al.addWidget(self.move_list, 1)
        self.graph = EvalGraph(70)
        self.graph.clicked.connect(self.goto)
        al.addWidget(self.graph)
        row = QHBoxLayout()
        for text, step in (("«", "first"), ("‹", -1), ("Next ➜", 1), ("›", 1), ("»", "last")):
            b = QPushButton(text)
            b.setCursor(Qt.PointingHandCursor)
            if text.startswith("Next"):
                b.setStyleSheet("background:#f2b544; color:#14161b; font-weight:800; border:none;")
                self.next_btn = b
            b.clicked.connect(lambda _=False, s=step: self.step(s))
            row.addWidget(b, 2 if text.startswith("Next") else 1)
        al.addLayout(row)
        row = QHBoxLayout()
        flip = QPushButton("Flip board")
        flip.clicked.connect(self.flip)
        back = QPushButton("← Another game")
        back.clicked.connect(lambda: self.pages.setCurrentIndex(0))
        row.addWidget(flip)
        row.addWidget(back)
        al.addLayout(row)
        self.sub.addWidget(ana)
        self.on_human_elo(self.human_elo.value())

        # Insights
        self.insights = QWidget()
        self.ins_lay = QVBoxLayout(self.insights)
        self.ins_lay.setContentsMargins(0, 0, 0, 0)
        self.ins_lay.setSpacing(8)
        self.sub.addWidget(self.insights)

        root = QHBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(12)
        root.addWidget(self.board_area, 1)
        root.addWidget(self.panel)

        # ---- workers (own Stockfish, own thread)
        self.thread = QThread()
        self.worker = ReviewWorker()
        self.worker.moveToThread(self.thread)
        self.worker.progress.connect(self.on_progress)
        self.worker.finished.connect(self.on_finished)
        self.req_run.connect(self.worker.run)
        self.req_stop.connect(self.worker.stop, Qt.BlockingQueuedConnection)
        self.thread.start()
        self.live_thread = QThread()
        self.live_worker = LiveWorker()
        self.live_worker.moveToThread(self.live_thread)
        self.live_worker.lines_ready.connect(self.on_lines)
        self.live_worker.judged.connect(self.on_judged)
        self.req_live.connect(self.live_worker.analyse)
        self.req_judge.connect(self.live_worker.judge)
        self.req_live_stop.connect(self.live_worker.stop, Qt.BlockingQueuedConnection)
        self.live_thread.start()
        self.net_thread = QThread()           # downloads run separately, so they never wait for analysis
        self.fetcher = Fetcher()
        self.fetcher.moveToThread(self.net_thread)
        self.fetcher.done.connect(self.on_games)
        self.req_fetch.connect(self.fetcher.fetch)
        self.net_thread.start()
        for c in (self.load_coach, self.coach):
            c.changed.connect(lambda: tama_coach.refresh_all_coaches(self.window()))
        self.show_position()

    # ---- loading
    def fetch(self):
        name = self.user.text().strip()
        if not name:
            self.load_status.setText("Type your Chess.com username first.")
            return
        self.settings["username"] = name
        save_settings(self.settings)
        self.fetch_btn.setEnabled(False)
        self.load_status.setText("Getting your games from Chess.com...")
        self.req_fetch.emit(name)

    def on_games(self, games, error):
        self.fetch_btn.setEnabled(True)
        if error:
            self.load_status.setText(error)
            return
        self.games = games
        self.game_list.clear()
        for g in games:
            QListWidgetItem(game_title(g, self.user.text()), self.game_list)
        if games:
            self.game_list.setCurrentRow(0)
        self.load_status.setText(f"{len(games)} recent games. Pick one and press Review Game "
                                 "(or double-click it).")

    def paste_pgn(self):
        d = PasteDialog(self)
        if d.exec() and d.text.toPlainText().strip():
            self.start(d.text.toPlainText(), {})

    def open_pgn(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open a PGN file", str(Path.home() / "Downloads"),
                                              "PGN (*.pgn);;All files (*)")
        if path:
            try:
                self.start(Path(path).read_text(encoding="utf-8", errors="replace"), {})
            except OSError as e:
                self.load_status.setText(f"Couldn't read the file: {e}")

    def load_pgn(self, pgn_text, meta=None):
        """Used by the practice tab's 'Review this game' button."""
        self.pages.setCurrentIndex(0)
        self.start(pgn_text, meta or {})

    def review_selected(self):
        row = self.game_list.currentRow()
        if row < 0 or row >= len(self.games):
            self.load_status.setText("Get your games first (or paste / open a PGN).")
            return
        g = self.games[row]
        self.start(g["pgn"], g)

    def start(self, pgn_text, meta):
        if self.running:
            self.worker.cancel = True
            self.load_status.setText("Stopping the previous review...")
            return
        try:
            game, _moves = read_game(pgn_text)
        except ValueError as e:
            self.load_status.setText(str(e))
            return
        self.game, self.meta, self.pgn_text = game, meta, pgn_text
        self.settings["depth"] = self.depth.currentIndex()
        save_settings(self.settings)
        self.running = True
        self.review_btn.setEnabled(False)
        self.progress.setValue(0)
        self.progress.show()
        self.load_status.setText("Stockfish is going through the game...")
        self.req_run.emit(pgn_text, DEPTHS[self.depth.currentIndex()][1])

    def on_progress(self, i, n):
        self.progress.setMaximum(n)
        self.progress.setValue(i)
        self.progress.setFormat(f"Analysing position {i} / {n}")

    def on_finished(self, plies, summary, error):
        self.running = False
        self.review_btn.setEnabled(True)
        self.progress.hide()
        if error:
            self.load_status.setText("Review stopped." if error == "cancelled" else error)
            return
        self.plies, self.summary = plies, summary
        self.live = {}
        self.retry = None
        self.load_status.setText("Done.")
        self.me = self.my_color()
        self.save_to_training()
        self.build_review()
        self.pages.setCurrentIndex(1)
        self.show_sub(0)
        self.goto(0)
        self.setFocus()

    def my_color(self):
        (wn, _), (bn, _) = self.players()
        me = (self.user.text() or "").strip().lower()
        if me and bn.lower() == me and wn.lower() != me:
            return chess.BLACK
        if wn == "You":
            return chess.WHITE
        if bn == "You":
            return chess.BLACK
        return chess.WHITE

    def save_to_training(self):
        """Feed the Train tab: Chess DNA, Blunder Fix and puzzles from this game."""
        try:
            key = self.meta.get("url") or hashlib.sha1(self.pgn_text.encode("utf-8", "replace")).hexdigest()[:16]
            h = self.game.headers
            title = f"{h.get('White', '?')} vs {h.get('Black', '?')} {h.get('Date', '')}".strip()
            boards, infos = self.summary["boards"], self.summary["infos"]
            rec = tama_coach.review_record(key, h, self.me, self.plies, boards, self.summary, None)
            mistakes, tactics = tama_coach.mistakes_and_tactics(title, self.me, self.plies, boards, infos)
            self.tactics_found = len(tactics)
            self.mistakes_found = len(mistakes)
            self.record = rec
            tama_coach.store().add_review(rec, mistakes, tactics)
        except Exception as e:  # noqa: BLE001  training data is a bonus; never break the review
            self.tactics_found = self.mistakes_found = 0
            self.record = {}
            print("training store:", e)

    # ---- review display
    def players(self):
        h = self.game.headers
        return ((h.get("White", "White"), h.get("WhiteElo", "")), (h.get("Black", "Black"), h.get("BlackElo", "")))

    def show_sub(self, i):
        for j, b in enumerate(self.tab_btns):
            b.setChecked(i == j)
        self.sub.setCurrentIndex(i)
        if i == 1:
            self.request_live()

    def report_text(self):
        me = self.me
        c = self.summary["counts"][me]
        acc = self.summary["accuracy"][me]
        if c["brilliant"]:
            return "Nice! You found a <b>brilliant move</b> this game. Go find it in Analysis."
        ph = (self.record or {}).get("phase_acc", {})
        known = {k: v for k, v in ph.items() if v is not None}
        if acc is not None and acc >= 90:
            return "Very clean game: you hardly gave anything away."
        if known:
            strong = max(known, key=known.get)
            weak = min(known, key=known.get)
            if c["blunder"] >= 2:
                return f"Your {strong} held up well. The <b>blunder count</b> is where this one slipped."
            if strong != weak:
                return f"Your {strong} held up well. Your <b>{weak}</b> is where this one slipped."
        return "Let's look at the key moments together. Press Start review."

    def build_review(self):
        (wn, wr), (bn, br) = self.players()
        self.view.flipped = self.me == chess.BLACK
        acc, counts, rating = self.summary["accuracy"], self.summary["counts"], self.summary["rating"]
        theirs = self.meta.get("accuracies") or {}

        # --- Report
        clear_layout(self.report_lay)
        rc = CoachBubble(56)
        rc.say(self.report_text())
        go = rc.add_button("Start review", gold=True)
        go.clicked.connect(lambda: (self.show_sub(1), self.goto(1)))
        rc.changed.connect(lambda: tama_coach.refresh_all_coaches(self.window()))
        self.report_lay.addWidget(rc)
        g = EvalGraph(80)
        g.set_data(self.summary["start_wp"], self.plies)
        g.clicked.connect(lambda i: (self.show_sub(1), self.goto(i)))
        self.report_lay.addWidget(g)
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(4)
        for col, (name, r) in ((0, (wn, wr)), (2, (bn, br))):
            lbl = QLabel(f"<b>{name}</b><br><span style='color:#9aa3b2;'>{r or ''}</span>")
            lbl.setAlignment(Qt.AlignCenter)
            grid.addWidget(lbl, 0, col)
        for col, color, key in ((0, chess.WHITE, "white"), (2, chess.BLACK, "black")):
            a = acc[color]
            grid.addWidget(big_box("-" if a is None else f"{a:.1f}", gold=color == self.me), 1, col)
        mid = QLabel("Accuracy")
        mid.setAlignment(Qt.AlignCenter)
        mid.setStyleSheet("color:#9aa3b2;")
        grid.addWidget(mid, 1, 1)
        if theirs:
            cc = QLabel(f"Chess.com: {theirs.get('white', 0):.1f} / {theirs.get('black', 0):.1f}")
            cc.setStyleSheet("color:#6b7280; font-size:8pt;")
            cc.setAlignment(Qt.AlignCenter)
            grid.addWidget(cc, 2, 0, 1, 3)
        for r, k in enumerate(LABELS, start=3):
            for col, color in ((0, chess.WHITE), (2, chess.BLACK)):
                n = QLabel(str(counts[color][k]))
                n.setAlignment(Qt.AlignCenter)
                n.setStyleSheet(f"color:{LABEL_COLORS[k] if counts[color][k] else '#6b7280'}; font-weight:800;")
                grid.addWidget(n, r, col)
            name = QWidget()
            nl = QHBoxLayout(name)
            nl.setContentsMargins(0, 0, 0, 0)
            ic = QLabel()
            ic.setPixmap(label_icon(k, 18))
            nl.addWidget(ic)
            nl.addWidget(QLabel(k.capitalize()))
            nl.addStretch()
            grid.addWidget(name, r, 1)
        r = 3 + len(LABELS)
        for col, color in ((0, chess.WHITE), (2, chess.BLACK)):
            grid.addWidget(big_box(str(rating[color] or "-")), r, col)
        gr = QLabel("Game rating")
        gr.setAlignment(Qt.AlignCenter)
        gr.setStyleSheet("color:#9aa3b2;")
        grid.addWidget(gr, r, 1)
        holder = QWidget()
        holder.setLayout(grid)
        self.report_lay.addWidget(holder)
        self.report_lay.addWidget(section(f"Principles  ·  {'White' if self.me == chess.WHITE else 'Black'}"))
        pr = QGridLayout()
        pr.setVerticalSpacing(2)
        rows = {"opening": 0, "middlegame": 0}
        for ph, col in (("opening", 0), ("middlegame", 2)):
            head = QLabel(ph.upper())
            head.setStyleSheet("color:#9aa3b2; font-size:8pt; font-weight:700;")
            pr.addWidget(head, 0, col, 1, 2)
        for ph, name, score, tip in self.summary["principles"][self.me]:
            col = 0 if ph == "opening" else 2
            rows[ph] += 1
            n = QLabel(name)
            n.setToolTip(tip)
            v = QLabel(f"{score:+d}")
            v.setStyleSheet(f"font-weight:800; color:{'#7bd88f' if score > 0 else ('#e06c64' if score < 0 else '#9aa3b2')};")
            pr.addWidget(n, rows[ph], col)
            pr.addWidget(v, rows[ph], col + 1)
        ph_w = QWidget()
        ph_w.setLayout(pr)
        self.report_lay.addWidget(ph_w)
        self.report_lay.addStretch()

        # --- move list
        self.move_list.blockSignals(True)
        self.move_list.clear()
        for p in self.plies:
            num = f"{p['number']}." if p["color"] == chess.WHITE else f"{p['number']}..."
            t = f"  ({p['time']:.0f}s)" if p.get("time") is not None else ""
            item = QListWidgetItem(f"{num} {p['san']}   {SYMBOLS[p['label']]} {p['label']}{t}")
            item.setForeground(QColor(LABEL_COLORS[p["label"]]) if p["label"] not in ("best", "good")
                               else QColor("#e7e9ee"))
            self.move_list.addItem(item)
        self.move_list.blockSignals(False)
        self.graph.set_data(self.summary["start_wp"], self.plies)
        self.build_insights()

    def build_insights(self):
        clear_layout(self.ins_lay)
        me = self.me
        rec = self.record or {}
        (wn, wr), (bn, br) = self.players()
        my_rating = wr if me == chess.WHITE else br
        expected = tama_coach.expected_accuracy(my_rating)
        history = [r for r in tama_coach.store().data["reviews"] if r.get("key") != rec.get("key")]
        ph = rec.get("phase_acc", {})
        good = [k for k, v in ph.items() if v is not None and expected and v >= expected + 5]
        bad = [k for k, v in ph.items() if v is not None and expected and v < expected - 5]
        if good and not bad:
            msg = "Solid across the board" + (f", with your {good[0]} a clear step above your level." if good else ".")
        elif bad and good:
            msg = f"Your {good[0]} was above your level; your {bad[0]} is the part to train."
        elif bad:
            msg = f"Your <b>{bad[0]}</b> cost you the most this game. The Train tab has drills for it."
        else:
            msg = "About your normal level this game. Keep reviewing and I'll spot patterns."
        c = CoachBubble(56)
        c.say(msg)
        c.changed.connect(lambda: tama_coach.refresh_all_coaches(self.window()))
        self.ins_lay.addWidget(c)
        if self.tactics_found or getattr(self, "mistakes_found", 0):
            box = QHBoxLayout()
            if self.tactics_found:
                b = QPushButton(f"🎯  {self.tactics_found} tactics from this game")
                b.clicked.connect(lambda: self.open_train.emit("puzzles"))
                box.addWidget(b)
            if getattr(self, "mistakes_found", 0):
                b = QPushButton(f"🩹  Fix {self.mistakes_found} mistakes")
                b.clicked.connect(lambda: self.open_train.emit("blunders"))
                box.addWidget(b)
            self.ins_lay.addLayout(box)
        title = "Where you stand this game" + (f"   vs ~{my_rating}" if my_rating else "")
        self.ins_lay.addWidget(section(title))
        avg = {}
        for k in ("opening", "middlegame", "endgame"):
            vals = [r["phase_acc"].get(k) for r in history if r.get("phase_acc", {}).get(k) is not None]
            avg[k] = sum(vals) / len(vals) if vals else None
        acc_me = self.summary["accuracy"][me]
        rows = [("Accuracy", acc_me), ("Opening", ph.get("opening")), ("Middlegame", ph.get("middlegame")),
                ("Endgame", ph.get("endgame"))]
        blunders = self.summary["counts"][me]["blunder"] + self.summary["counts"][me]["mistake"]
        grid = QGridLayout()
        grid.setVerticalSpacing(5)
        for r, (name, v) in enumerate(rows):
            if v is None:
                continue
            ref = expected
            color = "#7bd88f" if (ref is None or v >= ref) else ("#e6a23c" if v >= ref - 8 else "#e06c64")
            grid.addWidget(QLabel(name), r, 0)
            grid.addWidget(BarRow(v, ref, color), r, 1)
            if ref is None:
                verdict = f"{v:.0f}%"
            elif abs(v - ref) < 3:
                verdict = "≈ your level"
            else:
                verdict = f"{v - ref:+.0f} vs level"
            vl = QLabel(verdict)
            vl.setStyleSheet(f"color:{color}; font-weight:700;")
            grid.addWidget(vl, r, 2)
        bl_score = max(0, 100 - blunders * 18)
        grid.addWidget(QLabel("Blunders"), 4, 0)
        grid.addWidget(BarRow(bl_score, None, "#7bd88f" if blunders <= 1 else "#e06c64"), 4, 1)
        bl = QLabel(f"{blunders} mistake{'s' if blunders != 1 else ''}")
        bl.setStyleSheet(f"color:{'#7bd88f' if blunders <= 1 else '#e06c64'}; font-weight:700;")
        grid.addWidget(bl, 4, 2)
        gw = QWidget()
        gw.setLayout(grid)
        self.ins_lay.addWidget(gw)
        note = QLabel("White line = typical accuracy at this rating." +
                      (f" Your average over {len(history)} reviewed games: "
                       + ", ".join(f"{k} {v:.0f}%" for k, v in avg.items() if v is not None) if history else ""))
        note.setObjectName("playerDetail")
        note.setWordWrap(True)
        self.ins_lay.addWidget(note)

        self.ins_lay.addWidget(section("Accuracy per move"))
        mine = self.summary["move_acc"][me]
        theirs = self.summary["move_acc"][not me]
        my_plies = [p for p in self.plies if p["color"] == me]
        marks = [i for i, p in enumerate(my_plies) if p["label"] == "blunder"]
        a_me, a_them = self.summary["accuracy"][me], self.summary["accuracy"][not me]
        legend = QLabel(f"<span style='color:#f2b544;'>■ you {a_me or 0:.1f}</span> &nbsp; "
                        f"<span style='color:#9aa3b2;'>■ opponent {a_them or 0:.1f}</span> &nbsp; "
                        f"<span style='color:#e06c64;'>● blunders</span>")
        self.ins_lay.addWidget(legend)
        self.ins_lay.addWidget(LineChart(mine, theirs, marks))
        times_me = [p.get("time") for p in self.plies if p["color"] == me]
        times_them = [p.get("time") for p in self.plies if p["color"] != me]
        if any(t is not None for t in times_me):
            self.ins_lay.addWidget(section("Time per move"))
            self.ins_lay.addWidget(QLabel("<span style='color:#f2b544;'>■ you (up)</span> &nbsp; "
                                          "<span style='color:#9aa3b2;'>■ opponent (down)</span>"))
            self.ins_lay.addWidget(TimeBars([t or 0 for t in times_me], [t or 0 for t in times_them]))
            slow = [(t, p) for t, p in zip(times_me, my_plies) if t]
            if slow:
                t, p = max(slow, key=lambda x: x[0])
                self.ins_lay.addWidget(tama_coach.sparkle_label(
                    f"Your longest think: {t:.0f}s on move {p['number']} ({p['san']}, {p['label']})."))
        else:
            self.ins_lay.addWidget(tama_coach.sparkle_label("No clock times in this PGN (Chess.com games have them)."))
        self.ins_lay.addStretch()

    # ---- navigation
    def goto(self, i):
        if not self.plies:
            self.index = 0
            self.show_position()
            return
        self.index = max(0, min(len(self.plies), i))
        self.retry = None
        self.graph.set_current(self.index)
        self.move_list.blockSignals(True)
        self.move_list.setCurrentRow(self.index - 1)
        self.move_list.blockSignals(False)
        self.show_position()
        self.request_live()

    def step(self, s):
        if s == "first":
            self.goto(0)
        elif s == "last":
            self.goto(len(self.plies))
        else:
            self.goto(self.index + s)

    def flip(self):
        self.view.flipped = not self.view.flipped
        self.show_position()

    def keyPressEvent(self, e):
        keys = {Qt.Key_Left: -1, Qt.Key_Right: 1, Qt.Key_Home: "first", Qt.Key_End: "last"}
        if e.key() in keys and self.pages.currentIndex() == 1:
            self.step(keys[e.key()])
        else:
            super().keyPressEvent(e)

    def board_at(self, i):
        b = self.game.board() if self.game else chess.Board()
        for p in self.plies[:i]:
            b.push(p["move"])
        return b

    # ---- coach buttons
    def toggle_best(self):
        self.show_best = not self.show_best
        self.best_btn.setText("Hide best" if self.show_best else "Show best")
        self.show_position()

    def start_retry(self):
        if self.index == 0 or not self.plies:
            return
        p = self.plies[self.index - 1]
        self.retry_from = None
        self.retry = self.board_at(self.index - 1).fen()
        self.coach.say("Find a better move! Drag a piece on the board.", f"Retry {self.move_num(p)}")
        self.show_position()

    def on_press(self, sq):
        if not self.retry:
            return
        b = chess.Board(self.retry)
        pc = b.piece_at(sq)
        if pc and pc.color == b.turn:
            self.retry_from = sq
            self.view.start_drag(pc)
            self.show_position()

    def on_release(self, sq):
        self.view.end_drag()
        if not self.retry or self.retry_from is None:
            return
        frm, self.retry_from = self.retry_from, None
        b = chess.Board(self.retry)
        move = chess.Move(frm, sq)
        pc = b.piece_at(frm)
        if pc and pc.piece_type == chess.PAWN and chess.square_rank(sq) in (0, 7):
            move.promotion = chess.QUEEN
        if move in b.legal_moves:
            self.retry_move = move
            self.coach.say(f"Checking <b>{b.san(move)}</b>...", "Retry")
            self.req_judge.emit(self.retry, move.uci())
        self.show_position()

    def on_judged(self, fen, uci, loss, ev):
        if fen != self.retry:
            return
        b = chess.Board(fen)
        if 0 <= loss <= 3:
            self.retry = None
        self.show_position()
        san = b.san(chess.Move.from_uci(uci))
        if loss < 0:
            self.coach.say("The engine had a problem. Try again.", "Retry")
        elif loss <= 3:
            self.coach.say(f"<b>{san}</b> works ({ev}). Well found!", "✅ Correct")
        elif loss <= 8:
            self.coach.say(f"<b>{san}</b> is OK ({ev}), but there's something better. Try again or Show best.",
                           "Close")
        else:
            self.coach.say(f"<b>{san}</b> isn't it ({ev}). Try again or Show best.", "Not quite")

    def on_human_toggle(self, on):
        self.settings["human"] = on
        save_settings(self.settings)
        self.live = {}
        self.request_live()

    def on_human_elo(self, v):
        self.human_elo_lbl.setText(f"♟ {v * 100}")
        self.settings["human_elo"] = v * 100
        save_settings(self.settings)
        self.live = {k: val for k, val in self.live.items() if not val[2]}
        if hasattr(self, "game") and self.game is not None:
            self.request_live()

    def request_live(self):
        if not self.plies or self.sub.currentIndex() != 1 or self.pages.currentIndex() != 1:
            return
        b = self.board_at(self.index)
        fen = b.fen()
        cached = self.live.get(fen)
        if cached and (not self.human_cb.isChecked() or cached[2]):
            self.show_live(*cached)
            return
        self.live_worker.latest = fen
        self.lines_lbl.setText("<span style='color:#6b7280;'>engine thinking...</span>")
        hist = " ".join(m.uci() for m in b.move_stack)
        self.req_live.emit(fen, hist, self.human_cb.isChecked(), self.human_elo.value() * 100)

    def on_lines(self, fen, lines, depth, human, source):
        self.live[fen] = (lines, depth, human, source)
        if self.plies and fen == self.board_at(self.index).fen():
            self.show_live(lines, depth, human, source)

    def show_live(self, lines, depth, human, source):
        rows = []
        for ev, text in lines:
            neg = ev.startswith("-")
            chip = ("background:#e7e9ee; color:#14161b;" if not neg else "background:#3a3f4d; color:#ffffff;")
            rows.append(f"<span style='{chip} font-family:Consolas; font-weight:800;'>&nbsp;{ev}&nbsp;</span>"
                        f"&nbsp; <span style='color:#c9ccd3;'>{text}</span>")
        if depth:
            rows.append(f"<span style='color:#6b7280; font-size:8pt;'>depth {depth}</span>")
        self.lines_lbl.setText("<br>".join(rows) if rows else "<span style='color:#6b7280;'>Game over.</span>")
        if not self.human_cb.isChecked():
            self.human_lbl.setText("<span style='color:#6b7280;'>Turn on to see what players of this rating "
                                   "usually play here.</span>")
            return
        if not human:
            self.human_lbl.setText("<span style='color:#6b7280;'>...</span>")
            return
        out = []
        for i, (san, pct) in enumerate(human):
            bar = int(max(2, pct) * 1.6)
            out.append(f"<b style='color:#4aa3df;'>{i + 1}</b>&nbsp; <b>{san}</b> &nbsp;"
                       f"<span style='background:#4aa3df;'>{'&nbsp;' * max(1, bar // 6)}</span>"
                       f"&nbsp; <span style='color:#9aa3b2;'>{pct:.0f}%</span>")
        out.append(f"<span style='color:#6b7280; font-size:8pt;'>{source}</span>")
        self.human_lbl.setText("<br>".join(out))

    @staticmethod
    def move_num(p):
        return f"{p['number']}." if p["color"] == chess.WHITE else f"{p['number']}..."

    def show_position(self):
        if self.retry:
            board = chess.Board(self.retry)
            marks = Marks()
            if self.retry_from is not None:
                marks.fills.append((self.retry_from, QColor(60, 120, 220)))
            self.view.draw(board, marks, None, None, self.retry_from if self.view.drag_piece else None)
            self.update_bars()
            return
        board = self.board_at(self.index)
        marks = Marks()
        last = None
        if self.index > 0 and self.plies:
            p = self.plies[self.index - 1]
            last = p["move"]
            color = QColor(LABEL_COLORS[p["label"]])
            marks.badges.append((p["move"].to_square, SYMBOLS[p["label"]], color))
            bad = p["label"] not in ("best", "great", "brilliant")
            if p["best"] and p["best"] != p["move"] and (bad and (self.show_best or p["label"] in ("mistake", "blunder"))):
                marks.arrows.append((p["best"].from_square, p["best"].to_square, QColor(40, 160, 70), 0.13))
            head = (f"<b style='color:{LABEL_COLORS[p['label']]};'>{SYMBOLS[p['label']]}</b>"
                    f"&nbsp; <b>{self.move_num(p)} {p['head']}</b> &nbsp;<span style='color:#6b7280;'>{p['eval']}</span>")
            text = p.get("why") or ""
            if self.show_best and p["best_san"] and p["best"] != p["move"]:
                text += f"<br><span style='color:#3d7a2a;'>Best: <b>{p['best_san']}</b> &nbsp;{p['line']}</span>"
            self.coach.say(text, head)
            self.retry_btn.setVisible(bad)
            self.best_btn.setVisible(p["best"] is not None and p["best"] != p["move"])
        elif self.plies:
            self.coach.say("Start position. Press <b>Next</b> or use the arrow keys, or click a move / the graph.")
            self.retry_btn.hide()
            self.best_btn.hide()
        self.view.draw(board, marks, last, None)
        self.update_bars()

    def update_bars(self):
        if self.game is None:
            for bar, sym, name in ((self.board_area.top, "k", "Black"), (self.board_area.bottom, "K", "White")):
                bar.set(sym, name)
            return
        (wn, wr), (bn, br) = self.players()
        acc = self.summary.get("accuracy", {}) if self.plies else {}
        board = self.board_at(self.index)
        clock = {}
        for p in self.plies[:self.index]:
            if p.get("clock") is not None:
                clock[p["color"]] = p["clock"]

        def args(color):
            name, rating = (wn, wr) if color == chess.WHITE else (bn, br)
            a = acc.get(color)
            to_move = board.turn == color and not board.is_game_over()
            pill = tama_coach.fmt_secs(clock[color]) if color in clock else (f"{a:.1f}" if a is not None else "")
            detail = f"({rating})" if rating else ""
            if a is not None and color in clock:
                detail += f"  accuracy {a:.1f}"
            return ("K" if color == chess.WHITE else "k", name, detail, pill, to_move)

        top, bottom = (chess.WHITE, chess.BLACK) if self.view.flipped else (chess.BLACK, chess.WHITE)
        self.board_area.top.set(*args(top))
        self.board_area.bottom.set(*args(bottom))

    def shutdown(self):
        self.worker.cancel = True
        self.net_thread.quit()
        self.net_thread.wait(2000)
        if self.live_thread.isRunning():
            self.req_live_stop.emit()
            self.live_thread.quit()
            self.live_thread.wait(3000)
        if self.thread.isRunning():
            self.req_stop.emit()
            self.thread.quit()
            self.thread.wait(5000)
