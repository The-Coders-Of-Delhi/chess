"""
Win-probability and accuracy math.

The conversion from engine centipawns to winning chance is the logistic
curve published by Lichess (fitted on real games):

    win%(cp) = 50 + 50 * (2 / (1 + exp(-0.00368208 * cp)) - 1)
             = 100 / (1 + exp(-0.00368208 * cp))

with cp clamped to +-1000 (a forced mate counts as 1000, whatever its
distance).  Chess.com's Classification V2 uses the same idea ("expected
points", 0.00 = losing, 0.50 = even, 1.00 = winning) and publishes the
band cut-offs used by the classifier (see classifier.py).

Per-move accuracy uses the published Lichess curve of the practical loss:

    acc = 103.1668 * exp(-0.04354 * winPctLost) - 3.1669     (clamped 0..100)

A game score is the average of a volatility-weighted mean and a harmonic
mean of the per-move values (Lichess method), which rewards consistency
and punishes blunders.

Chess.com's own accuracy ("CAPS2") is proprietary; this module follows the
best publicly documented approximation, which the community has fitted
against chess.com Game Review output.
"""
import math

# Logistic steepness published by Lichess (scalachess eval.scala).
WIN_K = 0.00368208
# Mate scores are mapped to this centipawn magnitude before conversion.
MATE_CP = 1000

# Per-move accuracy curve constants (Lichess).
ACC_A = 103.1668
ACC_DECAY = 0.04354
ACC_B = 3.1669


def clamp(x, lo, hi):
    return max(lo, min(hi, x))


def win_pct(cp_white: float) -> float:
    """Probability (0..100) that White wins, from a White-POV centipawn eval."""
    cp = clamp(float(cp_white), -MATE_CP, MATE_CP)
    return 100.0 / (1.0 + math.exp(-WIN_K * cp))


def win_pct_pov(cp_pov: float) -> float:
    """Winning chance (0..100) for the side the eval is given from."""
    return win_pct(cp_pov)


def expected_points(cp_pov: float) -> float:
    """Chess.com's 'expected points' scale: 0 = losing, 0.5 = even, 1 = winning."""
    return win_pct(cp_pov) / 100.0


def move_accuracy(win_pct_lost: float) -> float:
    """Accuracy (0..100) for a move that gave up `win_pct_lost` winning-chance
    points (from the mover's point of view)."""
    lost = max(0.0, float(win_pct_lost))
    acc = ACC_A * math.exp(-ACC_DECAY * lost) - ACC_B
    return clamp(acc, 0.0, 100.0)


def volatility_weights(win_pcts, window=4):
    """Weight for each move: standard deviation of the win% series over a
    sliding window centred on it (sharp, swinging stretches count more)."""
    n = len(win_pcts)
    weights = []
    for i in range(n):
        lo = max(0, i - window)
        hi = min(n, i + window + 1)
        segment = win_pcts[lo:hi]
        mean = sum(segment) / len(segment)
        var = sum((x - mean) ** 2 for x in segment) / len(segment)
        weights.append(math.sqrt(var))
    # Never all-zero: fall back to uniform weights on a dead-flat game.
    if sum(weights) <= 1e-9:
        return [1.0] * n
    return weights


def game_accuracy(move_accs, win_pcts=None):
    """Overall accuracy (0..100) for one player.

    Average of a volatility-weighted mean and a harmonic mean of the
    per-move accuracies.  `move_accs` are the accuracy values of that
    player's moves in order; `win_pcts` the win% series used for weighting
    (defaults to uniform weighting).
    """
    accs = [clamp(a, 0.0, 100.0) for a in move_accs]
    if not accs:
        return 100.0
    if win_pcts is not None and len(win_pcts) == len(accs):
        weights = volatility_weights(win_pcts)
    else:
        weights = [1.0] * len(accs)
    wsum = sum(weights)
    weighted = sum(w * a for w, a in zip(weights, accs)) / wsum if wsum else sum(accs) / len(accs)
    floored = [max(a, 1.0) for a in accs]        # avoid division by zero
    harmonic = len(floored) / sum(1.0 / a for a in floored)
    return clamp((weighted + harmonic) / 2.0, 0.0, 100.0)


def eval_text(cp_white: float) -> str:
    """Human-readable eval label, e.g. '+1.4' or '#3' (White POV)."""
    if abs(cp_white) >= MATE_CP:
        # mate distance is not recoverable from the clamped cp; callers should
        # use eval_text_mate() when they know the mate score.
        sign = "+" if cp_white > 0 else "-"
        return f"{sign}M"
    return f"{cp_white / 100.0:+.1f}"


def eval_text_mate(mate_in: int) -> str:
    """Label for a mate score, e.g. '#5' or '#-3'."""
    return f"#{abs(mate_in) if mate_in > 0 else -abs(mate_in)}"
