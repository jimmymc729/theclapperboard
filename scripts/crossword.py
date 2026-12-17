#!/usr/bin/env python3
"""
The daily Clapperboard Mini: a 5x5 crossword with movie clues.

Making one is two steps, so that a script builds the grid and a person (or
the daily writing task) writes the clues:

  1. python scripts/crossword.py fill --date 2026-12-18 > /tmp/mini.json
     Fills a 5x5 grid from scripts/crossword_words.txt, leaning on the movie
     words in scripts/crossword_movie_words.txt. Every entry in the output
     has an empty "clue". Don't like a word? Run it again with
     --exclude word1,word2 (or another --seed).

  2. Write a clue into every "clue" field, then
     python scripts/crossword.py publish /tmp/mini.json
     That checks the puzzle (grid, answers, clues) and saves it as
     content/minis/<date>.json. build_site.py turns every file there into
     the /mini/ page.

  python scripts/crossword.py check      checks every saved puzzle.
"""
import argparse
import json
import random
import re
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
WORDS = REPO_ROOT / "scripts" / "crossword_words.txt"
MOVIE_WORDS = REPO_ROOT / "scripts" / "crossword_movie_words.txt"
MINIS_DIR = REPO_ROOT / "content" / "minis"

# Block patterns for a 5x5 ("#" is a black square). Every white square is
# in an across and a down entry of 3 or more letters.
TEMPLATES = [
    ["#....", ".....", ".....", ".....", "....#"],
    ["....#", ".....", ".....", ".....", "#...."],
    ["#...#", ".....", ".....", ".....", "#...#"],
    ["##...", "#....", ".....", "....#", "...##"],
    ["...##", "....#", ".....", "#....", "##..."],
]
BANNED_CLUE_WORDS = ("quiet", "quietly")


def read_words(path):
    out = []
    for line in path.read_text().splitlines():
        if line.startswith("#"):
            continue
        out += [w.lower() for w in line.split() if re.fullmatch(r"[a-zA-Z]+", w)]
    return out


def slots_of(grid):
    """Entries as (direction, row, col, cells) in reading order."""
    n = len(grid)
    slots = []
    for r in range(n):
        c = 0
        while c < n:
            if grid[r][c] != "#" and (c == 0 or grid[r][c - 1] == "#"):
                cells = []
                while c < n and grid[r][c] != "#":
                    cells.append((r, c)); c += 1
                if len(cells) >= 2:
                    slots.append(("across", r, cells[0][1], cells))
            else:
                c += 1
    for c in range(n):
        r = 0
        while r < n:
            if grid[r][c] != "#" and (r == 0 or grid[r - 1][c] == "#"):
                cells = []
                while r < n and grid[r][c] != "#":
                    cells.append((r, c)); r += 1
                if len(cells) >= 2:
                    slots.append(("down", cells[0][0], c, cells))
            else:
                r += 1
    return slots


def numbering(grid):
    """Standard crossword numbers: {(row, col): n}."""
    starts = sorted({(s[1], s[2]) for s in slots_of(grid)})
    return {rc: i + 1 for i, rc in enumerate(starts)}


def fill(template, words, movie, rng, deadline):
    by_len = {}
    for rank, w in enumerate(words):
        by_len.setdefault(len(w), []).append(w)
    rank = {w: i for i, w in enumerate(words)}
    slots = [s[3] for s in slots_of(template)]
    letters = {}
    used = set()

    def pattern(cells):
        return [letters.get(rc) for rc in cells]

    index = {}
    for w in words:
        for i, ch in enumerate(w):
            index.setdefault((len(w), i, ch), set()).add(w)
    full = {L: set(v) for L, v in by_len.items()}

    def candidates(cells):
        pat = pattern(cells)
        sets = [index.get((len(cells), i, ch), set()) for i, ch in enumerate(pat) if ch]
        if not sets:
            return list(full.get(len(cells), set()) - used)
        sets.sort(key=len)
        return list(set.intersection(*sets) - used)

    def score(w):
        # Movie words first, then common words, with some randomness.
        return (-3 if w in movie else 0) + rank[w] / 1500 + rng.random() * 1.2

    def solve(open_slots):
        if time.time() > deadline:
            return False
        if not open_slots:
            return True
        best, best_c = None, None
        for s in open_slots:
            if all(letters.get(rc) for rc in s):
                continue
            c = candidates(s)
            if not c:
                return False
            if best_c is None or len(c) < len(best_c):
                best, best_c = s, c
        if best is None:
            # every slot fully lettered: check each makes a real, unused word
            return all("".join(letters[rc] for rc in s) in by_len.get(len(s), []) for s in open_slots)
        rest = [s for s in open_slots if s is not best]
        for w in sorted(best_c, key=score)[:40]:
            placed = [rc for rc in best if rc not in letters]
            for rc, ch in zip(best, w):
                letters[rc] = ch
            used.add(w)
            # crossing slots must still have candidates
            if all(candidates(s) or all(letters.get(x) for x in s) for s in rest) and solve(rest):
                return True
            used.discard(w)
            for rc in placed:
                del letters[rc]
        return False

    if not solve(slots):
        return None
    entries = ["".join(letters[rc] for rc in s) for s in slots]
    if len(set(entries)) != len(entries):
        return None
    return ["".join("#" if template[r][c] == "#" else letters[(r, c)] for c in range(5)) for r in range(5)]


