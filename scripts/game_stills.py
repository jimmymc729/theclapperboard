#!/usr/bin/env python3
"""Give every option in the "which came first" (versus) and "odd one out"
games its own film still, shown on the answer button.

Stills, not posters: posters often print the release year or a
"Best Picture winner" badge, which would give the answer away. We ask TMDB
for backdrops with no language tag (textless frames) and fall back to any
backdrop only if a film has none.

  python3 scripts/game_stills.py fill            # every pick game post
  python3 scripts/game_stills.py fill SLUG ...   # just these posts
  python3 scripts/game_stills.py check           # list options still missing a still

Each option may carry "year" (release year) so the right film is matched
(West Side Story 1961, not 2021). The year is never shown on the page.
Needs TMDB_API_KEY in the environment. Never print the key.
"""
import json
import os
import re
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
POSTS = ROOT / "content" / "posts"
API = "https://api.themoviedb.org/3"
IMG = "https://image.tmdb.org/t/p/w780"


def norm(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    s = s.replace("&", "and")
    return re.sub(r"[^a-z0-9]+", "", s)


def pick_posts(slugs):
    out = []
    for f in sorted(POSTS.glob("*.json")):
        if slugs and f.stem not in slugs:
            continue
        p = json.loads(f.read_text())
        if any("pick" in it for it in p.get("items", [])):
            out.append((f, p))
    return out


def tmdb(session, path, **params):
    params["api_key"] = os.environ["TMDB_API_KEY"]
    r = session.get(API + path, params=params, timeout=20)
    r.raise_for_status()
    return r.json()


def find_movie(session, title, year):
    tries = []
    if year:
        tries += [{"primary_release_year": year}, {"year": year}]
    tries.append({})
    want = norm(title)
    for extra in tries:
        res = tmdb(session, "/search/movie", query=title, include_adult="false", **extra).get("results", [])
        if not res:
            continue
        exact = [m for m in res if norm(m.get("title", "")) == want or norm(m.get("original_title", "")) == want]
        if year:
            near = [m for m in (exact or res) if (m.get("release_date") or "")[:4].isdigit()
                    and abs(int(m["release_date"][:4]) - int(year)) <= 1]
            if near:
                return max(near, key=lambda m: m.get("vote_count", 0))
            if extra:
                continue
        if exact:
            return max(exact, key=lambda m: m.get("vote_count", 0))
        return res[0]
    return None


def best_still(session, movie_id, avoid):
    data = tmdb(session, f"/movie/{movie_id}/images", include_image_language="null")
    backs = data.get("backdrops") or []
    if not backs:
        data = tmdb(session, f"/movie/{movie_id}/images")
        backs = data.get("backdrops") or []
    backs = [b for b in backs if b.get("file_path") and b["file_path"] not in avoid]
    if not backs:
        return None
    backs.sort(key=lambda b: (b.get("vote_count", 0) >= 1, b.get("vote_average", 0), b.get("width", 0)), reverse=True)
    return IMG + backs[0]["file_path"]


def fill(slugs):
    import requests
    if not os.environ.get("TMDB_API_KEY"):
        sys.exit("TMDB_API_KEY is not set")
    s = requests.Session()
    changed_files = 0
    for f, p in pick_posts(slugs):
        changed = False
        used = set()
        for it in p["items"]:
            if "pick" not in it:
                continue
            if it.get("reveal_image"):
                used.add(it["reveal_image"].rsplit("/", 1)[-1])
            for o in it["options"]:
                if o.get("image"):
                    used.add(o["image"].rsplit("/", 1)[-1])
        for it in p["items"]:
            if "pick" not in it:
                continue
            for o in it["options"]:
                if o.get("image"):
                    continue
                m = find_movie(s, o["title"], o.get("year"))
                if not m:
                    print(f"  ! {f.stem}: no TMDB match for {o['title']!r}")
                    continue
                url = best_still(s, m["id"], {"/" + u for u in used})
                if not url:
                    print(f"  ! {f.stem}: no still for {o['title']!r} (tmdb {m['id']})")
                    continue
                o["image"] = url
                o["tmdb_id"] = m["id"]
                used.add(url.rsplit("/", 1)[-1])
                changed = True
                print(f"  {f.stem}: {o['title']} -> {m.get('title')} ({(m.get('release_date') or '')[:4]})")
        # The picture shown after answering: some older ones are
        # foreign-language posters. Swap in a second textless still of the
        # answer film (different from its button), once per round.
        for it in p["items"]:
            if "pick" not in it or it.get("reveal_still"):
                continue
            ans = next((o for o in it["options"] if o["title"] == it["answer"]), None)
            if not ans:
                continue
            mid = ans.get("tmdb_id")
            if not mid:
                m = find_movie(s, ans["title"], ans.get("year"))
                mid = m and m["id"]
            if not mid:
                continue
            url = best_still(s, mid, {"/" + u for u in used})
            if url:
                it["reveal_image"] = url
                used.add(url.rsplit("/", 1)[-1])
            it["reveal_still"] = True
            changed = True
        if changed:
            f.write_text(json.dumps(p, indent=2, ensure_ascii=False) + "\n")
            changed_files += 1
    print(f"updated {changed_files} post(s)")


def check():
    missing = 0
    for f, p in pick_posts(None):
        for it in p["items"]:
            for o in it.get("options", []) if "pick" in it else []:
                if not o.get("image"):
                    missing += 1
                    print(f"  {f.stem} #{it.get('number')}: {o['title']}")
    print(f"{missing} option(s) without a still")
    return missing


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "check"
    if cmd == "fill":
        fill(set(sys.argv[2:]))
    elif cmd == "check":
        check()
    else:
        sys.exit(__doc__)
