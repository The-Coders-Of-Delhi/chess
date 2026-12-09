"""
Stockfish (UCI) integration.

- Finds the Stockfish executable on the system (Windows/macOS/Linux).
- `Engine` is a blocking wrapper used inside worker threads.
- `EngineService` runs one engine in a QThread with a job queue so the GUI
  never freezes while the engine thinks (AI moves, live analysis, review).

Difficulty levels map to Stockfish's UCI_LimitStrength / UCI_Elo for real
playing strength, and to shallow noisy search for the beginner levels
(Stockfish's Elo floor is ~1320).
"""
import glob
import math
import os
import queue
import random
import shutil
from dataclasses import dataclass, field
from typing import Callable, List, Optional

import chess
import chess.engine

from .analysis.reviewer import Line

ENGINE_NAMES_WINDOWS = [
    "stockfish.exe",
    "stockfish-windows-x86-64-universal.exe",
    "stockfish-windows-x86-64-avx2.exe",
    "stockfish-windows-x86-64-sse41-popcnt.exe",
    "stockfish-windows-x86-64.exe",
]
ENGINE_NAMES_UNIX = [
    "stockfish",
    "stockfish-macos-m1",
    "stockfish-macos",
    "stockfish-ubuntu-x86-64",
    "stockfish-ubuntu-20.04-x86-64",
]


@dataclass
class Level:
    key: str
    name: str
    elo_label: str
    description: str
    mode: str                       # 'random' | 'noisy' | 'elo' | 'max'
    random_chance: float = 0.0
    depth: int = 1
    temperature: float = 0.0        # cp spread for noisy choice
    uci_elo: Optional[int] = None
    movetime_ms: int = 800          # engine search budget
    min_delay_ms: int = 1500        # visible "thinking" pause (chess.com-like)
    api_depth: int = 12             # search depth for chess-api.com (cloud)


LEVELS: List[Level] = [
    Level("beginner", "Beginner", "~600", "Plays casual, often random \u00b7 thinks ~1s",
          "random", random_chance=0.55, depth=1, temperature=400,
          movetime_ms=400, min_delay_ms=1100, api_depth=6),
    Level("easy", "Easy", "~1000", "Simple tactics, regular mistakes \u00b7 thinks ~1.5s",
          "noisy", depth=2, temperature=320,
          movetime_ms=600, min_delay_ms=1400, api_depth=8),
    Level("intermediate", "Intermediate", "~1500", "Club-player strength \u00b7 thinks ~1.7s",
          "noisy", depth=4, temperature=180,
          movetime_ms=900, min_delay_ms=1700, api_depth=10),
    Level("advanced", "Advanced", "~2000", "Strong club player \u00b7 thinks ~2s",
          "elo", uci_elo=2000, movetime_ms=1200, min_delay_ms=2000, api_depth=13),
    Level("expert", "Expert", "~2400", "Expert strength \u00b7 thinks ~2.3s",
          "elo", uci_elo=2300, movetime_ms=1500, min_delay_ms=2300, api_depth=15),
    Level("master", "Master", "~2700", "Near-master play \u00b7 thinks ~2.6s",
          "elo", uci_elo=2500, movetime_ms=1800, min_delay_ms=2600, api_depth=17),
    Level("max", "Maximum", "2900+", "Full Stockfish 19 strength \u00b7 thinks ~2.8s",
          "max", movetime_ms=2500, min_delay_ms=2800, api_depth=18),
]


def level_by_key(key: str) -> Level:
    for lv in LEVELS:
        if lv.key == key:
            return lv
    return LEVELS[2]


# ---------------------------------------------------------------------------
# engine discovery
# ---------------------------------------------------------------------------
def _search_dir(directory: str) -> Optional[str]:
    if not directory or not os.path.isdir(directory):
        return None
    names = ENGINE_NAMES_WINDOWS + ENGINE_NAMES_UNIX
    for name in names:
        p = os.path.join(directory, name)
        if os.path.isfile(p):
            return p
    for p in sorted(glob.glob(os.path.join(directory, "stockfish*"))):
        if os.path.isfile(p):
            return p
    return None


