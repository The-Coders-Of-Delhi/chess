"""
Game session: board stack, clocks, result handling (chess.js-style logic
ported from chess.html, powered by python-chess).
"""
import time
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

import chess


@dataclass
class GameConfig:
    player_color: Optional[chess.Color] = chess.WHITE   # None = local 2-player
    level_key: Optional[str] = "intermediate"           # None = local 2-player
    base_time_ms: Optional[int] = 10 * 60 * 1000        # None = unlimited
    increment_ms: int = 0
    player_name: str = "You"
    opponent_name: str = "Stockfish"
    player_rating: Optional[int] = None                 # for generous labels


@dataclass
class MoveMeta:
    move: chess.Move
    san: str
    fen_before: str
    capture: bool
    check: bool
    checkmate: bool
    castle: bool
    promotion: Optional[str]
    clock_ms: int                    # time left for the mover after the move


class GameSession:
    def __init__(self, config: GameConfig):
        self.config = config
        self._live: chess.Board = chess.Board()          # full move stack
        self.boards: List[chess.Board] = [self._live.copy(stack=False)]  # snapshots
        self.moves: List[chess.Move] = []
        self.meta: List[MoveMeta] = []
        self.white_ms = config.base_time_ms
        self.black_ms = config.base_time_ms
        self._move_started = time.monotonic()
        self.result: Optional[str] = None       # '1-0', '0-1', '1/2-1/2'
        self.result_text: str = ""
        self.in_book = True

    # -- state -----------------------------------------------------------
    @property
    def board(self) -> chess.Board:
        return self._live

    @property
    def ply(self) -> int:
        return len(self.moves)

    @property
    def game_over(self) -> bool:
        return self.result is not None

    def board_at(self, ply: int) -> chess.Board:
        return self.boards[max(0, min(ply, len(self.boards) - 1))]

    # -- clocks ----------------------------------------------------------
    def remaining_ms(self, color: chess.Color, now: Optional[float] = None) -> Optional[int]:
        if self.config.base_time_ms is None:
            return None
        ms = self.white_ms if color == chess.WHITE else self.black_ms
        if not self.game_over and self._live.turn == color:
            now = now if now is not None else time.monotonic()
            ms -= (now - self._move_started) * 1000.0
        return max(0, int(ms))

    def _settle_clock(self, mover: chess.Color) -> int:
        if self.config.base_time_ms is None:
            return 0
        now = time.monotonic()
        elapsed = (now - self._move_started) * 1000.0
        self._move_started = now
        if mover == chess.WHITE:
            self.white_ms = max(0.0, self.white_ms - elapsed)
            self.white_ms += self.config.increment_ms
            return int(self.white_ms)
        self.black_ms = max(0.0, self.black_ms - elapsed)
        self.black_ms += self.config.increment_ms
        return int(self.black_ms)

    def flag_fall(self) -> Optional[chess.Color]:
        """Returns the color that flagged, or None."""
        if self.config.base_time_ms is None or self.game_over:
            return None
        color = self._live.turn
        if self.remaining_ms(color) is not None and self.remaining_ms(color) <= 0:
            return color
        return None

    # -- moves -----------------------------------------------------------
    def can_push(self, move: chess.Move) -> bool:
        return move in self._live.legal_moves

    def push(self, move: chess.Move) -> MoveMeta:
        prev = self._live
        san = prev.san(move)
        fen_before = prev.fen()
        capture = prev.is_capture(move)
        castle = prev.is_castling(move)
        promotion = chess.piece_name(move.promotion) if move.promotion else None
        mover = prev.turn
        prev.push(move)
        self.boards.append(self._live.copy(stack=False))
        self.moves.append(move)
        check = self._live.is_check()
        checkmate = self._live.is_checkmate()
        clock = self._settle_clock(mover)
        meta = MoveMeta(move, san, fen_before, capture, check, checkmate,
                        castle, promotion, clock)
        self.meta.append(meta)
        self._update_result()
        return meta

    def undo(self, count: int = 2) -> int:
        """Take back `count` half-moves (default: your move + engine reply)."""
        if self.game_over and self.result_text.startswith("Time"):
            return 0
        n = 0
        while count > 0 and self.moves:
            self._live.pop()
            self.boards.pop()
            self.moves.pop()
            self.meta.pop()
            count -= 1
            n += 1
        if n:
            self.result = None
            self.result_text = ""
            self._move_started = time.monotonic()
        return n

    def _update_result(self):
        board = self.board
        if board.is_checkmate():
            winner = "White" if board.turn == chess.BLACK else "Black"
            self.result = "1-0" if board.turn == chess.BLACK else "0-1"
            self.result_text = f"Checkmate — {winner} wins"
        elif board.is_stalemate():
            self.result = "1/2-1/2"
            self.result_text = "Draw — stalemate"
        elif board.is_insufficient_material():
            self.result = "1/2-1/2"
            self.result_text = "Draw — insufficient material"
        elif board.can_claim_fifty_moves() or board.is_fifty_moves():
            self.result = "1/2-1/2"
            self.result_text = "Draw — fifty-move rule"
        elif board.can_claim_threefold_repetition() or board.is_repetition():
            self.result = "1/2-1/2"
            self.result_text = "Draw — threefold repetition"

    def finish_by_time(self, flagged: chess.Color):
        winner = "Black" if flagged == chess.WHITE else "White"
        self.result = "0-1" if flagged == chess.WHITE else "1-0"
        self.result_text = f"{winner} wins on time"

    def resign(self, color: chess.Color):
        winner = "Black" if color == chess.WHITE else "White"
        self.result = "0-1" if color == chess.WHITE else "1-0"
        self.result_text = f"{winner} wins by resignation"

    # -- export ----------------------------------------------------------
    def pgn(self) -> str:
        game = chess.pgn.Game()
        game.headers["Event"] = "Chess Desktop"
        if self.config.player_color is None:
            white_name, black_name = "White", "Black"
        elif self.config.player_color == chess.WHITE:
            white_name, black_name = self.config.player_name, self.config.opponent_name
        else:
            white_name, black_name = self.config.opponent_name, self.config.player_name
        game.headers["White"] = white_name
        game.headers["Black"] = black_name
        if self.result:
            game.headers["Result"] = self.result
        node = game
        for mv in self.moves:
            node = node.add_variation(mv)
        return str(game)
