"""
Tama Engine - the coach.

Everything the coach knows, all offline:
  * explain(...)        - a plain-language sentence for any move ("This hangs your knight on f6")
  * phase / principles  - opening / middlegame / endgame split and "develop pieces, castle early..." scores
  * game_rating(...)    - an Elo estimate for how a game was played
  * move_times(...)     - seconds spent per move, from the clock comments in Chess.com PGNs
  * Store               - tama_training.json: your reviewed games, your mistakes (Blunder Fix), puzzle
                          progress, Woodpecker cycles, opening drills and the daily plan
  * CoachBubble         - the coach's face + speech bubble (pick any picture you like as the coach)
"""
import json
import math
import random
import time
import uuid
from datetime import date, timedelta
from pathlib import Path

import chess
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSizePolicy,
    QVBoxLayout,
    QWidget,
)

HERE = Path(__file__).resolve().parent
STORE_FILE = HERE / "tama_training.json"
PUZZLE_FILES = [HERE / "puzzles_starter.json", HERE / "puzzles_imported.json"]
VALUES = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 0}
BAD = ("inaccuracy", "mistake", "blunder")
REVIEW_BOXES = [1, 2, 4, 7, 15, 30]       # Blunder Fix: days until you see a position again


def win_pct(cp):
    return 50 + 50 * (2 / (1 + math.exp(-0.00368208 * cp)) - 1)


def wp_of(info, color):
    return win_pct(info["score"].pov(color).score(mate_score=10000))


def material(board, color):
    return sum((VALUES[p.piece_type] if p.color == color else -VALUES[p.piece_type])
               for p in board.piece_map().values())


def swing(board, moves, color, plies=4):
    """Material change for `color` after playing the first few moves of a line."""
    b = board.copy(stack=False)
    m0 = material(b, color)
    for m in moves[:plies]:
        if m not in b.legal_moves:
            break
        b.push(m)
    return material(b, color) - m0


def piece_word(n):
    return {1: "a pawn", 2: "two pawns", 3: "a piece", 4: "a piece and a pawn", 5: "the exchange or more",
            6: "a lot of material"}.get(min(6, max(1, round(n))), "material") if n < 9 else "the queen"


