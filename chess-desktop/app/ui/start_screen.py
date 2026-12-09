"""
Start screen: mode, side, difficulty, time control, themes and options -
a chess.com-style game setup page.
"""
import os
import threading
from typing import Optional

import chess
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFrame, QGridLayout,
                               QHBoxLayout, QLabel, QPushButton, QScrollArea,
                               QSizePolicy, QVBoxLayout, QWidget)

from ..engine import LEVELS, Level
from ..themes import get_registry
from ..ui.styles import ACCENT, TEXT_DIM

PRESETS = [
    ("1+0", "Bullet", 60_000, 0),
    ("3+2", "Blitz", 180_000, 2000),
    ("5+0", "Blitz", 300_000, 0),
    ("10+0", "Rapid", 600_000, 0),
    ("15+10", "Rapid", 900_000, 10_000),
    ("30+0", "Classical", 1_800_000, 0),
    ("\u221E", "Unlimited", None, 0),
]


class _Signals(QObject):
    pack_done = Signal(bool, str)


class StartScreen(QWidget):
    start_requested = Signal(object)      # dict with the whole setup

    def __init__(self, engine_path: Optional[str], engine_name: str = "",
                 parent=None, engine_source: str = "api"):
        super().__init__(parent)
        self.engine_path = engine_path
        self.engine_name = engine_name
        self.engine_source = engine_source if engine_source in ("api", "local") else "api"
        self._signals = _Signals()
        self._signals.pack_done.connect(self._pack_done)
        self._time_idx = 3
        self._level_idx = 2

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        root.addWidget(scroll)
        container = QWidget()
        scroll.setWidget(container)
        lay = QVBoxLayout(container)
        lay.setContentsMargins(36, 28, 36, 28)
        lay.setSpacing(18)

        # header ------------------------------------------------------
        header = QHBoxLayout()
        logo = QLabel()
        reg = get_registry()
        from ..ui.pieceimg import piece_pixmap
        pm = piece_pixmap("cburnett", chess.Piece(chess.KNIGHT, chess.WHITE), 72)
        if not pm.isNull():
            logo.setPixmap(pm)
        header.addWidget(logo)
        title_col = QVBoxLayout()
        title = QLabel("Chess Desktop")
        f = QFont(self.font())
        f.setPointSize(26)
        f.setBold(True)
        title.setFont(f)
        sub = QLabel("Play against Stockfish \u00b7 chess.com-style game review, "
                     "accuracy & move classification")
        sub.setStyleSheet(f"color: {TEXT_DIM}; font-size: 13px;")
        title_col.addWidget(title)
        title_col.addWidget(sub)
        header.addLayout(title_col)
        header.addStretch(1)
        lay.addLayout(header)

        # mode selection ---------------------------------------------
        mode_card = self._card()
        ml = QVBoxLayout(mode_card)
        ml.addWidget(self._section("Game mode"))
        mode_row = QHBoxLayout()
        self.mode_btns = {}
        for key, name, desc in [
            ("ai", "Play vs Computer", "Stockfish at 7 difficulty levels"),
            ("local", "Two Players", "Pass-and-play on this computer"),
        ]:
            btn = QPushButton(f"{name}\n{desc}")
            btn.setCheckable(True)
            btn.setFixedHeight(64)
            btn.setStyleSheet(
                "QPushButton { text-align: left; padding: 10px 18px; }")
            btn.clicked.connect(lambda _=False, k=key: self._set_mode(k))
            mode_row.addWidget(btn)
            self.mode_btns[key] = btn
        ml.addLayout(mode_row)
        lay.addWidget(mode_card)

        # AI options --------------------------------------------------
        self.ai_card = self._card()
        al = QVBoxLayout(self.ai_card)
        al.addWidget(self._section("Play as"))
        side_row = QHBoxLayout()
        self.side_btns = {}
        for key, name in [("w", "White"), ("random", "Random"), ("b", "Black")]:
            btn = QPushButton(name)
            btn.setCheckable(True)
            btn.clicked.connect(lambda _=False, k=key: self._set_side(k))
            side_row.addWidget(btn)
            self.side_btns[key] = btn
        side_row.addStretch(1)
        al.addLayout(side_row)

        al.addWidget(self._section("Difficulty \u2014 click a level"))
        chip_row = QHBoxLayout()
        chip_row.setSpacing(6)
        self.level_btns = []
        for i, lv in enumerate(LEVELS):
            chip = QPushButton(lv.name)
            chip.setCheckable(True)
            chip.setProperty("levelChip", True)
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.clicked.connect(lambda _=False, idx=i: self._level_changed(idx))
            chip_row.addWidget(chip)
            self.level_btns.append(chip)
        chip_row.addStretch(1)
        al.addLayout(chip_row)
        self.level_card = QFrame()
        self.level_card.setObjectName("cardAlt")
        self.level_lay = QVBoxLayout(self.level_card)
        self.level_lay.setContentsMargins(14, 8, 14, 8)
        self.level_name = QLabel()
        self.level_name.setStyleSheet("font-size: 15px; font-weight: bold;")
        self.level_desc = QLabel()
        self.level_desc.setStyleSheet(f"color: {TEXT_DIM}; font-size: 11px;")
        self.level_desc.setWordWrap(True)
        self.level_elo = QLabel()
        self.level_elo.setStyleSheet(
            f"color: {ACCENT}; font-weight: bold; font-size: 13px;")
        self.level_lay.addWidget(self.level_name)
        self.level_lay.addWidget(self.level_elo)
        self.level_lay.addWidget(self.level_desc)
        al.addWidget(self.level_card)
        self._level_changed(self._level_idx)
        lay.addWidget(self.ai_card)

        # time controls ----------------------------------------------
        time_card = self._card()
        tl = QVBoxLayout(time_card)
        tl.addWidget(self._section("Time control"))
        grid = QGridLayout()
        grid.setSpacing(8)
        self.time_btns = []
        for i, (label, kind, base, inc) in enumerate(PRESETS):
            btn = QPushButton(f"{label}  \u00b7  {kind}")
            btn.setCheckable(True)
            btn.clicked.connect(lambda _=False, idx=i: self._set_time(idx))
            grid.addWidget(btn, i // 4, i % 4)
            self.time_btns.append(btn)
        tl.addLayout(grid)
        lay.addWidget(time_card)

        # appearance -------------------------------------------------
        look_card = self._card()
        gl = QGridLayout(look_card)
        gl.setVerticalSpacing(10)
        gl.addWidget(self._section("Board theme"), 0, 0, 1, 2)
        gl.addWidget(self._section("Piece set"), 0, 2, 1, 2)
        self.board_combo = QComboBox()
        self.piece_combo = QComboBox()
        self.board_preview = QLabel()
        self.board_preview.setFixedSize(120, 120)
        self.piece_preview = QLabel()
        self.piece_preview.setFixedSize(120, 120)
        for b in reg.boards:
            self.board_combo.addItem(b.name, b.key)
        for ps in reg.pieces:
            self.piece_combo.addItem(ps.name, ps.key)
        self.board_combo.currentIndexChanged.connect(self._theme_changed)
        self.piece_combo.currentIndexChanged.connect(self._theme_changed)
        gl.addWidget(self.board_combo, 1, 0)
        gl.addWidget(self.board_preview, 1, 1, 2, 1)
        gl.addWidget(self.piece_combo, 1, 2)
        gl.addWidget(self.piece_preview, 1, 3, 2, 1)
        gl.addWidget(QLabel("Also available: the exact chess.com boards &\n"
                            "pieces used by chess.html - see Online pack \u2192"),
                     2, 0, 1, 1)
        gl.addWidget(QLabel("Classic \u00b7 Tournament \u00b7 Alpha \u00b7 Fresca \u00b7 Maestro"),
                     2, 2, 1, 1)
        lay.addWidget(look_card)

        # options ----------------------------------------------------
        opt_card = self._card()
        ol = QGridLayout(opt_card)
        ol.setVerticalSpacing(12)
        ol.addWidget(self._section("Options"), 0, 0, 1, 2)
        self.checks = {}
        options = [
            ("eval_bar", "Evaluation bar", True),
            ("analysis", "Engine analysis (top lines)", True),
            ("live_review", "Live move classification", True),
            ("sounds", "Move sounds", True),
            ("coords", "Board coordinates", True),
            ("auto_review", "Full game review after game", True),
        ]
        for i, (key, label, default) in enumerate(options):
            cb = QCheckBox(label)
            cb.setChecked(default)
            self.checks[key] = cb
            ol.addWidget(cb, 1 + i // 2, i % 2)
        from PySide6.QtWidgets import QSpinBox
        rating_row = QHBoxLayout()
        rating_row.addWidget(QLabel(
            "Your playing rating \u2014 not a difficulty slider (it only adjusts "
            "how generous Brilliant/Great/Miss calls are, like chess.com):"))
        self.rating_spin = QSpinBox()
        self.rating_spin.setRange(400, 3000)
        self.rating_spin.setValue(1500)
        self.rating_spin.setSingleStep(100)
        rating_row.addWidget(self.rating_spin)
        rating_row.addStretch(1)
        ol.addLayout(rating_row, 3, 0, 1, 2)
        lay.addWidget(opt_card)

        # engine + online pack ---------------------------------------
        side_col = QHBoxLayout()
        engine_card = self._card()
        el = QVBoxLayout(engine_card)
        el.addWidget(self._section("Chess engine"))
        self.engine_combo = QComboBox()
        self.engine_combo.addItem(
            "Cloud Stockfish 19 \u2014 chess-api.com (recommended)", "api")
        self.engine_combo.addItem("Local Stockfish engine", "local")
        self.engine_combo.setCurrentIndex(
            1 if self.engine_source == "local" else 0)
        self.engine_combo.currentIndexChanged.connect(self._engine_source_changed)
        el.addWidget(self.engine_combo)
        self.engine_status = QLabel()
        self.engine_status.setWordWrap(True)
        self._update_engine_status()
        el.addWidget(self.engine_status)
        self.engine_btn = QPushButton("Locate Stockfish\u2026")
        self.engine_btn.clicked.connect(self._pick_engine)
        el.addWidget(self.engine_btn)
        side_col.addWidget(engine_card, 1)

        pack_card = self._card()
        pl = QVBoxLayout(pack_card)
        pl.addWidget(self._section("Online theme pack"))
        pl.addWidget(QLabel("Downloads the same boards & piece images\n"
                            "that chess.html uses from chess.com's CDN."))
        self.pack_btn = QPushButton("Download online themes")
        self.pack_btn.clicked.connect(self._download_pack)
        pl.addWidget(self.pack_btn)
        self.pack_status = QLabel("")
        self.pack_status.setStyleSheet(f"color: {TEXT_DIM}; font-size: 11px;")
        pl.addWidget(self.pack_status)
        side_col.addWidget(pack_card, 1)
        lay.addLayout(side_col)

        # start ------------------------------------------------------
        self.start_btn = QPushButton("Start Game")
        self.start_btn.setObjectName("accent")
        self.start_btn.setFixedHeight(58)
        self.start_btn.clicked.connect(self._on_start)
        lay.addWidget(self.start_btn)
        lay.addStretch(1)

        # defaults
        self._set_mode("ai")
        self._set_side("w")
        self._set_time(self._time_idx)
        self._level_changed(self._level_idx)
        self._theme_changed()

    # ------------------------------------------------------------------
    def _card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("card")
        return card

    def _section(self, text: str) -> QLabel:
        lbl = QLabel(text)
        f = QFont(self.font())
        f.setPointSize(12)
        f.setBold(True)
        lbl.setFont(f)
        lbl.setStyleSheet("color: #cfcac4;")
        return lbl

    def _set_mode(self, key: str):
        for k, btn in self.mode_btns.items():
            btn.setChecked(k == key)
            btn.setStyleSheet(
                "QPushButton { text-align: left; padding: 10px 18px; %s }" % (
                    f"background: {ACCENT}; color: #1d2413;" if k == key else ""))
        self.ai_card.setVisible(key == "ai")

    def _set_side(self, key: str):
        for k, btn in self.side_btns.items():
            btn.setChecked(k == key)

    def _set_time(self, idx: int):
        self._time_idx = idx
        for i, btn in enumerate(self.time_btns):
            btn.setChecked(i == idx)

    def _level_changed(self, idx: int):
        self._level_idx = int(idx)
        for i, btn in enumerate(self.level_btns):
            btn.setChecked(i == self._level_idx)
        lv: Level = LEVELS[self._level_idx]
        self.level_name.setText(f"{lv.name}")
        self.level_elo.setText(f"Engine strength: {lv.elo_label} Elo")
        self.level_desc.setText(lv.description)

    def _theme_changed(self, *_):
        reg = get_registry()
        board_key = self.board_combo.currentData()
        piece_key = self.piece_combo.currentData()
        # board preview: top-left 2x2 of the board image
        b = reg.board(board_key)
        pm = QPixmap(b.image)
        if not pm.isNull():
            crop = pm.copy(0, 0, pm.width() // 2, pm.height() // 2)
            self.board_preview.setPixmap(
                crop.scaled(120, 120, Qt.AspectRatioMode.IgnoreAspectRatio,
                            Qt.TransformationMode.SmoothTransformation))
        # piece preview: knight + pawn on a mini board
        from ..ui.pieceimg import piece_pixmap
        canvas = QPixmap(120, 120)
        canvas.fill(QColor(b.dark))
        p = QPainter(canvas)
        p.fillRect(0, 0, 60, 60, QColor(b.light))
        p.fillRect(60, 60, 60, 60, QColor(b.light))
        for piece, pos in [(chess.Piece(chess.KNIGHT, chess.WHITE), (66, 60)),
                           (chess.Piece(chess.PAWN, chess.BLACK), (6, 4))]:
            img = piece_pixmap(piece_key, piece, 52)
            if not img.isNull():
                p.drawPixmap(pos[0], pos[1], img)
        p.end()
        self.piece_preview.setPixmap(canvas)

    def _engine_source_changed(self, *_):
        self.engine_source = self.engine_combo.currentData()
        if hasattr(self, "engine_btn"):
            self.engine_btn.setEnabled(self.engine_source == "local")
        self._update_engine_status()

    def _update_engine_status(self):
        if getattr(self, "engine_source", "api") == "api":
            self.engine_status.setText(
                "\u2713  Cloud Stockfish 19 via chess-api.com \u2014 deep analysis,\n"
                "eval bar & strong moves. Falls back to a local engine if offline.")
            self.engine_status.setStyleSheet("color: #8fce5e;")
            if hasattr(self, "engine_btn"):
                self.engine_btn.setEnabled(False)
            return
        if hasattr(self, "engine_btn"):
            self.engine_btn.setEnabled(True)
        if self.engine_path:
            name = self.engine_name or "Stockfish"
            if isinstance(self.engine_path, (list, tuple)):
                detail = "Built-in engine (weak) \u2014 install Stockfish for full strength"
                name = "Built-in engine"
            else:
                detail = os.path.basename(self.engine_path)
            self.engine_status.setText(f"\u2713  Engine found: {name}\n{detail}")
            self.engine_status.setStyleSheet("color: #8fce5e;")
        else:
            self.engine_status.setText(
                "\u26a0  Stockfish not found. Download it from stockfishchess.org\n"
                "and use the button below to select the executable.")
            self.engine_status.setStyleSheet("color: #f7c631;")

    def set_engine(self, path: Optional[str], name: str = ""):
        self.engine_path = path
        self.engine_name = name
        self._update_engine_status()

    def _pick_engine(self):
        from PySide6.QtWidgets import QFileDialog
        path, _ = QFileDialog.getOpenFileName(
            self, "Select the Stockfish executable", "",
            "Executables (*.exe);;All files (*)")
        if path:
            self.engine_path = path
            self.engine_name = "Stockfish"
            self.engine_combo.setCurrentIndex(1)     # switch to local engine
            self._engine_source_changed()
            self._update_engine_status()

    # -- online theme pack (chess.html's CDN assets) --------------------
    def _download_pack(self):
        self.pack_btn.setEnabled(False)
        self.pack_status.setText("Downloading from assets-themes.chess.com\u2026")

        def work():
            from ..themes import download_online_pack
            def progress(done, total):
                self._signals.pack_done.emit(False,
                                             f"Downloading {done}/{total}\u2026")
            ok, err = download_online_pack(progress)
            msg = ("Online themes ready \u2014 they now appear in the theme lists."
                   if ok else
                   f"Download failed \u2014 {err or 'unknown error'}")
            self._signals.pack_done.emit(ok, msg)

        threading.Thread(target=work, daemon=True).start()

    def _pack_done(self, ok: bool, msg: str):
        self.pack_status.setText(msg)
        self.pack_btn.setEnabled(True)
        if ok:
            reg = get_registry()
            reg._scan_online()
            cur_b, cur_p = self.board_combo.currentData(), self.piece_combo.currentData()
            self.board_combo.blockSignals(True)
            self.piece_combo.blockSignals(True)
            self.board_combo.clear()
            self.piece_combo.clear()
            for b in reg.boards:
                self.board_combo.addItem(b.name, b.key)
            for ps in reg.pieces:
                self.piece_combo.addItem(ps.name, ps.key)
            idx = self.board_combo.findData(cur_b)
            self.board_combo.setCurrentIndex(max(0, idx))
            idx = self.piece_combo.findData(cur_p)
            self.piece_combo.setCurrentIndex(max(0, idx))
            self.board_combo.blockSignals(False)
            self.piece_combo.blockSignals(False)

    # ------------------------------------------------------------------
    def _on_start(self):
        mode = "ai" if self.mode_btns["ai"].isChecked() else "local"
        side_key = next((k for k, b in self.side_btns.items() if b.isChecked()), "w")
        if side_key == "random":
            import random as _r
            side_key = _r.choice(["w", "b"])
        label, kind, base, inc = PRESETS[self._time_idx]
        config = {
            "mode": mode,
            "color": {"w": chess.WHITE, "b": chess.BLACK}.get(side_key),
            "level_key": LEVELS[self._level_idx].key,
            "time_label": label,
            "base_time_ms": base,
            "increment_ms": inc,
            "board_theme": self.board_combo.currentData(),
            "piece_set": self.piece_combo.currentData(),
            "engine_path": self.engine_path,
            "engine_source": getattr(self, "engine_source", "api"),
            "player_rating": self.rating_spin.value(),
            "options": {k: cb.isChecked() for k, cb in self.checks.items()},
        }
        self.start_requested.emit(config)
