#!/usr/bin/env python3
"""
Chess Desktop - a Qt desktop chess app to play against Stockfish with
chess.com-style game review (accuracy, classification, eval bar & graph).

Run:  python main.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PySide6.QtGui import QFont  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("ChessDesktop")
    app.setOrganizationName("CodersOfDelhi")
    app.setStyle("Fusion")

    from app.ui.styles import app_stylesheet, init_fonts
    font, _ = init_fonts()
    app.setFont(QFont(font))
    app.setStyleSheet(app_stylesheet())

    from app.ui.main_window import MainWindow
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