# ---------------------------------------------------------------- explanations
def explain(before, move, label, inf_before, inf_after):
    """-> (headline, sentence, theme). theme feeds the Chess DNA report."""
    mover = before.turn
    after = before.copy(stack=False)
    after.push(move)
    san = before.san(move)
    best = inf_before[0]["pv"][0] if inf_before and inf_before[0].get("pv") else None
    best_san = before.san(best) if best else ""
    article = {"inaccuracy": "an inaccuracy", "mistake": "a mistake", "blunder": "a blunder", "good": "good"}
    head = f"{san} is {article.get(label, label)}" if label not in ("best", "great", "brilliant") else (
        {"best": f"{san} is best", "great": f"{san} is a great move", "brilliant": f"{san} is brilliant!!"}[label])

    if after.is_checkmate():
        return head, "That's <b>checkmate</b>. Game over!", "mate"
    if after.is_stalemate():
        return head, "That's <b>stalemate</b>, so the game is a draw.", "draw"

    sb = inf_before[0]["score"].pov(mover) if inf_before else None
    sa = inf_after[0]["score"].pov(mover) if inf_after else None
    reply = inf_after[0].get("pv", []) if inf_after else []
    reply_san = after.san(reply[0]) if reply and reply[0] in after.legal_moves else ""

    # --- mates
    if sa is not None and sa.is_mate() and sa.mate() < 0 and not (sb is not None and sb.is_mate() and sb.mate() < 0):
        n = -sa.mate()
        return head, (f"This lets your opponent force <b>checkmate</b> in {n}"
                      + (f", starting with {reply_san}." if reply_san else ".")
                      + (f" {best_san} was the way to stay safe." if best_san and best != move else "")), "allowed mate"
    if sb is not None and sb.is_mate() and sb.mate() > 0 and not (sa is not None and sa.is_mate() and sa.mate() > 0):
        return head, (f"You had a <b>forced checkmate</b> in {sb.mate()} starting with <b>{best_san}</b>. "
                      "Look for checks first!"), "missed mate"
    if sa is not None and sa.is_mate() and sa.mate() > 0:
        n = sa.mate()
        return head, (f"You now have a <b>forced mate in {n}</b>." if move == best or label in ("best", "great", "brilliant")
                      else f"Still winning: there is a mate in {n} from here."), "attack"

    played_swing = swing(before, [move] + reply, mover, 4)
    best_swing = swing(before, inf_before[0].get("pv", []), mover, 4) if inf_before else 0

    if label in BAD:
        # what does the opponent take?
        if played_swing <= -2 and reply:
            target = after.piece_at(reply[0].to_square) if after.is_capture(reply[0]) else None
            if target is not None and target.color == mover:
                where = chess.square_name(reply[0].to_square)
                return head, (f"This hangs your <b>{chess.piece_name(target.piece_type)}</b> on {where}: "
                              f"{reply_san} wins it. {('Better was <b>' + best_san + '</b>.') if best_san else ''}"), "hung piece"
            return head, (f"This loses {piece_word(-played_swing)} after {reply_san}. "
                          f"{('Better was <b>' + best_san + '</b>.') if best_san else ''}"), "hung piece"
        if best_swing >= 2 and best != move:
            how = tactic_name(before, best)
            return head, (f"You missed <b>{best_san}</b>{how}, which wins {piece_word(best_swing)}."), "missed tactic"
        if reply and before.is_capture(move) is False and after.is_check() is False and reply_san:
            threat = tactic_name(after, reply[0])
            if threat:
                return head, (f"This allows {reply_san}{threat}. {('<b>' + best_san + '</b> was better.') if best_san else ''}"),\
                    "allowed tactic"
        return head, (f"This gives away some of your winning chances. "
                      f"{('<b>' + best_san + '</b> was stronger.') if best_san else ''}"), "positional"

    # --- good moves
    if label == "brilliant":
        return head, "A <b>brilliant sacrifice</b>: you give material for a winning attack.", "brilliant"
    trick = tactic_name(before, move)
    if trick:
        return head, f"Nice{trick}! " + ("It wins material." if played_swing >= 2 else ""), "tactic"
    if label == "great":
        return head, "The <b>only move</b> that keeps you in the game. Everything else was much worse.", "great"
    if played_swing >= 2:
        return head, f"Wins {piece_word(played_swing)}.", "wins material"
    if before.is_castling(move):
        return head, "Castling: your king is safer and a rook joins the game.", "castle"
    if before.is_capture(move):
        cap = before.piece_at(move.to_square)
        word = chess.piece_name(cap.piece_type) if cap else "pawn"
        return head, f"Takes the {word}, and that's {'the best' if label == 'best' else 'a fine'} choice.", "capture"
    pc = before.piece_at(move.from_square)
    if pc and pc.piece_type in (chess.KNIGHT, chess.BISHOP) and chess.square_rank(move.from_square) in (0, 7) \
            and before.fullmove_number <= 12:
        return head, "Develops a piece, just what the opening needs.", "develop"
    if label == "best":
        return head, "That's exactly what the engine would play.", "best"
    return head, (f"A solid move. {('The engine slightly preferred <b>' + best_san + '</b>.') if best_san and best != move else ''}"), "good"


def tactic_name(board, move):
    """' - a fork' / ' with check' etc. for a move, or ''."""
    if move not in board.legal_moves:
        return ""
    b = board.copy(stack=False)
    mover = b.turn
    b.push(move)
    pc = b.piece_at(move.to_square)
    if pc is None:
        return ""
    attacked = [sq for sq in b.attacks(move.to_square)
                if b.piece_at(sq) and b.piece_at(sq).color != mover
                and (VALUES[b.piece_at(sq).piece_type] > VALUES[pc.piece_type] or b.piece_at(sq).piece_type == chess.KING
                     or not b.attackers(not mover, sq))]
    if len(attacked) >= 2:
        names = sorted({chess.piece_name(b.piece_at(sq).piece_type) for sq in attacked})
        return f", a <b>fork</b> on the {' and '.join(names)}"
    if b.is_check():
        return " with <b>check</b>"
    return ""


# ---------------------------------------------------------------- phases, principles, rating, clocks
def phase(board):
    pieces = sum(1 for p in board.piece_map().values() if p.piece_type not in (chess.PAWN, chess.KING))
    if pieces <= 6:
        return "endgame"
    if board.fullmove_number <= 10:
        return "opening"
    return "middlegame"


def _clip(v, lo=-3, hi=3):
    return int(max(lo, min(hi, round(v))))


