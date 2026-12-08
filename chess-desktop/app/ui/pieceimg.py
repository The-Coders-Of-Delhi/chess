"""Shared helper: load a piece image (SVG or PNG) as QPixmap."""
import chess
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QImage, QPixmap

from ..themes import get_registry

try:
    from PySide6.QtSvg import QSvgRenderer
except ImportError:  # pragma: no cover
    QSvgRenderer = None

_cache = {}


def piece_pixmap(set_key: str, piece: chess.Piece, size: int) -> QPixmap:
    key = (set_key, piece.color, piece.piece_type, size)
    if key in _cache:
        return _cache[key]
    reg = get_registry()
    path = reg.piece_path(set_key, piece)
    pm = None
    if path.endswith(".svg") and QSvgRenderer is not None:
        renderer = QSvgRenderer(path)
        if renderer.isValid():
            pm = QPixmap(size, size)
            pm.fill(Qt.GlobalColor.transparent)
            from PySide6.QtGui import QPainter
            p = QPainter(pm)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            renderer.render(p, QRectF(0, 0, size, size))
            p.end()
    else:
        img = QImage(path)
        if not img.isNull():
            pm = QPixmap.fromImage(img).scaled(
                size, size, Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation)
    if pm is None or pm.isNull():
        pm = QPixmap(size, size)
        pm.fill(Qt.GlobalColor.transparent)
    _cache[key] = pm
    return pm
