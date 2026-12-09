"""
The chess board widget: themes, pieces, highlights, drag & drop,
move animation, arrows (right-click), premoves, coordinates.

Rendering is 100% QPainter (CPU raster) - no OpenGL - so it runs on any
GPU (DirectX 10/11/12, any driver) and over remote desktop.
"""
from typing import Dict, List, Optional, Tuple

import chess
from PySide6.QtCore import (QEasingCurve, QPoint, QPointF, QRectF, QSize,
                            Qt, QVariantAnimation, Signal)
from PySide6.QtGui import (QBrush, QColor, QFont, QImage, QLinearGradient,
                           QPainter, QPen, QPixmap, QPolygonF, QRadialGradient)
try:
    from PySide6.QtSvg import QSvgRenderer
except ImportError:  # pragma: no cover
    QSvgRenderer = None
from PySide6.QtWidgets import QWidget

from ..themes import ThemeRegistry, get_registry

SQ_NAMES = [chess.square_name(s) for s in range(64)]

COLOR_LAST_MOVE = QColor(246, 246, 105, 110)
COLOR_SELECTED = QColor(246, 246, 105, 175)
COLOR_PREMOVE = QColor(255, 165, 0, 110)
COLOR_MARK = QColor(235, 97, 80, 175)
COLOR_DOT = QColor(20, 20, 20, 80)
COLOR_RING = QColor(20, 20, 20, 110)
COLOR_ARROW = QColor(30, 165, 80, 200)
COLOR_ARROW_PREVIEW = QColor(30, 165, 80, 120)
COLOR_CHECK = QColor(231, 76, 60)
COLOR_HOVER = QColor(255, 255, 255, 32)


