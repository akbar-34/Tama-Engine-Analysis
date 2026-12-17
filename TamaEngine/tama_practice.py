"""
Tama Engine - practice tab and shared engine code.

Start the whole app with  "Start Tama Engine.bat"  (or:  python tama_engine.py).
- Practice vs Stockfish, a built-in human-like bot, Maia (Lc0) or Maia-3
- Hints: top moves with win %, hover/click a piece to rate all its moves
- Move labels (brilliant ... blunder) and live accuracy
Stockfish is found automatically or picked once; the choice is saved in stockfish_path.txt.
"""
import importlib.util
import json
import re
import math
import os
import queue
import random
import subprocess
import sys
import threading
import time
from pathlib import Path

import chess
import chess.engine
import chess.polyglot
import chess.svg
from PySide6.QtCore import QObject, QPointF, QRectF, QThread, QTimer, Qt, Signal, Slot
from PySide6.QtGui import QColor, QFont, QIcon, QLinearGradient, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtSvgWidgets import QSvgWidget
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFileDialog, QFrame, QHBoxLayout, QLabel, QMessageBox,
    QPushButton, QScrollArea, QSizePolicy, QSlider, QTextEdit, QToolButton, QVBoxLayout, QWidget,
)

STOCKFISH_NAME = "stockfish-windows-x86-64-universal"   # preferred build
STOCKFISH_CONFIG = Path(__file__).resolve().with_name("stockfish_path.txt")
STOCKFISH_PATH = None   # set by resolve_stockfish() at startup


def find_stockfish():
    """Saved choice -> STOCKFISH_PATH env var -> search the usual folders."""
    candidates = []
    if STOCKFISH_CONFIG.exists():
        candidates.append(STOCKFISH_CONFIG.read_text(encoding="utf-8").strip().strip('"'))
    candidates.append(os.environ.get("STOCKFISH_PATH", ""))
    for c in candidates:
        if c and Path(c).is_file():
            return str(Path(c))
    here, home = Path(__file__).resolve().parent, Path.home()
    roots = [here, here.parent, Path("C:/stockfish"), Path("D:/"), Path("D:/stockfish"), home / "Downloads", home / "Desktop",
             home / "Documents", home / "OneDrive" / "Desktop", home / "OneDrive" / "Documents"]
    names = ("stockfish*.exe",) if sys.platform == "win32" else ("stockfish*",)
    for root in roots:
        if not root.is_dir():
            continue
        hits = []
        for depth in ("", "*/", "*/*/"):
            for name in names:
                try:
                    hits += [h for h in root.glob(depth + name) if h.is_file()]
                except OSError:
                    pass
        if hits:   # prefer the universal build, then the newest file
            hits.sort(key=lambda h: (STOCKFISH_NAME in h.name.lower(), h.stat().st_mtime), reverse=True)
            return str(hits[0])
    return None


def save_stockfish(path):
    global STOCKFISH_PATH
    STOCKFISH_PATH = path
    try:
        STOCKFISH_CONFIG.write_text(path, encoding="utf-8")
    except OSError:
        pass


def ask_for_stockfish(parent=None):
    path, _ = QFileDialog.getOpenFileName(
        parent, f"Select Stockfish ({STOCKFISH_NAME}.exe)", str(Path.home() / "Downloads"),
        "Stockfish (stockfish*.exe *.exe);;All files (*)")
    if path:
        save_stockfish(path)
    return path or None


def resolve_stockfish(parent=None):
    """Call once after QApplication exists. Returns the path, or None if the user cancelled."""
    path = find_stockfish() or ask_for_stockfish(parent)
    if path:
        save_stockfish(path)
    return path


def stockfish_error(parent, err):
    """Engine failed to start: let the user pick the right file (saved for next time)."""
    QMessageBox.critical(parent, "Stockfish didn't start",
                         f"Could not start Stockfish at:\n{STOCKFISH_PATH}\n\n{err}\n\n"
                         f"Pick the right file ({STOCKFISH_NAME}.exe) in the next window.")
    if ask_for_stockfish(parent):
        QMessageBox.information(parent, "Saved", "Saved. Close and reopen the app to use it.")


# ---------------------------------------------------------------- Maia (human neural net, via Lc0)
LC0_CONFIG = Path(__file__).resolve().with_name("lc0_path.txt")
MAIA_LEVELS = [1100, 1200, 1300, 1400, 1500, 1600, 1700, 1800, 1900, 2200, 2500]
MAIA_STRONG_NODES = 12    # "~2500": Maia 2200 thinking a few moves ahead (tested: ~+300 over plain Maia 2200)
MAIA_LINKS = (
    "Lc0 (Windows, CPU): https://github.com/LeelaChessZero/lc0/releases  ->  "
    "lc0-v0.32.1-windows-cpu-dnnl.zip (or ...-cpu-openblas.zip for old CPUs)\n"
    "Maia 1100-1900: https://github.com/CSSLab/maia-chess/releases/tag/v1.0  ->  maia-1100.pb.gz ... maia-1900.pb.gz\n"
    "Maia 2200: https://github.com/CallOn84/LeelaNets/tree/main/Nets/Maia%202200  ->  maia-2200.pb.gz"
)


def _search_roots():
    here, home = Path(__file__).resolve().parent, Path.home()
    return [here, here.parent, Path("C:/lc0"), Path("D:/lc0"), home / "Downloads", home / "Desktop", home / "Documents",
            home / "OneDrive" / "Desktop", home / "OneDrive" / "Documents"]


def _find_files(pattern, roots):
    hits = []
    for root in roots:
        if not root.is_dir():
            continue
        for depth in ("", "*/", "*/*/"):
            try:
                hits += [h for h in root.glob(depth + pattern) if h.is_file()]
            except OSError:
                pass
    return hits


def find_lc0():
    if LC0_CONFIG.exists():
        saved = LC0_CONFIG.read_text(encoding="utf-8").strip().strip('"')
        if saved and Path(saved).is_file():
            return saved
    hits = _find_files("lc0.exe" if sys.platform == "win32" else "lc0", _search_roots())
    if hits:
        hits.sort(key=lambda h: h.stat().st_mtime, reverse=True)
        return str(hits[0])
    return None


def find_maia_nets():
    """{rating: path} for every maia-XXXX.pb.gz found (script folder, the lc0 folder, Downloads...)."""
    roots = _search_roots()
    lc0 = find_lc0()
    if lc0:
        roots.insert(0, Path(lc0).parent)
    nets = {}
    for h in _find_files("maia-*.pb.gz", roots):
        try:
            nets.setdefault(int(h.name.split("-")[1].split(".")[0]), str(h))
        except ValueError:
            pass
    return nets


def maia_levels_available(nets):
    levels = sorted(nets)
    if 2200 in nets:
        levels.append(2500)
    return levels


def maia_setup(level):
    """(rating of the net to load, nodes) for a level."""
    return (2200, MAIA_STRONG_NODES) if level == 2500 else (level, 1)


def parse_lc0_stats(strings, board):
    """Lc0 VerboseMoveStats lines -> [(move, visits, policy%)]."""
    out = []
    for line in strings:
        parts = line.split()
        if not parts or parts[0] == "node":
            continue
        try:
            move = chess.Move.from_uci(parts[0])
        except ValueError:
            continue
        if move not in board.legal_moves:
            continue
        visits = policy = 0.0
        if "N:" in parts:
            visits = float(parts[parts.index("N:") + 1])
        if "(P:" in parts:
            policy = float(parts[parts.index("(P:") + 1].rstrip("%)"))
        out.append((move, visits, policy))
    return out


def maia_probs(stats, nodes):
    """[(move, %)] how often humans at this level play each move (visit share in the ~2500 mode)."""
    use_visits = nodes > 1 and any(v > 0 for _, v, _ in stats)
    vals = [(m, v if use_visits else p) for m, v, p in stats]
    total = sum(x for _, x in vals) or 1.0
    return sorted(((m, 100 * x / total) for m, x in vals), key=lambda t: -t[1])


def maia_pick(stats, nodes, rng=random):
    """Choose like the humans Maia learned from: sample by how often they play each move."""
    if not stats:
        return None, 1000
    if nodes > 1 and any(v > 0 for _, v, _ in stats):
        cand = [(m, v ** 2) for m, v, _ in stats if v > 0]          # stronger mode: favour well-searched moves
    else:
        # human move probabilities, slightly sharpened (p^2) so free pieces aren't thrown away too often
        cand = [(m, p ** 2) for m, _, p in stats if p >= 1.5] or [max(stats, key=lambda x: x[2])[::2]]
    moves, weights = zip(*cand)
    move = rng.choices(moves, weights)[0]
    top = max(p for _, _, p in stats)
    think = int(rng.uniform(600, 1500) if top > 70 else rng.uniform(1500, 4500))   # obvious moves come fast
    return move, think


# ---------------------------------------------------------------- Maia-3 (newest human model, one net for all ratings)
MAIA3_RANGE = (600, 2600)

