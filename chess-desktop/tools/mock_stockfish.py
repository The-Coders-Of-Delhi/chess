#!/usr/bin/env python3
"""
A tiny UCI engine used as fallback when Stockfish is not installed, and for
testing the app offline.  It plays a shallow material search - much weaker
than Stockfish, but fully UCI compatible (including MultiPV and movetime).

Usage:  python tools/mock_stockfish.py      (reads UCI commands on stdin)
"""
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import chess  # noqa: E402

PIECE_VAL = {chess.PAWN: 100, chess.KNIGHT: 320, chess.BISHOP: 330,
             chess.ROOK: 500, chess.QUEEN: 900, chess.KING: 0}
MATE = 10000
INF = 10 ** 7

_PST = {
    chess.PAWN: [0, 0, 0, 0, 0, 0, 0, 0,
                 5, 10, 10, -20, -20, 10, 10, 5,
                 5, -5, -10, 0, 0, -10, -5, 5,
                 0, 0, 0, 20, 20, 0, 0, 0,
                 5, 5, 10, 25, 25, 10, 5, 5,
                 10, 10, 20, 30, 30, 20, 10, 10,
                 50, 50, 50, 50, 50, 50, 50, 50,
                 0, 0, 0, 0, 0, 0, 0, 0],
    chess.KNIGHT: [-50, -40, -30, -30, -30, -30, -40, -50,
                   -40, -20, 0, 5, 5, 0, -20, -40,
                   -30, 5, 10, 15, 15, 10, 5, -30,
                   -30, 0, 15, 20, 20, 15, 0, -30,
                   -30, 5, 15, 20, 20, 15, 5, -30,
                   -30, 0, 10, 15, 15, 10, 0, -30,
                   -40, -20, 0, 0, 0, 0, -20, -40,
                   -50, -40, -30, -30, -30, -30, -40, -50],
    chess.BISHOP: [-20, -10, -10, -10, -10, -10, -10, -20,
                   -10, 5, 0, 0, 0, 0, 5, -10,
                   -10, 10, 10, 10, 10, 10, 10, -10,
                   -10, 0, 10, 10, 10, 10, 0, -10,
                   -10, 5, 5, 10, 10, 5, 5, -10,
                   -10, 0, 5, 10, 10, 5, 0, -10,
                   -10, 0, 0, 0, 0, 0, 0, -10,
                   -20, -10, -10, -10, -10, -10, -10, -20],
}


def evaluate(board: chess.Board) -> int:
    """Static eval in centipawns, White POV."""
    if board.is_checkmate():
        return -MATE if board.turn == chess.WHITE else MATE
    if board.is_stalemate() or board.is_insufficient_material():
        return 0
    score = 0
    for sq, piece in board.piece_map().items():
        v = PIECE_VAL[piece.piece_type]
        pst = _PST.get(piece.piece_type)
        if pst is not None:
            idx = sq if piece.color == chess.WHITE else chess.square_mirror(sq)
            v += pst[idx]
        score += v if piece.color == chess.WHITE else -v
    return score


def search(board: chess.Board, depth: int, alpha: int, beta: int) -> int:
    if board.is_checkmate():
        return -MATE + (3 - depth) if board.turn == chess.WHITE else MATE - (3 - depth)
    if board.is_game_over():
        return 0
    if depth <= 0:
        return evaluate(board)
    moves = list(board.legal_moves)
    moves.sort(key=lambda m: not board.is_capture(m))
    if board.turn == chess.WHITE:
        best = -INF
        for m in moves:
            board.push(m)
            best = max(best, search(board, depth - 1, alpha, beta))
            board.pop()
            alpha = max(alpha, best)
            if beta <= alpha:
                break
        return best
    best = INF
    for m in moves:
        board.push(m)
        best = min(best, search(board, depth - 1, alpha, beta))
        board.pop()
        beta = min(beta, best)
        if beta <= alpha:
            break
    return best


def best_moves(board: chess.Board, depth: int, multipv: int):
    """Top `multipv` moves as (move, score_pov, pv) with score from the
    side-to-move's point of view (UCI convention)."""
    sign = 1 if board.turn == chess.WHITE else -1
    scored = []
    for m in board.legal_moves:
        board.push(m)
        cp_white = search(board, depth - 1, -INF, INF)
        board.pop()
        scored.append((cp_white * sign, m))
    scored.sort(key=lambda t: -t[0])
    out = []
    for cp, m in scored[:multipv]:
        out.append((m, cp, [m]))
    return out


def main():
    board = chess.Board()
    multipv = 1
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        cmd, *rest = line.split()
        if cmd == "uci":
            print("id name MockFish 1.0 (built-in)")
            print("id author Chess Desktop")
            print("option name MultiPV type spin default 1 min 1 max 500")
            print("option name UCI_LimitStrength type check default false")
            print("option name UCI_Elo type spin default 1500 min 100 max 3000")
            print("option name Threads type spin default 1 min 1 max 64")
            print("option name Hash type spin default 16 min 1 max 4096")
            print("uciok")
        elif cmd == "isready":
            print("readyok")
        elif cmd == "ucinewgame":
            board = chess.Board()
        elif cmd == "setoption":
            # setoption name MultiPV value 3
            try:
                idx = rest.index("value")
                name = " ".join(rest[1:idx])
                value = " ".join(rest[idx + 1:])
                if name == "MultiPV":
                    multipv = max(1, int(value))
            except ValueError:
                pass
        elif cmd == "position":
            if rest and rest[0] == "startpos":
                board = chess.Board()
                rest = rest[1:]
            elif rest and rest[0] == "fen":
                fen = " ".join(rest[1:7])
                board = chess.Board(fen)
                rest = rest[7:]
            if rest and rest[0] == "moves":
                for uci in rest[1:]:
                    board.push_uci(uci)
        elif cmd == "go":
            max_depth = 2
            budget = 0.4            # seconds per move (fallback engine)
            multipv_req = multipv
            i = 0
            while i < len(rest):
                if rest[i] == "depth" and i + 1 < len(rest):
                    max_depth = max(1, min(3, int(rest[i + 1])))
                    i += 2
                elif rest[i] == "movetime" and i + 1 < len(rest):
                    ms = int(rest[i + 1])
                    budget = max(0.05, min(2.0, ms / 1000.0))
                    i += 2
                elif rest[i] == "multipv" and i + 1 < len(rest):
                    multipv_req = int(rest[i + 1])
                    i += 2
                else:
                    i += 1
            if board.is_game_over():
                print("bestmove (none)")
                sys.stdout.flush()
                continue
            import time as _time
            start = _time.monotonic()
            results = best_moves(board, 1, multipv_req)
            used_depth = 1
            for d in range(2, max_depth + 1):
                if _time.monotonic() - start > budget * 0.5:
                    break
                results = best_moves(board, d, multipv_req)
                used_depth = d
                if _time.monotonic() - start > budget:
                    break
            for rank, (mv, cp, pv) in enumerate(results, start=1):
                if cp >= MATE - 50:
                    score = "score mate 1"
                elif cp <= -MATE + 50:
                    score = "score mate -1"
                else:
                    score = f"score cp {cp}"
                pv_str = " ".join(m.uci() for m in pv)
                print(f"info depth {used_depth} multipv {rank} {score} pv {pv_str}")
            print(f"bestmove {results[0][0].uci()}")
        elif cmd == "quit":
            break
        sys.stdout.flush()


if __name__ == "__main__":
    main()
