"""
Board and piece themes.

Bundled themes ship with the app (generated boards + SVG piece sets) so it
works fully offline.  In the spirit of chess.html - which loads its boards
and pieces from chess.com's theme CDN
(https://assets-themes.chess.com/image/<code>/200.png and
 https://assets-themes.chess.com/image/<code>/150/wK.png ...) - the app can
optionally download that same "Online" theme pack (Default Wood, Stone,
Green Marble, Blue, Walnut boards and the c527p / ejgfv / neo / bases /
tournament piece sets) into assets/online/ when internet is available.
"""
import os
import urllib.request
from dataclasses import dataclass
from typing import Dict, List, Optional

import chess

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(HERE, "..", "assets")
BOARD_DIR = os.path.join(ASSETS, "boards")
PIECE_DIR = os.path.join(ASSETS, "pieces")
ONLINE_DIR = os.path.join(ASSETS, "online")

PIECE_FILES = {"k": "K", "q": "Q", "r": "R", "b": "B", "n": "N", "p": "P"}


@dataclass
class BoardTheme:
    key: str
    name: str
    image: str                      # path to full-board png
    light: str                      # fallback colours
    dark: str


@dataclass
class PieceSet:
    key: str
    name: str
    directory: str                  # contains wK.svg/bK.png ...
    ext: str = "svg"


BUNDLED_BOARDS = [
    BoardTheme("wood", "Default Wood", os.path.join(BOARD_DIR, "wood.png"), "#E8CFA0", "#A97B4F"),
    BoardTheme("stone", "Stone", os.path.join(BOARD_DIR, "stone.png"), "#C9CDD2", "#767E86"),
    BoardTheme("marble", "Green Marble", os.path.join(BOARD_DIR, "marble.png"), "#DCE4D2", "#4E6B52"),
    BoardTheme("blue", "Blue", os.path.join(BOARD_DIR, "blue.png"), "#DEE3E6", "#8CA2AD"),
    BoardTheme("walnut", "Walnut", os.path.join(BOARD_DIR, "walnut.png"), "#E3C292", "#8C5F3C"),
    BoardTheme("green", "Tournament Green", os.path.join(BOARD_DIR, "green.png"), "#EAECD0", "#779556"),
    BoardTheme("ice", "Ice", os.path.join(BOARD_DIR, "ice.png"), "#E9F1F7", "#9FBBD1"),
    BoardTheme("midnight", "Midnight", os.path.join(BOARD_DIR, "midnight.png"), "#7D8FA3", "#3E4C5E"),
    BoardTheme("rose", "Rose", os.path.join(BOARD_DIR, "rose.png"), "#F0D9D2", "#A96A6E"),
]

BUNDLED_PIECES = [
    PieceSet("cburnett", "Classic", os.path.join(PIECE_DIR, "cburnett")),
    PieceSet("merida", "Tournament", os.path.join(PIECE_DIR, "merida")),
    PieceSet("alpha", "Alpha", os.path.join(PIECE_DIR, "alpha")),
    PieceSet("fresca", "Fresca", os.path.join(PIECE_DIR, "fresca")),
    PieceSet("maestro", "Maestro", os.path.join(PIECE_DIR, "maestro")),
]

# The exact online themes used by chess.html (chess.com theme CDN).
ONLINE_BOARDS = [
    ("tru8a", "Online: Default Wood", "#E8CFA0", "#A97B4F"),
    ("9rdwe", "Online: Stone", "#C9CDD2", "#767E86"),
    ("green", "Online: Green Marble", "#EAECD0", "#779556"),
    ("blue", "Online: Blue", "#DEE3E6", "#8CA2AD"),
    ("walnut", "Online: Walnut", "#E3C292", "#8C5F3C"),
]
ONLINE_PIECES = [
    ("c527p", "Online: Classic"),
    ("ejgfv", "Online: Neo"),
    ("neo", "Online: Neo (2)"),
    ("bases", "Online: Bases"),
    ("tournament", "Online: Tournament"),
]

