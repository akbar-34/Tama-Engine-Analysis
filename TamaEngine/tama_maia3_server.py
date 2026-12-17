"""
Tama Engine - Maia-3 helper process.

Runs the Maia-3 model (University of Toronto CSSLab, https://github.com/CSSLab/maia3) and answers
one JSON request per line on stdin with one JSON reply per line on stdout:

  request : {"id": 1, "fen": "startpos" | "<fen>", "moves": ["e2e4", ...],
             "self_elo": 1500, "oppo_elo": 1500, "temperature": 0.8}
  reply   : {"id": 1, "move": "e7e5", "probs": [["e7e5", 41.2], ["c7c5", 18.0], ...]}
            {"id": 1, "error": "..."}

On start-up it prints {"ready": true, "model": "..."} once the model is loaded (it is downloaded to
the "models" folder next to this file the first time; after that it works offline).

    python tama_maia3_server.py --download-only      # just fetch the model (used by setup)
"""
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
os.environ.setdefault("HF_HOME", str(HERE / "models"))
DEFAULT_MODEL = "maia3-79m"     # most accurate; "maia3-23m" / "maia3-5m" are smaller and faster


def say(obj):
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


def build_engine(model, checkpoint=None):
    import torch
    from maia3 import uci as m3

    args = ["--model", model, "--device", "cpu", "--no-use-amp", "--use-uci-history",
            "--multipv", "8", "--temperature", "1", "--cache-dir", os.environ["HF_HOME"]]
    if checkpoint:          # a local .pt file instead of the Hugging Face download
        args += ["--checkpoint", checkpoint]
    cfg = m3.parse_args(args)
    torch.set_num_threads(max(1, (os.cpu_count() or 2) // 2))
    engine = m3.Maia3UCIEngine(cfg)
    if checkpoint:
        engine.ensure_model_loaded()
        return engine
    try:      # offline first: use the copy already downloaded
        cfg.local_files_only = True
        engine.ensure_model_loaded()
    except Exception:  # noqa: BLE001  not downloaded yet -> fetch it once
        cfg.local_files_only = False
        cfg.checkpoint_path = None
        engine.ensure_model_loaded()
    return engine


def answer(engine, req):
    import torch

    moves = req.get("moves") or []
    fen = req.get("fen") or "startpos"
    import chess

    expected = chess.Board() if fen == "startpos" else chess.Board(fen)   # raises on a bad FEN
    for u in moves:
        expected.push_uci(u)                                                 # raises on an illegal move
    head = "position startpos" if fen == "startpos" else f"position fen {fen}"
    engine.cmd_position(head + (" moves " + " ".join(moves) if moves else ""))
    if engine.board.fen() != expected.fen():   # Maia-3 silently keeps the old position on bad input
        raise RuntimeError("position was not accepted")
    engine.self_elo = int(req.get("self_elo", 1500))
    engine.oppo_elo = int(req.get("oppo_elo", engine.self_elo))
    engine.temperature = float(req.get("temperature", 1.0))
    with torch.no_grad():
        move, top = engine.score_moves()
    if move is None:
        raise RuntimeError("no legal move (game over?)")
    probs = [[item["move"].uci(), round(100.0 * float(item["policy"]), 2)] for item in top]
    return {"move": move.uci(), "probs": probs}


def main():
    # model size: --model maia3-23m, or the TAMA_MAIA3_MODEL setting (maia3-79m / maia3-23m / maia3-5m)
    model = os.environ.get("TAMA_MAIA3_MODEL", DEFAULT_MODEL)
    if "--model" in sys.argv:
        model = sys.argv[sys.argv.index("--model") + 1]
    checkpoint = os.environ.get("TAMA_MAIA3_CHECKPOINT")
    if "--checkpoint" in sys.argv:
        checkpoint = sys.argv[sys.argv.index("--checkpoint") + 1]
    try:
        engine = build_engine(model, checkpoint)
    except Exception as e:  # noqa: BLE001
        say({"ready": False, "error": f"{type(e).__name__}: {e}"})
        return 1
    if "--download-only" in sys.argv:
        print(f"Maia-3 model '{model}' is ready in {os.environ['HF_HOME']}", file=sys.stderr)
        return 0
    say({"ready": True, "model": model})
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        if line == "quit":
            break
        req = {}
        try:
            req = json.loads(line)
            reply = answer(engine, req)
            reply["id"] = req.get("id")
            say(reply)
        except Exception as e:  # noqa: BLE001
            say({"id": req.get("id"), "error": f"{type(e).__name__}: {e}"})
    return 0


if __name__ == "__main__":
    sys.exit(main())