def find_engine(configured=None) -> Optional[str]:
    """Locate a Stockfish executable. Returns None when not found."""
    if isinstance(configured, str) and os.path.isfile(configured):
        return configured
    app_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    found = _search_dir(os.path.join(app_dir, "stockfish"))
    if found:
        return found
    found = _search_dir(app_dir)
    if found:
        return found
    for name in ENGINE_NAMES_WINDOWS + ENGINE_NAMES_UNIX:
        p = shutil.which(name)
        if p:
            return p
    return None


def builtin_engine_command():
    """The bundled weak engine (tools/mock_stockfish.py) as a UCI command."""
    import sys
    app_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    script = os.path.join(app_dir, "tools", "mock_stockfish.py")
    return [sys.executable, os.path.abspath(script)]


# ---------------------------------------------------------------------------
# blocking engine wrapper (used inside worker threads)
# ---------------------------------------------------------------------------
class Engine:
    def __init__(self, path):
        self.path = path
        self._engine = chess.engine.SimpleEngine.popen_uci(path)
        self.name = self._engine.id.get("name", "Stockfish")
        self._elo_set = None

    # -- configuration ---------------------------------------------------
    def configure(self, elo: Optional[int] = None, threads: Optional[int] = None,
                  hash_mb: Optional[int] = None):
        opts = self._engine.options
        if threads is not None and "Threads" in opts:
            try:
                self._engine.configure({"Threads": max(1, int(threads))})
            except Exception:
                pass
        if hash_mb is not None and "Hash" in opts:
            try:
                self._engine.configure({"Hash": max(1, int(hash_mb))})
            except Exception:
                pass
        self.set_elo(elo)

    def set_elo(self, elo: Optional[int]):
        if self._elo_set == elo:
            return
        opts = self._engine.options
        try:
            if elo is not None and "UCI_LimitStrength" in opts:
                self._engine.configure({"UCI_LimitStrength": True})
                if "UCI_Elo" in opts:
                    self._engine.configure({"UCI_Elo": int(elo)})
            elif "UCI_LimitStrength" in opts:
                self._engine.configure({"UCI_LimitStrength": False})
        except Exception:
            pass
        self._elo_set = elo

    # -- analysis --------------------------------------------------------
    def analyse(self, board: chess.Board, multipv: int = 2,
                depth: Optional[int] = None,
                movetime: Optional[float] = None) -> List[Line]:
        # terminal positions have no engine score; handle them directly
        if not any(board.legal_moves):
            if board.is_checkmate():
                cp = -1000.0 if board.turn == chess.WHITE else 1000.0
                mate = -1 if board.turn == chess.WHITE else 1
            else:
                cp, mate = 0.0, None
            return [Line(cp, mate, "", "")]
        limit = chess.engine.Limit(depth=depth, time=movetime)
        results = self._engine.analyse(board, limit, multipv=max(1, multipv))
        if isinstance(results, dict):
            results = [results]
        lines = []
        for info in results:
            score = info.get("score")
            if score is None:
                continue
            pov = score.white()
            mate = pov.mate()
            if mate is not None:
                cp = 1000.0 * (1 if mate > 0 else -1)
            else:
                cp = float(max(-1000, min(1000, pov.score() or 0)))
            pv = info.get("pv") or []
            uci = pv[0].uci() if pv else ""
            try:
                pv_san = board.variation_san(pv[:10]) if pv else ""
            except ValueError:
                pv_san = ""
            lines.append(Line(cp, mate, uci, pv_san))
        return lines

    # -- move choice (difficulty levels) ---------------------------------
    def choose_move(self, board: chess.Board, level: Level,
                    think_ms: Optional[int] = None,
                    rng: Optional[random.Random] = None) -> chess.Move:
        rng = rng or random.Random()
        legal = list(board.legal_moves)
        if not legal:
            raise ValueError("no legal moves")

        if level.mode == "random" and rng.random() < level.random_chance:
            return rng.choice(legal)

        if level.mode in ("random", "noisy"):
            self.set_elo(None)
            results = self._engine.analyse(board, chess.engine.Limit(depth=level.depth),
                                           multipv=min(4, len(legal)))
            if isinstance(results, dict):
                results = [results]
            scored = []
            for info in results:
                mv = (info.get("pv") or [None])[0]
                if mv is None:
                    continue
                sc = info["score"].pov(board.turn)
                cp = 1000.0 if sc.mate() == 1 else (-1000.0 if sc.mate() == -1
                                                    else float(sc.score() or 0))
                scored.append((mv, cp))
            if not scored:
                return rng.choice(legal)
            best = max(c for _, c in scored)
            temp = max(1.0, level.temperature)
            weights = [math.exp((c - best) / temp) for _, c in scored]
            pick = rng.choices([m for m, _ in scored], weights=weights, k=1)[0]
            return pick

        # elo / max strength
        self.set_elo(level.uci_elo if level.mode == "elo" else None)
        seconds = (think_ms if think_ms is not None else level.movetime_ms) / 1000.0
        seconds = max(0.05, seconds)
        result = self._engine.play(board, chess.engine.Limit(time=seconds))
        return result.move or rng.choice(legal)

    def close(self):
        try:
            self._engine.quit()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Qt service: one engine on a worker thread with a job queue
