"""
Main window: start screen <-> game screen, engine services, sounds, settings.
"""
from typing import Optional, Tuple

import chess
from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (QMainWindow, QMessageBox, QStackedWidget)

from ..engine import EngineService, find_engine
from ..themes import get_registry
from ..ui.game_screen import GameScreen
from ..ui.start_screen import StartScreen
from ..ui.styles import init_fonts
from ..config import Config

try:
    from ..sounds import SoundManager
except Exception:  # pragma: no cover
    class SoundManager:
        def play(self, name): pass
        def set_enabled(self, e): pass


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        init_fonts()
        self.config = Config()
        self.sounds = SoundManager(
            enabled=self.config.get_bool("sounds", True))
        self.setWindowTitle("Chess Desktop \u2014 Play vs Stockfish")
        self.resize(1280, 800)
        self.setMinimumSize(1080, 700)

        reg = get_registry()
        from ..ui.pieceimg import piece_pixmap
        pm = piece_pixmap("cburnett", chess.Piece(chess.KNIGHT, chess.WHITE), 64)
        if not pm.isNull():
            self.setWindowIcon(QIcon(pm))

        self.play_service: Optional[EngineService] = None
        self.analysis_service: Optional[EngineService] = None
        self._service_key = None

        engine_path = self.config.get("engine_path") or find_engine()
        if not isinstance(engine_path, str):
            engine_path = find_engine()
        engine_name = ""
        if engine_path:
            engine_name = "Stockfish"

        self.stack = QStackedWidget()
        self.start_screen = StartScreen(
            engine_path, engine_name,
            engine_source=self.config.get("engine_source") or "api")
        self.game_screen = GameScreen()
        self.stack.addWidget(self.start_screen)
        self.stack.addWidget(self.game_screen)
        self.setCentralWidget(self.stack)

        self.start_screen.start_requested.connect(self._start_game)
        self.game_screen.new_game_requested.connect(self._back_to_start)

        geo = self.config.get("geometry")
        if geo:
            self.restoreGeometry(geo)

    # ------------------------------------------------------------------
    def ensure_services(self, engine_path: Optional[str],
                        engine_source: str = "local") -> bool:
        if engine_source != "api" and not engine_path:
            return False
        key = (engine_source, str(engine_path))
        if self.play_service is not None and self._service_key == key:
            return True
        self.close_services()
        try:
            if engine_source == "api":
                from ..chessapi import RemoteEngineService

                def make(name):
                    return RemoteEngineService(fallback_path=engine_path,
                                               parent=self, name=name)
            else:
                def make(name):
                    return EngineService(engine_path, self, name=name)
            self.play_service = make("play")
            self.analysis_service = make("analysis")
            self.play_service.start()
            self.analysis_service.start()
            self._service_key = key
            self.game_screen.attach_services(self.play_service, self.analysis_service)
            self.analysis_service.status_changed.connect(self._engine_status)
            return True
        except Exception as exc:
            QMessageBox.warning(self, "Engine error",
                                f"Could not start the chess engine:\n{exc}")
            return False

    def close_services(self):
        for svc in (self.play_service, self.analysis_service):
            if svc is not None:
                try:
                    svc.stop()
                except Exception:
                    pass
        self.play_service = None
        self.analysis_service = None
        self._service_key = None

    def _engine_status(self, msg: str):
        if "ready" in msg:
            name = msg.replace(" ready", "")
            self.start_screen.engine_name = name
            self.start_screen._update_engine_status()

    # ------------------------------------------------------------------
    def _start_game(self, config: dict):
        engine_path = config.get("engine_path")
        engine_source = config.get("engine_source", "api")
        builtin = False
        needs_engine = (config.get("mode") == "ai"
                        or config.get("options", {}).get("analysis")
                        or config.get("options", {}).get("eval_bar")
                        or config.get("options", {}).get("live_review")
                        or config.get("options", {}).get("auto_review"))
        if needs_engine:
            if not engine_path:
                engine_path = find_engine()
            if not engine_path:
                from ..engine import builtin_engine_command
                engine_path = builtin_engine_command()
                builtin = True
                self.start_screen.set_engine(None)
            if not self.ensure_services(engine_path, engine_source):
                return
        self.config.set("engine_path",
                        engine_path if (not builtin and isinstance(engine_path, str))
                        else "")
        self.config.set("engine_source", engine_source)
        self.config.set("level_key", config.get("level_key"))
        self.config.set("board_theme", config.get("board_theme"))
        self.config.set("piece_set", config.get("piece_set"))
        for k, v in config.get("options", {}).items():
            self.config.set(f"opt_{k}", v)
        self.sounds.set_enabled(config.get("options", {}).get("sounds", True))
        self.game_screen.start_game(config)
        self.stack.setCurrentWidget(self.game_screen)

    def _back_to_start(self):
        self.game_screen._clock_timer.stop()
        self.game_screen.gen += 1       # invalidate pending jobs
        self.stack.setCurrentWidget(self.start_screen)

    # ------------------------------------------------------------------
    def closeEvent(self, event):
        self.config.set("geometry", self.saveGeometry())
        self.config.sync()
        self.close_services()
        super().closeEvent(event)
