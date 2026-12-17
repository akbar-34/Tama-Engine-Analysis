"""Tama Engine - opening lines for the Opening Trainer (and to name openings in reviews)."""
import chess

# (name, side you train, moves). The side decides which moves YOU must find; the app plays the others.
LINES = [
    ("Italian Game: Giuoco Piano", "white", "e4 e5 Nf3 Nc6 Bc4 Bc5 c3 Nf6 d3 d6 O-O O-O Re1 a6 Bb3 Ba7 h3"),
    ("Italian Game: Two Knights", "black", "e4 e5 Nf3 Nc6 Bc4 Nf6 Ng5 d5 exd5 Na5 Bb5+ c6 dxc6 bxc6 Be2 h6 Nf3 e4 Ne5 Bd6"),
    ("Ruy Lopez: Closed", "white", "e4 e5 Nf3 Nc6 Bb5 a6 Ba4 Nf6 O-O Be7 Re1 b5 Bb3 d6 c3 O-O h3 Na5 Bc2 c5 d4"),
    ("Ruy Lopez: Berlin Defense", "black", "e4 e5 Nf3 Nc6 Bb5 Nf6 O-O Nxe4 d4 Nd6 Bxc6 dxc6 dxe5 Nf5 Qxd8+ Kxd8"),
    ("Scotch Game", "white", "e4 e5 Nf3 Nc6 d4 exd4 Nxd4 Nf6 Nxc6 bxc6 e5 Qe7 Qe2 Nd5 c4 Ba6"),
    ("Sicilian: Najdorf", "black", "e4 c5 Nf3 d6 d4 cxd4 Nxd4 Nf6 Nc3 a6 Be3 e5 Nb3 Be6 f3 Be7 Qd2 O-O O-O-O Nbd7"),
    ("Sicilian: Dragon", "black", "e4 c5 Nf3 d6 d4 cxd4 Nxd4 Nf6 Nc3 g6 Be3 Bg7 f3 O-O Qd2 Nc6 Bc4 Bd7 O-O-O Rc8"),
    ("Sicilian: Alapin", "white", "e4 c5 c3 Nf6 e5 Nd5 d4 cxd4 Nf3 Nc6 cxd4 d6 Bc4 Nb6 Bb5 dxe5 Nxe5 Bd7"),
    ("French: Advance", "black", "e4 e6 d4 d5 e5 c5 c3 Nc6 Nf3 Qb6 a3 c4 Nbd2 Na5 Be2 Bd7 O-O Ne7"),
    ("Caro-Kann: Classical", "black", "e4 c6 d4 d5 Nc3 dxe4 Nxe4 Bf5 Ng3 Bg6 h4 h6 Nf3 Nd7 h5 Bh7 Bd3 Bxd3 Qxd3 e6"),
    ("Scandinavian Defense", "black", "e4 d5 exd5 Qxd5 Nc3 Qa5 d4 Nf6 Nf3 Bf5 Bc4 e6 Bd2 c6 Nd5 Qd8 Nxf6+ Qxf6"),
    ("Queen's Gambit Declined", "white", "d4 d5 c4 e6 Nc3 Nf6 Bg5 Be7 e3 O-O Nf3 h6 Bh4 b6 cxd5 Nxd5 Bxe7 Qxe7"),
    ("Queen's Gambit Accepted", "black", "d4 d5 c4 dxc4 Nf3 Nf6 e3 e6 Bxc4 c5 O-O a6 dxc5 Qxd1 Rxd1 Bxc5"),
    ("Slav Defense", "black", "d4 d5 c4 c6 Nf3 Nf6 Nc3 dxc4 a4 Bf5 e3 e6 Bxc4 Bb4 O-O Nbd7 Qe2 O-O"),
    ("London System", "white", "d4 d5 Bf4 Nf6 e3 e6 Nf3 c5 c3 Nc6 Nbd2 Bd6 Bg3 O-O Bd3 b6 Ne5"),
    ("King's Indian Defense", "black", "d4 Nf6 c4 g6 Nc3 Bg7 e4 d6 Nf3 O-O Be2 e5 O-O Nc6 d5 Ne7 Ne1 Nd7"),
    ("Nimzo-Indian Defense", "black", "d4 Nf6 c4 e6 Nc3 Bb4 e3 O-O Bd3 d5 Nf3 c5 O-O Nc6 a3 Bxc3 bxc3 dxc4 Bxc4 Qc7"),
    ("English Opening", "white", "c4 e5 Nc3 Nf6 g3 d5 cxd5 Nxd5 Bg2 Nb6 Nf3 Nc6 O-O Be7 d3 O-O"),
    ("Vienna Game", "white", "e4 e5 Nc3 Nf6 f4 d5 fxe5 Nxe4 Nf3 Be7 d4 O-O Bd3 f5 exf6 Bxf6"),
    ("Petrov Defense", "black", "e4 e5 Nf3 Nf6 Nxe5 d6 Nf3 Nxe4 d4 d5 Bd3 Nc6 O-O Be7 c4 Nb4"),
    ("Pirc Defense", "black", "e4 d6 d4 Nf6 Nc3 g6 Nf3 Bg7 Be2 O-O O-O c6 a4 Nbd7 h3 e5"),
    ("Dutch: Leningrad", "black", "d4 f5 g3 Nf6 Bg2 g6 Nf3 Bg7 O-O O-O c4 d6 Nc3 Qe8 d5 a5"),
]