# ---------------------------------------------------------------- famous players (Rodent IV personalities)
# Rodent IV (GPL, github.com/nescitus/rodent-iv) plays in the style of famous players: each personality has
# its own evaluation style and, for the legends, an opening book made from that player's real games.
RODENT_CONFIG = Path(__file__).resolve().with_name("rodent_path.txt")
RODENT_RANGE = (800, 2800)
FAMOUS_TIME = 0.6         # seconds Rodent searches per move (its strength comes from the Elo setting)
# (Rodent's personality name, name shown in Tama, years, playing style)
LEGENDS = [
    ("Anderssen", "Adolf Anderssen", "1818-1879", "Romantic sacrifices - famous for the Immortal Game"),
    ("Morphy", "Paul Morphy", "1837-1884", "Lightning development and open lines, then a direct attack"),
    ("Steinitz", "Wilhelm Steinitz", "1836-1900", "First World Champion - solid, positional, loves to grab pawns"),
    ("Tarrasch", "Siegbert Tarrasch", "1862-1934", "Classical rules: space, mobility and active pieces"),
    ("Lasker", "Emanuel Lasker", "1868-1941", "Practical fighter who plays the opponent, not just the board"),
    ("Marshall", "Frank Marshall", "1877-1944", "Gambits and swashbuckling attacks"),
    ("Rubinstein", "Akiba Rubinstein", "1880-1961", "Elegant positional play and legendary rook endgames"),
    ("Nimzowitsch", "Aron Nimzowitsch", "1886-1935", "Hypermodern: prophylaxis, blockades and overprotection"),
    ("Reti", "Richard Reti", "1889-1929", "Hypermodern openings - controls the centre from a distance"),
    ("Alekhine", "Alexander Alekhine", "1892-1946", "Dynamic attacker with deep combinations"),
    ("Botvinnik", "Mikhail Botvinnik", "1911-1995", "Scientific and well prepared - the Soviet school"),
    ("Petrosian", "Tigran Petrosian", "1929-1984", "Iron defence and prophylaxis - very hard to beat"),
    ("Kortchnoi", "Viktor Korchnoi", "1931-2016", "Fierce counter-attacker who grabs material and defends it"),
    ("Larsen", "Bent Larsen", "1935-2010", "Creative and unusual - loves rare openings"),
    ("Tal", "Mikhail Tal", "1936-1992", "The Magician from Riga - wild sacrifices and complications"),
    ("Spassky", "Boris Spassky", "1937-2025", "Universal style - attacks, defends, does everything well"),
    ("Fischer", "Bobby Fischer", "1943-2008", "Crystal-clear chess - 1.e4 'best by test' and the Sicilian"),
    ("Karpov", "Anatoly Karpov", "born 1951", "The boa constrictor - slow, positional squeeze"),
    ("Kasparov", "Garry Kasparov", "born 1963", "Dynamic initiative and deep opening preparation"),
    ("Anand", "Viswanathan Anand", "born 1969", "Fast, flexible and sharp tactically"),
    ("Topalov", "Veselin Topalov", "born 1975", "Aggressive - loves exchange sacrifices"),
    ("Bosboom.txt", "Manuel Bosboom", "born 1963", "Dutch blitz wizard with unorthodox ideas"),
]
CHARACTERS = [
    ("Grumpy", "Grumpy", "character", "Attacks, restrains and loves blocked positions"),
    ("Amanda", "Amanda", "character", "Attacks first, then plays for activity"),
    ("Ampere", "Ampere", "character", "Attacker who still cares about pawn structure"),
    ("Cloe", "Cloe", "character", "Likes closed positions"),
    ("Deborah", "Deborah", "character", "Defensive player who loves her bishops"),
    ("Pedrita", "Pedrita", "character", "Pawns, defence and restraint"),
    ("Preston", "Preston", "character", "Materialistic, moderate attacker"),
    ("Spitfire", "Spitfire", "style", "All-out attacking style"),
    ("Dynamic", "Dynamic", "style", "Attacker who likes bishops and sometimes sacrifices"),
    ("Partisan", "Partisan", "style", "Quiet, sneaky openings - then an attack"),
    ("Pawnsacker", "Pawnsacker", "style", "Happy to give a pawn for activity"),
    ("Strangler", "Strangler", "style", "Slowly squeezes the life out of your position"),
    ("Defender", "Defender", "style", "Defends first, counter-attacks later"),
    ("Simple", "Simple", "style", "Plain, classical engine style"),
]
PERSONALITIES = LEGENDS + CHARACTERS


LEGEND_SEARCH = 0.4      # seconds Rodent's personality spends judging the human candidate moves
LEGEND_STYLE_T = 60      # centipawns: how strongly the legend's taste re-weights the human moves
LEGEND_MAIA_POWER = 0.8  # <1 gives the legend's taste a bit more say than plain popularity


def legend_book(alias):
    """Path of the opening book made from this legend's real games (from Rodent's personality file)."""
    rodent = find_rodent()
    if not rodent:
        return None
    folder = Path(rodent).parent
    pers = folder / "personalities" / (alias.lower().replace(".txt", "") + ".txt")
    try:
        m = re.search(r"GuideBookFile value (\S+)", pers.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return None
    if not m:
        return None
    for name in (m.group(1), m.group(1).replace("_", "-")):     # Spassky's file name has a typo in Rodent
        path = folder / "books" / name
        if path.is_file():
            return path
    return None


def book_moves(book, board):
    """[(move, % of the legend's games)] in this position, most played first."""
    try:
        with chess.polyglot.open_reader(book) as reader:
            entries = [e for e in reader.find_all(board) if e.move in board.legal_moves]
    except (OSError, ValueError, IndexError):
        return []
    total = sum(e.weight for e in entries) or 1
    merged = {}
    for e in entries:
        merged[e.move] = merged.get(e.move, 0) + 100 * e.weight / total
    return sorted(merged.items(), key=lambda t: -t[1])


def legend_mix(human_probs, style_scores):
    """Human candidate moves (Maia-3 %) re-weighted by the legend's own evaluation (centipawns)."""
    best = max(style_scores.values()) if style_scores else 0
    weights = {}
    for move, pct in human_probs:
        score = style_scores.get(move, best - 300)
        weights[move] = (max(pct, 0.01) / 100) ** LEGEND_MAIA_POWER * math.exp((score - best) / LEGEND_STYLE_T)
    total = sum(weights.values()) or 1
    return sorted(((m, 100 * w / total) for m, w in weights.items()), key=lambda t: -t[1])


def find_rodent():
    """Rodent's .exe - it must sit next to its 'personalities' and 'books' folders."""
    if RODENT_CONFIG.exists():
        saved = RODENT_CONFIG.read_text(encoding="utf-8").strip().strip('"')
        if saved and Path(saved).is_file():
            return saved
    names = ("rodent*.exe",) if sys.platform == "win32" else ("rodent*",)
    hits = []
    for name in names:
        hits += [h for h in _find_files(name, _search_roots())
                 if h.suffix.lower() in (".exe", "") and (h.parent / "personalities").is_dir()]
    if hits:
        hits.sort(key=lambda h: h.stat().st_mtime, reverse=True)
        return str(hits[0])
    return None
MAIA3_SERVER = Path(__file__).resolve().with_name("tama_maia3_server.py")
MAIA3_TEMPERATURE = 0.8   # <1 = a little less random than real players, so free pieces aren't thrown away so often


def maia3_installed():
    return (MAIA3_SERVER.exists() and importlib.util.find_spec("maia3") is not None
            and importlib.util.find_spec("torch") is not None)


class Maia3Client:
    """Talks to tama_maia3_server.py (a separate process, so PyTorch never slows down the window)."""

    def __init__(self):
        self.proc = None
        self.lines = None
        self.lock = threading.Lock()
        self.next_id = 0

    def _start(self):
        env = os.environ.copy()
        env.setdefault("HF_HOME", str(MAIA3_SERVER.parent / "models"))
        log = open(MAIA3_SERVER.parent / "maia3.log", "a", encoding="utf-8")
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        self.proc = subprocess.Popen([sys.executable, str(MAIA3_SERVER)], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=log, text=True, bufsize=1,
                                     env=env, creationflags=flags)
        self.lines = queue.Queue()
        threading.Thread(target=self._read, args=(self.proc, self.lines), daemon=True).start()
        first = self._get(timeout=900)          # first ever start may download the model
        if not first.get("ready"):
            raise RuntimeError(first.get("error", "Maia-3 did not start"))

    @staticmethod
    def _read(proc, lines):
        for line in proc.stdout:
            try:
                lines.put(json.loads(line))
            except ValueError:
                pass
        lines.put({"ready": False, "error": "Maia-3 stopped"})

    def _get(self, timeout):
        try:
            return self.lines.get(timeout=timeout)
        except queue.Empty:
            raise RuntimeError("Maia-3 did not answer in time")

    def ask(self, board, self_elo, oppo_elo=None, temperature=MAIA3_TEMPERATURE):
        """-> (move, [(move, %)])"""
        with self.lock:
            if self.proc is None or self.proc.poll() is not None:
                self._start()
            self.next_id += 1
            from_start = board.root().fen() == chess.STARTING_FEN
            req = {"id": self.next_id, "fen": "startpos" if from_start else board.fen(),
                   "moves": [m.uci() for m in board.move_stack] if from_start else [],
                   "self_elo": int(self_elo), "oppo_elo": int(oppo_elo or self_elo),
                   "temperature": temperature}
            try:
                self.proc.stdin.write(json.dumps(req) + "\n")
                self.proc.stdin.flush()
                deadline = time.time() + 60
                while True:
                    reply = self._get(timeout=max(1, deadline - time.time()))
                    if reply.get("id") == req["id"] or "ready" in reply:
                        break
            except (OSError, RuntimeError):
                self.close()
                raise
            if "error" in reply or "move" not in reply:
                raise RuntimeError(reply.get("error", "no answer"))
            return (chess.Move.from_uci(reply["move"]),
                    [(chess.Move.from_uci(u), p) for u, p in reply.get("probs", [])])

    def warm_up(self, done=None):
        """Start Maia-3 in the background so the first move isn't slow. done(ok) is called afterwards."""
        def run():
            ok = True
            try:
                with self.lock:
                    if self.proc is None or self.proc.poll() is not None:
                        self._start()
            except Exception:  # noqa: BLE001
                ok = False
            if done:
                done(ok)
        threading.Thread(target=run, daemon=True).start()

    def close(self):
        if self.proc is not None:
            try:
                self.proc.stdin.write("quit\n")
                self.proc.stdin.flush()
                self.proc.wait(timeout=3)
            except Exception:  # noqa: BLE001
                self.proc.kill()
        self.proc = None


MAIA3 = Maia3Client()     # one shared Maia-3 process for both tabs


def maia3_think_ms(probs):
    top = max((p for _, p in probs), default=0)
    return int(random.uniform(600, 1500) if top > 70 else random.uniform(1500, 4500))


ANALYSIS_TIME = 0.8   # seconds per position
ALL_MOVES_TIME = 1.5  # seconds per position when scoring EVERY legal move (screen analyzer)
MAX_MULTIPV = 80
BOT_TIME = 0.3        # seconds the bot thinks per move
HUMAN_TIME = 0.6      # engine seconds per move for the human-like bot (it then 'thinks' a bit longer)
HUMAN_ELO_RANGE = (400, 2600)
ENGINE_ELO_RANGE = (1320, 3190)
BOARD_PX = 640

VALUES = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9}
LABEL_COLORS = {
    "brilliant": "#1baca6", "great": "#5c8bb0", "best": "#759900", "good": "#95b776",
    "inaccuracy": "#e6a23c", "mistake": "#e58f2a", "blunder": "#ca3431",
}


# ---------------------------------------------------------------- evaluation helpers
def win_pct(cp):
    """Lichess win-probability formula (0-100) from centipawns."""
    return 50 + 50 * (2 / (1 + math.exp(-0.00368208 * cp)) - 1)


def material(board, color):
    total = 0
    for p in board.piece_map().values():
        if p.piece_type in VALUES:
            total += VALUES[p.piece_type] if p.color == color else -VALUES[p.piece_type]
    return total


def score_wp(info, mover):
    return win_pct(info["score"].pov(mover).score(mate_score=10000))


def fmt_score(info):
    s = info["score"].white()
    return f"#{s.mate()}" if s.is_mate() else f"{s.score() / 100:+.2f}"


