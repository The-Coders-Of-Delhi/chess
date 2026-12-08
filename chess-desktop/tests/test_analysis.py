#!/usr/bin/env python3
"""Headless sanity tests for the analysis package (mock engine, no Stockfish).

Run:  python tests/test_analysis.py
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import chess  # noqa: E402

from app.analysis import book as bookmod  # noqa: E402
from app.analysis.classifier import (BEST, BLUNDER, BOOK, BRILLIANT,  # noqa: E402
                                     GREAT, MISS, PrevMoveContext,
                                     classify_move)
from app.analysis.reviewer import Line, review_game  # noqa: E402
from app.analysis.winprob import game_accuracy, move_accuracy, win_pct  # noqa: E402

PIECE_VAL = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3,
             chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 0}
MATE = 1000
INF = 10 ** 6


def material_cp(board: chess.Board) -> float:
    """Static material eval, White POV."""
    if board.is_checkmate():
        return MATE if board.turn == chess.BLACK else -MATE
    if board.is_game_over():
        return 0.0
    s = 0.0
    for p in board.piece_map().values():
        v = PIECE_VAL[p.piece_type]
        s += v if p.color == chess.WHITE else -v
    return s * 100.0


def search_value(board: chess.Board, depth: int, alpha=-INF, beta=INF) -> float:
    """Negamax-ish minimax on material, White POV."""
    if board.is_checkmate():
        return MATE if board.turn == chess.BLACK else -MATE
    if board.is_game_over():
        return 0.0
    if depth == 0:
        return material_cp(board)
    moves = sorted(board.legal_moves,
                   key=lambda m: not board.is_capture(m))  # captures first
    if board.turn == chess.WHITE:
        best = -INF
        for m in moves:
            board.push(m)
            best = max(best, search_value(board, depth - 1, alpha, beta))
            board.pop()
            alpha = max(alpha, best)
            if beta <= alpha:
                break
        return best
    best = INF
    for m in moves:
        board.push(m)
        best = min(best, search_value(board, depth - 1, alpha, beta))
        board.pop()
        beta = min(beta, best)
        if beta <= alpha:
            break
    return best


MOCK_DEPTH = 3


def mock_analyse(board: chess.Board, multipv: int = 2):
    """Fake engine: depth-3 material search, returns up to `multipv` lines."""
    if not any(board.legal_moves):
        cp = material_cp(board)
        mate = None
        if cp >= MATE:
            mate = 1
        elif cp <= -MATE:
            mate = -1
        return [Line(cp, mate, "", "")]
    scored = []
    for mv in board.legal_moves:
        b = board.copy(stack=False)
        b.push(mv)
        cp_white = search_value(b, MOCK_DEPTH - 1)
        scored.append((cp_white, mv))
    scored.sort(key=lambda t: -(t[0] if board.turn == chess.WHITE else -t[0]))
    out = []
    for cp_white, mv in scored[:multipv]:
        mate = None
        if cp_white >= MATE:
            mate = 1
        elif cp_white <= -MATE:
            mate = -1
        out.append(Line(cp_white, mate, mv.uci(), board.san(mv)))
    return out


def run_uci(pgn_tokens):
    board = chess.Board()
    boards, moves = [board.copy()], []
    for tok in pgn_tokens:
        mv = board.parse_san(tok)
        moves.append(mv)
        board.push(mv)
        boards.append(board.copy())
    return boards, moves


def main():
    # --- win probability sanity -----------------------------------------
    assert abs(win_pct(0) - 50.0) < 1e-6
    assert win_pct(100) > 58 and win_pct(100) < 60
    assert abs(move_accuracy(0) - 100.0) < 0.01
    assert 60 < move_accuracy(10) < 66
    assert 35 < move_accuracy(20) < 45
    g = game_accuracy([100, 100, 40])
    assert 50 < g < 85, g
    print("winprob OK")

    # --- opening book ---------------------------------------------------
    bk = bookmod.get_book()
    assert bk.available, "book not found"
    start = chess.Board()
    assert bk.is_book_move(start, chess.Move.from_uci("e2e4").uci())
    assert bk.is_book_move(start, chess.Move.from_uci("g1f3").uci())
    boards2, _ = run_uci(["e4", "e5", "Nf3", "Nc6", "Bc4", "Bc5", "d3", "d6"])
    b8 = boards2[-1]
    assert not bk.is_book_move(b8, "f3e5"), "Nxe5?? should not be theory"
    print("book OK  (%d positions)" % len(bk.entries))

    # --- Brilliant: Légal-style piece sacrifice --------------------------
    # 1.e4 e5 2.Nf3 Nc6 3.Bc4 Bc5 4.Nc3 d6 5.d3 Bg4 6.Nxe5! (sacs the knight)
    boards, moves = run_uci(["e4", "e5", "Nf3", "Nc6", "Bc4", "Bc5", "Nc3",
                            "d6", "d3", "Bg4"])
    board_before = boards[-1]
    mv = chess.Move.from_uci("f3e5")           # Nxe5 piece sacrifice
    v = classify_move(board_before, mv, "f3e5", second_cp_pov=100.0,
                      best_cp_pov=250.0, after_cp_pov=280.0, rating=1500)
    assert v.label == BRILLIANT, (v.label, v.note, v.loss)
    print("brilliant OK:", v.label, "-", v.note)

    # same sacrifice but the position is already winning -> not brilliant
    v = classify_move(board_before, mv, "f3e5", second_cp_pov=100.0,
                      best_cp_pov=1200.0, after_cp_pov=1250.0, rating=1500)
    assert v.label != BRILLIANT, v.label
    print("brilliant guard OK:", v.label)

    # --- Great: the only move that avoids disaster ----------------------
    # 1.e4 e5 2.Bc4 Nc6 3.Qh5 - black must play g6 (or Nf6), everything
    # else drops the e5 pawn / allows Qxf7.
    boards, moves = run_uci(["e4", "e5", "Bc4", "Nc6", "Qh5"])
    board_before = boards[-1]                  # black to move
    mv = chess.Move.from_uci("g7g6")
    v = classify_move(board_before, mv, "g7g6", second_cp_pov=-450.0,
                      best_cp_pov=-40.0, after_cp_pov=-25.0, rating=1600)
    assert v.label == GREAT, (v.label, v.note, v.loss)
    print("great OK:", v.label, "-", v.note)

    # --- Miss: fail to capitalize on opponent mistake --------------------
    b = chess.Board()
    mv = chess.Move.from_uci("b1c3")
    v = classify_move(b, mv, "e2e4", second_cp_pov=60.0, best_cp_pov=70.0,
                      after_cp_pov=10.0,
                      prev_move=chess.Move.from_uci("e7e5"),
                      prev_ctx=PrevMoveContext(loss=15.0, my_win_before=48.0))
    assert v.label == MISS, (v.label, v.note)
    print("miss OK:", v.label, "-", v.note)

    # --- Blunder band ----------------------------------------------------
    b = chess.Board()
    mv = chess.Move.from_uci("f2f3")
    v = classify_move(b, mv, "e2e4", second_cp_pov=60.0, best_cp_pov=65.0,
                      after_cp_pov=-200.0)
    assert v.label == BLUNDER, v.label
    print("blunder OK")

    # --- integration: scholar's mate with mock engine --------------------
    boards, moves = run_uci(["e4", "e5", "Qh5", "Nc6", "Bc4", "Nf6", "Qxf7"])
    res = review_game(boards, moves, mock_analyse, multipv=2)
    labels = [p.verdict.label for p in res.plies]
    print("scholar labels:", labels)
    assert labels[0] == BOOK and labels[1] == BOOK
    # 3...Nf6?? allows Qxf7#
    assert labels[5] == BLUNDER, labels
    # Qxf7# is the engine's top move
    assert labels[6] in (BRILLIANT, GREAT, BEST), labels[6]
    assert 0 <= res.accuracy_white <= 100
    assert 0 <= res.accuracy_black <= 100
    print("accuracies: W %.1f  B %.1f" % (res.accuracy_white, res.accuracy_black))

    print("ALL ANALYSIS TESTS PASSED")


if __name__ == "__main__":
    main()
