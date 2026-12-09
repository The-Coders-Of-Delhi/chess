"""
Reusable game-screen widgets: player cards with clocks, the move list with
chess.com classification colours, and the engine analysis panel.
"""
import chess
from PySide6.QtCore import QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPixmap
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QHeaderView,
                               QLabel, QTableWidget, QTableWidgetItem, QVBoxLayout,
                               QWidget)

from ..analysis.classifier import LABEL_COLOR, LABEL_SYMBOL, LABEL_TEXT
from ..ui.styles import FONT_MONO, TEXT_DIM
from ..themes import get_registry


def fmt_clock(ms) -> str:
    if ms is None:
        return "\u221E"
    ms = max(0, int(ms))
    total = ms // 1000
    if total >= 3600:
        h = total // 3600
        m = (total % 3600) // 60
        return f"{h}:{m:02d}:{total % 60:02d}"
    m, s = divmod(total, 60)
    if total < 20:
        tenths = (ms % 1000) // 100
        return f"{m}:{s:02d}.{tenths}"
    return f"{m}:{s:02d}"


class PieceAvatar(QLabel):
    """Round avatar showing a piece from the current piece set."""

    def __init__(self, piece_type: int, color: chess.Color, size: int = 44):
        super().__init__()
        self.piece_type = piece_type
        self.color = color
        self.size = size
        self.setFixedSize(size, size)
        self.refresh()

    def refresh(self):
        from ..ui.pieceimg import piece_pixmap
        piece = chess.Piece(self.piece_type, self.color)
        pm = piece_pixmap("cburnett", piece, self.size - 8)
        if pm.isNull():
            self.setText(chess.piece_symbol(self.piece_type))
            return
        canvas = QPixmap(self.size, self.size)
        canvas.fill(QColor("#4b4844"))
        painter = QPainter(canvas)
        painter.drawPixmap((self.size - pm.width()) // 2,
                           (self.size - pm.height()) // 2, pm)
        painter.end()
        self.setPixmap(canvas)


class PlayerCard(QFrame):
    """Avatar + name + engine level + clock."""

    def __init__(self, name: str, sub: str = "", piece_type=chess.KING,
                 color=chess.WHITE, show_clock=True, parent=None):
        super().__init__(parent)
        self.setObjectName("cardAlt")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 8, 14, 8)
        self.avatar = PieceAvatar(piece_type, color, 46)
        lay.addWidget(self.avatar)
        info = QVBoxLayout()
        info.setSpacing(0)
        self.name_lbl = QLabel(name)
        f = QFont(self.font())
        f.setPointSize(11)
        f.setBold(True)
        self.name_lbl.setFont(f)
        self.sub_lbl = QLabel(sub)
        self.sub_lbl.setStyleSheet("color: #a9a5a0; font-size: 11px;")
        info.addWidget(self.name_lbl)
        info.addWidget(self.sub_lbl)
        lay.addLayout(info)
        lay.addStretch(1)
        self.clock = QLabel("")
        self.clock.setFont(QFont(FONT_MONO.family(), 22))
        self.clock.setStyleSheet("color: #e8e6e3;")
        self.clock.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.clock.setVisible(show_clock)
        lay.addWidget(self.clock)
        self._active = False

    def set_clock_ms(self, ms, active: bool):
        self.clock.setText(fmt_clock(ms))
        self._active = active
        low = ms is not None and ms < 20000
        if active:
            self.clock.setStyleSheet(
                f"color: {'#ff8a80' if low else '#ffffff'}; background: "
                f"{'#5a3a36' if low else '#57524d'}; border-radius: 8px;"
                f"padding: 2px 10px; font-weight: bold;")
        else:
            self.clock.setStyleSheet("color: #a9a5a0; padding: 2px 10px;")

    def set_names(self, name: str, sub: str = ""):
        self.name_lbl.setText(name)
        self.sub_lbl.setText(sub)


