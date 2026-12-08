"""
Animated chess.com-style evaluation bar (white bottom, black top).
"""
from PySide6.QtCore import QEasingCurve, QRectF, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import QWidget

from ..analysis.winprob import win_pct


class EvalBar(QWidget):
    def __init__(self, parent=None, flipped: bool = False):
        super().__init__(parent)
        self.setFixedWidth(26)
        self.setMinimumHeight(200)
        self._cp = 0.0                 # white POV centipawns
        self._target = 0.0
        self._shown = 0.0              # animated value
        self._mate_text = ""
        self._flipped = flipped
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(280)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._tick)

    def set_flipped(self, flipped: bool):
        self._flipped = flipped
        self.update()

    def set_eval(self, cp_white: float, mate_text: str = ""):
        """cp_white: centipawns from White's POV (use +-1000 for mates)."""
        self._cp = max(-1000.0, min(1000.0, cp_white))
        self._mate_text = mate_text
        self._target = win_pct(self._cp) / 100.0
        self._anim.stop()
        self._anim.setStartValue(self._shown)
        self._anim.setEndValue(self._target)
        self._anim.start()

    def _tick(self, v):
        self._shown = float(v)
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = self.width(), self.height()
        r = QRectF(2, 2, w - 4, h - 4)

        # frame
        p.setPen(QPen(QColor("#1b1917"), 1))
        p.setBrush(QColor("#1b1917"))
        p.drawRoundedRect(r, 6, 6)

        frac = self._shown
        if self._flipped:
            frac = 1.0 - frac
        white_h = r.height() * frac
        white_rect = QRectF(r.x(), r.bottom() - white_h, r.width(), white_h)
        black_rect = QRectF(r.x(), r.y(), r.width(), r.height() - white_h)

        grad_b = QLinearGradient(black_rect.topLeft(), black_rect.bottomLeft())
        grad_b.setColorAt(0, QColor("#4d4a46"))
        grad_b.setColorAt(1, QColor("#2c2926"))
        p.setBrush(grad_b)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(black_rect, 6, 6)

        grad_w = QLinearGradient(white_rect.topLeft(), white_rect.bottomLeft())
        grad_w.setColorAt(0, QColor("#f2f2f2"))
        grad_w.setColorAt(1, QColor("#d8d8d8"))
        p.setBrush(grad_w)
        p.drawRoundedRect(white_rect, 6, 6)

        # eval label at the favourable side
        label = self._mate_text
        if not label:
            label = f"{self._cp / 100.0:+.1f}"
            if abs(self._cp) < 50:
                label = "0.0"
        f = QFont(self.font())
        f.setPointSizeF(max(7.0, w * 0.34))
        f.setBold(True)
        p.setFont(f)
        if self._cp >= 0:
            p.setPen(QColor("#222"))
            p.drawText(white_rect.adjusted(0, 0, 0, -4),
                       Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom,
                       label)
        else:
            p.setPen(QColor("#eee"))
            p.drawText(black_rect.adjusted(0, 4, 0, 0),
                       Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop,
                       label)
        p.end()