def puzzle_from_grid(date, grid):
    nums = numbering(grid)
    out = {"date": date, "grid": [row.upper() for row in grid], "across": [], "down": []}
    for d, r, c, cells in slots_of(grid):
        out[d].append({"n": nums[(r, c)], "row": r, "col": c,
                       "answer": "".join(grid[rr][cc] for rr, cc in cells).upper(), "clue": ""})
    out["down"].sort(key=lambda e: e["n"])
    return out


def cmd_fill(a):
    words = read_words(WORDS)
    movie = set(read_words(MOVIE_WORDS))
    exclude = {w.strip().lower() for w in (a.exclude or "").split(",") if w.strip()}
    # Movie words join the pool even if they are not common words.
    pool = [w for w in dict.fromkeys(words + sorted(movie)) if w not in exclude and 3 <= len(w) <= 5]
    rng = random.Random(a.seed if a.seed is not None else f"{a.date}")
    best = None
    for attempt in range(60):
        t = rng.choice(TEMPLATES)
        grid = fill(t, pool, movie, rng, time.time() + 4)
        if not grid:
            continue
        p = puzzle_from_grid(a.date, grid)
        n_movie = sum(1 for e in p["across"] + p["down"] if e["answer"].lower() in movie)
        if best is None or n_movie > best[0]:
            best = (n_movie, p)
        if n_movie >= 3:
            break
    if not best:
        sys.exit("Could not fill a grid. Try another --seed or fewer --exclude words.")
    p = best[1]
    print("\n".join("  " + " ".join(row) for row in p["grid"]), file=sys.stderr)
    print("  movie words: " + ", ".join(e["answer"] for e in p["across"] + p["down"]
                                         if e["answer"].lower() in movie), file=sys.stderr)
    print(json.dumps(p, indent=2))


def problems(p):
    out = []
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", p.get("date", "")):
        out.append("date must be YYYY-MM-DD")
    grid = [r.lower() for r in p.get("grid") or []]
    if len(grid) != 5 or any(len(r) != 5 or not re.fullmatch(r"[a-z#]+", r) for r in grid):
        out.append("grid must be 5 rows of 5 letters or #")
        return out
    want = puzzle_from_grid(p["date"], grid)
    for d in ("across", "down"):
        got = p.get(d) or []
        if [(e.get("n"), (e.get("answer") or "").upper()) for e in got] != [(e["n"], e["answer"]) for e in want[d]]:
            out.append(f"{d} entries don't match the grid (expected {[(e['n'], e['answer']) for e in want[d]]})")
            continue
        for e in got:
            clue = (e.get("clue") or "").strip()
            tag = f"{e['n']} {d}"
            if not clue:
                out.append(f"{tag}: no clue"); continue
            if len(clue) > 90:
                out.append(f"{tag}: clue over 90 characters")
            if "—" in clue or "–" in clue:
                out.append(f"{tag}: no em or en dashes")
            if any(re.search(rf"\b{b}\b", clue, re.I) for b in BANNED_CLUE_WORDS):
                out.append(f"{tag}: banned word")
            if re.search(rf"\b{re.escape(e['answer'])}", clue, re.I):
                out.append(f"{tag}: the clue contains its own answer")
    entries = [e["answer"] for d in ("across", "down") for e in want[d]]
    if len(set(entries)) != len(entries):
        out.append("an answer appears twice")
    return out


def cmd_publish(a):
    p = json.loads(Path(a.path).read_text())
    probs = problems(p)
    if probs:
        sys.exit("Not published. Fix these:\n  " + "\n  ".join(probs))
    MINIS_DIR.mkdir(parents=True, exist_ok=True)
    keep = {k: p[k] for k in ("date", "title", "grid", "across", "down") if k in p}
    for d in ("across", "down"):
        keep[d] = [{k: e[k] for k in ("n", "row", "col", "answer", "clue")} for e in p[d]]
    out = MINIS_DIR / f"{p['date']}.json"
    out.write_text(json.dumps(keep, indent=2, ensure_ascii=False) + "\n")
    print(f"published {out.relative_to(REPO_ROOT)}")


def cmd_check(a):
    bad = 0
    for f in sorted(MINIS_DIR.glob("*.json")):
        probs = problems(json.loads(f.read_text()))
        if probs:
            bad += 1
            print(f"{f.name}:\n  " + "\n  ".join(probs))
    print("all minis OK" if not bad else f"{bad} mini(s) with problems")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fill"); f.add_argument("--date", required=True); f.add_argument("--seed", type=int)
    f.add_argument("--exclude")
    pb = sub.add_parser("publish"); pb.add_argument("path")
    sub.add_parser("check")
    a = ap.parse_args()
    {"fill": cmd_fill, "publish": cmd_publish, "check": cmd_check}[a.cmd](a)