def move_accuracy(loss):
    """Lichess per-move accuracy (0-100) from the win% the move gave away."""
    return max(0.0, min(100.0, 103.1668 * math.exp(-0.04354 * loss) - 3.1669))


class Accuracy:
    """Running accuracy per side - available after every move, not just at the end."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.moves = {chess.WHITE: [], chess.BLACK: []}

    def add(self, color, loss):
        self.moves[color].append(move_accuracy(loss))

    def text(self, color):
        m = self.moves[color]
        return "-" if not m else f"{sum(m) / len(m):.1f}% ({len(m)} moves)"


def quality(loss):
    """Quick label for a move from the win% it gives away (used for hover previews)."""
    if loss <= 2:
        return "best"
    if loss <= 5:
        return "good"
    if loss <= 10:
        return "inaccuracy"
    if loss <= 20:
        return "mistake"
    return "blunder"


def move_win_pcts(infos, turn):
    """{move: win% for the side to move after playing it} from a multipv analysis."""
    out = {}
    for info in infos or []:
        pv, score = info.get("pv"), info.get("score")
        if pv and score is not None:
            out[pv[0]] = win_pct(score.pov(turn).score(mate_score=10000))
    return out


def classify(prev_infos, new_infos, board_before, move, mover):
    """Return (label, win%-loss)."""
    best_move = prev_infos[0]["pv"][0]
    before = score_wp(prev_infos[0], mover)
    is_best = move == best_move

    # Win% after the move: reuse the earlier multipv line if the move was in the top 3
    after = None
    for info in prev_infos:
        if info.get("pv") and info["pv"][0] == move:
            after = score_wp(info, mover)
            break
    if after is None:
        if new_infos:
            after = score_wp(new_infos[0], mover)
        else:  # game ended after the move
            b = board_before.copy()
            b.push(move)
            after = 100.0 if b.is_checkmate() else 50.0

    loss = 0.0 if is_best else max(0.0, before - after)

    if loss <= 2:
        # Brilliant: (near-)best move that sacrifices material, not already crushing, not losing
        b = board_before.copy()
        m0 = material(b, mover)
        b.push(move)
        if new_infos and new_infos[0].get("pv"):
            b.push(new_infos[0]["pv"][0])
        sacrificed = material(b, mover) <= m0 - 2
        if sacrificed and before < 90 and after > 45:
            return "brilliant", loss
        # Great: the only good move (2nd best is much worse) in a game that is still undecided.
        # Not for moves in an already-won position, and not for obvious recaptures.
        last = board_before.peek() if board_before.move_stack else None
        recapture = last is not None and board_before.is_capture(move) and move.to_square == last.to_square
        if (is_best and len(prev_infos) > 1 and 10 <= before <= 90 and not recapture
                and before - score_wp(prev_infos[1], mover) >= 10):
            return "great", loss
        return ("best" if is_best else "good"), loss
    if loss <= 5:
        return "good", loss
    if loss <= 10:
        return "inaccuracy", loss
    if loss <= 20:
        return "mistake", loss
    return "blunder", loss


# ---------------------------------------------------------------- human-like bot
def human_style(elo):
    """How a player of this rating chooses moves.
    softness: how much win% a move may give away and still look attractive (bigger = sloppier)
    blunder: chance per move of simply missing something and playing a clearly bad move."""
    softness = 1 + 12 * math.exp(-(elo - 600) / 600)
    blunder = max(0.004, 0.16 * math.exp(-(elo - 600) / 550))
    return softness, blunder


# moves real people play a lot in the first few moves of a game
POPULAR_OPENING_MOVES = {
    "e4", "d4", "Nf3", "c4", "e5", "c5", "e6", "d5", "Nf6", "g6", "c6", "d6", "Nc3", "Nc6",
    "Bc4", "Bb5", "Bg5", "Bf4", "Be2", "Be7", "Bb4", "Bf5", "Bg4", "O-O", "g3", "Bg2", "Bg7",
    "e3", "Nbd7", "Nd2", "a6", "h6", "Qd2", "f4",
}


def opening_habit(board, move):
    """Weight multiplier for natural-looking opening moves (first ~5 moves each)."""
    if board.ply() >= 10:
        return 1.0
    piece = board.piece_at(move.from_square)
    if board.san(move) in POPULAR_OPENING_MOVES:
        return 4.0
    to_file = chess.square_file(move.to_square)
    if piece and piece.piece_type in (chess.PAWN, chess.KNIGHT) and to_file in (0, 7):
        return 0.15   # rim pawn / rim knight moves look odd this early
    return 1.0


def human_pick(board, infos, elo, rng=random):
    """Pick a move the way a human of `elo` might. Returns (move, think_ms)."""
    legal = list(board.legal_moves)
    if len(legal) == 1:
        return legal[0], 400
    scores = move_win_pcts(infos, board.turn)
    if not scores:
        return rng.choice(legal), 1000
    best = max(scores.values())
    worst = min(scores.values())
    loss = {m: best - scores.get(m, worst) for m in legal}   # unscored moves count as the worst seen
    softness, blunder = human_style(elo)
    if board.ply() < 12:
        softness *= 1.5          # more variety in the opening, like real people
    close = sum(1 for m in legal if loss[m] < 5)
    think = int(min(6000, 500 + 600 * min(close, 5) + rng.uniform(0, 1500)))

    # mate in one: almost everyone sees it, weaker players sometimes don't
    for m in legal:
        if loss[m] < 0.5:
            board.push(m)
            mate = board.is_checkmate()
            board.pop()
            if mate and rng.random() < min(0.98, 0.6 + elo / 5000):
                return m, min(think, 1500)

    # a real blunder: overlooks something and plays a clearly worse move
    if rng.random() < blunder:
        bad = [m for m in legal if loss[m] > 10]
        if bad:
            w = [3 if board.is_capture(m) else 2 if board.gives_check(m) else 1 for m in bad]
            return rng.choices(bad, w)[0], think

    return rng.choices(legal, _human_weights(board, legal, loss, softness))[0], think


def _human_weights(board, legal, loss, softness):
    last = board.peek() if board.move_stack else None
    weights = []
    for m in legal:
        w = math.exp(-loss[m] / softness) * opening_habit(board, m)
        if last and m.to_square == last.to_square and board.is_capture(m):
            w *= 3               # people almost always recapture
        weights.append(w)
    return weights


def human_distribution(board, infos, elo):
    """[(move, % chance)] of what the built-in human model would play here, most likely first."""
    legal = list(board.legal_moves)
    scores = move_win_pcts(infos, board.turn)
    if not legal or not scores:
        return []
    best, worst = max(scores.values()), min(scores.values())
    loss = {m: best - scores.get(m, worst) for m in legal}
    softness, _ = human_style(elo)
    if board.ply() < 12:
        softness *= 1.5
    w = _human_weights(board, legal, loss, softness)
    total = sum(w) or 1.0
    return sorted(((m, 100 * x / total) for m, x in zip(legal, w)), key=lambda t: -t[1])


def open_engine(path):
    """Start Stockfish / Lc0 hidden - without this, Windows opens a Command Prompt window for each one."""
    extra = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
    return chess.engine.SimpleEngine.popen_uci(path, **extra)


# ---------------------------------------------------------------- engine worker (own thread)
class EngineWorker(QObject):
    ready = Signal(str)               # "" if OK, else error message
    analysis_done = Signal(str, list)  # fen, infos
    analysis_failed = Signal(str)      # fen (engine error - safe to retry)
    bot_moved = Signal(str, str, int)  # fen, uci move, extra 'thinking' delay in ms
    hint_ready = Signal(str, str, list, str)  # fen, uci of the move ("" on failure), [(uci, %)], source
    bot_said = Signal(str, str)          # personality name, trash talk line

    def __init__(self):
        super().__init__()
        self.ana = None
        self.bot = None
        self.bot_elo = 1600
        self.mode = "engine"      # engine | human | maia
        self.lc0 = None
        self.lc0_net = None
        self.rodent = None
        self.personality = "Tal"
        self.taunting = True
        self.game_no = 0

    def _open_analysis_engine(self):
        self.ana = open_engine(STOCKFISH_PATH)
        self.ana.configure({"Threads": max(1, (os.cpu_count() or 2) // 2)})

    @Slot()
    def start(self):
        try:
            self._open_analysis_engine()
            self.bot = open_engine(STOCKFISH_PATH)
            self.ready.emit("")
        except Exception as e:  # noqa: BLE001
            self.ready.emit(str(e))

    def _configure_bot(self):
        if self.bot:
            try:
                if self.mode != "engine":   # full strength: the human model decides how well it plays
                    self.bot.configure({"UCI_LimitStrength": False})
                else:
                    elo = min(max(self.bot_elo, ENGINE_ELO_RANGE[0]), ENGINE_ELO_RANGE[1])
                    self.bot.configure({"UCI_LimitStrength": True, "UCI_Elo": int(elo)})
            except Exception:  # noqa: BLE001
                pass

    @Slot(int)
    def set_bot_elo(self, elo):
        self.bot_elo = int(elo)
        self._configure_bot()

    @Slot(str)
    def set_personality(self, alias):
        self.personality = alias

    @Slot(bool)
    def set_taunting(self, on):
        self.taunting = bool(on)

    @Slot()
    def new_game(self):
        self.game_no += 1      # tells Rodent a new game started (fresh opening book choices)

    def _open_rodent(self):
        if self.rodent is None:
            path = find_rodent()
            if not path:
                raise RuntimeError("Rodent IV not found")
            self.rodent = open_engine(path)
        return self.rodent

    def _legend_pick(self, board, alias, level):
        """A human move with a legend's taste -> (move, [(move, %)], source)."""
        book = legend_book(alias)
        if book:
            played = book_moves(book, board)
            if played:                                   # this position happened in the legend's games
                move = random.choices([m for m, _ in played], [p for _, p in played])[0]
                return move, played, "book"
        engine = self._open_rodent()
        engine.configure({"Personality": alias})
        engine.configure({"UCI_LimitStrength": False, "Taunting": False, "UseBook": False})
        if maia3_installed():
            _move, human = MAIA3.ask(board, level, temperature=1.0)
            cands = [(m, p) for m, p in human if p >= 2] or human[:1]
            infos = engine.analyse(board, chess.engine.Limit(time=LEGEND_SEARCH), multipv=len(cands),
                                   root_moves=[m for m, _ in cands])
            scores = {i["pv"][0]: i["score"].pov(board.turn).score(mate_score=10000)
                      for i in infos if i.get("pv")}
            mixed = legend_mix(cands, scores)
            move = random.choices([m for m, _ in mixed], [p for _, p in mixed])[0]
            return move, mixed, "style"
        # no Maia-3: the personality on its own, limited to the chosen level (less human)
        engine.configure({"UCI_LimitStrength": True,
                          "UCI_Elo": min(max(level, RODENT_RANGE[0]), RODENT_RANGE[1])})
        res = engine.play(board, chess.engine.Limit(time=LEGEND_SEARCH))
        return res.move, [], "engine"

    def _rodent_move(self, board):
        self._open_rodent()
        self.rodent.configure({"Personality": self.personality})          # personality first ...
        self.rodent.configure({"UCI_LimitStrength": True,                  # ... then strength & chat
                               "UCI_Elo": min(max(self.bot_elo, RODENT_RANGE[0]), RODENT_RANGE[1]),
                               "Taunting": self.taunting, "UseBook": True})
        res = self.rodent.play(board, chess.engine.Limit(time=FAMOUS_TIME),
                               info=chess.engine.INFO_ALL, game=self.game_no)
        said = res.info.get("string", "") if self.taunting else ""
        return res.move, said

    @Slot(str)
    def set_mode(self, mode):
        self.mode = mode
        self._configure_bot()

    def _maia_stats(self, board, level):
        """Run the Maia net for `level` on this position -> (stats, nodes)."""
        net_level, nodes = maia_setup(level)
        nets = find_maia_nets()
        if net_level not in nets:
            raise RuntimeError(f"maia-{net_level}.pb.gz not found")
        if self.lc0 is not None and self.lc0_net != nets[net_level]:
            self.lc0.quit()          # Lc0 only loads its net at start-up, so restart it for another level
            self.lc0 = None
        if self.lc0 is None:
            path = find_lc0()
            if not path:
                raise RuntimeError("lc0 not found")
            self.lc0 = open_engine(path)
            self.lc0.configure({"WeightsFile": nets[net_level], "VerboseMoveStats": True})
            self.lc0_net = nets[net_level]
        strings = []
        with self.lc0.analysis(board, chess.engine.Limit(nodes=nodes), info=chess.engine.INFO_ALL) as an:
            for info in an:
                if "string" in info:
                    strings.append(info["string"])
        return parse_lc0_stats(strings, board), nodes

    def _maia_move(self, board):
        """Ask the Maia net for its human move probabilities and sample one."""
        stats, nodes = self._maia_stats(board, self.bot_elo)
        move, think = maia_pick(stats, nodes)
        if move is None:
            raise RuntimeError("no move stats from lc0")
        return move, think

    @staticmethod
    def _board_from_payload(payload):
        """payload = "<current fen>|<uci moves from the starting position>" (history helps Maia)."""
        fen, _, moves = payload.partition("|")
        board = chess.Board()
        try:
            for u in moves.split():
                board.push_uci(u)
        except ValueError:
            board = chess.Board(fen)
        if board.fen() != fen:
            board = chess.Board(fen)
        return fen, board

    @Slot(str, str, int)
    def human_hint(self, payload, kind, level):
        """Screen tab advisor: what would a human of `level` play here?
        kind = maia | maia3 | legend:<Rodent personality>"""
        fen, board = self._board_from_payload(payload)
        source = ""
        try:
            if board.is_game_over():
                raise RuntimeError("game over")
            if kind.startswith("legend:"):
                move, probs, source = self._legend_pick(board, kind.split(":", 1)[1], level)
            elif kind == "maia3":
                move, probs = MAIA3.ask(board, level)
            else:
                stats, nodes = self._maia_stats(board, level)
                move, _ = maia_pick(stats, nodes)
                probs = maia_probs(stats, nodes)
            self.hint_ready.emit(fen, move.uci() if move else "", [(m.uci(), p) for m, p in probs[:6]], source)
        except Exception:  # noqa: BLE001
            if kind.startswith("legend:"):
                try:
                    if self.rodent:
                        self.rodent.quit()
                except Exception:  # noqa: BLE001
                    pass
                self.rodent = None
            if kind == "maia":
                try:
                    if self.lc0:
                        self.lc0.quit()
                except Exception:  # noqa: BLE001
                    pass
                self.lc0 = None
            self.hint_ready.emit(fen, "", [], "")

    def _run(self, fen, multipv, seconds):
        """Always answers with analysis_done or analysis_failed, so callers never wait forever."""
        try:
            board = chess.Board(fen)
            if board.is_game_over():
                self.analysis_done.emit(fen, [])
                return
            if self.ana is None:
                self._open_analysis_engine()
            n = min(multipv, board.legal_moves.count())
            infos = self.ana.analyse(board, chess.engine.Limit(time=seconds), multipv=n)
            self.analysis_done.emit(fen, infos)
        except Exception:  # noqa: BLE001  (engine crashed / hung up): restart it for next time
            try:
                if self.ana:
                    self.ana.quit()
            except Exception:  # noqa: BLE001
                pass
            self.ana = None
            self.analysis_failed.emit(fen)

    @Slot(str)
    def analyse(self, fen):
        """Top 3 lines."""
        self._run(fen, 3, ANALYSIS_TIME)

    @Slot(str)
    def analyse_all(self, fen):
        """Score every legal move (best first)."""
        self._run(fen, MAX_MULTIPV, ALL_MOVES_TIME)

    @Slot(str)
    def bot_play(self, payload):
        """payload = "<current fen>|<uci moves of the game from the start>" (Maia needs the history)."""
        fen, board = self._board_from_payload(payload)
        if board.is_game_over():
            return
        if self.mode == "famous":
            try:
                move, said = self._rodent_move(board)
                self.bot_moved.emit(fen, move.uci(), 0)
                if said:
                    self.bot_said.emit(self.personality, said)
                return
            except Exception:  # noqa: BLE001  Rodent problem: play this move with the built-in human model
                try:
                    if self.rodent:
                        self.rodent.quit()
                except Exception:  # noqa: BLE001
                    pass
                self.rodent = None
        if self.mode == "maia3":
            try:
                move, probs = MAIA3.ask(board, self.bot_elo)
                self.bot_moved.emit(fen, move.uci(), maia3_think_ms(probs))
                return
            except Exception:  # noqa: BLE001  Maia-3 problem: play this move with the built-in human model
                pass
        if self.mode == "maia":
            try:
                move, think = self._maia_move(board)
                self.bot_moved.emit(fen, move.uci(), think)
                return
            except Exception:  # noqa: BLE001  lc0/Maia problem: play this move with the built-in human model
                try:
                    if self.lc0:
                        self.lc0.quit()
                except Exception:  # noqa: BLE001
                    pass
                self.lc0 = None
        for attempt in (1, 2):
            try:
                if self.bot is None:
                    self.bot = open_engine(STOCKFISH_PATH)
                    self._configure_bot()
                if self.mode != "engine":
                    n = min(40, board.legal_moves.count())
                    infos = self.bot.analyse(board, chess.engine.Limit(time=HUMAN_TIME), multipv=n)
                    move, think = human_pick(board, infos, self.bot_elo)
                    self.bot_moved.emit(fen, move.uci(), think)
                else:
                    res = self.bot.play(board, chess.engine.Limit(time=BOT_TIME))
                    self.bot_moved.emit(fen, res.move.uci(), 0)
                return
            except Exception:  # noqa: BLE001  restart the bot engine and try once more
                try:
                    if self.bot:
                        self.bot.quit()
                except Exception:  # noqa: BLE001
                    pass
                self.bot = None
        self.bot_moved.emit(fen, random.choice(list(board.legal_moves)).uci(), 0)   # never freeze the game

    @Slot()
    def stop(self):
        for e in (self.ana, self.bot, self.lc0, self.rodent):
            if e:
                try:
                    e.quit()
                except Exception:  # noqa: BLE001
                    pass


