#!/usr/bin/env python3
"""
Box office top 5 for the homepage slate.

The daily writing task looks up the latest US weekend chart (Box Office
Mojo, The Numbers or a trade report) and runs:

    python scripts/box_office.py write --weekend "Dec 11-13, 2026" \\
        --source https://www.boxofficemojo.com/weekend/2026W50/ \\
        "Zero A.D.: The Birth of Christ (2026)" "Focker In-Law (2026)" ...

(titles in chart order, each "Title (YYYY)"). With TMDB_API_KEY set it
adds each film's top-billed cast, which is how build_site.py links an
actor post to a film. It writes content/box_office.json.

    python scripts/box_office.py check

prints which posts the homepage slate rotates in for the chart, or that none fits, using
the same box_office_picks() the build uses.
"""
import json
import os
import re
import sys
from datetime import date
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
OUT = REPO_ROOT / "content" / "box_office.json"
TMDB = "https://api.themoviedb.org/3"


def tmdb_cast(title: str, year, n: int = 8) -> list:
    key = os.environ.get("TMDB_API_KEY")
    if not key:
        return []
    import requests
    params = {"api_key": key, "query": title}
    if year:
        params["year"] = year
    hits = requests.get(f"{TMDB}/search/movie", params=params, timeout=20).json().get("results") or []
    if not hits:
        return []
    credits = requests.get(f"{TMDB}/movie/{hits[0]['id']}/credits", params={"api_key": key}, timeout=20).json()
    return [c["name"] for c in (credits.get("cast") or [])[:n] if c.get("name")]


def write(args):
    import argparse
    ap = argparse.ArgumentParser(prog="box_office.py write")
    ap.add_argument("--weekend", required=True)
    ap.add_argument("--source", required=True)
    ap.add_argument("titles", nargs="+")
    a = ap.parse_args(args)
    movies = []
    for rank, t in enumerate(a.titles[:5], 1):
        m = re.match(r"^(.*?)\s*\((\d{4})\)\s*$", t)
        title, year = (m.group(1), int(m.group(2))) if m else (t, None)
        try:
            cast = tmdb_cast(title, year)
        except Exception as e:  # cast is a bonus; the chart still counts
            print(f"  cast lookup failed for {title}: {e}")
            cast = []
        movies.append({"rank": rank, "title": title, "year": year, "cast": cast})
        print(f"  {rank}. {title} ({year}): {', '.join(cast[:4]) or 'no cast found'}")
    OUT.write_text(json.dumps({"updated": date.today().isoformat(), "weekend": a.weekend,
                               "source": a.source, "movies": movies}, indent=2, ensure_ascii=False) + "\n")
    print(f"wrote {OUT.relative_to(REPO_ROOT)}")


def check():
    sys.path.insert(0, str(REPO_ROOT))
    import build_site as b
    posts = b.load_posts()
    box = b.load_box_office()
    if not box:
        print("No current box office data (missing or older than %d days)." % b.BOX_OFFICE_MAX_AGE_DAYS)
        return
    newest = {p["slug"] for p in posts[:4]}
    picks = b.box_office_picks(posts, box, newest)
    for p, m in picks:
        print(f"Slate shows: No. {m['rank']} {m['title']} -> {p['title']} ({p['slug']})")
    if not picks:
        print("No post fits any film in the box office top 5.")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "write":
        write(sys.argv[2:])
    elif len(sys.argv) > 1 and sys.argv[1] == "check":
        check()
    else:
        sys.exit(__doc__)
