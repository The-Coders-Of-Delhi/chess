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
import shutil
import subprocess
import sys
import time
import urllib.request
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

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

# Browser-like request headers: assets-themes.chess.com sits behind a CDN that
# rejects plain urllib clients. Look exactly like Chrome loading chess.com.
DOWNLOAD_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")
DOWNLOAD_HEADERS = {
    "User-Agent": DOWNLOAD_USER_AGENT,
    "Accept": "image/avif,image/webp,image/png,image/*,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.chess.com/",
    "Connection": "close",
}
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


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


def _curl_exe() -> Optional[str]:
    if sys.platform == "win32":
        for cand in ("curl.exe", "curl"):
            path = shutil.which(cand)
            if path:
                return path
        return None
    return shutil.which("curl")


def _http_get(url: str, timeout: float = 20.0) -> Tuple[Optional[bytes], str]:
    """GET `url` as bytes. Tries urllib with browser headers first; on any
    failure falls back to the system curl (always present on Win10+).
    Returns (data, error_reason) - exactly one of the two is set."""
    first_err = ""
    try:
        req = urllib.request.Request(url, headers=DOWNLOAD_HEADERS)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = resp.read()
        return data, ""
    except Exception as exc:                      # noqa: BLE001
        first_err = f"{type(exc).__name__}: {exc}"
    curl = _curl_exe()
    if curl:
        try:
            args = [curl, "-sSL", "--max-time", str(int(timeout)), "--compressed"]
            for k, v in DOWNLOAD_HEADERS.items():
                args += ["-H", f"{k}: {v}"]
            args.append(url)
            proc = subprocess.run(args, capture_output=True, timeout=timeout + 5)
            if proc.returncode == 0 and proc.stdout:
                return proc.stdout, ""
            tail = proc.stderr.decode(errors="replace").strip()[:120]
            first_err += f" | curl exit {proc.returncode}: {tail or 'no data'}"
        except Exception as exc:                  # noqa: BLE001
            first_err += f" | curl: {type(exc).__name__}: {exc}"
    else:
        first_err += " | curl not found on this system"
    return None, first_err


def download_online_pack(progress=None) -> Tuple[bool, str]:
    """Download the chess.com theme pack used by chess.html.

    Returns (ok, error_detail). error_detail is '' when ok, otherwise the
    first real failure cause. Safe to call from a thread.
    """
    os.makedirs(os.path.join(ONLINE_DIR, "boards"), exist_ok=True)
    total = len(ONLINE_BOARDS) + len(ONLINE_PIECES) * 12
    done = 0
    ok = True
    first_err = ""

    def fetch(url: str, dest: str) -> bool:
        nonlocal done, ok, first_err
        if os.path.isfile(dest):
            done += 1
            return True
        last_err = "no response"
        for attempt in (1, 2):
            data, err = _http_get(url)
            if data and data[:8] == PNG_MAGIC:
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                with open(dest, "wb") as f:
                    f.write(data)
                done += 1
                if progress:
                    progress(done, total)
                time.sleep(0.15)          # gentle pacing for the CDN
                return True
            if data and not data.startswith(PNG_MAGIC):
                head = data[:24].decode(errors="replace")
                last_err = f"server returned non-PNG data ('{head}')"
            elif err:
                last_err = err
            if attempt == 1:
                time.sleep(0.4)
        ok = False
        if not first_err:
            first_err = f"{url.rsplit('/', 1)[-1]}: {last_err}"
        return False

    for code, *_ in ONLINE_BOARDS:
        fetch(BOARD_URL.format(code=code), _online_board_path(code))
    for code, _ in ONLINE_PIECES:
        d = _online_piece_dir(code)
        for lower, upper in PIECE_FILES.items():
            for color in ("w", "b"):
                url = PIECE_URL.format(code=code, name=f"{color}{lower}")
                fetch(url, os.path.join(d, f"{color}{upper}.png"))
    return ok, first_err


# singleton
_registry: Optional[ThemeRegistry] = None


def get_registry() -> ThemeRegistry:
    global _registry
    if _registry is None:
        _registry = ThemeRegistry()
    return _registry
