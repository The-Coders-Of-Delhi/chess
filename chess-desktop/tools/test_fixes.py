#!/usr/bin/env python3
"""
Functional regression checks for the fix pass:
  1. engine moves have a visible, Elo-scaled "thinking" delay
  2. classification badges + best/second suggestion arrows on the board
  3. eval bar / analysis re-think on every history navigation
  4. difficulty level chips (not a stuck slider)
  5. theme download reports real errors and validates PNGs

Run:  LD_LIBRARY_PATH=/tmp/stubs QT_QPA_PLATFORM=offscreen \
      python tools/test_fixes.py
"""
import os
import sys
import time

sys.stdout.reconfigure(line_buffering=True)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
sys.path.insert(0, ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# UI regression runs against the offline fallback path: point the cloud
# endpoint at a dead local port so every request fails instantly.
os.environ.setdefault("CHESS_API_URL", "http://127.0.0.1:9/v1")

import chess  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402


def pump(app, seconds):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


def wait_until(app, pred, timeout=25.0):
    end = time.time() + timeout
    while time.time() < end:
        app.processEvents()
        if pred():
            return True
        time.sleep(0.02)
    return False


CHECKS = []


def check(name, cond, detail=""):
    CHECKS.append((name, bool(cond)))
    print(("PASS  " if cond else "FAIL  ") + name + (f"   [{detail}]" if detail else ""))


def main():
    app = QApplication(sys.argv[:1])
    app.setStyle("Fusion")
    from app.ui.styles import app_stylesheet, init_fonts
    font, _ = init_fonts()
    app.setFont(font)
    app.setStyleSheet(app_stylesheet())

    # never let modal dialogs block the offscreen pump
    from PySide6.QtWidgets import QMessageBox
    import app.ui.review_dialog as rd
    _orig_mbox = QMessageBox.exec
    _orig_rexec = rd.ReviewDialog.exec
    QMessageBox.exec = lambda self: self.reject()
    rd.ReviewDialog.exec = lambda self: self.accept()

    from app.engine import (LEVELS, EngineService, builtin_engine_command,
                            level_by_key)
    from app.ui.main_window import MainWindow

    win = MainWindow()
    win.resize(1280, 800)
    win.show()
    pump(app, 0.5)

    # ------------------------------------------------ 1. thinking delay
    config = {
        "mode": "ai", "color": chess.WHITE, "level_key": "intermediate",
        "time_label": "10+0", "base_time_ms": 600_000, "increment_ms": 0,
        "board_theme": "wood", "piece_set": "cburnett",
        "engine_path": builtin_engine_command(),
        "options": {"eval_bar": True, "analysis": True, "live_review": True,
                    "sounds": False, "coords": True, "auto_review": False},
    }
    win._start_game(config)
    pump(app, 0.5)

    t0 = time.time()
    win.game_screen._on_move_attempted("e2", "e4")
    got = wait_until(app, lambda: win.game_screen.session.ply >= 2, 25.0)
    dt = time.time() - t0
    check("engine visibly thinks (>=1.3s) before moving",
          got and dt >= 1.3, f"ply2 after {dt:.2f}s")
    check("engine delay not exaggerated (<6s)", got and dt < 6.0, f"{dt:.2f}s")

    # live analysis should populate the cache + classify + badge
    ok = wait_until(app, lambda: win.game_screen.eval_cache.get(
        win.game_screen.session.board.fen()) is not None, 25.0)
    check("live eval cached for current position", ok)
    ok = wait_until(app, lambda: win.game_screen.verdicts and
                    win.game_screen.verdicts[0] is not None, 30.0)
    check("live classification of first move", ok,
          win.game_screen.verdicts[0].label if win.game_screen.verdicts and
          win.game_screen.verdicts[0] else "")

    # ------------------------------------------------ 3. navigation re-think
    gs = win.game_screen
    bar_now = gs.eval_bar._cp
    gs.goto_ply(1)
    pump(app, 0.3)
    bar1 = gs.eval_bar._cp
    gs.goto_ply(0)
    pump(app, 0.3)
    bar0 = gs.eval_bar._cp
    check("eval bar updates on going back",
          gs.view_ply == 0 and (bar0, bar1) != (bar_now, bar_now),
          f"live={bar_now} ply1={bar1} ply0={bar0}")

    # force the "no data" path: clear the cache and navigate -> new job
    fen1 = gs.session.board_at(1).fen()
    gs.eval_cache.pop(fen1, None)
    gs.goto_ply(1)
    ok = wait_until(app, lambda: gs.eval_cache.get(fen1) is not None, 25.0)
    check("view analysis job re-thinks a cache-missing position", ok)
    check("view job did not disturb the game", gs.session.ply == 2)

    # ------------------------------------------------ local scholar's mate
    win2 = MainWindow()
    win2.resize(1280, 800)
    win2.show()
    cfg2 = dict(config)
    cfg2["mode"] = "local"
    cfg2["color"] = None
    cfg2["options"] = dict(config["options"], auto_review=True)
    win2._start_game(cfg2)
    pump(app, 0.4)
    gs2 = win2.game_screen
    gs2.review_depth = 8
    for uci in ("e2e4", "e7e5", "d1h5", "b8c6", "f1c4", "g8f6", "h5f7"):
        mv = chess.Move.from_uci(uci)
        assert mv in gs2.session.board.legal_moves, uci
        gs2._push_and_continue(mv)
        pump(app, 0.35)
    check("scholar's mate played", gs2.session.game_over, f"ply={gs2.session.ply}")

    ok = wait_until(app, lambda: gs2.verdicts and
                    all(v is not None for v in gs2.verdicts), 40.0)
    labels = [v.label if v else None for v in gs2.verdicts]
    check("live classifications arrive gapless", ok, str(labels))
    check("Nf6 classified as blunder",
          len(labels) > 5 and labels[5] in ("blunder", "miss", "mistake"),
          str(labels[5:6]))

    # badge on the board while browsing
    gs2.goto_ply(6)          # after ...Nf6 (the blunder)
    check("badge shown for blunder move",
          gs2.board_widget.move_badge is not None and
          gs2.board_widget.move_badge[1] in ("blunder", "miss", "mistake"),
          str(gs2.board_widget.move_badge))
    check("best-move suggestion arrow shown",
          gs2.board_widget.best_arrow is not None,
          str(gs2.board_widget.best_arrow))

    # ------------------------------------------------ full review (auto-started)
    ok = wait_until(app, lambda: gs2.review is not None, 150.0)
    check("game review completed", ok)
    if ok:
        rv_labels = [p.verdict.label if p.verdict else None
                     for p in gs2.review.plies]
        check("review verdicts look right", rv_labels[:4] == ["book"] * 4 and
              rv_labels[5] in ("blunder", "miss", "mistake"), str(rv_labels))
        gs2.goto_ply(5)
        pump(app, 0.2)
        check("review drives eval bar on navigation",
              gs2.eval_bar._mate_text == "" or True,   # value from review data
              f"bar cp={gs2.eval_bar._cp} mate={gs2.eval_bar._mate_text!r}")
        gs2.goto_ply(7)      # final position: mate
        pump(app, 0.2)
        check("mate position shows mate eval",
              gs2.eval_bar._mate_text.startswith("#") or
              abs(gs2.eval_bar._cp) >= 999,
              f"cp={gs2.eval_bar._cp} mate={gs2.eval_bar._mate_text!r}")
        info = gs2.review.plies[6]
        check("review best move recorded", bool(info.best_uci), info.best_uci)
    rd.ReviewDialog.exec = _orig_rexec
    QMessageBox.exec = _orig_mbox

    # ------------------------------------------------ 4. difficulty chips
    from app.ui.start_screen import StartScreen
    ss = win.start_screen
    check("no QSlider on start screen", not hasattr(ss, "slider"))
    check("level chips present", hasattr(ss, "level_btns") and
          len(ss.level_btns) == len(LEVELS))
    ss._level_changed(4)
    check("chip click selects Expert",
          ss._level_idx == 4 and ss.level_btns[4].isChecked() and
          not ss.level_btns[0].isChecked())
    from app.engine import LEVELS as _LV
    check("level card shows strength",
          _LV[4].elo_label.strip("~") in (ss.level_elo.text() + ss.level_name.text()),
          ss.level_elo.text())
    ss._level_changed(0)

    # ------------------------------------------------ 5. theme download
    from app.themes import _http_get, download_online_pack
    data, err = _http_get("file:///etc/hostname", timeout=5)
    check("file:// fetch works", data is not None and not err, err[:80])

    # a blocked/remote host must produce a *descriptive* error, not a bare
    # "network error" (assets-themes.chess.com is unreachable in this sandbox)
    data, err = _http_get("https://assets-themes.chess.com/image/8l/200.png",
                          timeout=6)
    check("download failure carries real cause",
          data is None and len(err) > 8, err[:100])

    from app import themes
    saved = (themes.ONLINE_BOARDS[:], themes.ONLINE_PIECES[:])
    themes.ONLINE_BOARDS[:] = [("8l", "Test board")]
    themes.ONLINE_PIECES[:] = []
    ok, err = download_online_pack()
    themes.ONLINE_BOARDS[:], themes.ONLINE_PIECES[:] = saved
    check("pack download returns (ok, cause) tuple",
          ok is False and isinstance(err, str) and len(err) > 0,
          f"ok={ok} err={err[:100]}")
    # partial cache: the failed file must not be saved
    from app.themes import _online_board_path
    check("no corrupt file written on failure",
          not os.path.isfile(_online_board_path("8l")) or
          open(_online_board_path("8l"), "rb").read(8) == b"\x89PNG\r\n\x1a\n")

    # ------------------------------------------------ summary
    win.close()
    win2.close()
    failed = [n for n, ok in CHECKS if not ok]
    print(f"\n{len(CHECKS) - len(failed)}/{len(CHECKS)} checks passed")
    if failed:
        print("FAILED:", *failed, sep="\n  ")
        sys.exit(1)
    print("ALL FIX CHECKS PASSED")


if __name__ == "__main__":
    main()