def principles(boards, plies, color):
    """[(phase, name, score -3..+3, tip)] for one player. boards[i] = position before ply i."""
    out = []
    n = len(boards)
    # position after the opening (move 10 or the end)
    k10 = min(n - 1, 20)
    b10 = boards[k10]
    home = [chess.B1, chess.G1, chess.C1, chess.F1] if color == chess.WHITE else [chess.B8, chess.G8, chess.C8, chess.F8]
    still = sum(1 for sq in home if b10.piece_at(sq) and b10.piece_at(sq).color == color
                and b10.piece_at(sq).piece_type in (chess.KNIGHT, chess.BISHOP))
    out.append(("opening", "Develop pieces", _clip(3 - 1.5 * still), "Get knights and bishops out in the first 10 moves."))
    center = [chess.D4, chess.E4, chess.D5, chess.E5]
    ctrl = []
    for b in boards[:k10 + 1]:
        mine = sum(len(b.attackers(color, sq)) + (1 if b.piece_at(sq) and b.piece_at(sq).color == color else 0) for sq in center)
        theirs = sum(len(b.attackers(not color, sq)) + (1 if b.piece_at(sq) and b.piece_at(sq).color != color else 0) for sq in center)
        ctrl.append(mine - theirs)
    out.append(("opening", "Control the center", _clip(sum(ctrl) / max(1, len(ctrl)) * 1.2), "Pawns and pieces on/aiming at d4, e4, d5, e5."))
    castled_at = None
    for i, p in enumerate(plies):
        if p["color"] == color and boards[i].is_castling(p["move"]):
            castled_at = boards[i].fullmove_number
            break
    if castled_at is not None:
        cs = 2 if castled_at <= 10 else (1 if castled_at <= 15 else 0)
    else:
        cs = -2 if n > 30 else 0
    out.append(("opening", "Castle early", cs, "Castle before move 10-12 to keep your king safe."))

    mid = [i for i, b in enumerate(boards[:-1]) if phase(b) == "middlegame"]
    if mid:
        mob = []
        shield = []
        rooks = []
        for i in mid[::2]:
            b = boards[i].copy(stack=False)
            b.turn = color
            mine = b.legal_moves.count()
            b.turn = not color
            theirs = b.legal_moves.count()
            mob.append(mine - theirs)
            k = b.king(color)
            if k is not None:
                d = 1 if color == chess.WHITE else -1
                f, r = chess.square_file(k), chess.square_rank(k)
                cnt = 0
                for df in (-1, 0, 1):
                    for dr in (1, 2):
                        ff, rr = f + df, r + d * dr
                        if 0 <= ff < 8 and 0 <= rr < 8:
                            pc = b.piece_at(chess.square(ff, rr))
                            cnt += 1 if pc and pc.piece_type == chess.PAWN and pc.color == color else 0
                shield.append(cnt)
            for sq in b.pieces(chess.ROOK, color):
                file_pawns = [s for s in chess.SquareSet(chess.BB_FILES[chess.square_file(sq)]) if
                              b.piece_at(s) and b.piece_at(s).piece_type == chess.PAWN and b.piece_at(s).color == color]
                rooks.append(0 if file_pawns else 1)
        out.append(("middlegame", "Active pieces", _clip(sum(mob) / len(mob) / 4), "More legal moves than your opponent = active pieces."))
        out.append(("middlegame", "Guard your king", _clip(sum(shield) / max(1, len(shield)) * 1.5 - 1.5),
                    "Keep 2-3 pawns in front of your castled king."))
        caps = [p for i, p in enumerate(plies) if p["color"] == color and boards[i].is_capture(p["move"])
                and phase(boards[i]) != "opening"]
        if caps:
            good = sum(1 for p in caps if p["label"] not in BAD)
            out.append(("middlegame", "Trade wisely", _clip((good / len(caps) - 0.6) * 8),
                        "Trade when it helps you: when ahead, or to remove a strong enemy piece."))
        if rooks:
            out.append(("middlegame", "Rooks on open files", _clip(sum(rooks) / len(rooks) * 6 - 2),
                        "Put rooks on files with no pawns of your own."))
        b = boards[mid[-1]]
        files = [chess.square_file(sq) for sq in b.pieces(chess.PAWN, color)]
        doubled = len(files) - len(set(files))
        isolated = sum(1 for f in set(files) if (f - 1) not in files and (f + 1) not in files)
        out.append(("middlegame", "Keep pawns together", _clip(2 - doubled - isolated),
                    "Avoid doubled and isolated pawns."))
    return out


ACC_TO_ELO = [(40, 300), (50, 550), (60, 800), (70, 1100), (78, 1400), (84, 1700), (88, 1950), (92, 2250),
              (95, 2550), (98, 2850)]


def acc_elo(acc):
    if acc is None:
        return None
    pts = ACC_TO_ELO
    if acc <= pts[0][0]:
        return pts[0][1]
    for (a1, e1), (a2, e2) in zip(pts, pts[1:]):
        if acc <= a2:
            return e1 + (e2 - e1) * (acc - a1) / (a2 - a1)
    return pts[-1][1]


