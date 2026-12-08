#!/usr/bin/env python3
"""
Headless UI harness: builds the app offscreen, plays a few moves against the
built-in engine, and saves screenshots for visual inspection.

Run:  QT_QPA_PLATFORM=offscreen python tools/screenshot.py [outdir]
"""
import os
import sys
import time

sys.stdout.reconfigure(line_buffering=True)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
sys.path.insert(0, ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import chess  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402


def pump(app, seconds=2.0):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.02)


def main():
    outdir = sys.argv[1] if len(sys.argv) > 1 else "/tmp/shots"
    os.makedirs(outdir, exist_ok=True)

    app = QApplication(sys.argv[:1])
    app.setStyle("Fusion")
    from app.ui.styles import app_stylesheet, init_fonts
    font, _ = init_fonts()
    app.setFont(font)
    app.setStyleSheet(app_stylesheet())

    from app.engine import builtin_engine_command
    from app.ui.main_window import MainWindow

    win = MainWindow()
    win.resize(1280, 800)
    win.show()
    pump(app, 0.6)
    win.grab().save(os.path.join(outdir, "1_start.png"))
    print("start screen saved")

    # start a game vs the built-in engine
    config = {
        "mode": "ai",
        "color": chess.WHITE,
        "level_key": "intermediate",
        "time_label": "10+0",
        "base_time_ms": 600_000,
        "increment_ms": 0,
        "board_theme": "wood",
        "piece_set": "cburnett",
        "engine_path": builtin_engine_command(),
        "options": {"eval_bar": True, "analysis": True, "live_review": True,
                    "sounds": False, "coords": True, "auto_review": False},
    }
    win._start_game(config)
    pump(app, 1.5)
    win.grab().save(os.path.join(outdir, "2_game_start.png"))
    print("game start saved")

    # play a few plies, letting the engine answer each time
    seq = ["e2e4", "g1f3", "f1c4", "b1c3"]
    for uci in seq:
        board = win.game_screen.session.board
        try:
            mv = chess.Move.from_uci(uci)
            if mv in board.legal_moves and win.game_screen._is_human_turn():
                win.game_screen._push_and_continue(mv)
        except Exception as exc:
            print("move error", uci, exc)
        pump(app, 3.0)          # engine reply + live analysis

    pump(app, 2.0)
    win.grab().save(os.path.join(outdir, "3_game_mid.png"))
    print("mid game saved; ply =", win.game_screen.session.ply)

    # flip the board
    win.game_screen.board_widget.flip()
    pump(app, 0.3)
    win.grab().save(os.path.join(outdir, "4_flipped.png"))
    win.game_screen.board_widget.flip()

    # theme switch demo
    win.game_screen._quick_theme(board="marble", piece="alpha")
    pump(app, 0.3)
    win.grab().save(os.path.join(outdir, "5_theme.png"))
    win.game_screen._quick_theme(board="wood", piece="cburnett")

    # run review on the partial game (auto-close the modal dialog)
    import app.ui.review_dialog as rd
    _orig_exec = rd.ReviewDialog.exec

    def fake_exec(self):
        self.show()
        pump(app, 0.8)
        self.grab().save(os.path.join(outdir, "6_review_dialog.png"))
        self.accept()
    rd.ReviewDialog.exec = fake_exec

    if win.game_screen.session.ply >= 4:
        win.game_screen.review_depth = 10
        win.game_screen.run_review()
        pump(app, 60.0)
        win.grab().save(os.path.join(outdir, "6_after_review.png"))
        print("review done; verdicts:",
              [(p.san, p.verdict.label) for p in (win.game_screen.review.plies if win.game_screen.review else [])])
    rd.ReviewDialog.exec = _orig_exec

    pump(app, 1.0)
    win.grab().save(os.path.join(outdir, "7_final.png"))
    print("ALL SHOTS SAVED to", outdir)
    win.close()
    app.quit()


if __name__ == "__main__":
    main()
