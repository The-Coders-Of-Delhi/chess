"""
Game evaluation graph (chess.com style): win-chance area chart with
coloured move dots, clickable to jump to a position.
"""
from typing import List, Optional

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (QBrush, QColor, QFont, QLinearGradient, QPainter,
                           QPainterPath, QPen)
from PySide6.QtWidgets import QWidget

from ..analysis.winprob import win_pct


class EvalGraph(QWidget):
    ply_selected = Signal(int)          # 0 = start position, i = after move i

    def __init__(self, parent=None, height: int = 150):
        super().__init__(parent)
        self.setFixedHeight(height)
        self.setMinimumWidth(240)
        self._evals_white: List[float] = []       # cp per position (n+1)
        self._labels: List[Optional[str]] = []    # classification per move
        self._hover_ply: Optional[int] = None

    def set_game(self, evals_white: List[float], labels: List[Optional[str]]):
        self._evals_white = list(evals_white)
        self._labels = list(labels)
        self.update()

    def clear(self):
        self._evals_white = []
        self._labels = []
        self.update()

    # ------------------------------------------------------------------
    def _ply_at(self, x: float) -> Optional[int]:
        n = len(self._evals_white) - 1
        if n <= 0:
            return None
        ply = round((x - 6) / max(1.0, self.width() - 12) * n)
        return max(0, min(n, ply))

    def mouseMoveEvent(self, event):
        self._hover_ply = self._ply_at(event.position().x())
        self.update()

    def leaveEvent(self, event):
        self._hover_ply = None
        self.update()

    def mousePressEvent(self, event):
        ply = self._ply_at(event.position().x())
        if ply is not None:
            self.ply_selected.emit(ply)

    # ------------------------------------------------------------------
    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), QColor("#211f1c"))
        p.setPen(QPen(QColor("#4b4844"), 1))
        p.drawRoundedRect(QRectF(1, 1, w - 2, h - 2), 8, 8)

        if len(self._evals_white) < 2:
            f = QFont(self.font())
            f.setPointSize(10)
            p.setFont(f)
            p.setPen(QColor("#7d7975"))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Game eval graph")
            p.end()
            return

        n = len(self._evals_white) - 1
        left, right = 6, w - 6
        mid = h / 2.0

        def x_of(ply: int) -> float:
            return left + (right - left) * (ply / n)

        def y_of(cp: float) -> float:
            f = win_pct(cp) / 100.0        # 0..1 white winning chance
            return h - 6 - f * (h - 12)

        # area fill: white below the curve, black above
        path = QPainterPath()
        path.moveTo(x_of(0), mid)
        for i, cp in enumerate(self._evals_white):
            path.lineTo(x_of(i), y_of(cp))
        path.lineTo(x_of(n), mid)
        path.closeSubpath()
        grad = QLinearGradient(0, 0, 0, h)
        grad.setColorAt(0.0, QColor(60, 57, 53))     # black side
        grad.setColorAt(0.5, QColor(60, 57, 53))
        grad.setColorAt(0.52, QColor(232, 230, 227))
        grad.setColorAt(1.0, QColor(232, 230, 227))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(grad))
        p.drawPath(path)

        # midline
        p.setPen(QPen(QColor("#8a8580"), 1, Qt.PenStyle.DashLine))
        p.drawLine(QPointF(left, mid), QPointF(right, mid))

        # curve outline
        p.setPen(QPen(QColor("#141210"), 2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        curve = QPainterPath()
        curve.moveTo(x_of(0), y_of(self._evals_white[0]))
        for i, cp in enumerate(self._evals_white):
            curve.lineTo(x_of(i), y_of(cp))
        p.drawPath(curve)

        # classification dots
        colors = {"brilliant": "#26c2a3", "great": "#749bbf", "best": "#81b64c",
                  "excellent": "#a3d168", "good": "#95b776", "book": "#a88865",
                  "forced": "#9aa7b0", "inaccuracy": "#f7c631", "miss": "#e58e2c",
                  "mistake": "#ffa459", "blunder": "#fa412d"}
        for i, lab in enumerate(self._labels):
            if not lab or i + 1 >= len(self._evals_white):
                continue
            c = QColor(colors.get(lab, "#888"))
            x = x_of(i + 1)
            y = y_of(self._evals_white[i + 1])
            p.setPen(QPen(QColor("#211f1c"), 1.5))
            p.setBrush(QBrush(c))
            p.drawEllipse(QPointF(x, y), 3.4, 3.4)

        # hover indicator
        if self._hover_ply is not None:
            x = x_of(self._hover_ply)
            p.setPen(QPen(QColor("#f7c631", 160), 1.2))
            p.drawLine(QPointF(x, 5), QPointF(x, h - 5))
            cp = self._evals_white[self._hover_ply]
            text = f"{'#' if abs(cp) >= 1000 else ''}{cp / 100.0:+.1f}"
            f = QFont(self.font())
            f.setPointSizeF(9)
            f.setBold(True)
            p.setFont(f)
            tw = p.fontMetrics().horizontalAdvance(text) + 10
            rect = QRectF(min(max(x - tw / 2, 3), w - tw - 3), 6, tw, 18)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#141210", 210))
            p.drawRoundedRect(rect, 4, 4)
            p.setPen(QColor("#e8e6e3"))
            p.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
        p.end()
