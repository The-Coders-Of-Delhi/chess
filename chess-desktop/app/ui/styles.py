"""
Palette and QSS for the chess.com-inspired dark look.
"""
from PySide6.QtGui import QColor, QFont, QFontDatabase

# palette
BG = "#262421"            # window background (warm near-black)
PANEL = "#3a3733"         # cards
PANEL_ALT = "#312e2b"
BORDER = "#4b4844"
TEXT = "#e8e6e3"
TEXT_DIM = "#a9a5a0"
ACCENT = "#81b64c"        # chess.com green
ACCENT_DARK = "#6fa13e"
RED = "#fa412d"
YELLOW = "#f7c631"
ORANGE = "#ffa459"
TEAL = "#26c2a3"
BLUE = "#749bbf"
TAN = "#a88865"

# classification colours (chess.com)
CLASS_COLORS = {
    "brilliant": "#26c2a3",
    "great": "#749bbf",
    "best": "#81b64c",
    "excellent": "#a3d168",
    "good": "#95b776",
    "book": "#a88865",
    "forced": "#9aa7b0",
    "inaccuracy": "#f7c631",
    "miss": "#e58e2c",
    "mistake": "#ffa459",
    "blunder": "#fa412d",
}

FONT_UI = None
FONT_MONO = None


def init_fonts():
    global FONT_UI, FONT_MONO
    families = QFontDatabase.families()
    for cand in ("Segoe UI", "SF Pro Text", "Noto Sans", "DejaVu Sans", "Arial"):
        if cand in families:
            FONT_UI = QFont(cand, 10)
            break
    else:
        FONT_UI = QFont()
        FONT_UI.setPointSize(10)
    for cand in ("Consolas", "SF Mono", "DejaVu Sans Mono", "Menlo", "Courier New"):
        if cand in families:
            FONT_MONO = QFont(cand, 11)
            break
    else:
        FONT_MONO = QFont("monospace", 11)
    return FONT_UI, FONT_MONO


def app_stylesheet() -> str:
    return f"""
    QWidget {{
        background: {BG};
        color: {TEXT};
        font-size: 14px;
    }}
    QLabel {{ background: transparent; }}
    QPushButton {{
        background: {PANEL};
        border: 1px solid {BORDER};
        border-radius: 8px;
        padding: 8px 16px;
        font-weight: 600;
    }}
    QPushButton:hover {{ background: #46423d; }}
    QPushButton:pressed {{ background: #2f2c29; }}
    QPushButton:disabled {{ color: {TEXT_DIM}; background: #2f2c29; }}
    QPushButton#accent {{
        background: {ACCENT};
        color: #1d2413;
        border: none;
        font-size: 16px;
        padding: 12px 24px;
    }}
    QPushButton#accent:hover {{ background: #93c95c; }}
    QPushButton#danger {{ background: #57322c; border: 1px solid #7a3f36; color: #ffb4a8; }}
    QPushButton#danger:hover {{ background: #6b3a31; }}
    QPushButton#ghost {{
        background: transparent; border: 1px solid {BORDER};
    }}
    QFrame#card {{
        background: {PANEL};
        border: 1px solid {BORDER};
        border-radius: 12px;
    }}
    QFrame#cardAlt {{
        background: {PANEL_ALT};
        border: 1px solid {BORDER};
        border-radius: 12px;
    }}
    QComboBox {{
        background: {PANEL};
        border: 1px solid {BORDER};
        border-radius: 8px;
        padding: 6px 10px;
        min-height: 22px;
    }}
    QComboBox:hover {{ background: #46423d; }}
    QComboBox QAbstractItemView {{
        background: {PANEL};
        border: 1px solid {BORDER};
        selection-background-color: {ACCENT};
        selection-color: #1d2413;
    }}
    QCheckBox {{ spacing: 8px; }}
    QCheckBox::indicator {{
        width: 34px; height: 20px;
        border-radius: 10px;
        background: #55514c;
        border: none;
    }}
    QCheckBox::indicator:checked {{ background: {ACCENT}; }}
    QCheckBox::indicator:unchecked {{ background: #55514c; }}
    QPushButton[levelChip="true"] {{
        padding: 7px 13px;
        border-radius: 9px;
        background: #46423d;
        border: 1px solid {BORDER};
        font-size: 12px;
    }}
    QPushButton[levelChip="true"]:hover {{ background: #55504a; border-color: {ACCENT}; }}
    QPushButton[levelChip="true"]:checked {{
        background: {ACCENT};
        color: #1d2413;
        border-color: {ACCENT};
        font-weight: bold;
    }}
    QSlider::groove:horizontal {{
        height: 8px; border-radius: 4px; background: #55514c;
    }}
    QSlider::handle:horizontal {{
        width: 20px; height: 20px; margin: -7px 0;
        border-radius: 10px; background: {ACCENT};
    }}
    QScrollArea {{ border: none; }}
    QScrollBar:vertical {{
        background: transparent; width: 10px; margin: 0;
    }}
    QScrollBar::handle:vertical {{
        background: #55514c; border-radius: 5px; min-height: 30px;
    }}
    QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
    QTableWidget {{
        background: transparent;
        border: none;
        gridline-color: transparent;
        selection-background-color: #46423d;
    }}
    QHeaderView::section {{ background: transparent; border: none; }}
    QToolTip {{
        background: {PANEL}; color: {TEXT};
        border: 1px solid {BORDER}; padding: 4px;
    }}
    QProgressBar {{
        background: #55514c; border: none; border-radius: 6px;
        text-align: center; color: {TEXT};
    }}
    QProgressBar::chunk {{ background: {ACCENT}; border-radius: 6px; }}
    """