def game_rating(acc_me, acc_opp, opp_rating=None, moves=40):
    """Rough Elo of how a game was played (shorter games say less, so they're pulled to the middle)."""
    est = acc_elo(acc_me)
    if est is None:
        return None
    if opp_rating:
        try:
            est = 0.5 * est + 0.5 * (int(opp_rating) + 12 * ((acc_me or 0) - (acc_opp or acc_me or 0)))
        except (TypeError, ValueError):
            pass
    weight = min(1.0, moves / 40)
    est = weight * est + (1 - weight) * 1200
    return int(round(max(100, min(3200, est)) / 50) * 50)


def expected_accuracy(rating):
    """Typical accuracy at a rating (rough, used for 'where you stand')."""
    if not rating:
        return None
    try:
        r = int(rating)
    except (TypeError, ValueError):
        return None
    for (a1, e1), (a2, e2) in zip(ACC_TO_ELO, ACC_TO_ELO[1:]):
        if r <= e2:
            return a1 + (a2 - a1) * (r - e1) / (e2 - e1)
    return 98


def move_times(game):
    """Seconds spent on each ply (None where unknown) from [%clk] comments + the TimeControl header."""
    base, inc = None, 0
    tc = game.headers.get("TimeControl", "")
    try:
        if "+" in tc:
            base, inc = (float(x) for x in tc.split("+", 1))
        elif tc and tc != "-" and "/" not in tc:
            base = float(tc)
    except ValueError:
        pass
    clocks = [node.clock() for node in game.mainline()]
    out = []
    for i, c in enumerate(clocks):
        prev = clocks[i - 2] if i >= 2 else base
        if c is None or prev is None:
            out.append(None)
        else:
            out.append(max(0.0, prev - c + (inc if i >= 2 else 0)))
    return out


# ---------------------------------------------------------------- the training store
def today():
    return date.today().isoformat()


class Store:
    """tama_training.json. Small, human-readable, written after every change."""

    def __init__(self, path=STORE_FILE):
        self.path = Path(path)
        self.data = {}
        self.load()

    def load(self):
        try:
            self.data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.data = {}
        for k, v in (("reviews", []), ("mistakes", []), ("puzzles", {}), ("woodpecker", {}), ("openings", {}),
                     ("plan", {}), ("coach", {}), ("game_puzzles", []), ("puzzle_rating", 1200)):
            self.data.setdefault(k, v)

    def save(self):
        try:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.data, indent=1), encoding="utf-8")
            tmp.replace(self.path)
        except OSError:
            pass

    # --- reviews / mistakes
    def add_review(self, record, mistakes, tactics):
        key = record.get("key")
        self.data["reviews"] = [r for r in self.data["reviews"] if r.get("key") != key] + [record]
        known = {(m["fen"], m["played"]) for m in self.data["mistakes"]}
        for m in mistakes:
            if (m["fen"], m["played"]) not in known:
                m.update({"id": uuid.uuid4().hex[:10], "box": 0, "due": today(), "tries": 0, "solved": 0})
                self.data["mistakes"].append(m)
        have = {p["fen"] for p in self.data["game_puzzles"]}
        for t in tactics:
            if t["fen"] not in have:
                t["id"] = "g" + uuid.uuid4().hex[:9]
                self.data["game_puzzles"].append(t)
        day = self.data["plan"].setdefault(today(), {})
        day["review"] = day.get("review", 0) + 1
        self.save()

    def due_mistakes(self):
        t = today()
        return [m for m in self.data["mistakes"] if m.get("due", t) <= t]

    def grade_mistake(self, mid, correct):
        for m in self.data["mistakes"]:
            if m["id"] == mid:
                m["tries"] += 1
                if correct:
                    m["solved"] += 1
                    m["box"] = min(len(REVIEW_BOXES) - 1, m["box"] + 1)
                else:
                    m["box"] = 0
                m["due"] = (date.today() + timedelta(days=REVIEW_BOXES[m["box"]] if correct else 1)).isoformat()
        self.save()

    # --- puzzles
    def all_puzzles(self):
        out = []
        for f in PUZZLE_FILES:
            try:
                for i, p in enumerate(json.loads(f.read_text(encoding="utf-8"))):
                    p.setdefault("id", f"{f.stem}-{i}")
                    out.append(p)
            except (OSError, ValueError):
                pass
        return out + list(self.data["game_puzzles"])

    def puzzle_result(self, pid, rating, correct, seconds):
        me = self.data["puzzle_rating"]
        expected = 1 / (1 + 10 ** ((rating - me) / 400))
        self.data["puzzle_rating"] = int(round(me + 32 * ((1 if correct else 0) - expected)))
        rec = self.data["puzzles"].setdefault(pid, {"tries": 0, "solved": 0})
        rec["tries"] += 1
        rec["solved"] += 1 if correct else 0
        rec["last"] = today()
        rec["seconds"] = round(seconds, 1)
        self.save()

    def next_puzzle(self, rng=random):
        """Unsolved puzzle near your puzzle rating."""
        me = self.data["puzzle_rating"]
        done = {k for k, v in self.data["puzzles"].items() if v.get("solved")}
        pool = [p for p in self.all_puzzles() if p["id"] not in done]
        if not pool:
            pool = self.all_puzzles()
        if not pool:
            return None
        pool.sort(key=lambda p: abs(p.get("rating", 1200) - me))
        return rng.choice(pool[:max(1, min(15, len(pool)))])

    # --- daily plan
    def plan_done(self, task):
        return self.data["plan"].get(today(), {}).get(task, False)

    def mark_plan(self, task):
        self.data["plan"].setdefault(today(), {})[task] = True
        # keep only the last 60 days
        for d in sorted(self.data["plan"])[:-60]:
            del self.data["plan"][d]
        self.save()