def prepare_maia(parent):
    """Make sure Lc0 and at least one Maia net are available (asks the user if needed).
    Returns the playable Maia levels, or [] if Maia can't be used."""
    if not find_lc0():
        QMessageBox.information(
            parent, "Maia needs Lc0",
            "Maia runs inside the free Lc0 engine. Download (once):\n\n" + MAIA_LINKS +
            "\n\nUnzip Lc0 and put the maia-*.pb.gz files in the same folder as this script "
            "(or next to lc0.exe). Then pick lc0.exe in the next window.")
        path, _ = QFileDialog.getOpenFileName(parent, "Select lc0.exe", str(Path.home() / "Downloads"),
                                              "Lc0 (lc0.exe lc0);;All files (*)")
        if not path:
            return []
        try:
            LC0_CONFIG.write_text(path, encoding="utf-8")
        except OSError:
            pass
    levels = maia_levels_available(find_maia_nets())
    if not levels:
        QMessageBox.information(
            parent, "No Maia files found",
            "Lc0 is ready, but no maia-*.pb.gz files were found. Download the levels you want:\n\n"
            + MAIA_LINKS + "\n\nPut them in the same folder as this script, then choose Maia again.")
    return levels


# ---------------------------------------------------------------- Tama Engine look
APP_NAME = "Tama Engine"
ACCENT = "#f2b544"
BOARD_COLORS = {
    "square light": "#e9e4d4", "square dark": "#7a8aa3",
    "square light lastmove": "#ead98a", "square dark lastmove": "#b3a55a",
    "margin": "#14161b", "coord": "#9aa3b2",
}
STYLE = """
QWidget { background: #14161b; color: #e7e9ee; font-family: "Segoe UI", "Inter", sans-serif; font-size: 10pt; }
QLabel { background: transparent; }
QPushButton { background: #222632; border: 1px solid #333949; border-radius: 7px; padding: 7px 10px; }
QPushButton:hover { border-color: #f2b544; }
QPushButton:pressed { background: #2b3040; }
QPushButton:disabled { color: #6b7280; }
QComboBox { background: #222632; border: 1px solid #333949; border-radius: 7px; padding: 6px 10px; }
QComboBox:hover { border-color: #f2b544; }
QComboBox::drop-down { border: none; width: 22px; }
QComboBox QAbstractItemView { background: #1b1f29; border: 1px solid #333949;
    selection-background-color: #f2b544; selection-color: #14161b; }
QTextEdit { background: #1a1d25; border: 1px solid #2a2f3c; border-radius: 8px; padding: 6px; }
QCheckBox { spacing: 8px; background: transparent; }
QCheckBox::indicator { width: 16px; height: 16px; border-radius: 4px; border: 1px solid #4a5163; background: #1a1d25; }
QCheckBox::indicator:checked { background: #f2b544; border-color: #f2b544; }
QSlider { background: transparent; }
QSlider::groove:horizontal { height: 6px; background: #2a2f3c; border-radius: 3px; }
QSlider::sub-page:horizontal { background: #f2b544; border-radius: 3px; }
QSlider::handle:horizontal { background: #f7d58c; width: 16px; margin: -6px 0; border-radius: 8px; }
QTabWidget::pane { border: none; }
QTabBar { background: #14161b; }
QTabBar::tab { background: transparent; color: #9aa3b2; padding: 10px 22px; font-weight: 600;
    border-bottom: 2px solid transparent; }
QTabBar::tab:selected { color: #f2b544; border-bottom: 2px solid #f2b544; }
QTabBar::tab:hover { color: #e7e9ee; }
QScrollBar:vertical { background: transparent; width: 10px; }
QScrollBar::handle:vertical { background: #333949; border-radius: 5px; min-height: 24px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
#header { background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #1e2333, stop:1 #14161b);
    border-bottom: 1px solid #262b38; }
#sectionTitle { color: #9aa3b2; font-size: 8pt; font-weight: 700; letter-spacing: 1px; }
#panel { background: #1c1f27; border-radius: 10px; }
#panelScroll, #panelViewport, #panelInner { background: #1c1f27; border: none; }
#nav { background: #15171d; border-top-left-radius: 10px; border-top-right-radius: 10px; }
#navBtn { background: #15171d; border: none; border-radius: 0; color: #9aa3b2; padding: 9px 4px 8px 4px;
    font-size: 9pt; }
#navBtn:hover { color: #e7e9ee; }
#navBtn:checked { background: #1c1f27; color: #f2b544; }
#primary { background: #f2b544; color: #14161b; font-size: 13pt; font-weight: 800; border: none;
    border-radius: 9px; padding: 12px; }
#primary:hover { background: #ffc965; }
#primary:pressed { background: #d99c2b; }
#bigCombo { font-size: 11pt; font-weight: 700; padding: 10px 14px; }
#playerBar { background: transparent; }
#playerName { font-weight: 700; font-size: 10.5pt; }
#playerDetail { color: #9aa3b2; }
#footer { color: #6b7280; font-size: 8.5pt; }
QListWidget { background: #1a1d25; border: 1px solid #2a2f3c; border-radius: 8px; padding: 4px; outline: none; }
QListWidget::item { padding: 2px 4px; border-radius: 4px; }
QListWidget::item:hover { background: #232733; }
QListWidget::item:selected { background: #f2b544; color: #14161b; }
QLineEdit, QPlainTextEdit { background: #1a1d25; border: 1px solid #2a2f3c; border-radius: 7px; padding: 6px 8px;
    selection-background-color: #f2b544; selection-color: #14161b; }
QLineEdit:focus, QPlainTextEdit:focus { border-color: #f2b544; }
QProgressBar { background: #1a1d25; border: 1px solid #2a2f3c; border-radius: 7px; text-align: center;
    color: #e7e9ee; height: 22px; }
QProgressBar::chunk { background: #f2b544; border-radius: 6px; }
QToolTip { background: #232733; color: #e7e9ee; border: 1px solid #333949; }
"""


