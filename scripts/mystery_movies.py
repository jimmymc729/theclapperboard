"""Picks the movies for Flickle's "Guess the movie!" picture.

Writes content/mystery_movies.json: well-known films with their poster,
year, US rating, main genre and runtime, all from TMDB. build_site.py
publishes them without titles and script.js draws a different one each time.

Upcoming Flickle answers (and the last two weeks') are left out, read from
flickle.io's own schedule, so the picture never gives a puzzle away. If
that schedule or TMDB can't be read, the existing list is left alone.

Refreshes on Mondays, or straight away while the list is short. Needs
TMDB_API_KEY. Run with --force to refresh now.
"""
import json
import os
import re
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "content" / "mystery_movies.json"
BASE = "https://api.themoviedb.org/3"
WANT, MIN_OK = 120, 40
RATINGS = {"G", "PG", "PG-13", "R"}


def answers_to_avoid(page: str, today) -> set:
    start = page.index("const DAILY_ANSWER_SCHEDULE = {")
    block = page[start:page.index("};", start)]
    cutoff = (today - timedelta(days=14)).isoformat()
    rows = re.findall(r'"(\d{4}-\d\d-\d\d)":\s*\["((?:[^"\\]|\\.)*)",\s*(\d{4})\]', block)
    if len([1 for d, _, _ in rows if d >= today.isoformat()]) < 7:
        raise ValueError("Flickle's schedule looks empty")
    return {json.loads(f'"{t}"').lower() for d, t, _ in rows if d >= cutoff}


def us_rating(movie: dict) -> str:
    for c in (movie.get("release_dates") or {}).get("results", []):
        if c.get("iso_3166_1") == "US":
            # 3 = in theaters, 2 = limited, 1 = premiere; later ones can be
            # a home release or an unrated cut.
            dates = sorted(c.get("release_dates", []), key=lambda r: {3: 0, 2: 1, 1: 2}.get(r.get("type"), 3))
            for r in dates:
                if r.get("certification") in RATINGS:
                    return r["certification"]
    return ""


def pick(get, avoid: set) -> list:
    """The most-voted English-language films, one per series."""
    movies, series = [], set()
    for page in range(1, 26):
        results = get("/discover/movie", sort_by="vote_count.desc", with_original_language="en",
                      include_adult="false", language="en-US", page=page).get("results", [])
        for r in results:
            if (r.get("title") or "").lower() in avoid or not r.get("poster_path"):
                continue
            m = get(f"/movie/{r['id']}", language="en-US", append_to_response="release_dates")
            s = (m.get("belongs_to_collection") or {}).get("id")
            rating, genres = us_rating(m), m.get("genres") or []
            if (s and s in series) or not rating or not genres or not m.get("runtime") or not m.get("release_date"):
                continue
            if s:
                series.add(s)
            movies.append({"title": m["title"], "year": int(m["release_date"][:4]), "runtime": m["runtime"],
                           "genre": genres[0]["name"], "rating": rating, "poster": r["poster_path"]})
            if len(movies) >= WANT:
                return movies
        if not results:
            break
    return movies


def main():
    now = datetime.now(timezone.utc)
    old = json.loads(OUT.read_text()) if OUT.exists() else []
    if len(old) >= MIN_OK and now.weekday() != 0 and "--force" not in sys.argv:
        print(f"mystery_movies: {len(old)} movies, refreshes on Mondays")
        return
    key = os.environ.get("TMDB_API_KEY")
    if not key:
        print("mystery_movies: no TMDB_API_KEY, leaving the list as is")
        return
    import requests

    def get(path, **params):
        for attempt in range(3):
            r = requests.get(BASE + path, params={"api_key": key, **params}, timeout=20)
            if r.status_code == 429:
                time.sleep(3 * (attempt + 1))
                continue
            # No raise_for_status: its message would print the key.
            if r.status_code != 200:
                raise RuntimeError(f"TMDB answered {r.status_code} for {path}")
            return r.json()
        raise RuntimeError("TMDB is rate limiting")

    try:
        req = urllib.request.Request("https://flickle.io/", headers={"User-Agent": "clapperboard-bot"})
        page = urllib.request.urlopen(req, timeout=60).read().decode("utf-8")
        movies = pick(get, answers_to_avoid(page, now.date()))
    except Exception as e:
        detail = f" ({e})" if isinstance(e, (RuntimeError, ValueError)) else ""
        print(f"mystery_movies: {type(e).__name__}, leaving the list as is{detail}")
        return
    if len(movies) < MIN_OK:
        print(f"mystery_movies: only found {len(movies)}, leaving the list as is")
        return
    OUT.write_text("[\n" + ",\n".join(json.dumps(m, ensure_ascii=False) for m in movies) + "\n]\n")
    print(f"mystery_movies: wrote {len(movies)} movies")


if __name__ == "__main__":
    main()