STORE = None


def store():
    global STORE
    if STORE is None:
        STORE = Store()
    return STORE


def review_record(key, headers, me_color, plies, boards, summary, times):
    """What we keep about a reviewed game (for Chess DNA)."""
    phases = {"opening": [], "middlegame": [], "endgame": []}
    themes = {}
    trouble = 0
    from tama_practice import move_accuracy
    for i, p in enumerate(plies):
        if p["color"] != me_color:
            continue
        phases[phase(boards[i])].append(move_accuracy(p["loss"]))
        if p["label"] in ("mistake", "blunder"):
            themes[p.get("theme", "positional")] = themes.get(p.get("theme", "positional"), 0) + 1
    for p in plies:                       # blunders with under 30 s left on your clock
        if p["color"] == me_color and p["label"] == "blunder" and p.get("clock") is not None and p["clock"] < 30:
            trouble += 1
    acc = summary["accuracy"]
    res = headers.get("Result", "*")
    score = {"1-0": 1.0, "0-1": 0.0, "1/2-1/2": 0.5}.get(res)
    if score is not None and me_color == chess.BLACK:
        score = 1 - score
    return {
        "key": key, "date": headers.get("UTCDate", headers.get("Date", today())).replace(".", "-"),
        "reviewed": today(), "white": headers.get("White", "?"), "black": headers.get("Black", "?"),
        "me": "white" if me_color == chess.WHITE else "black",
        "opening": opening_name(headers, boards, plies),
        "score": score, "accuracy": acc.get(me_color), "opp_accuracy": acc.get(not me_color),
        "phase_acc": {k: (sum(v) / len(v) if v else None) for k, v in phases.items()},
        "counts": summary["counts"][me_color], "themes": themes, "time_trouble_blunders": trouble,
        "rating": summary.get("rating", {}).get(me_color), "moves": len(plies) // 2,
    }


def opening_name(headers, boards, plies):
    url = headers.get("ECOUrl", "")
    if url:
        name = url.rstrip("/").rsplit("/", 1)[-1].replace("-", " ")
        words = name.split()
        # "Sicilian Defense Najdorf Variation 6 Be3" -> first 4 words read best
        cut = []
        for w in words:
            if w[:1].isdigit():
                break
            cut.append(w)
        return " ".join(cut[:5]) or name
    if headers.get("Opening"):
        return headers["Opening"]
    from tama_openings import name_for_moves
    return name_for_moves([p["move"] for p in plies[:16]])


def mistakes_and_tactics(game_title, me_color, plies, boards, infos):
    """Your mistakes (for Blunder Fix) and tactic positions from the game (for Puzzles)."""
    mistakes, tactics = [], []
    for i, p in enumerate(plies):
        inf = infos[i]
        if not inf or not inf[0].get("pv"):
            continue
        b = boards[i]
        pv = inf[0]["pv"]
        if p["color"] == me_color and p["label"] in ("mistake", "blunder") and p["best"]:
            mistakes.append({"fen": b.fen(), "played": p["move"].uci(), "best": pv[0].uci(),
                             "line": [m.uci() for m in pv[:8]], "label": p["label"], "loss": round(p["loss"], 1),
                             "why": p.get("why", ""), "game": game_title, "date": today()})
        if len(inf) >= 2:
            w1, w2 = wp_of(inf[0], b.turn), wp_of(inf[1], b.turn)
            sc = inf[0]["score"].pov(b.turn)
            mate = sc.mate() if sc.is_mate() and sc.mate() > 0 else None
            if w1 >= 72 and w1 - w2 >= 22 and (mate or swing(b, pv, b.turn, 5) >= 2):
                quiet = not b.is_capture(pv[0]) and not b.gives_check(pv[0])
                rating = (700 + 220 * (mate - 1) if mate else 850) + (300 if quiet else 0)
                tactics.append({"fen": b.fen(), "moves": [pv[0].uci()], "line": [m.uci() for m in pv[:8]],
                                "rating": rating, "theme": f"mate in {mate}" if mate else "wins material",
                                "source": f"your game: {game_title}",
                                "missed": p["move"] != pv[0]})
    return mistakes, tactics


