#!/usr/bin/env python3
"""
Compiles the lichess-org/chess-openings TSV files into a compact opening book
used by the app to detect "Book" moves (chess.com style).

Input : /tmp/openings/chess-openings-master/*.tsv  (or --src)
Output: assets/book/openings.json.gz

Book format (JSON, gzipped):
{
  "names":  [opening name, ...],
  "entries": { "<zobrist-hex>": [[uci, name_idx, eco], ...], ... }
}

A move is a "book move" when its (position hash, uci) pair occurs in the
compiled book built from every prefix of every ECO line.
"""
import argparse
import gzip
import json
import os
import re
import sys

import chess
import chess.polyglot

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_SRC = "/tmp/openings/chess-openings-master"
DEFAULT_OUT = os.path.join(HERE, "..", "assets", "book", "openings.json.gz")
MAX_PLIES = 40  # ignore theory beyond move 20


def build(src_dir):
    names = []
    name_index = {}
    entries = {}

    def add(board, uci, name, eco):
        h = format(chess.polyglot.zobrist_hash(board), "016x")
        if name not in name_index:
            name_index[name] = len(names)
            names.append(name)
        lst = entries.setdefault(h, [])
        for e in lst:
            if e[0] == uci:
                return
        lst.append([uci, name_index[name], eco])

    total_lines = 0
    for fname in sorted(os.listdir(src_dir)):
        if not fname.endswith(".tsv"):
            continue
        with open(os.path.join(src_dir, fname), encoding="utf-8") as f:
            header = f.readline()
            for line in f:
                parts = line.rstrip("\n").split("\t")
                if len(parts) < 3:
                    continue
                eco, name, pgn = parts[0], parts[1], parts[2]
                board = chess.Board()
                ok = True
                for token in pgn.split():
                    token = re.sub(r"^\d+\.+", "", token)
                    if not token or token in ("1-0", "0-1", "1/2-1/2", "*"):
                        continue
                    try:
                        move = board.parse_san(token)
                    except ValueError:
                        ok = False
                        break
                    uci = move.uci()
                    add(board, uci, name, eco)
                    board.push(move)
                    if board.ply() >= MAX_PLIES:
                        break
                if ok:
                    total_lines += 1
    return names, entries, total_lines


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default=DEFAULT_SRC)
    ap.add_argument("--out", default=DEFAULT_OUT)
    args = ap.parse_args()

    if not os.path.isdir(args.src):
        print(f"Source directory not found: {args.src}", file=sys.stderr)
        sys.exit(1)

    names, entries, lines = build(args.src)
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with gzip.open(args.out, "wt", encoding="utf-8") as f:
        json.dump({"names": names, "entries": entries}, f, separators=(",", ":"))
    size = os.path.getsize(args.out)
    print(f"{lines} opening lines -> {len(entries)} book positions, "
          f"{len(names)} names")
    print(f"wrote {args.out} ({size/1024:.0f} KB)")


if __name__ == "__main__":
    main()
