# Tama Engine

An offline chess trainer for Windows: play human-like bots, review your games with a coach, and train on your own mistakes. Stockfish runs on your own PC, so reviews are free and unlimited.

## Features

### Play vs Bot
- Stockfish, a built-in human-like bot, Maia (Lc0), Maia-3 or famous players (Rodent IV personalities) at the rating you choose
- Hints with win %, hover or click a piece to rate every move it can make
- Every move is labelled (brilliant ... blunder), live accuracy
- **Blunder Shield**: stops you once before a blunder (play the move again to confirm)

### Game Review
- Load your games with your **Chess.com username** (Chess.com's free public API, no login), or paste / open a PGN
- **Report**: accuracy, move labels, game rating (Elo estimate), principles (develop pieces, castle early, rooks on open files...)
- **Analysis**: the coach explains every move ("This hangs your knight on f6"), Show best, Retry, live engine lines,
  and **Human moves**: what players of a chosen rating would play here (Maia-3 or the built-in human model)
- **Insights**: opening / middlegame / endgame vs your rating, accuracy per move, time per move
- Depth: Fast 0.3 s / Normal 1 s / Deep 3 s / Deepest 8 s per move

### Train
- **Today**: a daily plan made from your own games, with a streak
- **Puzzles**: rated puzzles (320 starter puzzles + tactics from your reviewed games). Optional: import the free
  [Lichess puzzle database](https://database.lichess.org/#puzzles) (`lichess_db_puzzle.csv.zst`)
- **Woodpecker**: the same puzzle set again and again, faster every cycle
- **Blunder Fix**: your own mistakes come back on a schedule (1, 2, 4, 7, 15, 30 days)
- **Openings**: drill 22 opening lines move by move
- **Chess DNA**: your phases, how you lose points, your openings, over all reviewed games

The coach is customisable: click its face to pick any picture and name.

## Setup (Windows)

1. Install **Python 3.12** from [python.org](https://www.python.org/downloads/) (tick *Add python.exe to PATH*).
2. Download **Stockfish** from [stockfishchess.org](https://stockfishchess.org/download/) and unzip it anywhere
   (e.g. `C:\stockfish`). Tama Engine finds it automatically, or asks you once.
3. Double-click **`setup_tama.bat`** (installs everything inside this folder; Maia-3 + PyTorch are a few hundred MB).
4. Start with **`Start Tama Engine.bat`**. If nothing appears, use `Start Tama Engine (with console).bat` to see the error.

Optional extras, placed in this folder:
- **Maia (Lc0)**: `lc0.exe` + its DLLs from [lczero.org](https://lczero.org) and `maia-1100.pb.gz` ... `maia-1900.pb.gz` from
  [maia-chess](https://github.com/CSSLab/maia-chess)
- **Famous players**: a `rodent` folder with `rodent-iv.exe`, `personalities\` and `books\` from
  [Rodent IV](https://github.com/nescitus/rodent-iv)

Only downloading Chess.com games and the first setup need internet; everything else works offline.

## Files

| File | What it is |
|---|---|
| `tama_engine.py` | main window |
| `tama_practice.py` | Play vs Bot, engines, bots, theme |
| `tama_review.py` | Game Review |
| `tama_train.py` | Train tab |
| `tama_coach.py` | the coach: explanations, principles, game rating, training data |
| `tama_openings.py` | opening lines |
| `tama_maia3_server.py` | runs Maia-3 in the background |
| `puzzles_starter.json` | 320 starter puzzles (generated with Stockfish) |

Your own data (`tama_training.json`, `review_settings.json`, `stockfish_path.txt`, ...) stays on your PC and is in `.gitignore`.

## Credits

- [Stockfish](https://stockfishchess.org) (GPLv3)
- [Maia](https://github.com/CSSLab/maia-chess) and [Maia-3](https://github.com/CSSLab/maia3), University of Toronto CSSLab (AGPL-3.0)
- [Lc0](https://lczero.org) (GPLv3)
- [Rodent IV](https://github.com/nescitus/rodent-iv) by Pawel Koziol (GPLv3)
- [Lichess puzzle database](https://database.lichess.org) (CC0)
- [python-chess](https://github.com/niklasf/python-chess), [PySide6](https://doc.qt.io/qtforpython/)
