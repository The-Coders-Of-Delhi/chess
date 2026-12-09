"""
Chess.com-style move classification.

Labels (matching Chess.com Game Review):
    Book, Forced, Brilliant (!!), Great (!), Best, Excellent (!?), Good,
    Miss, Inaccuracy (?!), Mistake (?), Blunder (??)

The scoring follows Chess.com's public Classification V2 description:
every evaluation becomes "expected points" (winning chance 0..1 via the
Lichess logistic curve) and a move is graded by how much winning chance it
gave up compared with the engine's best move:

    Best        0.00        (the engine's top move; +-1% tolerance for jitter)
    Excellent   0.00 - 0.02
    Good        0.02 - 0.05
    Inaccuracy  0.05 - 0.10
    Mistake     0.10 - 0.20
    Blunder     0.20 - 1.00

Special labels follow Chess.com's published definitions:
    Brilliant - "you find a good piece sacrifice": best or nearly best,
                real material sacrificed (not a piece that was doomed),
                not losing afterwards, and the position was not already
                completely winning before the move.
    Great     - "critical to the outcome": best or nearly best and every
                alternative is much worse (the only good move), with
                practical exclusions (recaptures, easy captures, moves
                out of check, ...).
    Miss      - you fail to capitalize on the opponent's mistake: an
                inaccuracy-or-worse move right after the opponent's
                mistake that hands the advantage back.

Chess.com is more generous with Brilliant/Great for lower-rated players;
the same rating scaling is implemented here.
"""
from dataclasses import dataclass, field
from typing import Optional

import chess

from .winprob import MATE_CP, move_accuracy, win_pct

# piece values (pawns) used by the sacrifice heuristics
PIECE_VALUE = {
    chess.PAWN: 1.0,
    chess.KNIGHT: 3.0,
    chess.BISHOP: 3.0,
    chess.ROOK: 5.0,
    chess.QUEEN: 9.0,
    chess.KING: 0.0,
}

BOOK = "book"
FORCED = "forced"
BRILLIANT = "brilliant"
GREAT = "great"
BEST = "best"
EXCELLENT = "excellent"
GOOD = "good"
INACCURACY = "inaccuracy"
MISTAKE = "mistake"
MISS = "miss"
BLUNDER = "blunder"

LABEL_ORDER = [BRILLIANT, GREAT, BEST, EXCELLENT, GOOD, BOOK, FORCED,
               INACCURACY, MISS, MISTAKE, BLUNDER]

LABEL_TEXT = {
    BOOK: "Book",
    FORCED: "Forced",
    BRILLIANT: "Brilliant",
    GREAT: "Great",
    BEST: "Best",
    EXCELLENT: "Excellent",
    GOOD: "Good",
    INACCURACY: "Inaccuracy",
    MISTAKE: "Mistake",
    MISS: "Miss",
    BLUNDER: "Blunder",
}

LABEL_SYMBOL = {
    BOOK: "\U0001F4D6",      # book
    FORCED: "\u2192",        # ->
    BRILLIANT: "!!",
    GREAT: "!",
    BEST: "\u2605",          # star
    EXCELLENT: "\u2713",     # check
    GOOD: "\u2022",          # dot
    INACCURACY: "?!",
    MISTAKE: "?",
    MISS: "X",
    BLUNDER: "??",
}

LABEL_COLOR = {
    BOOK: "#a88865",
    FORCED: "#9aa7b0",
    BRILLIANT: "#26c2a3",
    GREAT: "#749bbf",
    BEST: "#81b64c",
    EXCELLENT: "#a3d168",
    GOOD: "#95b776",
    INACCURACY: "#f7c631",
    MISTAKE: "#ffa459",
    MISS: "#e58e2c",
    BLUNDER: "#fa412d",
}


@dataclass
class MoveVerdict:
    label: str
    loss: float                      # winning-chance points given up (mover POV)
    win_before: float                # mover's win% before the move (best play)
    win_after: float                 # mover's win% after the move
    best_uci: str = ""
    acc: float = 100.0               # per-move accuracy 0..100
    note: str = ""                   # short human explanation

    @property
    def text(self):
        return LABEL_TEXT[self.label]

    @property
    def color(self):
        return LABEL_COLOR[self.label]