class BoardWidget(QWidget):
    move_attempted = Signal(object, object)      # from_sq, to_sq (str)
    square_clicked = Signal(str)
    arrow_changed = Signal()                     # right-click arrows updated
    sound_requested = Signal(str)                # 'move' | 'capture' | ...

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setMinimumSize(320, 320)
        self.setSizePolicy(self.sizePolicy().horizontalPolicy(),
                           self.sizePolicy().verticalPolicy())

        self._registry: ThemeRegistry = get_registry()
        self._board = chess.Board()
        self._flipped = False

        self.board_theme_key = "wood"
        self.piece_set_key = "cburnett"
        self.show_coordinates = True

        # overlays -------------------------------------------------------
        self.last_move: Optional[Tuple[str, str]] = None
        self.selected: Optional[str] = None
        self.legal_targets: Dict[str, bool] = {}       # sq -> is_capture
        self.check_square: Optional[str] = None
        self.premoves: List[Tuple[str, str]] = []
        self.marks: set = set()
        self.arrows: List[Tuple[str, str]] = []
        self.best_arrow: Optional[Tuple[str, str]] = None
        self.secondary_arrow: Optional[Tuple[str, str]] = None
        self.highlight_squares: Dict[str, str] = {}    # sq -> color hex
        self.move_badge: Optional[Tuple[str, str]] = None   # (sq, label_key)

        # interaction ----------------------------------------------------
        self.interactive = True                      # False while browsing history
        self.interactive_color: Optional[chess.Color] = None   # None = both sides
        self._drag_sq: Optional[str] = None
        self._drag_pos: Optional[QPointF] = None
        self._drag_active = False
        self._hover_sq: Optional[str] = None
        self._arrow_start: Optional[str] = None
        self._arrow_preview: Optional[str] = None

        # animation ------------------------------------------------------
        self._anim: Optional[dict] = None
        self._anim_value = 1.0
        self._anim_obj: Optional[QVariantAnimation] = None

        self._pix_cache: Dict[tuple, QPixmap] = {}
        self._board_cache: Optional[QPixmap] = None

    # ------------------------------------------------------------------
    # public API
    # ------------------------------------------------------------------
    def set_theme(self, board_key: str, piece_key: str):
        self.board_theme_key = board_key
        self.piece_set_key = piece_key
        self._pix_cache.clear()
        self._board_cache = None
        self.update()

    def set_board(self, board: chess.Board):
        self._board = board
        self.update()

    @property
    def board(self) -> chess.Board:
        return self._board

    def set_flipped(self, flipped: bool):
        if flipped != self._flipped:
            self._flipped = flipped
            self.update()

    def flip(self):
        self.set_flipped(not self._flipped)

    @property
    def flipped(self) -> bool:
        return self._flipped

    def clear_overlays(self):
        self.last_move = None
        self.selected = None
        self.legal_targets = {}
        self.check_square = None
        self.marks = set()
        self.arrows = []
        self.best_arrow = None
        self.secondary_arrow = None
        self.highlight_squares = {}
        self.move_badge = None
        self.update()

    def select_square(self, sq: Optional[str], legal: Optional[Dict[str, bool]] = None):
        self.selected = sq
        self.legal_targets = legal or {}
        self.update()

    def animate_move(self, move: chess.Move, board_before: chess.Board):
        piece = board_before.piece_at(move.from_square)
        captured = None
        if board_before.is_capture(move):
            if board_before.is_en_passant(move):
                cap_sq = chess.square(chess.square_file(move.to_square),
                                      chess.square_rank(move.from_square))
            else:
                cap_sq = move.to_square
            captured = board_before.piece_at(cap_sq)
        self._anim = {
            "piece": piece,
            "from": chess.square_name(move.from_square),
            "to": chess.square_name(move.to_square),
            "captured": captured,
            "cap_sq": chess.square_name(cap_sq) if captured else None,
        }
        self._anim_value = 0.0
        if self._anim_obj is not None:
            self._anim_obj.stop()
        anim = QVariantAnimation(self)
        anim.setDuration(160)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.Type.OutQuad)
        anim.valueChanged.connect(self._anim_tick)
        anim.finished.connect(self._anim_done)
        self._anim_obj = anim
        anim.start()

    def _anim_tick(self, v):
        self._anim_value = float(v)
        self.update()

    def _anim_done(self):
        self._anim = None
        self._anim_value = 1.0
        self.update()

    # ------------------------------------------------------------------
    # geometry
    # ------------------------------------------------------------------
    def _board_rect(self) -> QRectF:
        s = min(self.width(), self.height())
        x = (self.width() - s) / 2
        y = (self.height() - s) / 2
        return QRectF(x, y, s, s)

    def _square_size(self) -> float:
        return self._board_rect().width() / 8.0

    def _square_rect(self, sq: str) -> QRectF:
        file = ord(sq[0]) - ord("a")
        rank = int(sq[1]) - 1
        col = file if not self._flipped else 7 - file
        row = 7 - rank if not self._flipped else rank
        br = self._board_rect()
        ss = self._square_size()
        return QRectF(br.x() + col * ss, br.y() + row * ss, ss, ss)

    def _square_at(self, pos) -> Optional[str]:
        br = self._board_rect()
        if not br.contains(QPointF(pos)):
            return None
        ss = self._square_size()
        col = int((pos.x() - br.x()) // ss)
        row = int((pos.y() - br.y()) // ss)
        col = max(0, min(7, col))
        row = max(0, min(7, row))
        file = col if not self._flipped else 7 - col
        rank = 7 - row if not self._flipped else row
        return chess.square_name(chess.square(file, rank))

    def sizeHint(self) -> QSize:
        return QSize(560, 560)

    # ------------------------------------------------------------------
    # pieces
    # ------------------------------------------------------------------
    def _piece_pixmap(self, piece: chess.Piece, size: int) -> QPixmap:
        key = (self.piece_set_key, piece.color, piece.piece_type, size)
        if key in self._pix_cache:
            return self._pix_cache[key]
        path = self._registry.piece_path(self.piece_set_key, piece)
        pm = None
        try:
            if path.endswith(".svg") and QSvgRenderer is not None:
                renderer = QSvgRenderer(path)
                if renderer.isValid():
                    pm = QPixmap(size, size)
                    pm.fill(Qt.GlobalColor.transparent)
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
        except Exception:
            pm = None
        if pm is None or pm.isNull():
            # unicode fallback
            pm = QPixmap(size, size)
            pm.fill(Qt.GlobalColor.transparent)
            p = QPainter(pm)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            glyphs = {chess.KING: "\u265A", chess.QUEEN: "\u265B", chess.ROOK: "\u265C",
                      chess.BISHOP: "\u265D", chess.KNIGHT: "\u265E", chess.PAWN: "\u265F"}
            p.setFont(QFont("DejaVu Sans", int(size * 0.72)))
            p.setPen(QColor("#111") if piece.color == chess.WHITE else QColor("#ddd"))
            p.drawText(QRectF(0, 0, size, size), Qt.AlignmentFlag.AlignCenter,
                       glyphs[piece.piece_type])
            p.end()
        self._pix_cache[key] = pm
        return pm

    # ------------------------------------------------------------------
    # painting
    # ------------------------------------------------------------------
    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        br = self._board_rect()
        ss = self._square_size()

        # board texture ------------------------------------------------
        theme = self._registry.board(self.board_theme_key)
        need = int(br.width())
        if self._board_cache is None or self._board_cache.width() != need:
            img_path = theme.image
            try:
                src = QPixmap(img_path)
            except Exception:
                src = QPixmap()
            if src.isNull():
                self._board_cache = None
            else:
                self._board_cache = src.scaled(need, need,
                                               Qt.AspectRatioMode.IgnoreAspectRatio,
                                               Qt.TransformationMode.SmoothTransformation)
        if self._board_cache is not None:
            p.drawPixmap(br.topLeft().toPoint(), self._board_cache)
        else:
            light, dark = QColor(theme.light), QColor(theme.dark)
            for sq in SQ_NAMES:
                r = self._square_rect(sq)
                f = ord(sq[0]) - ord("a")
                rk = int(sq[1]) - 1
                p.fillRect(r, light if (f + rk) % 2 == 1 else dark)

        # overlays ----------------------------------------------------
        if self.last_move:
            for sq in self.last_move:
                p.fillRect(self._square_rect(sq), COLOR_LAST_MOVE)
        for sq, color in self.highlight_squares.items():
            c = QColor(color)
            c.setAlpha(110)
            p.fillRect(self._square_rect(sq), c)
        for sq in self.marks:
            p.fillRect(self._square_rect(sq), COLOR_MARK)
        for frm, to in self.premoves:
            p.fillRect(self._square_rect(frm), COLOR_PREMOVE)
            p.fillRect(self._square_rect(to), COLOR_PREMOVE)
        if self.selected:
            p.fillRect(self._square_rect(self.selected), COLOR_SELECTED)
        if self._hover_sq and self._drag_active is False:
            p.fillRect(self._square_rect(self._hover_sq), COLOR_HOVER)
        if self.check_square:
            r = self._square_rect(self.check_square)
            grad = QRadialGradient(r.center(), ss * 0.62)
            grad.setColorAt(0.0, QColor(231, 76, 60, 210))
            grad.setColorAt(0.65, QColor(231, 76, 60, 90))
            grad.setColorAt(1.0, QColor(231, 76, 60, 0))
            p.fillRect(r, QBrush(grad))

        # legal-move dots --------------------------------------------
        for sq, is_capture in self.legal_targets.items():
            r = self._square_rect(sq)
            if is_capture:
                pen = QPen(COLOR_RING, ss * 0.085)
                p.setPen(pen)
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawEllipse(r.center(), ss * 0.42, ss * 0.42)
            else:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QBrush(COLOR_DOT))
                p.drawEllipse(r.center(), ss * 0.16, ss * 0.16)

        # pieces ------------------------------------------------------
        anim_from = anim_to = None
        anim_piece = anim_cap = anim_cap_sq = None
        if self._anim:
            anim_piece = self._anim["piece"]
            anim_from = self._anim["from"]
            anim_to = self._anim["to"]
            anim_cap = self._anim["captured"]
            anim_cap_sq = self._anim["cap_sq"]

        piece_size = int(ss * 0.92)
        for sq in SQ_NAMES:
            piece = self._board.piece_at(chess.parse_square(sq))
            if piece is None:
                continue
            if anim_to and sq == anim_to and piece == anim_piece:
                continue  # drawn below during animation
            r = self._square_rect(sq)
            pm = self._piece_pixmap(piece, piece_size)
            target = QRectF(r.center().x() - piece_size / 2,
                            r.center().y() - piece_size / 2,
                            piece_size, piece_size)
            if anim_cap and sq == anim_cap_sq:
                p.setOpacity(max(0.0, 1.0 - self._anim_value * 1.4))
            p.drawPixmap(target.topLeft().toPoint(), pm)
            p.setOpacity(1.0)

        # animating piece --------------------------------------------
        if self._anim and anim_piece is not None:
            r0 = self._square_rect(anim_from)
            r1 = self._square_rect(anim_to)
            t = self._anim_value
            cx = r0.center().x() + (r1.center().x() - r0.center().x()) * t
            cy = r0.center().y() + (r1.center().y() - r0.center().y()) * t
            pm = self._piece_pixmap(anim_piece, piece_size)
            p.drawPixmap(QPoint(int(cx - piece_size / 2), int(cy - piece_size / 2)), pm)

        # drag piece --------------------------------------------------
        if self._drag_active and self._drag_sq and self._drag_pos:
            piece = self._board.piece_at(chess.parse_square(self._drag_sq))
            if piece is not None:
                size = int(ss * 1.02)
                pm = self._piece_pixmap(piece, size)
                p.setOpacity(0.92)
                p.drawPixmap(QPoint(int(self._drag_pos.x() - size / 2),
                                    int(self._drag_pos.y() - size / 2)), pm)
                p.setOpacity(1.0)

        # suggestion arrows (chess.com style) -------------------------
        if self.secondary_arrow:
            self._draw_arrow(p, self.secondary_arrow[0], self.secondary_arrow[1],
                             QColor(76, 130, 200, 130), ss)
        if self.best_arrow:
            self._draw_arrow(p, self.best_arrow[0], self.best_arrow[1],
                             QColor(106, 168, 79, 230), ss)   # best-move green
        for frm, to in self.arrows:
            self._draw_arrow(p, frm, to, COLOR_ARROW, ss)
        if self._arrow_start and self._arrow_preview:
            self._draw_arrow(p, self._arrow_start, self._arrow_preview,
                             COLOR_ARROW_PREVIEW, ss)

        # classification badge on the move's destination square -------
        if self.move_badge:
            self._draw_badge(p, self.move_badge[0], self.move_badge[1], ss)

        # coordinates -------------------------------------------------
        if self.show_coordinates:
            f = QFont(self.font())
            f.setPointSizeF(max(7.0, ss * 0.135))
            f.setBold(True)
            p.setFont(f)

            def _is_dark(sq: str) -> bool:
                fi = ord(sq[0]) - ord("a")
                rk = int(sq[1]) - 1
                return (fi + rk) % 2 == 0

            for i in range(8):
                # file letters on the bottom row
                file = i if not self._flipped else 7 - i
                letter = chr(ord("a") + file)
                bottom_rank = 1 if not self._flipped else 8
                sq = f"{letter}{bottom_rank}"
                r = QRectF(br.x() + i * ss, br.y() + 7 * ss, ss, ss)
                col = QColor("#f0f0f0") if _is_dark(sq) else QColor("#3c3c3c")
                p.setPen(col)
                p.drawText(r.adjusted(0, 0, -ss * 0.09, -ss * 0.05),
                           Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom,
                           letter)
                # rank numbers on the left column
                rank = 8 - i if not self._flipped else i + 1
                sq2 = f"a{rank}"
                r2 = QRectF(br.x(), br.y() + i * ss, ss, ss)
                col2 = QColor("#f0f0f0") if _is_dark(sq2) else QColor("#3c3c3c")
                p.setPen(col2)
                p.drawText(r2.adjusted(ss * 0.09, ss * 0.05, 0, 0),
                           Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop,
                           str(rank))
        p.end()

    def _draw_arrow(self, painter: QPainter, frm: str, to: str, color: QColor,
                    ss: float):
        """Chess.com-style rounded arrow with a solid triangular head."""
        if frm == to:
            return
        p0 = self._square_rect(frm).center()
        p2 = self._square_rect(to).center()
        dx = p2.x() - p0.x()
        dy = p2.y() - p0.y()
        dist = max(1.0, (dx * dx + dy * dy) ** 0.5)
        ux, uy = dx / dist, dy / dist
        px, py = -uy, ux                      # perpendicular

        tip = QPointF(p2.x() - ux * ss * 0.03, p2.y() - uy * ss * 0.03)
        head_len = ss * 0.36
        head_w = ss * 0.32
        base = QPointF(tip.x() - ux * head_len, tip.y() - uy * head_len)
        start = QPointF(p0.x() + ux * ss * 0.12, p0.y() + uy * ss * 0.12)

        # shaft (stops exactly at the head base, round caps)
        painter.setPen(QPen(color, ss * 0.175, Qt.PenStyle.SolidLine,
                            Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawLine(start, base)

        # head
        left = QPointF(base.x() + px * head_w / 2, base.y() + py * head_w / 2)
        right = QPointF(base.x() - px * head_w / 2, base.y() - py * head_w / 2)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(color))
        painter.drawPolygon(QPolygonF([tip, left, right]))

    def _draw_badge(self, painter: QPainter, sq: str, label: str, ss: float):
        """Small coloured classification chip on the top-right of a square
        (chess.com shows the !/?/!! ... badges on the board)."""
        from ..analysis.classifier import LABEL_COLOR, LABEL_SYMBOL
        symbol = LABEL_SYMBOL.get(label, "")
        if not symbol or any(ord(ch) >= 0x1F000 for ch in symbol):
            # emoji glyphs are unreliable in the board font -> crisp fallback
            symbol = {"book": "\u25c9", "forced": "\u2192"}.get(label, "")
        if not symbol:
            return
        color = QColor(LABEL_COLOR.get(label, "#888888"))
        r = self._square_rect(sq)
        rad = ss * 0.235
        center = QPointF(r.right() - ss * 0.20, r.top() + ss * 0.20)

        # drop shadow + dark ring + coloured fill
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, 90))
        painter.drawEllipse(center + QPointF(0.035 * ss, 0.05 * ss), rad, rad)
        painter.setBrush(color)
        painter.setPen(QPen(QColor(0, 0, 0, 160), max(1.0, ss * 0.018)))
        painter.drawEllipse(center, rad, rad)

        f = QFont(self.font())
        f.setBold(True)
        f.setPointSizeF(max(6.5, ss * 0.22 if len(symbol) == 1 else ss * 0.185))
        painter.setFont(f)
        painter.setPen(QColor("#1c1a17") if label in
                       ("best", "excellent", "good", "inaccuracy", "book")
                       else QColor("#ffffff"))
        painter.drawText(QRectF(center.x() - rad, center.y() - rad,
                                rad * 2, rad * 2),
                         Qt.AlignmentFlag.AlignCenter, symbol)

    # ------------------------------------------------------------------
    # interaction
    # ------------------------------------------------------------------
    def mousePressEvent(self, event):
        sq = self._square_at(event.position())
        if event.button() == Qt.MouseButton.RightButton:
            if sq:
                self._arrow_start = sq
                self._arrow_preview = sq
                self.update()
            return
        if event.button() != Qt.MouseButton.LeftButton or sq is None:
            return
        if not self.interactive:
            return
        # click-click move: the click landed on a highlighted target
        if sq in self.legal_targets and self.selected and self.selected != sq:
            self.move_attempted.emit(self.selected, sq)
            self.selected = None
            self.legal_targets = {}
            self.update()
            return
        piece = self._board.piece_at(chess.parse_square(sq))
        selectable = piece is not None and (
            self.interactive_color is None or piece.color == self.interactive_color)
        if selectable:
            self.selected = sq
            self._drag_sq = sq
            self._drag_pos = QPointF(event.position())
            self._drag_active = False       # becomes True once the mouse moves
            self.square_clicked.emit(sq)
            self.update()
        else:
            self.selected = None
            self.legal_targets = {}
            self.update()

    def mouseMoveEvent(self, event):
        pos = QPointF(event.position())
        self._hover_sq = self._square_at(event.position())
        if self._arrow_start:
            self._arrow_preview = self._hover_sq
        if self._drag_sq and event.buttons() & Qt.MouseButton.LeftButton:
            self._drag_active = True
            self._drag_pos = pos
        self.update()

    def mouseReleaseEvent(self, event):
        sq = self._square_at(event.position())
        if event.button() == Qt.MouseButton.RightButton and self._arrow_start:
            if sq and sq != self._arrow_start:
                pair = (self._arrow_start, sq)
                if pair in self.arrows:
                    self.arrows.remove(pair)
                else:
                    self.arrows.append(pair)
                self.arrow_changed.emit()
            elif sq == self._arrow_start:
                if sq in self.marks:
                    self.marks.discard(sq)
                else:
                    self.marks.add(sq)
            self._arrow_start = None
            self._arrow_preview = None
            self.update()
            return
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if self._drag_sq and self._drag_active and sq and sq != self._drag_sq and self.interactive:
            frm, to = self._drag_sq, sq
            self._drag_sq = None
            self._drag_pos = None
            self._drag_active = False
            self.selected = None
            self.legal_targets = {}
            self.move_attempted.emit(frm, to)
        else:
            self._drag_sq = None
            self._drag_pos = None
            self._drag_active = False
        self.update()

    def leaveEvent(self, event):
        self._hover_sq = None
        self.update()