BOARD_URL = "https://assets-themes.chess.com/image/{code}/200.png"
PIECE_URL = "https://assets-themes.chess.com/image/{code}/150/{name}.png"

DOWNLOAD_USER_AGENT = "Mozilla/5.0 (ChessDesktop theme loader)"


def _online_board_path(code: str) -> str:
    return os.path.join(ONLINE_DIR, "boards", f"{code}.png")


def _online_piece_dir(code: str) -> str:
    return os.path.join(ONLINE_DIR, "pieces", code)


class ThemeRegistry:
    def __init__(self):
        self.boards: List[BoardTheme] = list(BUNDLED_BOARDS)
        self.pieces: List[PieceSet] = list(BUNDLED_PIECES)
        self._scan_online()

    # -- registry --------------------------------------------------------
    def _scan_online(self):
        for code, name, light, dark in ONLINE_BOARDS:
            p = _online_board_path(code)
            if os.path.isfile(p):
                self.boards.append(BoardTheme(f"online:{code}", name, p, light, dark))
        for code, name in ONLINE_PIECES:
            d = _online_piece_dir(code)
            if os.path.isdir(d) and os.path.isfile(os.path.join(d, "wK.png")):
                self.pieces.append(PieceSet(f"online:{code}", name, d, "png"))

    def board(self, key: str) -> BoardTheme:
        for b in self.boards:
            if b.key == key:
                return b
        return self.boards[0]

    def piece_set(self, key: str) -> PieceSet:
        for p in self.pieces:
            if p.key == key:
                return p
        return self.pieces[0]

    # -- piece images ----------------------------------------------------
    def piece_path(self, set_key: str, piece: chess.Piece) -> str:
        ps = self.piece_set(set_key)
        color = "w" if piece.color == chess.WHITE else "b"
        name = color + PIECE_FILES[chess.piece_symbol(piece.piece_type)]
        path = os.path.join(ps.directory, f"{name}.{ps.ext}")
        return path

    # -- online pack -----------------------------------------------------
    def online_pack_complete(self) -> bool:
        for code, *_ in ONLINE_BOARDS:
            if not os.path.isfile(_online_board_path(code)):
                return False
        for code, _ in ONLINE_PIECES:
            if not os.path.isfile(os.path.join(_online_piece_dir(code), "wK.png")):
                return False
        return True


def download_online_pack(progress=None) -> bool:
    """Download the chess.com theme pack used by chess.html (best effort).

    Returns True when everything is cached. Safe to call from a thread.
    """
    os.makedirs(os.path.join(ONLINE_DIR, "boards"), exist_ok=True)
    total = len(ONLINE_BOARDS) + len(ONLINE_PIECES) * 12
    done = 0
    ok = True

    def fetch(url: str, dest: str) -> bool:
        nonlocal done
        if os.path.isfile(dest):
            done += 1
            return True
        try:
            req = urllib.request.Request(url, headers={"User-Agent": DOWNLOAD_USER_AGENT})
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = resp.read()
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with open(dest, "wb") as f:
                f.write(data)
            done += 1
            if progress:
                progress(done, total)
            return True
        except Exception:
            return False

    for code, *_ in ONLINE_BOARDS:
        if not fetch(BOARD_URL.format(code=code), _online_board_path(code)):
            ok = False
    for code, _ in ONLINE_PIECES:
        d = _online_piece_dir(code)
        for lower, upper in PIECE_FILES.items():
            for color in ("w", "b"):
                url = PIECE_URL.format(code=code, name=f"{color}{lower}")
                if not fetch(url, os.path.join(d, f"{color}{upper}.png")):
                    ok = False
    return ok


# singleton
_registry: Optional[ThemeRegistry] = None


def get_registry() -> ThemeRegistry:
    global _registry
    if _registry is None:
        _registry = ThemeRegistry()
    return _registry