@dataclass
class PrevMoveContext:
    """Context of the opponent's previous move, used for Miss detection."""
    loss: float = 0.0                # opponent's win% loss on their move
    my_win_before: float = 50.0      # my win% before the opponent's mistake


# ---------------------------------------------------------------------------
# static material heuristics
# ---------------------------------------------------------------------------
def _piece_val(piece: Optional[chess.Piece]) -> float:
    return PIECE_VALUE.get(piece.piece_type, 0.0) if piece else 0.0


def worst_case_material_loss(board: chess.Board, side: chess.Color):
    """Static estimate of the most material `side` could be forced to lose:
    for every attacked piece, an undefended piece loses its full value, a
    defended piece attacked by a cheaper one loses the difference.
    A king can capture an undefended piece but never a defended one.
    Returns (loss_in_pawns, value_of_the_piece_at_risk)."""
    them = not side
    worst = 0.0
    worst_piece = 0.0
    for sq, piece in board.piece_map().items():
        if piece.color != side or piece.piece_type == chess.KING:
            continue
        if not board.is_attacked_by(them, sq):
            continue
        pv = _piece_val(piece)
        defenders = board.attackers(side, sq)
        if not defenders:
            loss = pv
        else:
            non_king = [a for a in board.attackers(them, sq)
                        if board.piece_at(a).piece_type != chess.KING]
            if not non_king:
                loss = 0.0     # only the king attacks and the piece is defended
            else:
                cheapest = min(_piece_val(board.piece_at(a)) for a in non_king)
                loss = max(0.0, pv - cheapest)
        if loss > worst:
            worst = loss
            worst_piece = pv
    return worst, worst_piece


def is_recapture(board_before: chess.Board, move: chess.Move, prev_move: Optional[chess.Move]) -> bool:
    """True when the move captures the piece that moved to that square last."""
    if prev_move is None or not board_before.is_capture(move):
        return False
    return prev_move.to_square == move.to_square


def is_easy_capture(board_before: chess.Board, move: chess.Move) -> bool:
    if not board_before.is_capture(move):
        return False
    captured = board_before.piece_at(move.to_square)
    mover = board_before.piece_at(move.from_square)
    if captured is None:  # en passant
        return True
    if not board_before.is_attacked_by(not mover.color, move.to_square):
        return True   # undefended target
    return _piece_val(captured) >= _piece_val(mover)


def moved_away_from_cheaper_attacker(board_before: chess.Board, move: chess.Move) -> bool:
    mover = board_before.piece_at(move.from_square)
    if mover is None:
        return False
    attackers = board_before.attackers(not mover.color, move.from_square)
    return any(_piece_val(board_before.piece_at(a)) < _piece_val(mover) for a in attackers)


# ---------------------------------------------------------------------------
# rating-dependent generosity (Chess.com is more generous at low ratings)
# ---------------------------------------------------------------------------
def _sacrifice_threshold(rating: Optional[int]) -> float:
    if rating is None:
        return 2.0
    if rating < 1000:
        return 1.0
    if rating < 1400:
        return 1.5
    return 2.0


def _critical_gap(rating: Optional[int]) -> float:
    if rating is None:
        return 10.0
    if rating < 1000:
        return 5.0
    if rating < 1400:
        return 7.0
    return 10.0


