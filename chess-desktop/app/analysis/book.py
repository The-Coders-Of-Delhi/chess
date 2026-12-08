"""
Opening book ("Book" move detection, chess.com-style).

The book is compiled by tools/build_book.py from the lichess
chess-openings ECO database (3,800+ lines) into assets/book/openings.json.gz:
every prefix position of every theory line maps the position's Zobrist hash
to the theory moves available there.  A move is a "book move" when its
(position, move) pair occurs in the book.

Once the game leaves the book, later moves are not classified as book even
if the position transposes back into theory - this mirrors chess.com.
"""
import gzip
import json
import os

import chess
import chess.polyglot

HERE = os.path.dirname(os.path.abspath(__file__))
BOOK_PATH = os.path.join(HERE, "..", "..", "assets", "book", "openings.json.gz")


class OpeningBook:
    def __init__(self, path=BOOK_PATH):
        self.names = []
        self.entries = {}
        self.available = False
        try:
            with gzip.open(path, "rt", encoding="utf-8") as f:
                data = json.load(f)
            self.names = data["names"]
            self.entries = data["entries"]
            self.available = True
        except OSError:
            pass

    def _key(self, board: chess.Board) -> str:
        return format(chess.polyglot.zobrist_hash(board), "016x")

    def moves(self, board: chess.Board):
        """List of (uci, name, eco) theory moves available in `board`."""
        if not self.available:
            return []
        return [
            (e[0], self.names[e[1]] if e[1] < len(self.names) else "", e[2])
            for e in self.entries.get(self._key(board), [])
        ]

    def is_book_move(self, board: chess.Board, uci: str) -> bool:
        return any(m == uci for m, _, _ in self.moves(board))

    def opening_for(self, board: chess.Board, uci: str):
        """(name, eco) of the theory move `uci` in `board`, or None."""
        for m, name, eco in self.moves(board):
            if m == uci:
                return name, eco
        return None


_book = None


def get_book() -> OpeningBook:
    global _book
    if _book is None:
        _book = OpeningBook()
    return _book
