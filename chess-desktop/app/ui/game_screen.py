"""
The game screen: board, clocks, move list, live analysis, classification
toasts, premoves (from chess.html), review navigation and game review.
"""
import os
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import chess
from PySide6.QtCore import QObject, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QFont, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (QFileDialog, QFrame, QGridLayout, QHBoxLayout,
                               QLabel, QMessageBox, QPushButton, QScrollArea,
                               QSizePolicy, QSplitter, QVBoxLayout, QWidget)

from ..analysis import book as bookmod
from ..analysis.classifier import (LABEL_TEXT, MoveVerdict, PrevMoveContext,
                                   classify_move)
from ..analysis.reviewer import ReviewResult, review_game
from ..engine import EngineService, Level, level_by_key
from ..game import GameConfig, GameSession, MoveMeta
from ..themes import get_registry
from ..ui.eval_bar import EvalBar
from ..ui.eval_graph import EvalGraph
from ..ui.promotion import PromotionDialog
from ..ui.styles import ACCENT, TEXT_DIM
from ..ui.widgets import AnalysisPanel, MoveList, PlayerCard, StatusBanner


@dataclass
class LiveEval:
    cp_white: float
    mate_white: Optional[int]
    best_uci: str
    best_pv: str
    second_cp_pov: Optional[float]


class _ReviewSignals(QObject):
    progress = Signal(int, int)


