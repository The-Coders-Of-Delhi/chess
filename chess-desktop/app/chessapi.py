"""
chess-api.com backend: free cloud Stockfish 19 (POST /v1).

`RemoteEngine` duck-types `engine.Engine` (analyse / choose_move / close) so
every existing job closure (play, live analysis, review, hints) works with it
unchanged.  When the API is unreachable it falls back to a local UCI engine.

API reference: https://chess-api.com/  (POST json {fen, variants, depth,
maxThinkingTime, searchmoves} -> eval / mate / move / continuationArr ...).

The endpoint can be overridden with the CHESS_API_URL environment variable
(used by the offline tests).
"""
import json
import math
import os
import queue
import random
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Callable, List, Optional

import chess

from .analysis.reviewer import Line
from .engine import Engine, Level

CHESS_API_URL = os.environ.get("CHESS_API_URL", "https://chess-api.com/v1")
USER_AGENT = "chess-desktop/1.1 (Qt chess app; github.com/The-Coders-Of-Delhi/chess)"
MAX_VARIANTS = 5
MAX_DEPTH = 18
MAX_THINK_MS = 100          # free-tier cap


class ApiError(RuntimeError):
    """The chess-api.com service failed or answered garbage."""


# ---------------------------------------------------------------------------
# HTTP + response parsing
# ---------------------------------------------------------------------------
def post_position(payload: dict, *, url: Optional[str] = None,
                  timeout: float = 12.0, retries: int = 1):
    """POST one analysis request; return parsed JSON (dict or list)."""
    url = url or CHESS_API_URL
    body = json.dumps(payload).encode("utf-8")
    last = ""
    for attempt in range(retries + 1):
        req = urllib.request.Request(
            url, data=body,
            headers={"Content-Type": "application/json",
                     "Accept": "application/json",
                     "User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", "replace")
            try:
                return json.loads(raw)
            except json.JSONDecodeError:
                # tolerate NDJSON-style streaming replies
                entries = [json.loads(ln) for ln in raw.splitlines()
                           if ln.strip().startswith("{")]
                if entries:
                    return entries
                raise ApiError(f"unparseable response: {raw[:120]!r}")
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                detail = exc.read().decode("utf-8", "replace")[:160]
            except Exception:
                pass
            last = f"HTTP {exc.code} {detail}"
            if exc.code < 500 and attempt >= retries:
                raise ApiError(last)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last = f"network error: {exc}"
        if attempt < retries:
            time.sleep(0.3)
    raise ApiError(last)


@dataclass
class ApiMove:
    cp_white: float
    mate_white: Optional[int]
    uci: str
    pv_uci: List[str] = field(default_factory=list)
    san: str = ""
    depth: int = 0
    win_chance: Optional[float] = None
    type: str = ""


def _entry_move(e: dict) -> Optional[ApiMove]:
    uci = e.get("lan") or e.get("move") or ""
    if not uci and e.get("from") and e.get("to"):
        promo = e.get("promotion") or ""
        uci = f"{e['from']}{e['to']}{promo}"
    has_eval = any(k in e for k in ("eval", "centipawns", "mate", "winChance"))
    if not uci and not has_eval:
        return None

    mate = e.get("mate")
    mate_white = int(mate) if isinstance(mate, (int, float)) else None
    if mate_white is not None and "eval" not in e and "centipawns" not in e:
        cp = 1000.0 * (1 if mate_white > 0 else -1)
    else:
        cp_raw = e.get("centipawns")
        try:
            cp = float(cp_raw) if cp_raw is not None else float(e.get("eval", 0.0)) * 100.0
        except (TypeError, ValueError):
            cp = 0.0
        if mate_white is not None:
            cp = 1000.0 * (1 if mate_white > 0 else -1)
        else:
            cp = max(-1000.0, min(1000.0, cp))

    pv = [str(m) for m in (e.get("continuationArr") or []) if isinstance(m, str)]
    return ApiMove(cp_white=cp, mate_white=mate_white, uci=str(uci), pv_uci=pv,
                   san=str(e.get("san") or ""), depth=int(e.get("depth") or 0),
                   win_chance=e.get("winChance"),
                   type=str(e.get("type") or ""))


def parse_response(data) -> List[ApiMove]:
    """Accept every shape the service may answer with."""
    if isinstance(data, (str, bytes)):
        text = data.decode("utf-8", "replace") if isinstance(data, bytes) else data
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            data = [json.loads(ln) for ln in text.splitlines()
                    if ln.strip().startswith("{")]
    entries: List[dict] = []
    if isinstance(data, dict):
        for key in ("variants", "lines", "data", "results"):
            if isinstance(data.get(key), list):
                entries = [e for e in data[key] if isinstance(e, dict)]
                break
        if not entries:
            entries = [data]
    elif isinstance(data, list):
        entries = [e for e in data if isinstance(e, dict)]
    else:
        raise ApiError(f"unexpected response type: {type(data).__name__}")

    moves: List[ApiMove] = []
    errors = []
    for e in entries:
        if e.get("type") == "info":
            if e.get("error") or e.get("text"):
                errors.append(str(e.get("error") or e.get("text")))
            continue
        m = _entry_move(e)
        if m is not None:
            moves.append(m)

    # progressive duplicates: keep the deepest/latest entry per move;
    # a final 'bestmove' entry wins over intermediate 'move' entries
    best: "dict[str, ApiMove]" = {}
    order: List[str] = []
    for m in moves:
        key = m.uci or f"#{len(order)}"
        if key not in best:
            order.append(key)
        prev = best.get(key)
        if prev is None or (m.type == "bestmove") or (m.depth >= prev.depth):
            best[key] = m
    result = [best[k] for k in order]
    if not result and errors:
        raise ApiError("; ".join(errors[:2]))
    return result


def pv_to_san(board: chess.Board, uci_moves: List[str]) -> str:
    """Convert a UCI variation to SAN for display; stops at the first
    illegal ply.  Handles continuation arrays that do or don't include the
    first move."""
    if not uci_moves:
        return ""
    best_san = ""
    for cand in (uci_moves, uci_moves[1:]):
        b = board.copy(stack=False)
        sans = []
        ok = True
        for u in cand:
            try:
                mv = chess.Move.from_uci(u)
                if mv not in b.legal_moves:
                    ok = False
                    break
                sans.append(b.san(mv))
                b.push(mv)
            except (ValueError, AssertionError):
                ok = False
                break
        if len(sans) > len(best_san.split()):
            best_san = " ".join(sans)
        if ok and sans:
            break
    return best_san


# ---------------------------------------------------------------------------
# engine-compatible facade
# ---------------------------------------------------------------------------
class RemoteEngine:
    """Duck-types `engine.Engine`: analyse() / choose_move() / close()."""

    def __init__(self, url: Optional[str] = None,
                 fallback_factory: Optional[Callable[[], Engine]] = None,
                 on_status: Optional[Callable[[str], None]] = None):
        self.url = url or CHESS_API_URL
        self._fallback_factory = fallback_factory
        self._fallback: Optional[Engine] = None
        self._on_status = on_status
        self._fail_count = 0
        self._cooldown_until = 0.0

    # -- local fallback ---------------------------------------------------
    def _get_fallback(self) -> Engine:
        if self._fallback is None:
            if self._fallback_factory is None:
                raise ApiError("chess-api.com unreachable and no local engine")
            self._fallback = self._fallback_factory()
            name = getattr(self._fallback, "name", "Stockfish")
            if self._on_status:
                self._on_status(
                    f"chess-api.com unreachable \u2014 using local {name}")
        return self._fallback

    def _note_failure(self):
        # open the circuit immediately: one failed request already costs
        # seconds, and a dead network must never stall the whole game
        self._fail_count += 1
        if self._fail_count >= 1:
            self._cooldown_until = time.monotonic() + 120.0
            self._fail_count = 0

    def _note_success(self):
        self._fail_count = 0
        self._cooldown_until = 0.0

    # -- analysis ---------------------------------------------------------
    def _api_analyse(self, board: chess.Board, multipv: int,
                     depth: Optional[int], movetime: Optional[float]) -> List[Line]:
        payload = {
            "fen": board.fen(),
            "variants": max(1, min(MAX_VARIANTS, multipv)),
            "depth": max(2, min(MAX_DEPTH, depth or 12)),
            "maxThinkingTime": max(20, min(MAX_THINK_MS,
                                           int((movetime or 0.5) * 1000))),
        }
        data = post_position(payload, url=self.url)
        api_moves = parse_response(data)
        if not api_moves:
            raise ApiError("service returned no moves")
        lines = []
        for m in api_moves[: max(1, multipv)]:
            pv = [m.uci] + [u for u in m.pv_uci if u != m.uci] if m.uci else m.pv_uci
            pv_san = pv_to_san(board, pv)
            lines.append(Line(m.cp_white, m.mate_white, m.uci, pv_san))
        return lines

    def analyse(self, board: chess.Board, multipv: int = 2,
                depth: Optional[int] = None,
                movetime: Optional[float] = None) -> List[Line]:
        # terminal positions have no engine score; handle directly
        if not any(board.legal_moves):
            if board.is_checkmate():
                cp = -1000.0 if board.turn == chess.WHITE else 1000.0
                mate = -1 if board.turn == chess.WHITE else 1
            else:
                cp, mate = 0.0, None
            return [Line(cp, mate, "", "")]
        if time.monotonic() >= self._cooldown_until:
            try:
                result = self._api_analyse(board, multipv, depth, movetime)
                self._note_success()
                return result
            except ApiError:
                self._note_failure()
        return self._get_fallback().analyse(board, multipv=multipv,
                                            depth=depth, movetime=movetime)

    # -- move choice (difficulty levels) ----------------------------------
    def _api_move(self, board: chess.Board, level: Level,
                  think_ms: Optional[int], rng: random.Random) -> chess.Move:
        legal = list(board.legal_moves)
        if not legal:
            raise ValueError("no legal moves")
        if level.mode == "random" and rng.random() < level.random_chance:
            return rng.choice(legal)

        want = 1 if level.mode in ("elo", "max") else min(4, len(legal))
        payload = {
            "fen": board.fen(),
            "variants": max(1, min(MAX_VARIANTS, want)),
            "depth": max(2, min(MAX_DEPTH, getattr(level, "api_depth", 12))),
            "maxThinkingTime": MAX_THINK_MS,
        }
        data = post_position(payload, url=self.url)
        api_moves = parse_response(data)
        if not api_moves:
            raise ApiError("service returned no moves")

        sign = 1.0 if board.turn == chess.WHITE else -1.0
        scored = []
        for m in api_moves:
            try:
                mv = chess.Move.from_uci(m.uci)
            except ValueError:
                continue
            if mv not in legal:
                continue
            scored.append((mv, m.cp_white * sign))
        if not scored:
            raise ApiError("service returned only illegal moves")

        if level.mode in ("elo", "max"):
            return scored[0][0]

        # random / noisy: strength-scaled softmax over the candidate lines
        best = max(c for _, c in scored)
        temp = max(1.0, level.temperature)
        weights = [math.exp((c - best) / temp) for _, c in scored]
        return rng.choices([m for m, _ in scored], weights=weights, k=1)[0]

    def choose_move(self, board: chess.Board, level: Level,
                    think_ms: Optional[int] = None,
                    rng: Optional[random.Random] = None) -> chess.Move:
        rng = rng or random.Random()
        if time.monotonic() >= self._cooldown_until:
            try:
                result = self._api_move(board, level, think_ms, rng)
                self._note_success()
                return result
            except ApiError:
                self._note_failure()
        return self._get_fallback().choose_move(board, level, think_ms=think_ms,
                                                rng=rng)

    def close(self):
        if self._fallback is not None:
            try:
                self._fallback.close()
            except Exception:
                pass
            self._fallback = None


# ---------------------------------------------------------------------------
# Qt service: same job protocol as engine.EngineService
# ---------------------------------------------------------------------------
@dataclass
class JobResult:
    tag: str
    kind: str
    payload: object = None
    error: str = ""


try:
    from PySide6.QtCore import QObject, QThread, Signal, Slot

    class RemoteEngineService(QObject):
        """Job queue on a worker thread; closures receive a RemoteEngine."""

        finished_job = Signal(object)      # JobResult
        status_changed = Signal(str)

        def __init__(self, fallback_path=None, parent=None, name="api",
                     url: Optional[str] = None):
            super().__init__(parent)
            self.name = name
            self.url = url or CHESS_API_URL
            self._queue: "queue.Queue" = queue.Queue()
            self._thread = QThread(self)
            self._worker = _ApiWorker(self.url, fallback_path, self._queue)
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

        def submit(self, tag: str, kind: str, fn):
            self._queue.put((tag, kind, fn))

        # convenience helpers (same signatures as EngineService) ---------
        def submit_analyse(self, tag: str, board: chess.Board, multipv: int = 2,
                           depth: Optional[int] = None,
                           movetime: Optional[float] = None):
            fen = board.fen()
            def job(engine):
                return engine.analyse(chess.Board(fen), multipv=multipv,
                                      depth=depth, movetime=movetime)
            self.submit(tag, "analyse", job)

        def submit_play(self, tag: str, board: chess.Board, level: Level,
                        think_ms: Optional[int] = None,
                        seed: Optional[int] = None):
            fen = board.fen()
            def job(engine):
                return engine.choose_move(chess.Board(fen), level,
                                          think_ms=think_ms,
                                          rng=random.Random(seed))
            self.submit(tag, "play", job)

    class _ApiWorker(QObject):
        job_done = Signal(object)
        status = Signal(str)

        def __init__(self, url, fallback_path, q):
            super().__init__()
            self.url = url
            self.fallback_path = fallback_path
            self.q = q

        @Slot()
        def loop(self):
            from .engine import builtin_engine_command

            def fallback_factory():
                path = self.fallback_path or builtin_engine_command()
                return Engine(path)

            engine = RemoteEngine(url=self.url,
                                  fallback_factory=fallback_factory,
                                  on_status=self.status.emit)
            self.status.emit("chess-api.com Stockfish 19 ready")
            while True:
                job = self.q.get()
                if job is None:
                    break
                tag, kind, fn = job
                try:
                    payload = fn(engine)
                    self.job_done.emit(JobResult(tag, kind, payload))
                except Exception as exc:  # noqa: BLE001
                    self.job_done.emit(JobResult(tag, kind, None, str(exc)))
            engine.close()

except ImportError:  # allow importing without PySide6 (pure tests)
    pass