def make_icon(size=64):
    """The Tama Engine logo: a golden 'tama' (jewel) with a T."""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    g = QLinearGradient(0, 0, size, size)
    g.setColorAt(0, QColor("#ffd98a"))
    g.setColorAt(1, QColor("#c98a1c"))
    p.setBrush(g)
    p.setPen(QPen(QColor("#8a5a0a"), max(1, size // 32)))
    p.drawEllipse(QRectF(size * 0.06, size * 0.06, size * 0.88, size * 0.88))
    font = QFont("Segoe UI")
    font.setBold(True)
    font.setPixelSize(int(size * 0.56))
    p.setFont(font)
    p.setPen(QColor("#14161b"))
    p.drawText(QRectF(0, -size * 0.02, size, size), Qt.AlignCenter, "T")
    p.end()
    return pm


def apply_theme(app):
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    app.setWindowIcon(QIcon(make_icon(64)))
    app.setApplicationName(APP_NAME)


def section(text):
    lbl = QLabel(text.upper())
    lbl.setObjectName("sectionTitle")
    return lbl


def engine_status_html():
    def chip(name, ok):
        color, mark = ("#7bd88f", "&#10003;") if ok else ("#6b7280", "&ndash;")
        return (f"<span style='color:{color};'>{mark}</span>&nbsp;"
                f"<span style='color:{'#e7e9ee' if ok else '#6b7280'};'>{name}</span>")
    maia = bool(find_lc0() and find_maia_nets())
    return " &nbsp;&nbsp; ".join([chip("Stockfish", bool(STOCKFISH_PATH or find_stockfish())),
                                  chip("Maia (Lc0)", maia), chip("Maia-3", maia3_installed()),
                                  chip("Famous", bool(find_rodent()))])


def header_widget():
    w = QWidget()
    w.setObjectName("header")
    lay = QHBoxLayout(w)
    lay.setContentsMargins(18, 12, 18, 12)
    logo = QLabel()
    logo.setPixmap(make_icon(42))
    title = QLabel(f"<span style='font-size:20pt; font-weight:800; letter-spacing:5px; color:{ACCENT};'>TAMA</span>"
                   "<span style='font-size:20pt; font-weight:300; letter-spacing:5px; color:#e7e9ee;'>&nbsp;ENGINE</span>"
                   "<br><span style='font-size:8.5pt; color:#9aa3b2; letter-spacing:1px;'>"
                   "OFFLINE CHESS TRAINER &middot; HUMAN-LIKE BOTS &middot; LIVE SCREEN ANALYSIS</span>")
    status = QLabel(engine_status_html())
    status.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
    lay.addWidget(logo)
    lay.addSpacing(10)
    lay.addWidget(title)
    lay.addStretch()
    lay.addWidget(status)
    return w


def make_avatar(symbol, size=36):
    """Rounded tile with a chess piece, used in the player bars."""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#2a2f3c" if symbol.isupper() else "#c9ccd3"))   # contrast for white/black pieces
    p.drawRoundedRect(QRectF(0, 0, size, size), size * 0.2, size * 0.2)
    QSvgRenderer(chess.svg.piece(chess.Piece.from_symbol(symbol), size=45).encode()).render(
        p, QRectF(size * 0.1, size * 0.1, size * 0.8, size * 0.8))
    p.end()
    return pm


PILL_IDLE = "background:#222632; color:#9aa3b2; border-radius:6px; padding:5px 12px; font-weight:700;"
PILL_ACTIVE = "background:#f2b544; color:#14161b; border-radius:6px; padding:5px 12px; font-weight:800;"


class PlayerBar(QWidget):
    """Avatar, name, rating/details and a status pill - above and below the board."""

    def __init__(self):
        super().__init__()
        self.setObjectName("playerBar")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        self.avatar = QLabel()
        self.name = QLabel()
        self.name.setObjectName("playerName")
        self.detail = QLabel()
        self.detail.setObjectName("playerDetail")
        self.pill = QLabel()
        self.pill.setStyleSheet(PILL_IDLE)
        lay.addWidget(self.avatar)
        lay.addWidget(self.name)
        lay.addWidget(self.detail)
        lay.addStretch()
        lay.addWidget(self.pill)
        self._symbol = None

    def set(self, symbol, name, detail="", pill="", active=False):
        if symbol != self._symbol:
            self.avatar.setPixmap(make_avatar(symbol))
            self._symbol = symbol
        self.name.setText(name)
        self.detail.setText(detail)
        self.pill.setText(pill)
        self.pill.setVisible(bool(pill))
        self.pill.setStyleSheet(PILL_ACTIVE if active else PILL_IDLE)


class BoardArea(QWidget):
    """Board with a player bar above and below; the board grows/shrinks with the window and stays square."""
    BAR, GAP = 40, 8

    def __init__(self, board):
        super().__init__()
        self.top, self.bottom, self.board = PlayerBar(), PlayerBar(), board
        for w in (self.top, self.bottom, self.board):
            w.setParent(self)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMinimumSize(300, 300 + 2 * (self.BAR + self.GAP))

    def resizeEvent(self, e):
        w, h = self.width(), self.height()
        extra = 2 * (self.BAR + self.GAP)
        size = max(200, min(w - 16, h - extra - 16))
        x = (w - size) // 2
        y = max(0, (h - size - extra) // 2)
        self.top.setGeometry(x, y, size, self.BAR)
        self.board.setGeometry(x, y + self.BAR + self.GAP, size, size)
        self.bottom.setGeometry(x, y + self.BAR + self.GAP + size + self.GAP, size, self.BAR)
        super().resizeEvent(e)


def nav_icon(kind, color, size=26):
    """Small drawn icons for the nav: a knight (play) and a screen showing a board (read my screen)."""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    if kind == "play":
        svg = chess.svg.piece(chess.Piece(chess.KNIGHT, chess.WHITE), size=45)
        svg = svg.replace("#ffffff", color).replace('"#fff"', f'"{color}"')
        QSvgRenderer(svg.encode()).render(p, QRectF(0, 0, size, size))
    elif kind == "train":        # a target
        p.setPen(QPen(QColor(color), max(2, size // 13)))
        p.setBrush(Qt.NoBrush)
        for r in (0.42, 0.26):
            p.drawEllipse(QPointF(size / 2, size / 2), size * r, size * r)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(color))
        p.drawEllipse(QPointF(size / 2, size / 2), size * 0.1, size * 0.1)
    elif kind == "review":       # a little evaluation graph
        p.setPen(QPen(QColor(color), max(2, size // 13)))
        p.setBrush(Qt.NoBrush)
        p.drawLine(QPointF(size * 0.1, size * 0.88), QPointF(size * 0.9, size * 0.88))
        pts = [(0.12, 0.62), (0.3, 0.45), (0.45, 0.58), (0.62, 0.25), (0.78, 0.4), (0.9, 0.15)]
        p.drawPolyline(QPolygonF([QPointF(size * x, size * y) for x, y in pts]))
    else:
        p.setPen(QPen(QColor(color), max(2, size // 13)))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(QRectF(size * 0.08, size * 0.12, size * 0.84, size * 0.58), 3, 3)
        p.drawLine(QPointF(size * 0.5, size * 0.70), QPointF(size * 0.5, size * 0.84))
        p.drawLine(QPointF(size * 0.3, size * 0.86), QPointF(size * 0.7, size * 0.86))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(color))
        cell = size * 0.12
        for r in range(3):
            for c in range(4):
                if (r + c) % 2 == 0:
                    p.drawRect(QRectF(size * 0.26 + c * cell, size * 0.23 + r * cell, cell, cell))
    p.end()
    return pm


class NavBar(QWidget):
    """Icon tabs at the top of the right-hand panel."""
    ITEMS = [("play", "Play vs Bot"), ("review", "Game Review"), ("train", "Train")]
    switched = Signal(int)

    def __init__(self, current=0):
        super().__init__()
        self.setObjectName("nav")
        self.setAttribute(Qt.WA_StyledBackground, True)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.buttons = []
        for i, (kind, label) in enumerate(self.ITEMS):
            b = QToolButton()
            b.setObjectName("navBtn")
            b.setText(label)
            b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
            b.setIconSize(QPixmap(26, 26).size())
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            b.clicked.connect(lambda _=False, i=i: self.switched.emit(i))
            b.kind = kind
            lay.addWidget(b)
            self.buttons.append(b)
        self.set_current(current)

    def set_current(self, i):
        for j, b in enumerate(self.buttons):
            b.setChecked(i == j)
            b.setIcon(QIcon(nav_icon(b.kind, ACCENT if i == j else "#9aa3b2")))


def make_think_slider(seconds=2.0):
    """Draggable 0.1-5 s think time (0.1 s steps). Returns (label, slider); seconds = slider.value() / 10."""
    label = QLabel()
    slider = QSlider(Qt.Horizontal)
    slider.setRange(1, 50)
    slider.setValue(int(seconds * 10))

    def show(v):
        label.setText(f"Think time: {v / 10:.1f} s")
    slider.valueChanged.connect(show)
    show(slider.value())
    return label, slider


def make_panel():
    """The right-hand panel: returns (frame, layout for content, slot layout for the nav bar)."""
    frame = QFrame()
    frame.setObjectName("panel")
    frame.setMinimumWidth(320)
    frame.setMaximumWidth(430)
    outer = QVBoxLayout(frame)
    outer.setContentsMargins(0, 0, 0, 0)
    outer.setSpacing(0)
    nav_slot = QVBoxLayout()
    outer.addLayout(nav_slot)
    # the content scrolls when the window is too short, instead of squeezing widgets on top of each other
    scroll = QScrollArea()
    scroll.setObjectName("panelScroll")
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.NoFrame)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    scroll.viewport().setObjectName("panelViewport")
    inner = QWidget()
    inner.setObjectName("panelInner")
    content = QVBoxLayout(inner)
    content.setContentsMargins(16, 14, 16, 12)
    content.setSpacing(8)
    scroll.setWidget(inner)
    outer.addWidget(scroll, 1)
    return frame, content, nav_slot


def panel_footer():
    lbl = QLabel(f"<span style='color:{ACCENT}; font-weight:800; letter-spacing:2px;'>TAMA</span>"
                 f"<span style='color:#9aa3b2; letter-spacing:2px;'> ENGINE</span>&nbsp;&nbsp;&nbsp;"
                 + engine_status_html())
    lbl.setObjectName("footer")
    lbl.setAlignment(Qt.AlignCenter)
    return lbl


def prepare_rodent(parent):
    """Make sure the Rodent IV folder is available (asks the user once). Returns True if it is."""
    if find_rodent():
        return True
    QMessageBox.information(
        parent, "Famous players need Rodent IV",
        "The famous-player bots and the legend advisor run on the free Rodent IV engine.\n\n"
        "Unzip the 'rodent' folder (rodent-iv.exe + 'personalities' + 'books') into your "
        "Tama Engine folder, or pick rodent-iv.exe in the next window.")
    path, _ = QFileDialog.getOpenFileName(parent, "Select rodent-iv.exe", str(Path(__file__).resolve().parent),
                                          "Rodent (rodent*.exe rodent*);;All files (*)")
    if not path:
        return False
    if not (Path(path).parent / "personalities").is_dir():
        QMessageBox.warning(parent, "Personalities missing",
                            "rodent-iv.exe must be in the same folder as its 'personalities' and 'books' folders.")
        return False
    try:
        RODENT_CONFIG.write_text(path, encoding="utf-8")
    except OSError:
        pass
    return True


# ---------------------------------------------------------------- board marks (shared by both tabs)
QUALITY_COLORS = {
    "best": QColor(40, 160, 70), "good": QColor(130, 190, 70), "inaccuracy": QColor(230, 190, 40),
    "mistake": QColor(235, 135, 35), "blunder": QColor(210, 50, 45),
}
TOP_COLORS = [QColor(21, 120, 27), QColor(30, 100, 200), QColor(120, 120, 120)]


class Marks:
    """Everything drawn on a board: tinted squares, arrows and percentage badges."""

    def __init__(self):
        self.fills = []    # (square, QColor)
        self.arrows = []   # (from, to, QColor, width factor)
        self.badges = []   # (square, text, QColor)


def _rc(sq, white_bottom):
    f, r = chess.square_file(sq), chess.square_rank(sq)
    return (7 - r, f) if white_bottom else (r, 7 - f)


def draw_arrow(p, a, b, color, width):
    dx, dy = b.x() - a.x(), b.y() - a.y()
    length = math.hypot(dx, dy)
    if length < 1:
        return
    ux, uy = dx / length, dy / length
    head = width * 2.6
    p.setPen(QPen(color, width, Qt.SolidLine, Qt.RoundCap))
    p.drawLine(a, QPointF(b.x() - ux * head * 0.8, b.y() - uy * head * 0.8))
    left = QPointF(b.x() - ux * head - uy * head * 0.5, b.y() - uy * head + ux * head * 0.5)
    right = QPointF(b.x() - ux * head + uy * head * 0.5, b.y() - uy * head - ux * head * 0.5)
    p.setPen(Qt.NoPen)
    p.setBrush(color)
    p.drawPolygon(QPolygonF([b, left, right]))


def paint_marks(p, size, white_bottom, marks):
    cell = size / 8

    def center(sq):
        row, col = _rc(sq, white_bottom)
        return QPointF((col + 0.5) * cell, (row + 0.5) * cell)

    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    for sq, color in marks.fills:
        row, col = _rc(sq, white_bottom)
        c = QColor(color)
        c.setAlpha(110)
        p.setBrush(c)
        p.drawRect(QRectF(col * cell, row * cell, cell, cell))
    for a, b, color, wf in marks.arrows:
        c = QColor(color)
        c.setAlpha(200)
        draw_arrow(p, center(a), center(b), c, cell * wf)
    font = QFont()
    font.setBold(True)
    font.setPixelSize(max(9, int(cell * 0.2)))
    p.setFont(font)
    for sq, text, color in marks.badges:
        row, col = _rc(sq, white_bottom)
        w, h = cell * 0.62, cell * 0.3
        r = QRectF(col * cell + (cell - w) / 2, row * cell + cell - h - cell * 0.05, w, h)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(color))
        p.drawRoundedRect(r, h * 0.35, h * 0.35)
        p.setPen(QColor(255, 255, 255))
        p.drawText(r, Qt.AlignCenter, text)


def build_marks(board, infos, focus_sq=None):
    """Arrows/badges/coloured squares + the text for the side panel.
    focus_sq: a piece of the side to move whose every move should be rated; None = engine's top 3."""
    marks, rows = Marks(), []
    if infos is None:
        return marks, ["<i>analysing...</i>"]
    if board.is_game_over():
        return marks, [f"<i>Game over: {board.result()}</i>"]
    scores = move_win_pcts(infos, board.turn)
    best = max(scores.values()) if scores else 50.0
    side = "White" if board.turn else "Black"
    pc = board.piece_at(focus_sq) if focus_sq is not None else None
    if pc is not None and pc.color == board.turn:
        per_target = {}
        for m in board.legal_moves:
            if m.from_square == focus_sq and m in scores:
                if m.to_square not in per_target or scores[m] > scores[per_target[m.to_square]]:
                    per_target[m.to_square] = m
        ranked = sorted(per_target.values(), key=lambda m: -scores[m])
        name = chess.piece_name(pc.piece_type).capitalize()
        rows.append(f"<b>{name} on {chess.square_name(focus_sq)}</b> "
                    f"<span style='color:gray'>({side}'s winning chance after each move)</span>")
        marks.fills.append((focus_sq, QColor(60, 120, 220)))
        for i, m in enumerate(ranked):
            q = quality(best - scores[m])
            color = QUALITY_COLORS[q]
            marks.fills.append((m.to_square, color))
            marks.badges.append((m.to_square, f"{scores[m]:.0f}%", color))
            if i == 0:
                marks.arrows.append((m.from_square, m.to_square, color, 0.13))
            rows.append(f"{board.san(m)} &nbsp;<b style='color:{color.name()}'>{q}</b> &nbsp;{scores[m]:.0f}%")
        if not ranked:
            rows.append("<i>this piece has no legal moves</i>")
        return marks, rows
    rows.append(f"<span style='color:gray'>{side} to move. % = {side}'s winning chance. "
                "Hover a piece to rate all its moves.</span>")
    for i, info in enumerate((infos or [])[:3]):
        pv = info.get("pv")
        if not pv:
            continue
        m = pv[0]
        wp = scores.get(m, 50.0)
        marks.arrows.append((m.from_square, m.to_square, TOP_COLORS[i], 0.16 if i == 0 else 0.11))
        marks.badges.append((m.to_square, f"{wp:.0f}%", QUALITY_COLORS[quality(best - wp)]))
        try:
            text = board.variation_san(pv[:6])
        except Exception:  # noqa: BLE001
            text = ""
        rows.append(f"<b>{i + 1}.</b> {fmt_score(info)} ({wp:.0f}%) &nbsp; {text}")
    return marks, rows


# ---------------------------------------------------------------- board widget
class BoardWidget(QSvgWidget):
    pressed = Signal(int)
    released = Signal(int)
    hovered = Signal(int)    # square under the mouse, -1 when the mouse leaves the board

    def __init__(self):
        super().__init__()
        self.setMinimumSize(200, 200)      # the BoardArea keeps it square and as large as possible
        self.flipped = False
        self.drag_piece = None
        self.drag_pos = None
        self._renderer = None
        self.mouse_pos = None
        self.marks = Marks()
        self.setMouseTracking(True)

    def draw(self, board, marks, lastmove, selected, hide_sq=None):
        self.marks = marks or Marks()
        if hide_sq is not None:  # the piece being dragged is painted under the cursor instead
            board = board.copy(stack=False)
            board.remove_piece_at(hide_sq)
        svg = chess.svg.board(
            board, size=BOARD_PX, coordinates=False, colors=BOARD_COLORS,
            orientation=chess.BLACK if self.flipped else chess.WHITE,
            lastmove=lastmove,
            fill={selected: "#f2b54488"} if selected is not None else {},
        )
        self.load(svg.encode())

    def _square_at(self, pos):
        cell = self.width() / 8
        col = min(7, max(0, int(pos.x() // cell)))
        row = min(7, max(0, int(pos.y() // cell)))
        if self.flipped:
            return chess.square(7 - col, row)
        return chess.square(col, 7 - row)

    def start_drag(self, piece):
        self.drag_piece = piece
        self.drag_pos = self.mouse_pos
        self._renderer = QSvgRenderer(chess.svg.piece(piece, size=int(BOARD_PX / 8)).encode())
        self.update()

    def end_drag(self):
        self.drag_piece = None
        self.drag_pos = None
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.mouse_pos = e.position()
            self.pressed.emit(self._square_at(e.position()))

    def mouseMoveEvent(self, e):
        self.hovered.emit(self._square_at(e.position()))
        if self.drag_piece is not None:
            self.drag_pos = e.position()
            self.update()

    def leaveEvent(self, e):
        self.hovered.emit(-1)
        super().leaveEvent(e)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.released.emit(self._square_at(e.position()))

    def paintEvent(self, e):
        super().paintEvent(e)
        p = QPainter(self)
        paint_marks(p, self.width(), not self.flipped, self.marks)
        p.end()
        if self.drag_piece is not None and self.drag_pos is not None and self._renderer:
            cell = self.width() / 8
            p = QPainter(self)
            self._renderer.render(p, QRectF(self.drag_pos.x() - cell / 2,
                                            self.drag_pos.y() - cell / 2, cell, cell))
            p.end()


# ---------------------------------------------------------------- main window
class Main(QWidget):
    req_analysis = Signal(str)
    req_bot = Signal(str)
    req_elo = Signal(int)
    req_mode = Signal(str)
    req_personality = Signal(str)
    req_taunt = Signal(bool)
    req_newgame = Signal()
    req_stop = Signal()
    maia3_loaded = Signal(bool)

    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} - Practice")
        self.maia3_loaded.connect(lambda ok: self.status.setText(
            "Maia-3 is ready." if ok else "Maia-3 could not start - the built-in human bot plays instead. "
            "See maia3.log in the Tama Engine folder."))
        self.board = chess.Board()
        self.player_color = chess.WHITE
        self.selected = None
        self.drag_from = None
        self.cache = {}        # fen -> infos
        self.pending = {}      # after_fen -> (prev_fen, move, mover, san_label, after_fen) awaiting a label
        self.engine_ok = False
        self.focus_sq = None   # piece whose moves are rated (hovered / clicked)
        self.bot_asked_at = 0.0

        # --- UI
        self.view = BoardWidget()
        self.view.pressed.connect(self.on_press)
        self.view.released.connect(self.on_release)
        self.view.hovered.connect(self.on_hover)

        self.color_box = QComboBox()
        self.color_box.addItems(["Play as White", "Play as Black"])
        self.color_box.currentIndexChanged.connect(lambda _: self.update_bars())
        self.elo_label = QLabel("Bot Elo: 1600")
        self.elo = QSlider(Qt.Horizontal)
        self.elo.setRange(1320, 3190)
        self.elo.setValue(1600)
        self.elo.valueChanged.connect(self.on_elo)
        self.style_box = QComboBox()
        self.style_box.addItems(["Bot: Stockfish (engine)",
                                 "Bot: Human-like (built-in)",
                                 "Bot: Maia (Lc0) - trained on real human games",
                                 "Bot: Maia-3 - newest human model, any rating",
                                 "Bot: Famous players & characters"])
        self.style_box.setObjectName("bigCombo")
        self.style_box.currentIndexChanged.connect(self.on_style)
        self.maia_levels = []
        # famous players: picker + description + trash talk (only shown for that bot style)
        self.pers_box = QComboBox()
        self.pers_box.addItem("\u2014 Legends \u2014")
        for alias, name, years, _style in LEGENDS:
            self.pers_box.addItem(f"{name}  \u00b7  {years}", alias)
        self.pers_box.addItem("\u2014 Characters & styles \u2014")
        for alias, name, kind, _style in CHARACTERS:
            self.pers_box.addItem(f"{name}  \u00b7  {kind}", alias)
        for i in range(self.pers_box.count()):
            if self.pers_box.itemData(i) is None:       # section headers can't be picked
                self.pers_box.model().item(i).setEnabled(False)
        self.pers_box.setCurrentIndex(self.pers_box.findData("Tal"))
        self.pers_box.currentIndexChanged.connect(self.on_personality)
        self.pers_desc = QLabel()
        self.pers_desc.setObjectName("playerDetail")
        self.pers_desc.setWordWrap(True)
        self.taunt_cb = QCheckBox("Trash talk")
        self.taunt_cb.setChecked(True)
        self.taunt_cb.toggled.connect(lambda on: self.req_taunt.emit(on))
        for w in (self.pers_box, self.pers_desc, self.taunt_cb):
            w.hide()                                    # shown when "Famous players" is chosen
        self.new_btn = QPushButton("New Game")
        self.new_btn.setObjectName("primary")
        self.new_btn.setCursor(Qt.PointingHandCursor)
        self.new_btn.clicked.connect(self.new_game)
        self.flip_btn = QPushButton("Flip board")
        self.flip_btn.clicked.connect(self.flip)
        self.shield_cb = QCheckBox("Blunder Shield")
        self.shield_cb.setToolTip("Stops you once before a blunder: play the same move again to confirm it.")
        self.shield_cb.setChecked(False)
        self.shield_move = None
        self.show_lines = QCheckBox("Show hints")
        self.show_lines.setChecked(True)
        self.show_lines.stateChanged.connect(self.refresh)
        self.status = QLabel("Starting engine...")
        self.status.setObjectName("playerDetail")
        self.lines = QTextEdit()
        self.lines.setReadOnly(True)
        self.lines.setMinimumHeight(70)
        self.log = QTextEdit()
        self.log.setReadOnly(True)
        self.accuracy = Accuracy()
        self.acc_label = QLabel("Your accuracy so far: -")
        self.acc_label.setStyleSheet(f"font-weight: bold; color: {ACCENT};")

        self.board_area = BoardArea(self.view)
        self.panel, side, self.nav_slot = make_panel()
        side.addWidget(self.style_box)
        side.addWidget(self.pers_box)
        side.addWidget(self.pers_desc)
        side.addWidget(self.taunt_cb)
        side.addWidget(self.elo_label)
        side.addWidget(self.elo)
        self.think_label, self.think = make_think_slider(2.0)
        side.addWidget(self.think_label)
        side.addWidget(self.think)
        side.addWidget(self.color_box)
        side.addSpacing(4)
        side.addWidget(self.new_btn)
        self.review_btn = QPushButton("Review game")
        self.review_btn.setToolTip("Open this game in Game Review")
        row = QHBoxLayout()
        row.addWidget(self.flip_btn)
        row.addWidget(self.review_btn)
        side.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(self.show_lines)
        row.addWidget(self.shield_cb)
        row.addStretch()
        side.addLayout(row)
        side.addWidget(self.status)
        side.addWidget(section("Hints"))
        side.addWidget(self.lines, 1)
        side.addWidget(section("Your moves"))      # accuracy is shown in your player bar
        side.addWidget(self.log, 1)
        side.addWidget(panel_footer())
        root = QHBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(12)
        root.addWidget(self.board_area, 1)
        root.addWidget(self.panel)
        self.resize(1100, 800)

        # --- engine thread
        self.thread = QThread()
        self.worker = EngineWorker()
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.start)
        self.worker.ready.connect(self.on_ready)
        self.worker.analysis_done.connect(self.on_analysis)
        self.worker.analysis_failed.connect(self.on_analysis_failed)
        self.worker.bot_moved.connect(self.on_bot_move)
        self.worker.bot_said.connect(self.on_bot_said)
        self.req_personality.connect(self.worker.set_personality)
        self.req_taunt.connect(self.worker.set_taunting)
        self.req_newgame.connect(self.worker.new_game)
        self.req_analysis.connect(self.worker.analyse_all)
        self.req_bot.connect(self.worker.bot_play)
        self.req_elo.connect(self.worker.set_bot_elo)
        self.req_mode.connect(self.worker.set_mode)
        self.req_stop.connect(self.worker.stop, Qt.BlockingQueuedConnection)
        self.thread.start()

        self.refresh()

    # ---- engine callbacks
    def on_ready(self, err):
        if err:
            self.status.setText("Engine failed to start")
            stockfish_error(self, err)
            return
        self.engine_ok = True
        self.req_mode.emit(self.mode())
        self.req_personality.emit(self.personality()[0])
        self.req_taunt.emit(self.taunt_cb.isChecked())
        self.req_elo.emit(self.elo.value())
        self.new_game()

    def on_analysis(self, fen, infos):
        self.cache[fen] = infos
        # classify the user's last move once the position after it has been analysed
        item = self.pending.pop(fen, None)     # every one of your moves gets labelled, even fast ones
        if item:
            prev_fen, move, mover, label, _ = item
            if self.cache.get(prev_fen):
                try:
                    kind, loss = classify(self.cache[prev_fen], infos, chess.Board(prev_fen), move, mover)
                    self.accuracy.add(mover, loss)
                    self.acc_label.setText(f"Your accuracy so far: {self.accuracy.text(mover)}")
                    self.log.append(
                        f'{label} <b style="color:{LABEL_COLORS[kind]}">{kind}</b> '
                        f'<span style="color:gray">(-{loss:.1f}%)</span>')
                except Exception:  # noqa: BLE001
                    self.log.append(label)
            else:
                self.log.append(label)
        if fen == self.board.fen():
            self.refresh()

    def on_analysis_failed(self, fen):
        # engine hiccup: it restarts itself, so just ask again
        QTimer.singleShot(300, lambda: self.req_analysis.emit(fen))

    def on_hover(self, sq):
        if sq < 0:
            if self.drag_from is None and self.selected is None:
                self.set_focus(None)      # mouse left the board: back to the top 3 arrows
            return
        pc = self.board.piece_at(sq)
        if pc and pc.color == self.player_color and self.board.turn == self.player_color \
                and self.drag_from is None:
            self.set_focus(sq)
        # over an empty square / enemy piece: keep showing the last piece

    def set_focus(self, sq):
        if sq != self.focus_sq:
            self.focus_sq = sq
            self.refresh()

    def on_bot_move(self, fen, uci, think_ms=0, waited=False):
        if not waited:   # the bot "thinks" for the chosen time (counted from when it was asked)
            remaining = self.think.value() * 100 - int((time.time() - self.bot_asked_at) * 1000)
            QTimer.singleShot(max(0, remaining), lambda: self.on_bot_move(fen, uci, 0, True))
            return
        if fen != self.board.fen():
            return
        self.play(chess.Move.from_uci(uci), by_user=False)

    # ---- UI actions
    def mode(self):
        return ("engine", "human", "maia", "maia3", "famous")[self.style_box.currentIndex()]

    def personality(self):
        """(alias, name, years/kind, style) of the chosen famous player."""
        alias = self.pers_box.currentData() or "Tal"
        return next(p for p in PERSONALITIES if p[0] == alias)

    def on_personality(self, _index):
        alias, name, years, style = self.personality()
        self.pers_desc.setText(style)
        self.req_personality.emit(alias)
        self.on_elo(self.elo.value())

    def on_bot_said(self, alias, text):
        # Rodent's chat lines are its own (not real quotes of the player), and it would talk after every
        # move - so: label it as the bot, skip repeats, and only chat now and then.
        if text == getattr(self, "last_said", None) or random.random() > 0.4:
            return
        self.last_said = text
        name = next((p[1] for p in PERSONALITIES if p[0] == alias), alias)
        name = f"{name.split()[-1]} bot" if alias in {p[0] for p in LEGENDS} else name
        self.log.append(f"<span style='color:#9aa3b2;'>\U0001f4ac <b>{name}</b>: <i>\u201c{text}\u201d</i></span>")

    def snap_maia(self, v):
        return min(self.maia_levels, key=lambda lv: abs(lv - v)) if self.maia_levels else v

    def on_elo(self, v):
        mode = self.mode()
        if mode == "maia":
            snapped = self.snap_maia(v)
            if snapped != v:
                self.elo.blockSignals(True)
                self.elo.setValue(snapped)
                self.elo.blockSignals(False)
                v = snapped
            text = "~2500 (Maia 2200 + search, estimate)" if v == 2500 else f"{v} (Maia)"
        elif mode == "maia3":
            v = int(round(v / 50.0) * 50)
            text = f"{v} (Maia-3)"
        elif mode == "famous":
            text = f"{v} ({self.personality()[1]})"
        else:
            text = f"{v}{' (human-like)' if mode == 'human' else ''}"
        self.elo_label.setText(f"Bot Elo: {text}")
        if self.engine_ok:
            self.req_elo.emit(v)
        if hasattr(self, "board_area"):
            self.update_bars()

    def on_style(self, _index):
        mode = self.mode()
        if mode == "maia":
            if not self.prepare_maia():
                self.style_box.blockSignals(True)
                self.style_box.setCurrentIndex(1)    # fall back to the built-in human-like bot
                self.style_box.blockSignals(False)
                mode = "human"
        if mode == "maia3" and not maia3_installed():
            QMessageBox.information(
                self, "Maia-3 isn't installed",
                "Maia-3 needs a few extra packages. Close Tama Engine and run setup_tama.bat "
                "(it installs them and downloads the model once).\n\n"
                "Until then the built-in human-like bot is used.")
            self.style_box.blockSignals(True)
            self.style_box.setCurrentIndex(1)
            self.style_box.blockSignals(False)
            mode = "human"
        if mode == "famous" and not self.prepare_rodent():
            self.style_box.blockSignals(True)
            self.style_box.setCurrentIndex(1)       # fall back to the built-in human-like bot
            self.style_box.blockSignals(False)
            mode = "human"
        for w in (self.pers_box, self.pers_desc, self.taunt_cb):
            w.setVisible(mode == "famous")
        if mode == "maia3":
            self.status.setText("Loading Maia-3... (the very first start can take a minute)")
            MAIA3.warm_up(lambda ok: self.maia3_loaded.emit(ok))
        if mode == "maia":
            lo, hi = self.maia_levels[0], self.maia_levels[-1]
        elif mode == "maia3":
            lo, hi = MAIA3_RANGE
        elif mode == "famous":
            lo, hi = RODENT_RANGE
        else:
            lo, hi = HUMAN_ELO_RANGE if mode == "human" else ENGINE_ELO_RANGE
        v = min(max(self.elo.value(), lo), hi)
        self.elo.blockSignals(True)
        self.elo.setRange(lo, hi)
        self.elo.setValue(v)
        self.elo.blockSignals(False)
        if self.engine_ok:
            self.req_mode.emit(mode)
        self.on_elo(v)

    def prepare_maia(self):
        self.maia_levels = prepare_maia(self)
        return bool(self.maia_levels)

    def prepare_rodent(self):
        """Famous players need the Rodent IV engine folder. Returns True if it's available."""
        if prepare_rodent(self):
            self.on_personality(0)
            return True
        return False

    def flip(self):
        self.view.flipped = not self.view.flipped
        self.refresh()

    def new_game(self):
        if not self.engine_ok:
            return
        self.board = chess.Board()
        self.player_color = chess.WHITE if self.color_box.currentIndex() == 0 else chess.BLACK
        self.view.flipped = self.player_color == chess.BLACK
        self.selected = None
        self.focus_sq = None
        self.pending = {}
        self.cache.clear()
        self.lines.clear()
        self.log.clear()
        self.accuracy.reset()
        self.acc_label.setText("Your accuracy so far: -")
        self.req_newgame.emit()
        self.after_move()

    def try_move(self, frm, to):
        piece = self.board.piece_at(frm)
        move = chess.Move(frm, to)
        if piece and piece.piece_type == chess.PAWN and chess.square_rank(to) in (0, 7):
            move.promotion = chess.QUEEN  # auto-queen
        if move in self.board.legal_moves:
            if self.shielded(move):
                return True
            self.play(move, by_user=True)
            return True
        return False

    def shielded(self, move):
        """Blunder Shield: if this move throws the game away, stop once and warn."""
        if not self.shield_cb.isChecked() or self.shield_move == move:
            self.shield_move = None
            return False
        scores = move_win_pcts(self.cache.get(self.board.fen()), self.board.turn)
        if move not in scores or not scores:
            return False
        drop = max(scores.values()) - scores[move]
        if drop < 20:
            return False
        self.shield_move = move
        self.selected = None
        self.status.setText(f"\U0001F6E1 Blunder Shield: {self.board.san(move)} drops {drop:.0f}% of your "
                            "winning chances. Look again, or play it again to confirm.")
        self.status.setStyleSheet("color:#ff8a80; font-weight:700;")
        self.refresh()
        QTimer.singleShot(6000, lambda: self.status.setStyleSheet(""))
        return True

    def on_press(self, sq):
        if not self.engine_ok or self.board.is_game_over() or self.board.turn != self.player_color:
            return
        piece = self.board.piece_at(sq)
        own = piece is not None and piece.color == self.player_color
        if self.selected is not None and sq != self.selected:
            # click-to-move: a piece is already selected
            frm = self.selected
            self.selected = None
            if self.try_move(frm, sq):
                return
        if own:
            self.selected = sq
            self.drag_from = sq
            self.focus_sq = sq            # clicking a piece rates all of its moves
            self.view.start_drag(piece)
        else:
            self.selected = None
        self.refresh()

    def on_release(self, sq):
        self.view.end_drag()
        frm, self.drag_from = self.drag_from, None
        if frm is not None and sq != frm:
            self.selected = None
            if self.try_move(frm, sq):
                return
        self.refresh()

    # ---- game flow
    def play(self, move, by_user):
        if by_user:
            num = self.board.fullmove_number
            dots = "." if self.board.turn == chess.WHITE else "..."
            label = f"{num}{dots} {self.board.san(move)}"
            before = self.board.fen()
            self.board.push(move)
            self.pending[self.board.fen()] = (before, move, not self.board.turn, label, self.board.fen())
        else:
            self.board.push(move)
        self.focus_sq = None
        self.after_move()

    def after_move(self):
        self.refresh()
        if self.board.is_game_over():
            self.status.setText(f"Game over: {self.board.result()}")
            if self.pending:  # classify the final move (needs "after" analysis)
                self.req_analysis.emit(self.board.fen())
            return
        if self.board.turn == self.player_color:
            self.status.setText("Your move")
        else:   # ask the bot first so it isn't kept waiting behind the full analysis
            self.status.setText("Bot is thinking...")
            self.bot_asked_at = time.time()
            self.req_bot.emit(self.board.fen() + "|" + " ".join(m.uci() for m in self.board.move_stack))
        self.req_analysis.emit(self.board.fen())

    # ---- display
    def refresh(self, *_):
        marks = Marks()
        if self.show_lines.isChecked():
            focus = self.focus_sq if self.board.turn == self.player_color else None
            marks, rows = build_marks(self.board, self.cache.get(self.board.fen()), focus)
            self.lines.setHtml("<br>".join(rows))
        else:
            self.lines.setHtml("<i>Hints are hidden.</i>")
        last = self.board.peek() if self.board.move_stack else None
        self.view.draw(self.board, marks, last, self.selected, self.drag_from)
        self.update_bars()

    def game_pgn(self):
        """This game as PGN (for Game Review)."""
        import chess.pgn
        game = chess.pgn.Game.from_board(self.board)
        bot = self.elo_label.text().replace("Bot Elo: ", "")
        them = f"Tama bot ({bot})"
        if self.mode() == "famous":
            them = f"{self.personality()[1]} bot ({self.elo.value()})"
        you = "You"
        game.headers["White"], game.headers["Black"] = (you, them) if self.player_color == chess.WHITE else (them, you)
        game.headers["Event"] = "Tama Engine practice"
        return str(game)

    def update_bars(self):
        """Opponent bar above the board, you below (swapped if you flip the board)."""
        you = self.player_color
        bot_names = {"engine": "Stockfish", "human": "Human-like bot", "maia": "Maia", "maia3": "Maia-3"}
        bot = self.personality()[1] if self.mode() == "famous" else bot_names.get(self.mode(), "Bot")
        level = self.elo_label.text().replace("Bot Elo: ", "").split(" (")[0]
        over = self.board.is_game_over()
        bot_turn = self.board.turn != you and not over
        you_turn = self.board.turn == you and not over
        acc = self.accuracy.text(you)
        bot_args = ("k" if you == chess.WHITE else "K", bot, f"({level})",
                    "thinking..." if bot_turn else "", bot_turn)
        you_args = ("K" if you == chess.WHITE else "k", "You",
                    f"accuracy {acc}" if acc != "-" else "",
                    "Your move" if you_turn else (self.board.result() if over else ""), you_turn)
        you_bottom = self.view.flipped == (you == chess.BLACK)
        top, bottom = (bot_args, you_args) if you_bottom else (you_args, bot_args)
        self.board_area.top.set(*top)
        self.board_area.bottom.set(*bottom)

    def shutdown(self):
        MAIA3.close()
        if self.thread.isRunning():
            self.req_stop.emit()
            self.thread.quit()
            self.thread.wait(3000)

    def closeEvent(self, e):
        self.shutdown()
        super().closeEvent(e)


if __name__ == "__main__":
    app = QApplication(sys.argv)
    apply_theme(app)
    if not resolve_stockfish():
        sys.exit("No Stockfish selected.")
    w = Main()
    w.show()
    sys.exit(app.exec())
