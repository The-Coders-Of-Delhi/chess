# Chess Desktop — Play vs Stockfish with chess.com-style Game Review

A Qt desktop chess app: play against Stockfish at seven difficulty levels,
with an animated **evaluation bar**, live **engine analysis**, and a
chess.com-style **Game Review** — brilliant/great/best/excellent/good/book/
inaccuracy/mistake/miss/blunder classification and per-side **accuracy**.

The game/board logic, theme system (multiple boards & piece sets) and
premoves are ported from [`../chess.html`](../chess.html).

![screenshot](docs/screenshot.png)

## Features

* **Play vs Computer** — **cloud Stockfish 19 via
  [chess-api.com](https://chess-api.com/)** (default) at 7 levels
  (Beginner ~600 → Maximum 2900+), or a **local Stockfish** binary, or
  **Two Players** pass-and-play. Difficulty is picked with one-click level
  chips; each level shows its strength and how long the engine thinks.
  The engine always pauses a natural, Elo-scaled time (≈1–3 s) before moving —
  stronger levels think longer — so games feel like chess.com, never instant.
  If the network is down the app automatically falls back to a local engine.
* **Time controls** — 1+0, 3+2, 5+0, 10+0, 15+10, 30+0 or Unlimited, with increments.
* **Evaluation bar** — animated, chess.com style, mate scores shown as `#N`.
  Walking back and forward through the game always *re-thinks*: the bar, the
  analysis panel and the arrows are recomputed (or freshly analysed by the
  engine) for every position you view.
* **Engine analysis panel** — live eval + top 3 engine lines.
* **Move classification** (chess.com Game Review labels), shown live after
  every move and in the full post-game review, using chess.com's own SVG
  badge icons on the board, in the move list and on the review cards:
  * `!!` Brilliant — best-or-near-best **good piece sacrifice**
  * `!` Great — the only good move in a critical position
  * `★` Best · `✓` Excellent · Book · Forced · `•` Good
  * `?!` Inaccuracy · `X` Miss — you failed to capitalize on a mistake
  * `?` Mistake · `??` Blunder
* **On-board analysis display** — while reviewing/browsing, every move shows
  its classification badge on the landing square (red `??`, green `★`, …) and
  the position shows a best-move arrow plus the runner-up line, chess.com style.
* **Accuracy %** per player (win-probability model, see below) + eval graph.
* **Themes** — 9 generated boards (wood, walnut, stone, marble, blue, green,
  ice, midnight, rose) and 5 piece sets (Classic, Tournament, Alpha, Fresca,
  Maestro), switchable at any time from the start screen or the ⚙ menu.
* **Online theme pack** — the *exact* chess.com boards & pieces used by
  `chess.html` (Default Wood, Stone, Green Marble, Blue, Walnut + the
  c527p / ejgfv / neo / bases / tournament piece sets) can be downloaded
  from chess.com's public theme CDN into `assets/online/` with one click.
* **Premoves** (orange highlights), drag & drop + click-click moves,
  right-click arrows and square marks, move animation, sounds,
  takeback, hints (best-move arrow), board flip, PGN export.
* Works fully offline (the opening book and all themes are bundled).

## Windows install (5 minutes)

1. **Install Python 3.10+** from [python.org](https://python.org)
   (tick "Add python.exe to PATH").
2. **(Optional) Download Stockfish** from [stockfishchess.org](https://stockfishchess.org/download/)
   (the Windows x86-64 build) if you want to play offline — with internet the
   app uses the free [chess-api.com](https://chess-api.com/) cloud Stockfish 19
   automatically. Unzip it anywhere — e.g. next to this folder,
   or in `chess-desktop/stockfish/`.
3. Open a terminal in this folder and run:

```bat
pip install -r requirements.txt
python main.py
```

The app finds `stockfish*.exe` automatically (app folder, `stockfish/` subfolder,
or PATH). If it can't, use **Locate Stockfish…** on the start screen.
No Stockfish? The app still runs with a weak **built-in engine** so you can
try everything — but install Stockfish for real strength and accurate review.

> **DirectX 10 / old GPU note:** the whole UI is drawn with Qt's CPU raster
> painter — no OpenGL, no DirectX requirement at all. It runs on any Windows
> PC (including DirectX 10-era GPUs, remote desktop, VMs).

### Optional: single .exe

```bat
pip install pyinstaller
pyinstaller --noconfirm --windowed --name ChessDesktop --add-data "assets;assets" --add-data "tools;tools" main.py
```

## Linux / macOS

```bash
sudo apt install stockfish        # or brew install stockfish
pip install -r requirements.txt
python main.py
```

## How classification & accuracy work

Chess.com's exact algorithms (CAPS2, Classification V2) are proprietary, so
this app implements the best publicly documented equivalents:

* Every engine eval is converted to a **win probability** with the logistic
  curve published by Lichess: `win% = 50 + 50·(2/(1+e^(−0.00368208·cp))−1)`
  (mate scores count as ±1000 cp).
* A move is graded by the **expected points it gave up** vs the engine's best
  move, using Chess.com's published bands:
  Best 0.00 · Excellent ≤0.02 · Good ≤0.05 · Inaccuracy ≤0.10 · Mistake ≤0.20
  · Blunder >0.20.
* **Brilliant / Great / Miss** follow Chess.com's published definitions
  (piece sacrifice; the only good move; failing to punish a mistake) with the
  same rating-based generosity for lower-rated players.
* **Book** moves come from the bundled ECO book (compiled from the lichess
  `chess-openings` database, 3,800+ lines).
* **Accuracy** uses the published Lichess per-move curve
  `103.1668·e^(−0.04354·win%lost) − 3.1669`, and the game score is the average
  of a volatility-weighted mean and a harmonic mean of the move scores.

Engine depth for live feedback is ~12; the full Game Review runs at depth 16
(30–90 seconds for a long game).

## Project layout

```
chess-desktop/
├── main.py               entry point
├── requirements.txt
├── app/
│   ├── engine.py         UCI/Stockfish wrapper + worker threads + levels
│   ├── game.py           game state, clocks, results, PGN
│   ├── themes.py         board & piece themes (+ chess.com online pack)
│   ├── sounds.py         move sounds
│   ├── config.py         saved settings
│   ├── analysis/
│   │   ├── winprob.py    win-probability + accuracy math
│   │   ├── classifier.py chess.com move classification
│   │   ├── book.py       opening book ("Book" moves)
│   │   └── reviewer.py   full-game review
│   └── ui/               board widget, eval bar, eval graph, screens...
├── assets/
│   ├── boards/           generated board textures
│   ├── pieces/           5 SVG piece sets
│   ├── sounds/           generated WAV sounds
│   └── book/openings.json.gz
└── tools/
    ├── generate_assets.py   regenerates boards & sounds
    ├── build_book.py        rebuilds the opening book
    ├── mock_stockfish.py    built-in weak UCI engine (fallback/testing)
    └── screenshot.py        headless UI test harness
```

## Tests

```bash
python tests/test_analysis.py        # classification/accuracy/book (no Qt)
QT_QPA_PLATFORM=offscreen python tools/screenshot.py /tmp/shots   # UI harness
```