class MoveList(QTableWidget):
    """Two-column move list; each move clickable; coloured by classification."""
    ply_selected = Signal(int)

    def __init__(self, parent=None):
        super().__init__(0, 3, parent)
        self.setHorizontalHeaderLabels(["#", "White", "Black"])
        self.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.verticalHeader().setVisible(False)
        self.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.setShowGrid(False)
        self.setStyleSheet("QTableWidget { background: transparent; }")
        self.itemClicked.connect(self._on_click)
        self._ply_rows = {}

    def _on_click(self, item: QTableWidgetItem):
        ply = item.data(Qt.ItemDataRole.UserRole)
        if ply is not None:
            self.ply_selected.emit(int(ply))

    def clear_moves(self):
        self.setRowCount(0)
        self._ply_rows = {}

    def add_move(self, ply: int, san: str, label: str = "", mvno: int = 0,
                 is_white: bool = True):
        row = ply // 2
        col = 1 if is_white else 2
        while self.rowCount() <= row:
            r = self.rowCount()
            self.insertRow(r)
            num = QTableWidgetItem(f"{r + 1}.")
            num.setForeground(QColor("#7d7975"))
            num.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self.setItem(r, 0, num)
            for c in (1, 2):
                placeholder = QTableWidgetItem("")
                placeholder.setFlags(Qt.ItemFlag.ItemIsEnabled)
                self.setItem(r, c, placeholder)
        symbol = LABEL_SYMBOL.get(label, "")
        color = LABEL_COLOR.get(label, "#e8e6e3")
        item = self.item(row, col)
        item.setText(san)
        if label:
            from .moveicons import label_icon
            item.setIcon(label_icon(label, 18))
            item.setToolTip(LABEL_TEXT.get(label, label))
        item.setForeground(QColor(color))
        item.setData(Qt.ItemDataRole.UserRole, ply + 1)   # view ply after this move
        self._ply_rows[ply] = (row, col)

    def set_classification(self, ply: int, label: str, san: str):
        row, col = self._ply_rows.get(ply, (None, None))
        if row is None:
            return
        color = LABEL_COLOR.get(label, "#e8e6e3")
        item = self.item(row, col)
        item.setText(san)
        if label:
            from .moveicons import label_icon
            item.setIcon(label_icon(label, 18))
            item.setToolTip(LABEL_TEXT.get(label, label))
        item.setForeground(QColor(color))

    def select_ply(self, view_ply: int):
        """Highlight the move leading to view_ply (0 clears)."""
        self.clearSelection()
        if view_ply <= 0:
            return
        row, col = self._ply_rows.get(view_ply - 1, (None, None))
        if row is not None:
            item = self.item(row, col)
            self.setCurrentItem(item)
            self.scrollToItem(item)


class AnalysisPanel(QFrame):
    """Engine eval + top lines, chess.com style."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 12)
        lay.setSpacing(6)
        head = QHBoxLayout()
        self.title = QLabel("Engine Analysis")
        f = QFont(self.font())
        f.setBold(True)
        f.setPointSize(11)
        self.title.setFont(f)
        self.eval_label = QLabel("0.0")
        self.eval_label.setFont(QFont(FONT_MONO.family(), 18))
        self.eval_label.setStyleSheet("color: #e8e6e3;")
        head.addWidget(self.title)
        head.addStretch(1)
        head.addWidget(self.eval_label)
        lay.addLayout(head)
        self.lines = []
        for i in range(3):
            lbl = QLabel("")
            lbl.setWordWrap(True)
            lbl.setStyleSheet("color: #b9b5b0; font-size: 12px;")
            lbl.setVisible(False)
            lay.addWidget(lbl)
            self.lines.append(lbl)
        self.status = QLabel("Depth -")
        self.status.setStyleSheet("color: #7d7975; font-size: 11px;")
        lay.addWidget(self.status)

    def set_eval_text(self, text: str, mate: bool = False):
        self.eval_label.setText(text)
        self.eval_label.setStyleSheet(
            f"color: {'#f7c631' if mate else '#e8e6e3'};")

    def set_lines(self, pv_texts, depth_text=""):
        for i, lbl in enumerate(self.lines):
            if i < len(pv_texts) and pv_texts[i]:
                lbl.setText(pv_texts[i])
                lbl.setVisible(True)
            else:
                lbl.setVisible(False)
        if depth_text:
            self.status.setText(depth_text)


class StatusBanner(QFrame):
    """Status line + live classification toast (chess.com style)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 10)
        self.icon = QLabel("")
        self.icon.setFixedWidth(38)
        self.icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.text = QLabel("Your turn")
        f = QFont(self.font())
        f.setPointSize(12)
        f.setBold(True)
        self.text.setFont(f)
        self.sub = QLabel("")
        self.sub.setStyleSheet("color: #a9a5a0; font-size: 11px;")
        lay.addWidget(self.icon)
        col = QVBoxLayout()
        col.setSpacing(0)
        col.addWidget(self.text)
        col.addWidget(self.sub)
        lay.addLayout(col)
        self._toast_timer = QTimer(self)
        self._toast_timer.setSingleShot(True)
        self._toast_timer.timeout.connect(self._reset)
        self._default_text = "Your turn"
        self._default_sub = ""

    def set_status(self, text: str, sub: str = ""):
        self._default_text = text
        self._default_sub = sub
        if not self._toast_timer.isActive():
            self.text.setText(text)
            self.sub.setText(sub)
            self.icon.setText("")

    def show_toast(self, label_key: str, text: str):
        color = LABEL_COLOR.get(label_key, "#e8e6e3")
        from .moveicons import label_pixmap
        self.icon.setPixmap(label_pixmap(label_key, 30))
        self.text.setText(text)
        self.text.setStyleSheet(f"color: {color};")
        self.sub.setText(LABEL_TEXT.get(label_key, "").upper())
        self._toast_timer.start(2200)

    def _reset(self):
        self.text.setText(self._default_text)
        self.text.setStyleSheet("color: #e8e6e3;")
        self.icon.clear()
        self.icon.setStyleSheet("")
        self.sub.setText(self._default_sub)