# ---------------------------------------------------------------------------
# main entry point
# ---------------------------------------------------------------------------
def classify_move(
    board_before: chess.Board,
    move: chess.Move,
    best_uci: str,
    second_cp_pov: Optional[float],
    best_cp_pov: float,
    after_cp_pov: float,
    *,
    in_book: bool = False,
    prev_move: Optional[chess.Move] = None,
    prev_ctx: Optional[PrevMoveContext] = None,
    rating: Optional[int] = None,
    mate_before: Optional[int] = None,
    mate_after: Optional[int] = None,
    check_mate_rule: bool = True,
) -> MoveVerdict:
    """Classify `move` played in `board_before`.

    best_cp_pov   - engine eval of the position, mover's POV (best play).
    after_cp_pov  - engine eval of the position after the move, mover's POV
                    (= minus the opponent's best score in the next position).
    second_cp_pov - eval of the engine's second choice, mover's POV (for
                    "only good move" detection), or None when unavailable.
    mate_before / mate_after - forced-mate distance from the mover's POV
                    (positive = mover mates, negative = mover is mated).
    """
    mover = board_before.turn
    legal = list(board_before.legal_moves)
    is_forced = len(legal) == 1

    win_before = win_pct(best_cp_pov)
    win_after = win_pct(after_cp_pov)
    loss = max(0.0, win_before - win_after)

    uci = move.uci()
    captured = board_before.piece_at(move.to_square)
    captured_val = _piece_val(captured)
    if board_before.is_en_passant(move):
        captured_val = 1.0
    mover_piece = board_before.piece_at(move.from_square)

    def verdict(label, note=""):
        acc = 100.0 if label in (BOOK, FORCED) else move_accuracy(loss)
        return MoveVerdict(label, loss, win_before, win_after, best_uci, acc, note)

    # ---- Book and Forced come first -------------------------------------
    if in_book:
        return verdict(BOOK, "Main-line opening theory.")
    if is_forced:
        return verdict(FORCED, "The only legal move.")

    played_is_top = (uci == best_uci) or (loss <= 1.0)
    near_best = loss <= 2.0

    # ---- Brilliant: best-or-near-best good piece sacrifice ---------------
    if near_best:
        board_after = board_before.copy(stack=False)
        board_after.push(move)
        worst_after, risk_piece = worst_case_material_loss(board_after, mover)
        worst_before, _ = worst_case_material_loss(board_before, mover)
        # the move must CREATE the risk (not a piece that was doomed anyway),
        # and the material genuinely sacrificed must be worth the threshold
        created_risk = worst_after > worst_before
        sac_value = max(0.0, worst_after - captured_val)
        threshold = _sacrifice_threshold(rating)
        piece_involved = risk_piece >= 3.0          # pawn-only sacs don't count
        not_losing = win_after >= 50.0
        was_not_winning = win_before < 90.0
        if (created_risk and sac_value >= threshold and piece_involved
                and not_losing and was_not_winning):
            return verdict(BRILLIANT,
                           "A great piece sacrifice - the engine's top choice!")

    # ---- Great: the only good move in a critical position ----------------
    if near_best and second_cp_pov is not None:
        gap = _critical_gap(rating)
        second_win = win_pct(second_cp_pov)
        critical = (
            (win_before - second_win) >= gap
            or (best_cp_pov - second_cp_pov) >= 300.0          # >= 3 pawns
            or (best_cp_pov > 200 and second_cp_pov <= -MATE_CP * 0.8)   # only move that doesn't lose
            or (best_cp_pov >= MATE_CP * 0.8 and second_cp_pov < MATE_CP * 0.5)  # only move that wins fast
        )
        excluded = (
            board_before.is_check()
            or is_recapture(board_before, move, prev_move)
            or is_easy_capture(board_before, move)
            or moved_away_from_cheaper_attacker(board_before, move)
            or second_win >= 97.0
        )
        if critical and not excluded:
            return verdict(GREAT, "The only good move - a game-changing find!")

    # ---- Miss: failed to capitalize on the opponent's mistake ------------
    if prev_ctx is not None and loss >= 5.0 and prev_ctx.loss >= 10.0:
        anchor = prev_ctx.my_win_before        # my win% before their mistake
        if anchor - 5.0 <= win_after <= anchor + 12.0:
            return verdict(MISS, "You missed your chance to capitalize!")

    # ---- Mate-safety overlays -------------------------------------------
    if check_mate_rule:
        hopeless_before = best_cp_pov <= -600.0
        if mate_after is not None and mate_after < 0 and abs(mate_after) <= 2:
            if (mate_before is None or mate_before > 0 or abs(mate_before) > 2) \
                    and not hopeless_before:
                return verdict(BLUNDER, "That allows forced checkmate!")
        if (mate_before is not None and mate_before < 0 and mate_before <= -7
                and mate_after is not None and -3 <= mate_after < 0):
            return verdict(MISTAKE, "That speeds up the opponent's mate.")

    # ---- Ordinary bands (Chess.com expected-points cut-offs) -------------
    if played_is_top:
        return verdict(BEST, "The engine's top choice!")
    if loss <= 2.0:
        return verdict(EXCELLENT, "Almost as good as the best move.")
    if loss <= 5.0:
        return verdict(GOOD, "A decent move.")
    if loss <= 10.0:
        return verdict(INACCURACY, "A slight inaccuracy.")
    if loss <= 20.0:
        return verdict(MISTAKE, "That worsens your position.")
    return verdict(BLUNDER, "A game-changing mistake.")