# ---------------------------------------------------------------------------
@dataclass
class JobResult:
    tag: str
    kind: str
    payload: object = None
    error: str = ""


try:
    from PySide6.QtCore import QObject, QThread, Signal, Slot

    class EngineService(QObject):
        """Runs an Engine inside a QThread. Submit jobs with submit(); results
        come back on the finished_job signal (never blocks the GUI)."""

        finished_job = Signal(object)      # JobResult
        status_changed = Signal(str)

        def __init__(self, engine_path, parent=None, name="engine"):
            super().__init__(parent)
            self.engine_path = engine_path      # executable path or command list
            self.name = name
            self._queue: "queue.Queue[Optional[tuple]]" = queue.Queue()
            self._thread = QThread(self)
            self._worker = _EngineWorker(engine_path, self._queue)
            self._worker.moveToThread(self._thread)
            self._worker.job_done.connect(self.finished_job)
            self._worker.status.connect(self.status_changed)
            self._thread.started.connect(self._worker.loop)
            self._started = False

        def start(self):
            if not self._started:
                self._started = True
                self._thread.start()

        def stop(self):
            if self._started:
                self._queue.put(None)
                self._thread.quit()
                self._thread.wait(4000)
                self._started = False

        def submit(self, tag: str, kind: str, fn: Callable[[Engine], object]):
            self._queue.put((tag, kind, fn))

        # convenience helpers -------------------------------------------
        def submit_analyse(self, tag: str, board: chess.Board, multipv: int = 2,
                           depth: Optional[int] = None,
                           movetime: Optional[float] = None):
            fen = board.fen()
            def job(engine: Engine):
                b = chess.Board(fen)
                return engine.analyse(b, multipv=multipv, depth=depth, movetime=movetime)
            self.submit(tag, "analyse", job)

        def submit_play(self, tag: str, board: chess.Board, level: Level,
                        think_ms: Optional[int] = None, seed: Optional[int] = None):
            fen = board.fen()
            def job(engine: Engine):
                b = chess.Board(fen)
                rng = random.Random(seed)
                return engine.choose_move(b, level, think_ms=think_ms, rng=rng)
            self.submit(tag, "play", job)

    class _EngineWorker(QObject):
        job_done = Signal(object)
        status = Signal(str)

        def __init__(self, engine_path, q):
            super().__init__()
            self.engine_path = engine_path
            self.q = q

        @Slot()
        def loop(self):
            engine = None
            try:
                engine = Engine(self.engine_path)
                self.status.emit(f"{engine.name} ready")
            except Exception as exc:
                self.status.emit(f"engine error: {exc}")
            while True:
                job = self.q.get()
                if job is None:
                    break
                tag, kind, fn = job
                if engine is None:
                    self.job_done.emit(JobResult(tag, kind, None, "engine unavailable"))
                    continue
                try:
                    payload = fn(engine)
                    self.job_done.emit(JobResult(tag, kind, payload))
                except Exception as exc:  # noqa: BLE001
                    self.job_done.emit(JobResult(tag, kind, None, str(exc)))
            if engine is not None:
                engine.close()

except ImportError:  # allow importing this module without PySide6 (tests)
    pass
