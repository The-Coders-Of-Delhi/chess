"""
Game Review dialog: chess.com-style accuracy cards, move classification
counts and the evaluation graph.
"""
from typing import List

import chess
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QPushButton, QVBoxLayout)

from ..analysis.classifier import LABEL_ORDER, LABEL_SYMBOL, LABEL_TEXT
from ..analysis.reviewer import ReviewResult
from ..ui.eval_graph import EvalGraph
from ..ui.styles import TEXT_DIM


class _ScoreCard(QFrame):
    def __init__(self, title: str, parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 14, 18, 14)
        self.title = QLabel(title)
        self.title.setStyleSheet(f"color: {TEXT_DIM}; font-size: 12px;")
        self.big = QLabel("--")
        f = QFont(self.font())
        f.setPointSize(34)
        f.setBold(True)
        self.big.setFont(f)
        self.big.setStyleSheet("color: #e8e6e3;")
        self.sub = QLabel("")
        self.sub.setStyleSheet(f"color: {TEXT_DIM}; font-size: 11px;")
        lay.addWidget(self.title)
        lay.addWidget(self.big)
        lay.addWidget(self.sub)


class ReviewDialog(QDialog):
    review_moves = Signal()
    new_game = Signal()

    def __init__(self, result: ReviewResult, session, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Game Review")
        self.setMinimumSize(760, 640)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 20, 24, 20)
        lay.setSpacing(14)

        header = QLabel("Game Review")
        f = QFont(self.font())
        f.setPointSize(20)
        f.setBold(True)
        header.setFont(f)
        lay.addWidget(header)

        # accuracy cards ---------------------------------------------
        row = QHBoxLayout()
        row.setSpacing(14)
        white_name, black_name = self._names(session)
        self.card_w = _ScoreCard(f"Accuracy \u00b7 {white_name}")
        self.card_b = _ScoreCard(f"Accuracy \u00b7 {black_name}")
        self.card_w.big.setText(f"{result.accuracy_white:.1f}%")
        self.card_b.big.setText(f"{result.accuracy_black:.1f}%")
        self.card_w.sub.setText(self._summary(result, True))
        self.card_b.sub.setText(self._summary(result, False))
        row.addWidget(self.card_w)
        row.addWidget(self.card_b)
        lay.addLayout(row)

        # classification counts ---------------------------------------
        counts_frame = QFrame()
        counts_frame.setObjectName("cardAlt")
        grid = QGridLayout(counts_frame)
        grid.setVerticalSpacing(8)
        grid.setHorizontalSpacing(18)
        title = QLabel("Move classification")
        title.setStyleSheet("font-weight: bold; font-size: 13px;")
        grid.addWidget(title, 0, 0, 1, 4)
        col = 0
        row_i = 1
        for label in LABEL_ORDER:
            nw = result.count(label, True)
            nb = result.count(label, False)
            if nw == 0 and nb == 0:
                continue
            color = self._color(label)
            cell = QLabel()
            from .moveicons import icon_path
            icon_html = ""
            ipath = icon_path(label)
            if ipath:
                icon_html = (f"<img src='{ipath}' width='17' height='17'"
                             f" valign='middle'>&nbsp;")
            cell.setText(
                f"{icon_html}<span style='color:{color}; font-weight:bold;'>"
                f"{LABEL_TEXT[label]}</span><br/>"
                f"<span style='color:{TEXT_DIM};'>{white_name}: <b style='color:#e8e6e3'>{nw}</b>"
                f" &nbsp; {black_name}: <b style='color:#e8e6e3'>{nb}</b></span>")
            grid.addWidget(cell, row_i, col)
            col += 1
            if col >= 4:
                col = 0
                row_i += 1
        lay.addWidget(counts_frame)

        # graph ------------------------------------------------------
        self.graph = EvalGraph(height=170)
        evals = list(result.evals_white)
        labels = [p.verdict.label if p.verdict else None for p in result.plies]
        self.graph.set_game(evals, labels)
        lay.addWidget(self.graph, 1)

        # buttons ----------------------------------------------------
        buttons = QHBoxLayout()
        review_btn = QPushButton("Review Moves")
        review_btn.setObjectName("accent")
        review_btn.clicked.connect(self._review)
        new_btn = QPushButton("New Game")
        new_btn.clicked.connect(self._new)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        buttons.addWidget(review_btn, 2)
        buttons.addWidget(new_btn, 1)
        buttons.addWidget(close_btn, 1)
        lay.addLayout(buttons)

    # ------------------------------------------------------------------
    def _names(self, session):
        if session and session.config.player_color == chess.BLACK:
            return session.config.player_name, session.config.opponent_name
        if session and session.config.player_color == chess.WHITE:
            return session.config.player_name, session.config.opponent_name
        return "White", "Black"

    def _summary(self, result: ReviewResult, white: bool) -> str:
        d = result.counts_white if white else result.counts_black
        best = d.get("best", 0) + d.get("brilliant", 0) + d.get("great", 0)
        bad = d.get("blunder", 0) + d.get("mistake", 0) + d.get("miss", 0)
        return f"{best} best \u00b7 {d.get('inaccuracy', 0)} inaccuracies \u00b7 {bad} mistakes"

    def _color(self, label: str) -> str:
        from ..analysis.classifier import LABEL_COLOR
        return LABEL_COLOR.get(label, "#e8e6e3")

    def _review(self):
        self.review_moves.emit()
        self.accept()

    def _new(self):
        self.new_game.emit()
        self.accept()
