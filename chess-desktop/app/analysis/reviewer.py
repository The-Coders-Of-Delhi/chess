"""
Full-game review (chess.com-style Game Review).

Evaluates every position of the game once (MultiPV 2) and derives, for
every move, the three evaluations the classifier needs:

    before  = E[i]        (best play in the position, before the move)
    after   = E[i+1]      (value of the played move - the position it leaves)
    second  = 2nd best    (for "only good move" / Great detection)

All converted to the mover's point of view before classification.
"""
from dataclasses import dataclass, field
from typing import Callable, List, Optional

import chess

from . import book as bookmod
from .classifier import (LABEL_ORDER, MoveVerdict, PrevMoveContext,
                         classify_move)
from .winprob import game_accuracy


@dataclass
class Line:
    """One engine line."""
    cp_white: float            # centipawns, White POV (clamped +-1000)
    mate_white: Optional[int]  # forced mate distance, White POV, or None
    uci: str                   # first move of the line
    pv_san: str                # principal variation, SAN


@dataclass
class PlyInfo:
    ply: int
    uci: str
    san: str
    mover: chess.Color
    cp_white: float                          # eval before the move (graph value)
    mate_white: Optional[int]
    best_uci: str = ""
    best_pv: str = ""
    second_cp_pov: Optional[float] = None
    second_uci: str = ""
    verdict: Optional[MoveVerdict] = None
    in_book: bool = False


@dataclass
class ReviewResult:
    plies: List[PlyInfo] = field(default_factory=list)
    evals_white: List[float] = field(default_factory=list)   # E[0..N]
    mates_white: List[Optional[int]] = field(default_factory=list)
    accuracy_white: float = 100.0
    accuracy_black: float = 100.0
    counts_white: dict = field(default_factory=dict)
    counts_black: dict = field(default_factory=dict)

    def count(self, label, white: bool) -> int:
        d = self.counts_white if white else self.counts_black
        return d.get(label, 0)


def _pov(cp_white: float, mover: chess.Color) -> float:
    return cp_white if mover == chess.WHITE else -cp_white


def review_game(
    boards: List[chess.Board],
    moves: List[chess.Move],
    analyse: Callable[[chess.Board, int], List[Line]],
    *,
    multipv: int = 2,
    on_progress: Optional[Callable[[int, int], None]] = None,
    open_book=None,
) -> ReviewResult:
    """Review a game.

    boards  - the n+1 positions: boards[i] is the position BEFORE moves[i],
              boards[n] is the position after the final move.
    analyse - callable(board, multipv) -> list[Line] (best first).
    """
    if open_book is None:
        open_book = bookmod.get_book()

    n = len(moves)
    result = ReviewResult()

    # ---- one evaluation per position ------------------------------------
    lines_per_pos: List[List[Line]] = []
    for i in range(n + 1):
        lines_per_pos.append(analyse(boards[i], multipv))
        if on_progress:
            on_progress(i, n + 1)

    for i in range(n + 1):
        ln = lines_per_pos[i][0] if lines_per_pos[i] else Line(0.0, None, "", "")
        result.evals_white.append(ln.cp_white)
        result.mates_white.append(ln.mate_white)

    # ---- classify each move --------------------------------------------
    in_book = True
    prev_ctx: Optional[PrevMoveContext] = None
    prev_move: Optional[chess.Move] = None
    acc_series = {chess.WHITE: [], chess.BLACK: []}
    win_series = {chess.WHITE: [], chess.BLACK: []}

    for i, move in enumerate(moves):
        board = boards[i]
        mover = board.turn
        sign = 1.0 if mover == chess.WHITE else -1.0

        pos_lines = lines_per_pos[i]
        best_uci = pos_lines[0].uci if pos_lines else ""
        best_pv = pos_lines[0].pv_san if pos_lines else ""
        best_cp_pov = _pov(result.evals_white[i], mover)
        second_cp_pov = None
        second_uci = ""
        if len(pos_lines) > 1:
            second_cp_pov = _pov(pos_lines[1].cp_white, mover)
            second_uci = pos_lines[1].uci

        after_cp_pov = _pov(result.evals_white[i + 1], mover)

        mate_before = None
        if result.mates_white[i] is not None:
            mate_before = int(result.mates_white[i] * sign)
        mate_after = None
        if result.mates_white[i + 1] is not None:
            mate_after = int(result.mates_white[i + 1] * sign)

        uci = move.uci()
        if in_book:
            in_book = open_book.is_book_move(board, uci)

        verdict = classify_move(
            board, move, best_uci, second_cp_pov, best_cp_pov, after_cp_pov,
            in_book=in_book,
            prev_move=prev_move,
            prev_ctx=prev_ctx,
            rating=None,
            mate_before=mate_before,
            mate_after=mate_after,
        )

        result.plies.append(PlyInfo(
            ply=i, uci=uci, san=board.san(move), mover=mover,
            cp_white=result.evals_white[i],
            mate_white=result.mates_white[i],
            best_uci=best_uci, best_pv=best_pv,
            second_cp_pov=second_cp_pov, second_uci=second_uci,
            verdict=verdict,
            in_book=in_book,
        ))

        acc_series[mover].append(verdict.acc)
        win_series[mover].append(verdict.win_before)

        counts = result.counts_white if mover == chess.WHITE else result.counts_black
        counts[verdict.label] = counts.get(verdict.label, 0) + 1

        prev_ctx = PrevMoveContext(loss=verdict.loss,
                                   my_win_before=100.0 - verdict.win_before)
        prev_move = move

        if on_progress:
            on_progress(n + 1 + i, 2 * n + 1)

    result.accuracy_white = game_accuracy(acc_series[chess.WHITE], win_series[chess.WHITE])
    result.accuracy_black = game_accuracy(acc_series[chess.BLACK], win_series[chess.BLACK])
    return result