# ---------------------------------------------------------------- the coach's face
def default_coach_pixmap(size=72):
    """Tama, the default coach: a golden jewel with a face (an original character)."""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    s = size
    g = QRadialGradient(QPointF(s * 0.38, s * 0.32), s * 0.62)
    g.setColorAt(0, QColor("#ffe7a8"))
    g.setColorAt(0.55, QColor("#f2b544"))
    g.setColorAt(1, QColor("#b9781a"))
    p.setBrush(g)
    p.setPen(QPen(QColor("#7a4f0c"), max(1.0, s / 36)))
    body = QPainterPath()
    body.moveTo(s * 0.5, s * 0.06)
    body.cubicTo(s * 0.86, s * 0.1, s * 0.96, s * 0.42, s * 0.9, s * 0.64)
    body.cubicTo(s * 0.84, s * 0.88, s * 0.66, s * 0.96, s * 0.5, s * 0.96)
    body.cubicTo(s * 0.34, s * 0.96, s * 0.16, s * 0.88, s * 0.1, s * 0.64)
    body.cubicTo(s * 0.04, s * 0.42, s * 0.14, s * 0.1, s * 0.5, s * 0.06)
    p.drawPath(body)
    # facet shine
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(255, 255, 255, 90))
    p.drawEllipse(QRectF(s * 0.24, s * 0.16, s * 0.2, s * 0.12))
    # eyes
    for ex in (0.36, 0.64):
        p.setBrush(QColor("#ffffff"))
        p.drawEllipse(QPointF(s * ex, s * 0.5), s * 0.1, s * 0.12)
        p.setBrush(QColor("#1a1c22"))
        p.drawEllipse(QPointF(s * ex + s * 0.015, s * 0.52), s * 0.055, s * 0.065)
        p.setBrush(QColor("#ffffff"))
        p.drawEllipse(QPointF(s * ex + s * 0.035, s * 0.49), s * 0.018, s * 0.018)
    # brows (coach face)
    p.setPen(QPen(QColor("#5c3a08"), max(1.5, s / 26), Qt.SolidLine, Qt.RoundCap))
    p.drawLine(QPointF(s * 0.27, s * 0.35), QPointF(s * 0.43, s * 0.38))
    p.drawLine(QPointF(s * 0.73, s * 0.35), QPointF(s * 0.57, s * 0.38))
    # smile
    p.setBrush(Qt.NoBrush)
    p.drawArc(QRectF(s * 0.4, s * 0.6, s * 0.2, s * 0.14), 200 * 16, 140 * 16)
    # blush
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(235, 120, 90, 110))
    p.drawEllipse(QPointF(s * 0.24, s * 0.66), s * 0.06, s * 0.035)
    p.drawEllipse(QPointF(s * 0.76, s * 0.66), s * 0.06, s * 0.035)
    p.end()
    return pm


COACH_DIR = HERE / "coach"          # coach/coach.png + coach/name.txt = the default coach


def coach_name():
    name = store().data["coach"].get("name")
    if name:
        return name
    try:
        return (COACH_DIR / "name.txt").read_text(encoding="utf-8").strip() or "Tama"
    except OSError:
        return "Tama"


def coach_image():
    path = store().data["coach"].get("image")
    if path == "tama":                    # "Use Tama (default)" was chosen
        return None
    if path:
        return path
    folder = COACH_DIR / "coach.png"
    return str(folder) if folder.exists() else None


