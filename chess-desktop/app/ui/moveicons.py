"""
Move-classification icons (chess.com's own SVG badge set, saved in
assets/icons/<label>.svg) rendered to QPixmap/QIcon with caching.

Used by the board badges, the move list, the status toast and the review
dialog so every classification looks identical to chess.com.
"""
import os
from typing import Optional

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap

try:
    from PySide6.QtSvg import QSvgRenderer
except ImportError:  # pragma: no cover
    QSvgRenderer = None

from ..analysis.classifier import LABEL_COLOR, LABEL_TEXT

ICONS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                         "..", "..", "assets", "icons")

_cache: dict = {}


def icon_path(label: str) -> Optional[str]:
    path = os.path.join(ICONS_DIR, f"{label}.svg")
    return path if os.path.isfile(path) else None


def label_icon(label: str, px: int = 24) -> QIcon:
    """Icon for a classification label (falls back to a drawn badge)."""
    return QIcon(label_pixmap(label, px))


def label_pixmap(label: str, px: int = 24) -> QPixmap:
    key = (label, px)
    if key in _cache:
        return _cache[key]
    pm = _render_svg(label, px)
    if pm is None or pm.isNull():
        pm = _draw_fallback(label, px)
    _cache[key] = pm
    return pm


def _render_svg(label: str, px: int) -> Optional[QPixmap]:
    path = icon_path(label)
    if not path or QSvgRenderer is None:
        return None
    renderer = QSvgRenderer(path)
    if not renderer.isValid():
        return None
    pm = QPixmap(px, px)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    # the badges draw a circle inscribed in the 18x19 viewBox -> square fit
    side = float(px)
    renderer.render(p, QRectF(0.0, (side - side * 19.0 / 18.0) / 2.0, side,
                              side * 19.0 / 18.0))
    p.end()
    return pm


def _draw_fallback(label: str, px: int) -> QPixmap:
    """Generic circular badge when the SVG is missing."""
    pm = QPixmap(px, px)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    color = QColor(LABEL_COLOR.get(label, "#888888"))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(color)
    p.drawEllipse(1, 1, px - 2, px - 2)
    p.setPen(QColor("#ffffff"))
    text = (LABEL_TEXT.get(label) or "?")[:1].upper()
    f = p.font()
    f.setBold(True)
    f.setPointSizeF(max(6.0, px * 0.42))
    p.setFont(f)
    p.drawText(QRectF(0, 0, px, px), Qt.AlignmentFlag.AlignCenter, text)
    p.end()
    return pm