class GameScreen(QWidget):
    new_game_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.session: Optional[GameSession] = None
        self.play_service: Optional[EngineService] = None
        self.analysis_service: Optional[EngineService] = None
        self.level: Level = level_by_key("intermediate")
        self.options: Dict[str, bool] = {}
        self.gen = 0
        self.view_ply: Optional[int] = None       # None = live edge
        self.verdicts: List[Optional[MoveVerdict]] = []
        self.eval_cache: Dict[str, LiveEval] = {}
        self.review: Optional[ReviewResult] = None
        self.review_depth = 16
        self._review_signals = _ReviewSignals()
        self._review_signals.progress.connect(self._review_progress)
        self._pending_review = False
        self._ai_thinking = False
        self.premove_queue: List[Tuple[str, str, Optional[int]]] = []
        self._build_ui()
        self._clock_timer = QTimer(self)
        self._clock_timer.setInterval(200)
        self._clock_timer.timeout.connect(self._tick_clocks)

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------
    def _build_ui(self):
        root = QHBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(16)

        # ---- left: players + board ---------------------------------
        left = QVBoxLayout()
        left.setSpacing(10)

        self.top_card = PlayerCard("Stockfish", "")
        self.bottom_card = PlayerCard("You", "")

        board_row = QHBoxLayout()
        board_row.setSpacing(10)
        self.eval_bar = EvalBar()
        board_row.addWidget(self.eval_bar)
        from ..ui.board import BoardWidget
        self.board_widget = BoardWidget()
        self.board_widget.move_attempted.connect(self._on_move_attempted)
        self.board_widget.square_clicked.connect(self._on_square_clicked)
        board_row.addWidget(self.board_widget, 1)

        left.addWidget(self.top_card)
        left.addLayout(board_row, 1)
        left.addWidget(self.bottom_card)

        root.addLayout(left, 3)

        # ---- right: status, analysis, moves, buttons ----------------
        right = QVBoxLayout()
        right.setSpacing(10)

        self.status_banner = StatusBanner()
        right.addWidget(self.status_banner)

        self.analysis_panel = AnalysisPanel()
        right.addWidget(self.analysis_panel)

        self.eval_graph = EvalGraph(height=130)
        self.eval_graph.ply_selected.connect(self.goto_ply)
        right.addWidget(self.eval_graph)

        self.move_list = MoveList()
        self.move_list.ply_selected.connect(self.goto_ply)
        right.addWidget(self.move_list, 1)

        nav = QHBoxLayout()
        self.nav_first = QPushButton("\u23ee")
        self.nav_prev = QPushButton("\u25c0")
        self.nav_live = QPushButton("Live")
        self.nav_next = QPushButton("\u25b6")
        self.nav_last = QPushButton("\u23ed")
        for b in (self.nav_first, self.nav_prev, self.nav_live, self.nav_next,
                  self.nav_last):
            b.setFixedHeight(32)
            nav.addWidget(b)
        self.nav_first.clicked.connect(lambda: self.goto_ply(0))
        self.nav_prev.clicked.connect(lambda: self.goto_ply(self._cur_ply() - 1))
        self.nav_next.clicked.connect(lambda: self.goto_ply(self._cur_ply() + 1))
        self.nav_last.clicked.connect(lambda: self.goto_ply(self.session.ply if self.session else 0))
        self.nav_live.clicked.connect(lambda: self.goto_ply(None))
        right.addLayout(nav)

        grid = QGridLayout()
        grid.setSpacing(8)
        self.btn_hint = QPushButton("Hint")
        self.btn_undo = QPushButton("Takeback")
        self.btn_flip = QPushButton("Flip")
        self.btn_resign = QPushButton("Resign")
        self.btn_review = QPushButton("Game Review")
        self.btn_pgn = QPushButton("Save PGN")
        self.btn_new = QPushButton("New Game")
        self.btn_menu = QPushButton("\u2699")
        for i, b in enumerate([self.btn_hint, self.btn_undo, self.btn_flip,
                               self.btn_resign, self.btn_review, self.btn_pgn,
                               self.btn_new, self.btn_menu]):
            b.setFixedHeight(38)
            grid.addWidget(b, i // 2, i % 2)
        self.btn_resign.setObjectName("danger")
        self.btn_review.setObjectName("accent")
        self.btn_review.setFixedHeight(38)
        self.btn_hint.clicked.connect(self._on_hint)
        self.btn_undo.clicked.connect(self._on_takeback)
        self.btn_flip.clicked.connect(self.board_widget.flip)
        self.btn_resign.clicked.connect(self._on_resign)
        self.btn_review.clicked.connect(self._on_review_clicked)
        self.btn_pgn.clicked.connect(self._on_save_pgn)
        self.btn_new.clicked.connect(self.new_game_requested.emit)
        self.btn_menu.clicked.connect(self._on_menu)
        right.addLayout(grid)

        right_widget = QWidget()
        right_widget.setLayout(right)
        right_widget.setFixedWidth(360)
        root.addWidget(right_widget, 2)

        QShortcut(QKeySequence(Qt.Key.Key_Left), self, activated=lambda: self.goto_ply(self._cur_ply() - 1))
        QShortcut(QKeySequence(Qt.Key.Key_Right), self, activated=lambda: self.goto_ply(self._cur_ply() + 1))

    # ------------------------------------------------------------------
    # game lifecycle
    # ------------------------------------------------------------------
    def attach_services(self, play: EngineService, analysis: EngineService):
        for svc in (self.play_service, self.analysis_service):
            if svc is not None:
                try:
                    svc.finished_job.disconnect(self._on_job)
                except (RuntimeError, TypeError):
                    pass
        self.play_service = play
        self.analysis_service = analysis
        play.finished_job.connect(self._on_job)
        analysis.finished_job.connect(self._on_job)

    def start_game(self, config: dict, player_name: str = "You"):
        self.gen += 1
        self.options = config.get("options", {})
        self.eval_cache.clear()
        self.review = None
        self.view_ply = None
        self.premove_queue.clear()
        self.board_widget.premoves.clear()
        self.board_widget.clear_overlays()

        mode = config.get("mode", "ai")
        color = config.get("color", chess.WHITE)
        level_key = config.get("level_key", "intermediate")
        self.level = level_by_key(level_key)
        gconf = GameConfig(
            player_color=color if mode == "ai" else None,
            level_key=level_key if mode == "ai" else None,
            base_time_ms=config.get("base_time_ms"),
            increment_ms=config.get("increment_ms", 0),
            player_name=player_name,
            opponent_name=f"Stockfish \u00b7 {self.level.name}"
            if mode == "ai" else "Player 2",
            player_rating=config.get("player_rating"),
        )
        self.session = GameSession(gconf)
        self.verdicts = []
        self._ai_thinking = False

        reg = get_registry()
        self.board_widget.set_theme(config.get("board_theme", "wood"),
                                    config.get("piece_set", "cburnett"))
        self.board_widget.set_board(self.session.board)
        self.board_widget.set_flipped(
            mode == "ai" and color == chess.BLACK)
        self.board_widget.interactive = True
        self.board_widget.interactive_color = (
            color if mode == "ai" else None)
        self.eval_bar.set_flipped(mode == "ai" and color == chess.BLACK)
        self.eval_bar.set_eval(0.0)
        self.eval_graph.clear()
        self.move_list.clear_moves()

        show_clock = config.get("base_time_ms") is not None
        is_black = mode == "ai" and color == chess.BLACK
        if mode == "ai":
            if is_black:
                self.top_card.set_names(player_name, "You")
                self.bottom_card.set_names(gconf.opponent_name, self.level.description)
            else:
                self.top_card.set_names(gconf.opponent_name, self.level.description)
                self.bottom_card.set_names(player_name, "You")
        else:
            self.top_card.set_names("Player 2", "Black")
            self.bottom_card.set_names("Player 1", "White")
        self.top_card.clock.setVisible(show_clock)
        self.bottom_card.clock.setVisible(show_clock)

        self.analysis_panel.setVisible(self.options.get("analysis", True))
        self.eval_bar.setVisible(self.options.get("eval_bar", True))
        self.board_widget.show_coordinates = self.options.get("coords", True)
        self.btn_resign.setEnabled(mode == "ai")
        self.btn_undo.setEnabled(True)
        self.btn_hint.setEnabled(mode == "ai" and self.play_service is not None)

        self.status_banner.set_status("Your turn" if self._is_human_turn()
                                      else f"{self.level.name} is thinking\u2026")
        self._play_sound("game_start")
        self._clock_timer.start()
        self._refresh_clocks()
        self._request_live_analysis()
        if not self._is_human_turn():
            self._request_engine_move()

    def _is_human_turn(self) -> bool:
        if not self.session:
            return False
        pc = self.session.config.player_color
        return pc is None or self.session.board.turn == pc

    def _cur_ply(self) -> int:
        return self.view_ply if self.view_ply is not None else (
            self.session.ply if self.session else 0)

    # ------------------------------------------------------------------
    # clocks
    # ------------------------------------------------------------------
    def _tick_clocks(self):
        if not self.session or self.session.game_over:
            return
        self._refresh_clocks()
        if self.view_ply is not None:
            return
        flagged = self.session.flag_fall()
        if flagged is not None:
            self.session.finish_by_time(flagged)
            self._play_sound("game_end")
            self._game_over()

    def _refresh_clocks(self):
        if not self.session:
            return
        show = self.session.config.base_time_ms is not None
        if not show:
            self.top_card.set_clock_ms(None, False)
            self.bottom_card.set_clock_ms(None, False)
            return
        turn = self.session.board.turn
        pc = self.session.config.player_color
        if pc is None:
            top_color, bot_color = chess.BLACK, chess.WHITE
        else:
            if pc == chess.WHITE:
                top_color, bot_color = chess.BLACK, chess.WHITE
            else:
                top_color, bot_color = chess.WHITE, chess.BLACK
        self.top_card.set_clock_ms(self.session.remaining_ms(top_color),
                                   turn == top_color and not self.session.game_over)
        self.bottom_card.set_clock_ms(self.session.remaining_ms(bot_color),
                                      turn == bot_color and not self.session.game_over)

    # ------------------------------------------------------------------
    # moves
    # ------------------------------------------------------------------
    def _on_square_clicked(self, sq: str):
        """Compute legal-move dots when a piece is selected."""
        if not self.session or self.view_ply is not None:
            return
        board = self.session.board
        piece = board.piece_at(chess.parse_square(sq))
        if piece is None:
            return
        targets: Dict[str, bool] = {}
        if piece.color == board.turn and not self.session.game_over:
            for m in board.legal_moves:
                if chess.square_name(m.from_square) == sq:
                    targets[chess.square_name(m.to_square)] = board.is_capture(m)
        self.board_widget.select_square(sq, targets)

    def _on_move_attempted(self, frm: str, to: str):
        if not self.session or self.view_ply is not None:
            return
        board = self.session.board
        if self.session.game_over:
            return
        candidates = [m for m in board.legal_moves
                      if chess.square_name(m.from_square) == frm
                      and chess.square_name(m.to_square) == to]
        if not candidates:
            # premove when it is not our turn (chess.html feature)
            if not self._is_human_turn():
                self.premove_queue.append((frm, to, chess.QUEEN))
                self.board_widget.premoves.append((frm, to))
                self.board_widget.update()
            else:
                self._play_sound("illegal")
            self.board_widget.selected = None
            self.board_widget.legal_targets = {}
            return
        move = candidates[0]
        if len(candidates) > 1:      # promotion
            piece_type = self._ask_promotion(board.turn)
            if piece_type is None:
                return
            move = next(m for m in candidates if m.promotion == piece_type)
        self._push_and_continue(move)

    def _ask_promotion(self, color: chess.Color) -> Optional[int]:
        dlg = PromotionDialog(color, self.board_widget.piece_set_key, self)
        center = self.board_widget.mapToGlobal(self.board_widget.rect().center())
        dlg.move(center.x() - dlg.width() // 2, center.y() - dlg.height() // 2)
        dlg.exec()
        return dlg.result_piece()

    def _push_and_continue(self, move: chess.Move, animate: bool = True):
        session = self.session
        board_before = session.board.copy(stack=False)
        fen_before = board_before.fen()
        meta = session.push(move)
        self.verdicts.append(None)
        ply = session.ply - 1

        self.board_widget.set_board(session.board)
        self.board_widget.last_move = (
            chess.square_name(move.from_square), chess.square_name(move.to_square))
        self.board_widget.selected = None
        self.board_widget.legal_targets = {}
        self.board_widget.check_square = (
            chess.square_name(session.board.king(session.board.turn))
            if session.board.is_check() else None)
        if animate:
            self.board_widget.animate_move(move, board_before)

        # sound
        if session.game_over and session.board.is_checkmate():
            self._play_sound("game_end")
        elif meta.check:
            self._play_sound("check")
        elif meta.castle:
            self._play_sound("castle")
        elif meta.promotion:
            self._play_sound("promote")
        elif meta.capture:
            self._play_sound("capture")
        else:
            self._play_sound("move")

        self.move_list.add_move(ply, meta.san, "", ply, is_white=(ply % 2 == 0))
        self.move_list.select_ply(session.ply)

        self._classify_pending()

        if session.game_over:
            self._game_over()
            return

        # premove execution
        if self.premove_queue and self._is_human_turn():
            self._execute_premoves()

        if not self._is_human_turn():
            self.status_banner.set_status(f"{self.level.name} is thinking\u2026",
                                          meta.san)
            self._request_engine_move()
        else:
            who = "Your turn" if self.session.config.player_color is not None \
                else ("White to move" if session.board.turn == chess.WHITE
                      else "Black to move")
            self.status_banner.set_status(who, meta.san)

        self._request_live_analysis()

    def _execute_premoves(self):
        queue, self.premove_queue = self.premove_queue, []
        self.board_widget.premoves.clear()
        self.board_widget.update()
        for frm, to, promo in queue:
            board = self.session.board
            for m in board.legal_moves:
                if (chess.square_name(m.from_square) == frm
                        and chess.square_name(m.to_square) == to):
                    self._push_and_continue(m)
                    return

    # ------------------------------------------------------------------
    # engine
    # ------------------------------------------------------------------
    def _think_ms(self) -> Optional[int]:
        if self.session is None:
            return 800
        base = self.session.config.base_time_ms
        if base is None:
            return self.level.movetime_ms
        remaining = self.session.remaining_ms(self.session.board.turn)
        if remaining is None:
            return self.level.movetime_ms
        return int(max(250, min(self.level.movetime_ms, remaining / 30.0)))

    def _request_engine_move(self):
        if not self.play_service or not self.session:
            return
        self._ai_thinking = True
        self.play_service.submit_play(f"play:{self.gen}", self.session.board,
                                      self.level, self._think_ms())

    def _request_live_analysis(self):
        if not self.analysis_service or not self.session:
            return
        if not (self.options.get("analysis", True)
                or self.options.get("eval_bar", True)
                or self.options.get("live_review", True)):
            return
        self.analysis_service.submit_analyse(
            f"live:{self.gen}", self.session.board, multipv=3,
            depth=12, movetime=0.35)

    def _on_job(self, result):
        if not result.tag.endswith(f":{self.gen}"):
            return
        kind = result.tag.split(":")[0]
        if result.error:
            if kind == "play":
                self._ai_thinking = False
                self.status_banner.set_status("Engine error \u2014 playing a random move")
                if self.session and not self.session.game_over:
                    import random
                    mv = random.choice(list(self.session.board.legal_moves))
                    self._push_and_continue(mv)
            elif kind == "review":
                self._pending_review = False
                self.status_banner.set_status("Game Review failed", result.error[:80])
            return
        if kind == "play":
            self._ai_thinking = False
            move = result.payload
            if (self.session and not self.session.game_over
                    and self.view_ply is None and move in self.session.board.legal_moves):
                self._push_and_continue(move)
        elif kind == "live":
            self._on_live_analysis(result.payload)
        elif kind == "hint":
            lines = result.payload
            if lines and self.session:
                self.board_widget.best_arrow = (
                    chess.square_name(chess.Move.from_uci(lines[0].uci).from_square),
                    chess.square_name(chess.Move.from_uci(lines[0].uci).to_square)) \
                    if lines[0].uci else None
                self.board_widget.update()
                self.status_banner.set_status("Hint", f"Try: {lines[0].pv_san}")
        elif kind == "review":
            self._on_review_done(result.payload)

    def _on_live_analysis(self, lines):
        if not self.session or not lines:
            return
        board = self.session.board
        fen = board.fen()
        top = lines[0]
        second_pov = None
        if len(lines) > 1:
            sign = 1.0 if board.turn == chess.WHITE else -1.0
            second_pov = lines[1].cp_white * sign
        self.eval_cache[fen] = LiveEval(
            cp_white=top.cp_white, mate_white=top.mate_white,
            best_uci=top.uci, best_pv=top.pv_san, second_cp_pov=second_pov)

        # eval bar
        mate_text = ""
        if top.mate_white is not None and abs(top.mate_white) <= 20:
            mate_text = f"#{abs(top.mate_white) if top.mate_white > 0 else -abs(top.mate_white)}"
        self.eval_bar.set_eval(top.cp_white, mate_text)

        # analysis panel
        if self.options.get("analysis", True):
            import re
            sign = 1.0 if board.turn == chess.WHITE else -1.0
            pov = top.cp_white * sign
            label = f"#{abs(top.mate_white)}" if top.mate_white else f"{pov / 100.0:+.1f}"
            self.analysis_panel.set_eval_text(label, mate=top.mate_white is not None)
            pvs = []
            for i, l in enumerate(lines[:3]):
                if l.pv_san:
                    clean = re.sub(r"^\d+\.(\.\.)?\s*", "", l.pv_san)
                    pvs.append(f"{i + 1}) {clean}")
            self.analysis_panel.set_lines(pvs, "Depth 12 \u00b7 instant")

        self._classify_pending()

    # ------------------------------------------------------------------
    # classification (live, chess.com quick-review style)
    # ------------------------------------------------------------------
    def _classify_pending(self):
        if not self.session or not self.session.moves:
            return
        if not self.options.get("live_review", True):
            return
        i = len(self.session.moves) - 1
        if self.verdicts[i] is not None:
            return
        board_before = self.session.boards[i]
        board_after = self.session.boards[i + 1]
        before = self.eval_cache.get(board_before.fen())
        after = self.eval_cache.get(board_after.fen())
        if before is None or after is None:
            return
        move = self.session.moves[i]
        mover = board_before.turn
        sign = 1.0 if mover == chess.WHITE else -1.0
        best_cp_pov = before.cp_white * sign
        after_cp_pov = after.cp_white * sign
        mate_before = before.mate_white * sign if before.mate_white is not None else None
        mate_after = after.mate_white * sign if after.mate_white is not None else None

        # opening book tracking
        uci = move.uci()
        bk = bookmod.get_book()
        in_book = False
        if i == 0 or (self.verdicts[i - 1] and self.verdicts[i - 1].label == "book"):
            in_book = bk.is_book_move(board_before, uci)

        prev_move = self.session.moves[i - 1] if i > 0 else None
        prev_ctx = None
        if i > 0 and self.verdicts[i - 1] is not None:
            pv = self.verdicts[i - 1]
            prev_ctx = PrevMoveContext(loss=pv.loss,
                                       my_win_before=100.0 - pv.win_before)

        verdict = classify_move(
            board_before, move, before.best_uci, before.second_cp_pov,
            best_cp_pov, after_cp_pov,
            in_book=in_book, prev_move=prev_move, prev_ctx=prev_ctx,
            rating=self.session.config.player_rating if mover ==
            self.session.config.player_color else None,
            mate_before=mate_before, mate_after=mate_after)
        self.verdicts[i] = verdict
        self.move_list.set_classification(i, verdict.label, self.session.meta[i].san)

        # graph data
        self._update_graph()

        # toast (like chess.com's live feedback)
        interesting = verdict.label in ("brilliant", "great", "miss", "mistake",
                                        "blunder", "inaccuracy", "best")
        if interesting:
            name = ("You" if mover == self.session.config.player_color
                    else self.level.name) if self.session.config.player_color is not None \
                else ("White" if mover == chess.WHITE else "Black")
            text = {
                "brilliant": "Brilliant move!!",
                "great": "Great move!",
                "best": "Best move!",
                "miss": "You missed your chance!",
                "blunder": "Blunder!",
                "mistake": "Mistake!",
                "inaccuracy": "Inaccuracy",
            }.get(verdict.label, verdict.text)
            self.status_banner.show_toast(verdict.label, f"{name}: {text}")

    def _update_graph(self):
        if not self.session:
            return
        evals = []
        for i in range(self.session.ply + 1):
            fen = self.session.boards[i].fen()
            le = self.eval_cache.get(fen)
            evals.append(le.cp_white if le else 0.0)
        labels = [v.label if v else None for v in self.verdicts]
        self.eval_graph.set_game(evals, labels)

    # ------------------------------------------------------------------
    # game over + review
    # ------------------------------------------------------------------
    def _game_over(self):
        self._clock_timer.stop()
        self._refresh_clocks()
        self.board_widget.interactive = False
        res = self.session.result_text
        self.status_banner.set_status(res)
        self.btn_resign.setEnabled(False)
        self._update_graph()
        if self.options.get("auto_review", True) and self.play_service is not None \
                and self.analysis_service is not None and self.session.ply >= 2:
            QTimer.singleShot(600, self.run_review)
        else:
            box = QMessageBox(self)
            box.setWindowTitle("Game over")
            box.setText(res)
            review_btn = box.addButton("Game Review", QMessageBox.ButtonRole.AcceptRole)
            box.addButton("Close", QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton() is review_btn:
                self.run_review()

    def run_review(self):
        if not self.session or self.session.ply == 0 or not self.analysis_service:
            return
        self._pending_review = True
        self.status_banner.set_status("Analysing game\u2026", "Game Review is running")
        fens = [b.fen() for b in self.session.boards]
        moves = list(self.session.moves)
        depth = self.review_depth
        signals = self._review_signals

        def job(engine):
            boards = [chess.Board(f) for f in fens]

            def analyse(b, multipv):
                return engine.analyse(b, multipv=multipv, depth=depth)

            return review_game(boards, moves, analyse, multipv=2,
                               on_progress=lambda a, b: signals.progress.emit(a, b))

        self.analysis_service.submit(f"review:{self.gen}", "review", job)

    def _review_progress(self, done: int, total: int):
        if self._pending_review:
            self.status_banner.set_status(
                "Analysing game\u2026",
                f"{min(done, total)}/{total} positions \u00b7 depth {self.review_depth}")

    def _on_review_done(self, result: ReviewResult):
        self._pending_review = False
        self.review = result
        self.status_banner.set_status("Game Review ready", "Click any move to explore")
        self._update_graph()
        from ..ui.review_dialog import ReviewDialog
        dlg = ReviewDialog(result, self.session, self)
        dlg.review_moves.connect(self._enter_review_mode)
        dlg.new_game.connect(self.new_game_requested.emit)
        dlg.exec()

    def _enter_review_mode(self):
        self.goto_ply(self.session.ply)
        self.status_banner.set_status("Review mode",
                                      "Use \u25c0 \u25b6 to walk through the game")

    def goto_ply(self, ply: Optional[int]):
        if not self.session:
            return
        if ply is None or ply >= self.session.ply:
            self.view_ply = None
            self.board_widget.interactive = not self.session.game_over
            self.board_widget.set_board(self.session.board)
            if self.session.moves:
                last = self.session.moves[-1]
                self.board_widget.last_move = (
                    chess.square_name(last.from_square),
                    chess.square_name(last.to_square))
                self.board_widget.check_square = (
                    chess.square_name(self.session.board.king(self.session.board.turn))
                    if self.session.board.is_check() else None)
            self.board_widget.best_arrow = None
            self.board_widget.highlight_squares = {}
            self.move_list.select_ply(self.session.ply)
            self.status_banner.set_status(
                "Game over" if self.session.game_over
                else ("Your turn" if self._is_human_turn() else
                      f"{self.level.name} is thinking\u2026"))
            self.board_widget.update()
            return
        ply = max(0, ply)
        self.view_ply = ply
        self.board_widget.interactive = False
        board = self.session.board_at(ply)
        self.board_widget.set_board(board)
        self.board_widget.selected = None
        self.board_widget.legal_targets = {}
        if ply > 0:
            mv = self.session.moves[ply - 1]
            self.board_widget.last_move = (
                chess.square_name(mv.from_square), chess.square_name(mv.to_square))
        else:
            self.board_widget.last_move = None
        self.board_widget.check_square = (
            chess.square_name(board.king(board.turn)) if board.is_check() else None)

        # best-move arrow for mistakes (review) or live hints
        self.board_widget.best_arrow = None
        self.board_widget.highlight_squares = {}
        if self.review and 0 < ply <= len(self.review.plies):
            info = self.review.plies[ply - 1]
            if info.verdict and info.verdict.label in (
                    "blunder", "mistake", "miss", "inaccuracy") and info.best_uci:
                m = chess.Move.from_uci(info.best_uci)
                self.board_widget.best_arrow = (
                    chess.square_name(m.from_square), chess.square_name(m.to_square))
                self.board_widget.highlight_squares[chess.square_name(m.to_square)] = "#e0423c"
            vtxt = info.verdict.text if info.verdict else ""
            self.status_banner.set_status(
                f"Move {ply}: {info.san} \u2014 {vtxt}", info.verdict.note if info.verdict else "")
        else:
            self.status_banner.set_status(f"Viewing move {ply}/{self.session.ply}")
        self.move_list.select_ply(ply)
        self.board_widget.update()

    # ------------------------------------------------------------------
    # buttons
    # ------------------------------------------------------------------
    def _on_hint(self):
        if not self.analysis_service or not self.session or self.session.game_over:
            return
        self.analysis_service.submit_analyse(f"hint:{self.gen}", self.session.board,
                                             multipv=1, movetime=0.6)

    def _on_takeback(self):
        if not self.session or self.session.ply == 0:
            return
        pc = self.session.config.player_color
        n = 1 if pc is None else 2
        if pc is not None and self.session.board.turn != pc:
            n = 1
        self.gen += 1
        self._ai_thinking = False
        self.session.undo(n)
        del self.verdicts[self.session.ply:]
        self.view_ply = None
        self.board_widget.set_board(self.session.board)
        self.board_widget.clear_overlays()
        self.board_widget.premoves.clear()
        if self.session.moves:
            last = self.session.moves[-1]
            self.board_widget.last_move = (
                chess.square_name(last.from_square), chess.square_name(last.to_square))
        self._rebuild_move_list()
        self.status_banner.set_status("Takeback", "")
        if self.session.game_over or self._is_human_turn():
            pass
        else:
            self._request_engine_move()
        self._request_live_analysis()

    def _rebuild_move_list(self):
        self.move_list.clear_moves()
        for i, meta in enumerate(self.session.meta):
            v = self.verdicts[i] if i < len(self.verdicts) else None
            self.move_list.add_move(i, meta.san, v.label if v else "",
                                    i, is_white=(i % 2 == 0))
        self.move_list.select_ply(self.session.ply)

    def _on_resign(self):
        if not self.session or self.session.game_over:
            return
        pc = self.session.config.player_color or chess.WHITE
        self.session.resign(pc)
        self._play_sound("game_end")
        self._game_over()

    def _on_review_clicked(self):
        if not self.session:
            return
        if self.review is not None:
            self._enter_review_mode()
        else:
            self.run_review()

    def _on_save_pgn(self):
        if not self.session:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save PGN", "game.pgn",
                                              "PGN files (*.pgn)")
        if path:
            with open(path, "w", encoding="utf-8") as f:
                f.write(self.session.pgn() + "\n")
            self.status_banner.set_status("PGN saved", os.path.basename(path))

    def _on_menu(self):
        from PySide6.QtWidgets import QMenu
        menu = QMenu(self)
        reg = get_registry()
        board_menu = menu.addMenu("Board theme")
        for b in reg.boards:
            act = board_menu.addAction(b.name)
            act.triggered.connect(lambda _=False, k=b.key: self._quick_theme(board=k))
        piece_menu = menu.addMenu("Piece set")
        for ps in reg.pieces:
            act = piece_menu.addAction(ps.name)
            act.triggered.connect(lambda _=False, k=ps.key: self._quick_theme(piece=k))
        menu.addSeparator()
        coords = menu.addAction("Coordinates")
        coords.setCheckable(True)
        coords.setChecked(self.board_widget.show_coordinates)
        coords.triggered.connect(self._toggle_coords)
        sounds = menu.addAction("Sounds")
        sounds.setCheckable(True)
        sounds.setChecked(self.options.get("sounds", True))
        sounds.triggered.connect(lambda v: self.options.__setitem__("sounds", v))
        menu.exec(self.btn_menu.mapToGlobal(self.btn_menu.rect().bottomLeft()))

    def _quick_theme(self, board=None, piece=None):
        self.board_widget.set_theme(board or self.board_widget.board_theme_key,
                                    piece or self.board_widget.piece_set_key)

    def _toggle_coords(self, checked: bool):
        self.board_widget.show_coordinates = checked
        self.board_widget.update()

    def _play_sound(self, name: str):
        if self.options.get("sounds", True):
            win = self.window()
            sounds = getattr(win, "sounds", None)
            if sounds:
                sounds.play(name)