def coach_pixmap(size=72):
    path = coach_image()
    if path and Path(path).exists():
        src = QPixmap(path)
        if not src.isNull():
            side = min(src.width(), src.height())
            src = src.copy((src.width() - side) // 2, (src.height() - side) // 2, side, side)
            src = src.scaled(size, size, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            pm = QPixmap(size, size)
            pm.fill(Qt.transparent)
            p = QPainter(pm)
            p.setRenderHint(QPainter.Antialiasing)
            clip = QPainterPath()
            clip.addRoundedRect(QRectF(0, 0, size, size), size * 0.22, size * 0.22)
            p.setClipPath(clip)
            p.drawPixmap(0, 0, src)
            p.setClipping(False)
            p.setPen(QPen(QColor("#f2b544"), 2))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(QRectF(1, 1, size - 2, size - 2), size * 0.22, size * 0.22)
            p.end()
            return pm
    return default_coach_pixmap(size)


class CoachDialog(QDialog):
    """Pick the coach's picture and name."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Choose your coach")
        self.resize(420, 240)
        self.image = store().data["coach"].get("image", "")
        lay = QVBoxLayout(self)
        row = QHBoxLayout()
        self.preview = QLabel()
        self.preview.setFixedSize(84, 84)
        row.addWidget(self.preview)
        col = QVBoxLayout()
        col.addWidget(QLabel("Coach name"))
        self.name = QLineEdit(coach_name())
        col.addWidget(self.name)
        pick = QPushButton("Choose picture...")
        pick.clicked.connect(self.pick)
        reset = QPushButton("Use Tama (default)")
        reset.clicked.connect(self.reset)
        col.addWidget(pick)
        col.addWidget(reset)
        row.addLayout(col, 1)
        lay.addLayout(row)
        note = QLabel("Any PNG/JPG works. The picture stays on this PC.")
        note.setObjectName("playerDetail")
        note.setWordWrap(True)
        lay.addWidget(note)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self.show_preview()

    def show_preview(self):
        old = store().data["coach"].get("image")
        store().data["coach"]["image"] = self.image
        self.preview.setPixmap(coach_pixmap(84))
        store().data["coach"]["image"] = old

    def pick(self):
        path, _ = QFileDialog.getOpenFileName(self, "Coach picture", str(Path.home() / "Pictures"),
                                              "Images (*.png *.jpg *.jpeg *.webp *.bmp)")
        if path:
            self.image = path
            self.show_preview()

    def reset(self):
        self.image = "tama"
        self.name.setText("Tama")
        self.show_preview()

    def accept(self):
        store().data["coach"] = {"name": self.name.text().strip() or "Tama", "image": self.image}
        store().save()
        super().accept()


class CoachBubble(QFrame):
    """The coach's face next to a speech bubble, optionally with buttons under the text."""
    changed = Signal()

    def __init__(self, size=64):
        super().__init__()
        self.size_ = size
        self.setObjectName("coach")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.face = QLabel()
        self.face.setFixedSize(size, size)
        self.face.setCursor(Qt.PointingHandCursor)
        self.face.setToolTip("Click to change your coach")
        self.face.mousePressEvent = lambda _e: self.choose()
        lay.addWidget(self.face, 0, Qt.AlignTop)
        self.bubble = QFrame()
        self.bubble.setObjectName("bubble")
        self.bubble.setStyleSheet("#bubble { background:#f4f1ea; border-radius:12px; }"
                                  "#bubble QLabel { color:#1d2029; background:transparent; }"
                                  "#bubble QPushButton { background:#2a2f3c; color:#f4f1ea; border:none; "
                                  "border-radius:7px; padding:6px 10px; font-weight:700; }"
                                  "#bubble QPushButton#gold { background:#f2b544; color:#14161b; }")
        b = QVBoxLayout(self.bubble)
        b.setContentsMargins(12, 9, 12, 10)
        b.setSpacing(6)
        self.head = QLabel()
        self.head.setWordWrap(True)
        self.text = QLabel()
        self.text.setWordWrap(True)
        self.text.setTextFormat(Qt.RichText)
        self.head.setTextFormat(Qt.RichText)
        for lbl in (self.head, self.text):          # long text wraps instead of widening the panel
            lbl.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        b.addWidget(self.head)
        b.addWidget(self.text)
        self.buttons = QHBoxLayout()
        self.buttons.setSpacing(6)
        b.addLayout(self.buttons)
        lay.addWidget(self.bubble, 1)
        self.refresh_face()

    def refresh_face(self):
        self.face.setPixmap(coach_pixmap(self.size_))

    def choose(self):
        if CoachDialog(self.window()).exec():
            self.changed.emit()

    def say(self, text, head=""):
        self.head.setText(head)
        self.head.setVisible(bool(head))
        self.text.setText(text)

    def add_button(self, text, gold=False):
        btn = QPushButton(text)
        if gold:
            btn.setObjectName("gold")
        btn.setCursor(Qt.PointingHandCursor)
        self.buttons.addWidget(btn)
        return btn


def refresh_all_coaches(root):
    for w in root.findChildren(CoachBubble):
        w.refresh_face()


# ---------------------------------------------------------------- small charts
class BarRow(QWidget):
    """'Where you stand' style bar: a value 0-100 on a track, with a marker for a reference value."""

    def __init__(self, value, ref=None, color="#7bd88f"):
        super().__init__()
        self.value, self.ref, self.color = value, ref, color
        self.setMinimumHeight(16)
        self.setMaximumHeight(16)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#11131a"))
        p.drawRoundedRect(QRectF(0, 3, w, h - 6), 5, 5)
        if self.value is not None:
            v = max(0, min(100, self.value))
            p.setBrush(QColor(self.color))
            p.drawRoundedRect(QRectF(0, 3, w * v / 100, h - 6), 5, 5)
            p.setBrush(QColor("#f2b544"))
            p.drawEllipse(QPointF(max(5, w * v / 100 - 1), h / 2), 5, 5)
        if self.ref is not None:
            x = w * max(0, min(100, self.ref)) / 100
            p.setPen(QPen(QColor("#e7e9ee"), 2))
            p.drawLine(QPointF(x, 1), QPointF(x, h - 1))
        p.end()


class LineChart(QWidget):
    """Two smoothed lines (you in gold, opponent in grey), red dots on blunders."""

    def __init__(self, a, b, marks=()):
        super().__init__()
        self.a, self.b, self.marks = a, b, set(marks)
        self.setMinimumHeight(110)

    def _path(self, vals, w, h):
        pts = [QPointF(6 + (w - 12) * i / max(1, len(vals) - 1), 6 + (h - 12) * (1 - v / 100)) for i, v in enumerate(vals)]
        path = QPainterPath()
        if not pts:
            return path, pts
        path.moveTo(pts[0])
        for p0, p1 in zip(pts, pts[1:]):
            mx = (p0.x() + p1.x()) / 2
            path.cubicTo(QPointF(mx, p0.y()), QPointF(mx, p1.y()), p1)
        return path, pts

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        p.setPen(QPen(QColor("#2a2f3c"), 1, Qt.DotLine))
        p.drawLine(0, h - 6, w, h - 6)
        for vals, color, width in ((self.b, "#6b7280", 1.5), (self.a, "#f2b544", 2.5)):
            if len(vals) < 2:
                continue
            path, pts = self._path(vals, w, h)
            p.setPen(QPen(QColor(color), width))
            p.setBrush(Qt.NoBrush)
            p.drawPath(path)
            if vals is self.a:
                p.setPen(QPen(QColor("#ca3431"), 2))
                p.setBrush(QColor("#ffb3ad"))
                for i in self.marks:
                    if i < len(pts):
                        p.drawEllipse(pts[i], 4, 4)
        p.end()


class TimeBars(QWidget):
    """Time per move: your moves up (gold), opponent's down (grey); the longest think is labelled."""

    def __init__(self, mine, theirs):
        super().__init__()
        self.mine, self.theirs = mine, theirs
        self.setMinimumHeight(130)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        mid = h / 2
        n = max(len(self.mine), len(self.theirs), 1)
        top = max([t for t in self.mine + self.theirs if t] + [1])
        bw = (w - 8) / n
        f = QFont()
        f.setPixelSize(10)
        f.setBold(True)
        p.setFont(f)
        for vals, up, color, hi in ((self.mine, True, QColor(242, 181, 68, 150), QColor("#f2b544")),
                                    (self.theirs, False, QColor(107, 114, 128, 150), QColor("#c9ccd3"))):
            if not vals:
                continue
            peak = max(range(len(vals)), key=lambda i: vals[i] or 0)
            for i, t in enumerate(vals):
                if not t:
                    continue
                bh = (mid - 14) * t / top
                x = 4 + i * bw
                p.setPen(Qt.NoPen)
                p.setBrush(hi if i == peak else color)
                p.drawRect(QRectF(x + 1, mid - bh if up else mid, max(1.0, bw - 2), bh))
                if i == peak:
                    p.setPen(hi)
                    p.drawText(QRectF(x - 20, (mid - bh - 13) if up else (mid + bh + 1), bw + 40, 12),
                               Qt.AlignCenter, f"{t:.0f}s")
        p.setPen(QPen(QColor("#2a2f3c"), 1))
        p.drawLine(QPointF(0, mid), QPointF(w, mid))
        p.end()


def sparkle_label(text, color="#9aa3b2"):
    lbl = QLabel(text)
    lbl.setStyleSheet(f"color:{color};")
    lbl.setWordWrap(True)
    return lbl


def fmt_secs(s):
    s = int(s)
    return f"{s // 60}:{s % 60:02d}"


def now():
    return time.time()
