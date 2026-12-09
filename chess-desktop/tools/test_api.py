#!/usr/bin/env python3
"""
Offline tests for the chess-api.com backend (mock HTTP server), the response
parser, the fallback chain and the classification icon set.

Run:  LD_LIBRARY_PATH=/tmp/stubs QT_QPA_PLATFORM=offscreen python tools/test_api.py
"""
import json
import os
import sys
import threading
import time

sys.stdout.reconfigure(line_buffering=True)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
sys.path.insert(0, ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import chess  # noqa: E402

from app.chessapi import (ApiError, ApiMove, RemoteEngine, parse_response,  # noqa: E402
                          post_position, pv_to_san)

CHECKS = []


def check(name, cond, detail=""):
    CHECKS.append((name, bool(cond)))
    print(("PASS  " if cond else "FAIL  ") + name + (f"   [{detail}]" if detail else ""))


# ---------------------------------------------------------------------------
# mock chess-api.com server
# ---------------------------------------------------------------------------
class MockApi:
    """Mimics POST /v1: returns bestmove-style entries computed with
    python-chess so every move is legal for the posted FEN."""

    def __init__(self):
        from http.server import BaseHTTPRequestHandler, HTTPServer
        self.requests = []
        api = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                n = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(n).decode("utf-8")
                req = json.loads(body)
                api.requests.append(req)
                resp = api.make_response(req)
                raw = json.dumps(resp).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self.httpd = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}/v1"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def make_response(self, req):
        board = chess.Board(req["fen"])
        legal = list(board.legal_moves)
        want = max(1, min(int(req.get("variants", 1)), len(legal)))
        entries = []
        for i, mv in enumerate(legal[:want]):
            b = board.copy(stack=False)
            b.push(mv)
            # crude "eval": material of the resulting position
            vals = {1: 1, 2: 3, 3: 3, 4: 5, 5: 9, 6: 0}
            mat = sum(vals[p.piece_type] * (1 if p.color == chess.WHITE else -1)
                      for p in b.piece_map().values())
            cp = mat * 100 + (50 - i * 25)
            entries.append({
                "type": "bestmove",
                "move": mv.uci(), "lan": mv.uci(),
                "san": board.san(mv),
                "eval": cp / 100.0, "centipawns": str(cp),
                "mate": None,
                "winChance": 50.0 + cp / 40.0,
                "depth": int(req.get("depth", 12)),
                "continuationArr": [mv.uci()],
            })
        return entries if want > 1 else entries[0]

    def close(self):
        self.httpd.shutdown()


def dead_url():
    return "http://127.0.0.1:9/v1"