def line_moves(san_line):
    b = chess.Board()
    out = []
    for san in san_line.split():
        m = b.parse_san(san)
        out.append(m)
        b.push(m)
    return out


def all_lines():
    """[{'id','name','side','moves': [Move]}] for every built-in line."""
    out = []
    for i, (name, side, line) in enumerate(LINES):
        out.append({"id": f"line{i}", "name": name, "side": side, "moves": line_moves(line)})
    return out


# a few extra names for opening detection (first moves only)
NAMES = [
    ("e4 e5 Nf3 Nc6 Bc4", "Italian Game"), ("e4 e5 Nf3 Nc6 Bb5", "Ruy Lopez"), ("e4 e5 Nf3 Nc6 d4", "Scotch Game"),
    ("e4 e5 Nf3 Nf6", "Petrov Defense"), ("e4 e5 Nc3", "Vienna Game"), ("e4 e5 f4", "King's Gambit"),
    ("e4 e5 Nf3 d6", "Philidor Defense"), ("e4 e5 Qh5", "Wayward Queen Attack"), ("e4 e5 Bc4", "Bishop's Opening"),
    ("e4 c5 c3", "Sicilian: Alapin"), ("e4 c5 Nc3", "Sicilian: Closed"), ("e4 c5", "Sicilian Defense"),
    ("e4 e6", "French Defense"), ("e4 c6", "Caro-Kann Defense"), ("e4 d5", "Scandinavian Defense"),
    ("e4 d6", "Pirc Defense"), ("e4 g6", "Modern Defense"), ("e4 Nf6", "Alekhine's Defense"),
    ("e4 Nc6", "Nimzowitsch Defense"), ("e4 e5", "King's Pawn Game"), ("e4", "King's Pawn Opening"),
    ("d4 d5 c4 dxc4", "Queen's Gambit Accepted"), ("d4 d5 c4 e6", "Queen's Gambit Declined"),
    ("d4 d5 c4 c6", "Slav Defense"), ("d4 d5 c4", "Queen's Gambit"), ("d4 d5 Bf4", "London System"),
    ("d4 Nf6 Bf4", "London System"), ("d4 Nf6 c4 e6 Nc3 Bb4", "Nimzo-Indian Defense"),
    ("d4 Nf6 c4 g6 Nc3 d5", "Grunfeld Defense"), ("d4 Nf6 c4 g6", "King's Indian Defense"),
    ("d4 Nf6 c4 c5", "Benoni Defense"), ("d4 Nf6 c4 e6", "Indian Game"), ("d4 f5", "Dutch Defense"),
    ("d4 d5", "Queen's Pawn Game"), ("d4 Nf6", "Indian Game"), ("d4", "Queen's Pawn Opening"),
    ("c4", "English Opening"), ("Nf3", "Reti Opening"), ("g3", "King's Fianchetto"), ("b3", "Nimzo-Larsen Attack"),
    ("f4", "Bird's Opening"),
]


def name_for_moves(moves):
    b = chess.Board()
    sans = []
    for m in moves:
        if m not in b.legal_moves:
            break
        sans.append(b.san(m))
        b.push(m)
    text = " ".join(sans)
    best = ""
    for prefix, name in NAMES:
        if (text + " ").startswith(prefix + " ") and len(prefix) > len(best):
            best = prefix
            found = name
    for _id, (name, _side, line) in enumerate(LINES):          # the training lines are more specific
        key = " ".join(line.split()[:8])
        if len(sans) >= 8 and text.startswith(key):
            return name
    return found if best else "Unknown opening"
