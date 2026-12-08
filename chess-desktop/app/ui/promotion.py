"""
Promotion picker: chess.com-style strip of pieces shown near the board.
"""
from typing import Optional

import chess
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QDialog, QFrame, QHBoxLayout, QPushButton, QVBoxLayout

from ..themes import get_registry

PIECE_ORDER = [chess.QUEEN, chess.ROOK, chess.BISHOP, chess.KNIGHT]


class PromotionDialog(QDialog):
    chosen = Signal(int)        # piece type, or 0 when cancelled

    def __init__(self, color: chess.Color, set_key: str = "cburnett", parent=None):
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self._color = color
        self._result = 0

        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 6, 6, 6)
        card = QFrame()
        card.setStyleSheet(
            "QFrame { background: #312e2b; border: 1px solid #4b4844;"
            " border-radius: 10px; }"
            "QPushButton { background: transparent; border: none;"
            " border-radius: 8px; padding: 6px; }"
            "QPushButton:hover { background: #46423d; }")
        lay = QHBoxLayout(card)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(4)
        reg = get_registry()
        from ..ui.pieceimg import piece_pixmap
        for ptype in PIECE_ORDER:
            btn = QPushButton()
            btn.setFixedSize(64, 64)
            pm = piece_pixmap(set_key, chess.Piece(ptype, color), 52)
            if not pm.isNull():
                btn.setIcon(pm)
                btn.setIconSize(pm.size())
            else:
                btn.setText(chess.piece_name(ptype).title())
            btn.clicked.connect(lambda _=False, t=ptype: self._pick(t))
            lay.addWidget(btn)
        outer.addWidget(card)
        self.setStyleSheet("background: transparent;")
        self.setFixedSize(self.sizeHint())

    def _pick(self, ptype: int):
        self._result = ptype
        self.chosen.emit(ptype)
        self.accept()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self._result = 0
            self.chosen.emit(0)
            self.reject()
        else:
            super().keyPressEvent(event)

    def result_piece(self) -> Optional[int]:
        return self._result or None