# ---------------------------------------------------------------------------
def main():
    # ------------------------------------------------ parser
    m = parse_response({"type": "bestmove", "lan": "e2e4", "eval": 0.35,
                        "depth": 12, "continuationArr": ["e2e4", "e7e5"]})
    check("parse single dict", len(m) == 1 and m[0].uci == "e2e4"
          and abs(m[0].cp_white - 35.0) < 1e-6, str(m[0]))

    m = parse_response([
        {"type": "move", "lan": "e2e4", "eval": 0.2, "depth": 8},
        {"type": "move", "lan": "e2e4", "eval": 0.3, "depth": 11},
        {"type": "bestmove", "lan": "e2e4", "eval": 0.35, "depth": 12},
        {"type": "bestmove", "lan": "d2d4", "eval": 0.28, "depth": 12},
    ])
    check("parse list, dedupe progressive updates",
          len(m) == 2 and m[0].uci == "e2e4" and abs(m[0].cp_white - 35) < 1e-6
          and m[1].uci == "d2d4", str([(x.uci, x.cp_white) for x in m]))

    m = parse_response('{"type": "bestmove", "move": "g1f3", "centipawns": "12", '
                       '"mate": null}\n')
    check("parse NDJSON text", len(m) == 1 and m[0].uci == "g1f3"
          and m[0].cp_white == 12.0)

    m = parse_response({"type": "bestmove", "mate": -5, "move": "h7h6"})
    check("mate sign preserved (black mates)",
          m[0].mate_white == -5 and m[0].cp_white == -1000.0, str(m[0].cp_white))

    try:
        m = parse_response([{"type": "info", "error": "depth too high"}])
        raised = False
    except ApiError:
        m = None
        raised = True
    check("info-only response raises ApiError", raised)

    b = chess.Board()
    san = pv_to_san(b, ["e2e4", "e7e5", "g1f3"])
    check("pv_to_san converts", san == "e4 e5 Nf3", san)
    san = pv_to_san(b, ["e7e5", "e2e4"])
    check("pv_to_san tolerates missing first ply", san in ("e5 e4", "e4"), san)

    # ------------------------------------------------ live mock server
    from app.engine import LEVELS
    lv = {l.key: l for l in LEVELS}
    api = MockApi()
    try:
        data = post_position({"fen": chess.STARTING_FEN, "variants": 1,
                              "depth": 10}, url=api.url, timeout=5)
        legal = {m.uci() for m in chess.Board().legal_moves}
        check("post_position roundtrip",
              isinstance(data, dict) and data.get("lan") in legal,
              str(data.get("move") if isinstance(data, dict) else "?"))

        eng = RemoteEngine(url=api.url)
        board = chess.Board()
        lines = eng.analyse(board, multipv=3, depth=10)
        check("RemoteEngine.analyse maps lines",
              len(lines) == 3 and all(l.uci for l in lines),
              str([(l.uci, l.cp_white) for l in lines]))
        check("lines carry SAN pv", all(l.pv_san for l in lines),
              lines[0].pv_san)

        mv = eng.choose_move(board, lv["advanced"], rng=__import__("random").Random(1))
        check("advanced plays the best API line",
              mv.uci() == lines[0].uci, f"{mv.uci()} vs {lines[0].uci}")

        moves = set()
        for seed in range(12):
            mv = eng.choose_move(board, lv["beginner"],
                                 rng=__import__("random").Random(seed))
            moves.add(mv.uci())
        check("beginner varies its moves", len(moves) >= 2, str(moves))

        # legality of everything the API mapping produced
        check("all analyse moves legal", all(
            chess.Move.from_uci(l.uci) in board.legal_moves for l in lines))
    finally:
        api.close()

    # ------------------------------------------------ fallback chain
    from app.engine import Engine, builtin_engine_command
    statuses = []
    eng = RemoteEngine(url=dead_url(),
                       fallback_factory=lambda: Engine(builtin_engine_command()),
                       on_status=statuses.append)
    board = chess.Board()
    t0 = time.time()
    mv = eng.choose_move(board, lv["advanced"])
    dt = time.time() - t0
    check("dead API falls back to local engine",
          mv in board.legal_moves and dt < 20.0, f"{mv.uci()} in {dt:.1f}s")
    check("fallback status reported", any("unreachable" in s for s in statuses),
          "; ".join(statuses)[:80])
    lines = eng.analyse(board, multipv=2, depth=3)
    check("analyse falls back too", bool(lines) and lines[0].uci,
          lines[0].uci if lines else "")

    # ------------------------------------------------ service + review closure
    from PySide6.QtWidgets import QApplication
    app = QApplication(sys.argv[:1])
    from app.chessapi import RemoteEngineService
    from app.analysis.reviewer import review_game

    svc = RemoteEngineService(fallback_path=builtin_engine_command(),
                              name="api-test", url=api_url_dead())
    results = []
    svc.finished_job.connect(lambda r: results.append(r))
    svc.start()
    fen = chess.STARTING_FEN

    def review_job(engine):
        boards = [chess.Board(fen)]
        mv = chess.Move.from_uci("e2e4")
        boards.append(chess.Board(fen))
        boards[1].push(mv)
        def an(board, multipv):
            return engine.analyse(board, multipv=multipv, depth=3)
        return review_game(boards, [mv], an, multipv=2)

    svc.submit("review:1", "review", review_job)
    end = time.time() + 60
    while time.time() < end and not results:
        app.processEvents()
        time.sleep(0.02)
    app.processEvents()
    ok = bool(results) and results[0].error == "" and results[0].payload is not None
    check("service review closure works (via fallback)", ok,
          results[0].error[:60] if results else "no result")
    svc.stop()

    # ------------------------------------------------ icons
    from app.analysis.classifier import LABEL_ORDER
    from app.ui.moveicons import icon_path, label_pixmap
    missing = [l for l in LABEL_ORDER if not icon_path(l)]
    check("all 11 classification SVGs present", not missing, str(missing))
    bad = []
    for l in LABEL_ORDER:
        pm = label_pixmap(l, 24)
        if pm.isNull():
            bad.append(l)
    check("all icons render to QPixmap", not bad, str(bad))

    failed = [n for n, ok in CHECKS if not ok]
    print(f"\n{len(CHECKS) - len(failed)}/{len(CHECKS)} checks passed")
    if failed:
        print("FAILED:", *failed, sep="\n  ")
        os._exit(1)
    print("ALL API/ICON CHECKS PASSED")
    os._exit(0)


def api_url_dead():
    return dead_url()


if __name__ == "__main__":
    main()
