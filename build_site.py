#!/usr/bin/env python3
"""
Static site builder for The Clapperboard — plain HTML, zero build tooling.

Reads every listicle-post JSON file in content/posts/, renders plain .html
files using nothing but the Python standard library (no npm, no build step
other than "run this script"), and writes the result to docs/.

All internal links and asset references are relative (with explicit
"index.html" filenames rather than clean directory URLs), so the site works
two ways with zero configuration:

  1. Double-click docs/index.html and click around directly in a browser —
     no server, no GitHub, nothing installed.
  2. Push it to GitHub and serve docs/ via GitHub Pages — the same relative
     links resolve just as well over https.

Usage:
    python3 build_site.py

Run this after adding or editing anything in content/posts/, or after
scripts/generate_post.py adds new listicles.
"""

import html
import json
import random
import re
import shutil
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent
CONTENT_DIR = ROOT / "content" / "posts"
TRAILERS_PATH = ROOT / "content" / "trailers.json"
ENGAGEMENT_PATH = ROOT / "content" / "engagement.json"
ASSETS_DIR = ROOT / "assets"
OUT_DIR = ROOT / "docs"

# Set once in main() from load_trailers() — lets base_page() decide whether
# to show the "Trailers" nav link without threading an extra argument through
# every single page-builder function.
HAS_TRAILERS = False

SITE = {
    "name": "The Clapperboard",
    "tagline": "The stories behind the stories.",
    "description": "Movie facts, personality quizzes, guess-the-movie games, and the latest trailers.",
    "url": "https://theclapperboard.com",
    "flickle_url": "https://flickle.io",
    "flickle_name": "Flickle",
    "flickle_tagline": "The daily movie guessing game.",
}

GA_MEASUREMENT_ID = "G-B3W2EJRMYK"  # Google Analytics 4 property for theclapperboard.com

CATEGORY_EMOJI = {"Actors": "🎭", "Movies": "🎬", "Games": "🎮", "Flickle": "🟩"}
CATEGORY_SLUGS = {"Actors": "actors", "Movies": "movies", "Games": "games", "Flickle": "flickle"}

REACTIONS = [("😂", "LOL"), ("😍", "LOVE"), ("😱", "WOW"), ("🧠", "TIL")]

# trailers.json is now a genuinely large library (see update_trailers.py's
# TARGET_COUNT), not a small curated handful — the homepage's horizontal
# "Latest Trailers" shelf was never meant to hold the WHOLE thing inline, just
# a taste of it with "See All Trailers →" for the rest. Capping it here keeps
# the homepage itself from growing an ever-longer scroll shelf as the trailer
# library grows; the full list still lives at /trailers/ regardless of this
# number. trailers.json is already popularity-sorted, so a plain slice keeps
# the biggest/most-talked-about trailers up front exactly like before.
HOMEPAGE_TRAILER_SHELF_COUNT = 20


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------

def _asset_version() -> str:
    """Short hash of style.css + script.js, added to their URLs (?v=...) so
    browsers pick up a changed stylesheet straight away instead of showing
    a cached old one next to new page markup."""
    import hashlib
    h = hashlib.sha1()
    for name in ("style.css", "script.js"):
        f = Path(__file__).parent / "assets" / name
        if f.exists():
            h.update(f.read_bytes())
    return h.hexdigest()[:8]


ASSET_VERSION = _asset_version()


def esc(value) -> str:
    """HTML-escape anything, treating None as empty string."""
    return html.escape(str(value)) if value is not None else ""


REDIRECTS_PATH = Path(__file__).parent / "content" / "redirects.json"
FLICKLE_HINTS_PATH = Path(__file__).parent / "content" / "flickle_hints.json"
FLICKLE_ARCHIVE_PATH = Path(__file__).parent / "content" / "flickle_archive.json"

# Recurring series. A post joins one explicitly ("series" in its JSON, set by
# generate_post.py --series) or, for older posts, by its title. Columns with
# no keyword rule only hold posts written for them.
SERIES = [
    ("box-office", "💰 Box Office", "Budgets, grosses, record runs and flops, with the numbers explained. New every Monday.",
     r"box office|box-office|gross|budget|flop|highest-paid|paid a fortune"),
    ("casting", "🎭 Casting Stories", "Who almost played the part, who got recast, and how the role was won.",
     r"recast|almost (played|cast)|turned down|lost (more )?roles|audition|casting|cast as|almost played"),
    ("behind-the-scenes", "🎬 Behind the Scenes", "How famous films were actually made, and what nearly went wrong.",
     r"behind the scenes|behind-the-scenes|on set|filming|production|deleted|almost cut|disaster|secrets"),
    ("streaming-weekend", "📺 Streaming This Weekend", "Every Friday: what is actually worth watching this weekend.", None),
    ("trailer-week", "🎥 Trailers of the Week", "Every Wednesday: the new trailers worth your time, ranked.", None),
]
SERIES_BY_SLUG = {s[0]: s for s in SERIES}


def post_series(p):
    """The series a post belongs to, or None."""
    if p.get("series") in SERIES_BY_SLUG:
        return SERIES_BY_SLUG[p["series"]]
    if p.get("category") in ("Flickle", "Games") or p.get("flickle_answer"):
        return None
    text = (p.get("title", "") + " " + p.get("slug", "").replace("-", " ")).lower()
    for s_ in SERIES:
        if s_[3] and re.search(s_[3], text):
            return s_
    return None


def today_et() -> str:
    """Today's date where most readers are (US Eastern), for "New today"."""
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo("America/New_York")).strftime("%Y-%m-%d")
    except Exception:
        return datetime.now().strftime("%Y-%m-%d")


def load_json_file(path, default):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return default


def load_redirects() -> dict:
    """Retired posts: {"old-slug": "/posts/new-slug/"}. A retired post's JSON
    stays in content/posts (nothing is deleted), but it's left out of every
    list and the sitemap, and its URL becomes a redirect page so old links
    and search results still land somewhere useful."""
    if REDIRECTS_PATH.exists():
        data = json.loads(REDIRECTS_PATH.read_text())
        return {k: v for k, v in data.items() if not k.startswith("_")}
    return {}


def redirect_page(target: str) -> str:
    url = SITE["url"] + target
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>Moved | {esc(SITE['name'])}</title>
<link rel="canonical" href="{esc(url)}">
<meta name="robots" content="noindex">
<meta http-equiv="refresh" content="0; url={esc(url)}">
</head><body><p>This page has moved: <a href="{esc(url)}">{esc(url)}</a></p></body></html>
"""


def load_posts():
    posts = []
    retired = load_redirects()
    for f in sorted(CONTENT_DIR.glob("*.json")):
        if f.stem in retired:
            continue
        data = json.loads(f.read_text())
        data.setdefault("slug", f.stem)
        posts.append(data)
    # Sort by generated_at (a real timestamp) when a post has one, falling
    # back to the plain "date" field for older posts written before that
    # field existed. Without this, two posts published the same calendar
    # day — routine, since several get published per run — would only ever
    # tiebreak alphabetically by slug (the order sorted(CONTENT_DIR.glob())
    # happened to collect them in above), not by which was actually written
    # first. ISO timestamp strings and plain "YYYY-MM-DD" strings compare
    # correctly against each other lexicographically, so old and new posts
    # sort sensibly together with no migration needed.
    posts.sort(key=lambda p: p.get("generated_at") or p.get("date", ""), reverse=True)
    return posts


def load_trailers() -> list:
    """Reads content/trailers.json — a plain snapshot written by
    scripts/update_trailers.py, not a hand-authored content file. Missing
    entirely (e.g. the very first build before that script has ever run) is
    treated the same as "no trailers yet", not an error."""
    if not TRAILERS_PATH.exists():
        return []
    try:
        return json.loads(TRAILERS_PATH.read_text())
    except (json.JSONDecodeError, OSError):
        return []


def load_engagement() -> dict:
    """Reads content/engagement.json — a plain snapshot written by
    scripts/fetch_engagement.py from real GA4 data, not hand-authored.
    Missing or unreadable (no GA4 credentials configured yet, or the very
    first build before that script has ever run) is treated as "no
    engagement data yet", not an error — every post just scores 0, so
    "Trending" quietly behaves the same as "Newest" until real data exists."""
    if not ENGAGEMENT_PATH.exists():
        return {}
    try:
        return json.loads(ENGAGEMENT_PATH.read_text())
    except (json.JSONDecodeError, OSError):
        return {}


def trending_order(posts: list, engagement: dict) -> list:
    """Same posts, reordered by real engagement score instead of publish
    date. Python's sort is stable, and `posts` arrives already newest-first
    (see load_posts()), so anything tied on score — including every post
    with no engagement data yet, which is most brand-new posts — keeps
    falling back to newest-first amongst themselves rather than some
    arbitrary or reversed order."""
    return sorted(posts, key=lambda p: engagement.get(p["slug"], {}).get("score", 0), reverse=True)


def view_toggle(group_id: str, tabs: list) -> str:
    """Wraps 2+ pre-rendered versions of the same content in a client-side
    tab switcher — e.g. Newest/Trending post ordering, or an All / In
    Theaters Now / Coming Soon trailer filter. Every version is fully
    rendered into the page at build time; script.js just toggles which one
    is visible (see the .view-toggle-group handler in script.js), so
    switching tabs is instant with no reload and works even with
    JS-blocking privacy tools (it just shows whichever tab is first in
    `tabs`, and the others silently do nothing rather than erroring).

    `tabs` is a list of (key, label, html) tuples — the FIRST tab in the
    list is the one shown by default."""
    buttons = "\n".join(
        f'      <button type="button" class="view-toggle-btn{" active" if i == 0 else ""}" data-view="{esc(key)}">{label}</button>'
        for i, (key, label, _) in enumerate(tabs)
    )
    panels = "".join(
        f'    <div data-view-panel="{esc(key)}"{"" if i == 0 else " hidden"}>\n{html}    </div>\n'
        for i, (key, label, html) in enumerate(tabs)
    )
    return f"""  <div class="view-toggle-group" data-toggle-group="{esc(group_id)}">
    <div class="view-toggle-tabs">
{buttons}
    </div>
{panels}  </div>
"""


def pretty_date(iso: str) -> str:
    try:
        return datetime.strptime(iso, "%Y-%m-%d").strftime("%B %-d, %Y")
    except (ValueError, TypeError):
        return iso or ""


BOX_OFFICE_PATH = Path(__file__).resolve().parent / "content" / "box_office.json"
BOX_OFFICE_MAX_AGE_DAYS = 10
# Posts written before a film came out ("most anticipated", "coming soon")
# read wrong once it's in cinemas, so they never fill the box office slot.
PREVIEW_POST_RE = re.compile(r"upcoming|coming|anticipated|arriving|worth the wait|worth the hype|preview", re.I)


def load_box_office() -> dict:
    """content/box_office.json, written by scripts/box_office.py from the
    daily writing task's research: the latest US box office top 5, each
    with its top-billed cast. Missing, unreadable or older than
    BOX_OFFICE_MAX_AGE_DAYS means "no data" and the slate falls back."""
    try:
        box = json.loads(BOX_OFFICE_PATH.read_text())
        age = (datetime.now().date() - datetime.strptime(box["updated"], "%Y-%m-%d").date()).days
        return box if age <= BOX_OFFICE_MAX_AGE_DAYS and box.get("movies") else {}
    except (OSError, ValueError, KeyError):
        return {}


def _post_text_parts(p: dict) -> tuple:
    body = [p.get("intro", "")]
    for i in p.get("items") or []:
        body += [i.get("heading", ""), i.get("text", ""), i.get("reveal_title", ""), i.get("reveal_text", "")]
    if p.get("quiz"):
        body += [r.get("name", "") + " " + r.get("description", "") for r in p["quiz"].get("results", [])]
    return p.get("title", ""), p.get("dek", ""), " ".join(body)


def box_office_picks(posts: list, box: dict, exclude: set) -> list:
    """The best post about each film in the box office top 5 or one of its
    stars: [(post, movie), ...] in chart order, each post used once. Only
    strong matches count (the film or a star named in the post's title or
    dek, or the film's full title in the body)."""
    picks, exclude = [], set(exclude)
    def has(name, text):
        return bool(name) and re.search(r"(?<![\w])" + re.escape(name) + r"(?![\w])", text, re.I) is not None
    for movie in (box.get("movies") or [])[:5]:
        title = movie.get("title", "")
        names = [title]
        if ":" in title and len(title.split(":")[0].split()) >= 2:
            names.append(title.split(":")[0].strip())   # "The Hunger Games"
        if ":" in title and len(title.split(":", 1)[1].split()) >= 3:
            names.append(title.split(":", 1)[1].strip())  # "Sunrise on the Reaping"
        single_word = len(title.split()) == 1           # "Ebenezer": too common for the body
        cast = movie.get("cast") or []
        best, best_score = None, 0
        for p in posts:
            if p["slug"] in exclude or p.get("category") == "Flickle" or p.get("flickle_answer"):
                continue
            if PREVIEW_POST_RE.search(p.get("title", "") + " " + p["slug"]):
                continue
            t, d, b = _post_text_parts(p)
            score = 0
            for n in names:
                score = max(score, 10 if has(n, t) else 6 if has(n, d) else (0 if single_word else 6 if has(n, b) else 0))
            for c in cast:
                score += 8 if has(c, t) else 4 if has(c, d) else 0
            if p.get("category") != "Games":
                score += 1
            if score > best_score:
                best, best_score = p, score
        if best is not None and best_score >= 6:
            picks.append((best, movie))
            exclude.add(best["slug"])
    return picks


def slate_items(posts: list, rest: list, trailers: list, engagement: dict, root: str) -> list:
    """Everything the homepage slate can show. The slate shows one at a
    time: script.js picks one this reader hasn't seen yet on every visit,
    then moves on to another every few seconds. The first item is what the
    page shows before (or without) JavaScript.

    `rest` is the posts that aren't already in the four cards below it.
    Each item: kind (so two of a kind don't follow each other), label,
    title, url, and for films not out yet `opens`, so the reader's own
    clock works out "opens in 3 days"."""
    items, used = [], set()

    def add_post(p, kind, label):
        if p["slug"] in used or p.get("category") == "Flickle" or p.get("flickle_answer"):
            return False
        if len(p["title"]) > 90:   # wouldn't fit the slate without being cut off
            return False
        used.add(p["slug"])
        items.append({"kind": kind, "label": label, "title": p["title"],
                      "url": f"{root}posts/{p['slug']}/index.html"})
        return True

    today = datetime.strptime(today_et(), "%Y-%m-%d").date()

    def age(p):
        try:
            return (today - datetime.strptime((p.get("date") or "")[:10], "%Y-%m-%d").date()).days
        except ValueError:
            return 9999

    top_slugs = {p["slug"] for p in posts} - {p["slug"] for p in rest}
    for p, movie in box_office_picks(posts, load_box_office(), top_slugs):
        add_post(p, "boxoffice", f"No. {movie.get('rank', 1)} at the box office: {movie.get('title', '')}")

    for p in [q for q in rest if age(q) <= 7 and q.get("category") != "Games"][:8]:
        add_post(p, "new", "New this week")

    n = 0
    for p in trending_order(rest, engagement):
        if n >= 6 or (engagement.get(p["slug"]) or {}).get("score", 0) <= 0:
            break
        n += add_post(p, "popular", "Most read this month")

    for t in homepage_trailer_shelf(trailers)[:8] if trailers else []:
        item = {"kind": "trailer", "label": "Watch the trailer", "title": t["title"],
                "url": f"{root}trailers/{slugify(t['title'])}/index.html"}
        if t.get("theatrical", True) and t.get("release_date"):
            item["opens"] = t["release_date"]
        items.append(item)

    # Games and older posts are drawn fresh each day, so the whole back
    # catalogue gets its turn.
    rng = random.Random(today.isoformat())
    games = [q for q in rest if q.get("category") == "Games" and q["slug"] not in used]
    for p in rng.sample(games, min(8, len(games))):
        add_post(p, "game", "Take the quiz" if p.get("quiz") else "Play a round")
    older = [q for q in rest if age(q) > 7 and q.get("category") not in ("Games", "Flickle")
             and q["slug"] not in used and not PREVIEW_POST_RE.search(q["title"] + " " + q["slug"])]
    for p in rng.sample(older, min(10, len(older))):
        add_post(p, "archive", "From the archive")
    return items


def read_minutes(p: dict) -> int:
    text_blob = " ".join([
        p.get("dek", ""),
        *[i.get("text", "") for i in p.get("items", [])],
        *[i.get("reveal_text", "") for i in p.get("items", [])],
        *[i.get("quote", "") for i in p.get("items", [])],
    ])
    if p.get("quiz"):
        quiz = p["quiz"]
        text_blob += " " + quiz.get("intro", "")
        text_blob += " " + " ".join(q.get("question", "") for q in quiz.get("questions", []))
        text_blob += " " + " ".join(r.get("description", "") for r in quiz.get("results", []))
    words = len(re.findall(r"\S+", text_blob))
    return max(1, round(words / 200))


def category_pill(category: str) -> str:
    emoji = CATEGORY_EMOJI.get(category, "🎬")
    return f'<span class="pill">{emoji} {esc(category)}</span>'


def opinion_pill() -> str:
    """Sits next to the regular category pill on posts flagged
    "opinion": true (see generate_post.py) — a grounded stance/ranking
    piece rather than a plain facts listicle. Visually distinct on purpose:
    the site's credibility rests on "this is sourced and factual," so
    anything that's taking a real stance instead should be clearly
    labeled as such rather than blending in."""
    return '<span class="pill pill-opinion">🗣️ Our Take</span>'


def game_type_pill(p) -> str:
    """A second pill, alongside the category pill, specifically for Games
    posts — "Games" alone doesn't distinguish the different interactions
    a Games post might be: a multi-question personality quiz, a single
    reveal-based guess-the-movie trivia card (emoji or quote clue), or a
    zoomed-poster + guess-the-year game. Empty string for every other
    category, or for a Games post that's none of these shapes (shouldn't
    happen, but this degrades gracefully rather than guessing)."""
    if p.get("quiz"):
        return '<span class="pill pill-quiz">🧩 Quiz</span>'
    if p.get("poster_guess"):
        return '<span class="pill pill-poster">🖼️ Poster ID</span>'
    if p.get("year_guess"):
        return '<span class="pill pill-year">🗓️ Guess The Year</span>'
    if p.get("category") == "Games" and p.get("items"):
        kind = clue_kind(p)
        if kind == "versus":
            return '<span class="pill pill-trivia">⚖️ This Or That</span>'
        if kind == "odd":
            return '<span class="pill pill-trivia">🔍 Odd One Out</span>'
        if kind:
            return '<span class="pill pill-trivia">🎯 Trivia</span>'
    return ""


def is_clue_item(it) -> bool:
    return "emoji" in it or "quote" in it or "pick" in it


def clue_kind(p) -> str:
    """emoji / quote / versus / odd, from the first clue item."""
    for it in p.get("items") or []:
        if "pick" in it:
            return it["pick"]
        if "emoji" in it:
            return "emoji"
        if "quote" in it:
            return "quote"
    return ""


def is_clue_game(p) -> bool:
    """An emoji-clue or quote-clue guessing game (the "Trivia" pill)."""
    if p.get("category") != "Games" or p.get("quiz") or p.get("poster_guess") or p.get("year_guess"):
        return False
    return any(is_clue_item(it) for it in p.get("items") or [])


def bare_title(t: str) -> str:
    """'Jaws (1975)' -> 'Jaws', for the multiple-choice buttons."""
    return re.sub(r"\s*\(\d{4}\)\s*$", "", t or "").strip()


GAME_SHARE_IMAGE = "assets/game-share.jpg"


MYSTERY_MOVIES_PATH = ROOT / "content" / "mystery_movies.json"
MYSTERY_IMAGE = "assets/flickle-mystery.jpg"


def mystery_poster_html() -> str:
    """Flickle's picture, drawn in the page: a blurred movie poster with
    that movie's real year, rating, genre and runtime around it. script.js
    fills it with a different movie every time (from mystery-movies.json,
    written by write_mystery_movies); without JavaScript it stays a plain
    question mark. Shared links still use the finished MYSTERY_IMAGE."""
    tiles = "".join(f'<span class="mp-tile mp-{k}"><small>{k}</small><b>?</b></span>'
                    for k in ("year", "rating", "genre", "runtime"))
    return (f'<div class="mp" role="img" aria-label="Guess the movie from a blurred poster and four facts">'
            f'<span class="mp-head">Guess the <em>movie!</em></span>'
            f'<span class="mp-poster"><span class="mp-q">?</span></span>{tiles}'
            f'<span class="mp-logo"><i></i><i></i><i></i> Flickle</span></div>')


def write_mystery_movies(out_dir: Path) -> None:
    """The movies script.js can draw, without their titles: the answer
    shouldn't be sitting in the page. content/mystery_movies.json has the
    titles, and leaves out every upcoming Flickle answer."""
    movies = json.loads(MYSTERY_MOVIES_PATH.read_text())
    short = {"Science Fiction": "Sci-Fi"}
    rows = [{"p": m["poster"], "y": m["year"], "r": m["rating"],
             "g": short.get(m["genre"], m["genre"]), "t": m["runtime"]} for m in movies]
    (out_dir / "assets" / "mystery-movies.json").write_text(json.dumps(rows, separators=(",", ":")))


def cover_html(p, cls: str = "", page: bool = False) -> str:
    """The cover picture for a post card or post page. Clue games used to
    show a still from one of their own answers (79 of 92 did), which gave
    a clue away before anyone played. They get a drawn "mystery" card
    instead: the clue style, a big glyph, and how many movies are inside."""
    # Not on the answer post's own page: another movie's facts right above
    # the hints would read as hints for that day's answer.
    if not page and (p.get("cover_image") or "").endswith(MYSTERY_IMAGE):
        return mystery_poster_html()
    if not is_clue_game(p):
        return f'<img src="{esc(p["cover_image"])}" alt="{esc(p["title"])}" loading="lazy">'
    items = [it for it in p.get("items") or [] if is_clue_item(it)]
    kind = clue_kind(p)
    # This-or-that and odd-one-out name every film on screen anyway, so
    # their stills give nothing away: the cover is a collage of them.
    stills = list(dict.fromkeys(it.get("reveal_image") for it in items if it.get("reveal_image")))
    if kind in ("versus", "odd") and len(stills) >= (2 if kind == "versus" else 4):
        n = 2 if kind == "versus" else 4
        pick = stills[1:n + 1] if len(stills) > n else stills[:n]
        imgs = "".join(f'<img src="{esc(u)}" alt="" loading="lazy">' for u in pick)
        badge = ('<span class="collage-vs">VS</span>' if kind == "versus"
                 else '<span class="collage-tag">Odd one out</span>')
        return f"""<div class="collage-cover collage-{kind}{cls}" role="img" aria-label="{esc(p['title'])}">
        {imgs}{badge}
      </div>"""
    if kind == "versus":
        glyph = '<span class="mystery-emoji">🆚</span>'
        label = "This or that?"
    elif kind == "odd":
        glyph = '<span class="mystery-emoji">🔍</span>'
        label = "Spot the odd one out"
    elif kind == "emoji":
        glyph = f'<span class="mystery-emoji">{esc(items[0]["emoji"])}</span>'
        label = "Name it from the emoji"
    else:
        glyph = '<span class="mystery-quote">&ldquo;&nbsp;&rdquo;</span>'
        label = "Name it from one line"
    return f"""<div class="mystery-cover{cls}" role="img" aria-label="{esc(p['title'])}">
        {glyph}
        <span class="mystery-label">{label}</span>
        <span class="mystery-count">{len(items)} {"rounds" if kind in ("versus", "odd") else "to guess"} &middot; how many can you get?</span>
      </div>"""


def next_clue_game(p, posts_by_slug: dict):
    """The game offered when you finish one. Same format first (emoji or
    quote), ranked by views, and each game points at the one after it in
    that ranking, so finishing any game leads somewhere new instead of
    every game sending people to the same top post."""
    fmt = clue_kind(p)
    games = [q for q in posts_by_slug.values() if is_clue_game(q)]
    def f(q):
        return clue_kind(q)
    ranked = sorted(games, key=lambda q: (f(q) != fmt, -ENGAGEMENT.get(q["slug"], {}).get("views", 0), q["slug"]))
    slugs = [q["slug"] for q in ranked]
    if p["slug"] not in slugs or len(slugs) < 2:
        return None
    i = slugs.index(p["slug"])
    return ranked[(i + 1) % len(ranked)] if ranked[(i + 1) % len(ranked)]["slug"] != p["slug"] else None


def theater_status_pill(iso: str, theatrical: bool = True) -> str:
    """Trailers now cover both already-released and still-upcoming movies
    (see scripts/update_trailers.py), so a flat "In theaters {date}" label
    would read oddly for something that opened weeks ago. Renders the
    distinction as a small pill rather than plain caption text — solid for
    anything already out, lighter/outlined for anything still upcoming —
    so the two states read as genuinely different information at a glance,
    not just two different date strings in the same font.

    TMDB's /discover/movie only surfaces one release date per movie, which
    is very often a streaming/digital date rather than a theatrical one —
    so a released movie isn't automatically "in theaters" just because its
    release date has passed. `theatrical` (resolved once in
    update_trailers.py via the real US release_dates list — see
    has_us_theatrical_release()) distinguishes those: a released,
    non-theatrical movie gets an honest "Streaming Now" pill instead of a
    flatly wrong "In Theaters Now" one. Defaults to True so any
    trailers.json written before this field existed still renders exactly
    as before rather than erroring or guessing."""
    try:
        release = datetime.strptime(iso, "%Y-%m-%d").date()
    except (ValueError, TypeError):
        release = None
    if release is not None and release <= datetime.now().date():
        if theatrical:
            return '<span class="status-pill status-pill-now">🎬 In Theaters Now</span>'
        return '<span class="status-pill status-pill-streaming">📺 Streaming Now</span>'
    return f'<span class="status-pill status-pill-upcoming">🍿 Coming {esc(pretty_date(iso))}</span>'


def is_upcoming(iso: str) -> bool:
    """Same released-vs-upcoming split as theater_status_pill(), returned
    as a plain bool instead of a rendered pill — used to build the All / In
    Theaters Now / Coming Soon filter tabs on the trailers index."""
    try:
        release = datetime.strptime(iso, "%Y-%m-%d").date()
    except (ValueError, TypeError):
        return False
    return release > datetime.now().date()


def slugify(text: str) -> str:
    """Turns a movie title into a URL-safe slug, e.g. "The Odyssey" ->
    "the-odyssey" — trailers don't come from a JSON file with a filename to
    borrow a slug from (like posts do), so one has to be derived from the
    title itself at build time instead."""
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug or "trailer"


# --------------------------------------------------------------------------
# Shared page chrome
#
# `root` is the relative path prefix back to the site root, computed per
# page depth: "" for docs/index.html, "../" for docs/posts/index.html,
# "../../" for docs/posts/<slug>/index.html.
# --------------------------------------------------------------------------

def social_image_size(url: str) -> str:
    """Swaps a TMDB image URL's size tier (e.g. /w780/, /w500/) up to
    /w1280/, but ONLY for the og:image/twitter:image meta tags — never the
    on-page <img> that reuses the same stored URL. X's own guidance wants
    at least 1200x628 for reliable full-quality summary_large_image
    rendering; the w780 tier used for regular on-page images (roughly
    780x439) is below that and was the likely cause of X's card sometimes
    rendering inconsistently even though the tags themselves are correct.
    Bumping every on-page image to match would add real page weight for a
    quality bump that only matters at the moment of sharing, so this stays
    scoped to just the two social tags via a simple URL string swap — no
    extra fetch, no new stored field, just a different size segment on the
    same already-resolved TMDB URL.

    Anything that isn't a recognized TMDB image URL (e.g. a locally hosted
    custom photo, see custom-photos/) is returned unchanged rather than
    risking a broken substitution on a URL that was never in that
    /t/p/w###/ format to begin with."""
    match = re.match(r"^(https://image\.tmdb\.org/t/p/)w\d+(/.+)$", url)
    if not match:
        return url
    return f"{match.group(1)}w1280{match.group(2)}"


def base_page(title: str, description: str, canonical_path: str, body: str, root: str,
              image: str = "", schema: str = "") -> str:
    # Both og:image AND twitter:image are emitted (rather than relying on
    # Twitter/X falling back to og:image, which it usually does but isn't
    # guaranteed) — this is what makes a shared link unfurl into a card with
    # a real image instead of a bare text link, on both Facebook/iMessage
    # (which read og:*) and X (which prefers twitter:* when present).
    social_image_url = social_image_size(image) if image else ""
    social_image = f"""<meta property="og:image" content="{esc(social_image_url)}">
<meta name="twitter:image" content="{esc(social_image_url)}">""" if image else ""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<!-- Google tag (gtag.js) -->
<script async src="https://www.googletagmanager.com/gtag/js?id={GA_MEASUREMENT_ID}"></script>
<script>
  window.dataLayer = window.dataLayer || [];
  function gtag(){{dataLayer.push(arguments);}}
  gtag('js', new Date());

  gtag('config', '{GA_MEASUREMENT_ID}');
</script>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{esc(title)}</title>
<meta name="description" content="{esc(description)}">
<link rel="canonical" href="{SITE['url']}{canonical_path}">
<link rel="icon" type="image/svg+xml" href="{root}assets/favicon.svg">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Poppins:wght@700;800;900&display=swap" rel="stylesheet">
<link rel="stylesheet" href="{root}assets/style.css?v={ASSET_VERSION}">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(description)}">
<meta property="og:type" content="article">
<meta property="og:url" content="{SITE['url']}{canonical_path}">
{social_image}
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{esc(title)}">
<meta name="twitter:description" content="{esc(description)}">
{schema}
</head>
<body>
  <div class="clapper-stripes" aria-hidden="true"></div>
  <header class="site-header">
    <div class="wrap header-inner">
      <a class="brand" href="{root}index.html">🎬 {esc(SITE['name'])}</a>
      <nav class="header-nav">
        <a class="header-all-posts" href="{root}posts/index.html">All Posts</a>
        <a class="flickle-link" {flickle_attrs("header")}>Play {esc(SITE['flickle_name'])} →</a>
      </nav>
    </div>
    <div class="category-nav-wrap">
      <div class="wrap category-nav">
        <a href="{root}posts/index.html">All Posts</a>
        {"".join(f'<a href="{root}posts/{slug}/index.html">{esc(CATEGORY_EMOJI.get(cat, ""))} {esc(cat)}</a>' for cat, slug in CATEGORY_SLUGS.items())}
        <a href="{root}mini/index.html">🧩 The Mini</a>
        <a href="{root}flickle-hints-today/index.html">💡 Flickle Hints</a>
        <a href="{root}series/index.html">📚 Series</a>
        {f'<a href="{root}trailers/index.html">🎥 Trailers</a>' if HAS_TRAILERS else ""}
      </div>
    </div>
  </header>

  <main class="wrap page-main">
{body}
  </main>

  <footer class="site-footer">
    <div class="wrap">
      <p>{esc(SITE['name'])} is an independent fan/entertainment site. Movie stills, posters, and
        photos are used for commentary and reference purposes and are sourced via TMDB. Not
        affiliated with any studio.</p>
      <p>Made by the people behind <a {flickle_attrs("footer")}>{esc(SITE['flickle_name'])}</a>, the daily movie guessing game. <a href="{root}flickle-hints-today/index.html">Today's Flickle hints</a> · <a href="{root}flickle-answers/index.html">Past Flickle answers</a> · <a href="{root}how-to-win-at-flickle/index.html">How to win at Flickle</a>.</p>
      <p>This product uses the TMDB API but is not endorsed or certified by TMDB.</p>
    </div>
  </footer>

  <script src="{root}assets/script.js?v={ASSET_VERSION}"></script>
</body>
</html>
"""


def flickle_href(placement: str, variant: str = "", extra: dict = None) -> str:
    """Every Flickle link carries UTM tags naming the spot it came from
    (header, inline, end-of-post, sticky bar, game finish...) and which
    copy it showed, so Flickle's own analytics can tell which placements
    actually send players. The whole point of this site is sending people
    to Flickle, so this is the number that matters."""
    from urllib.parse import urlencode
    params = dict(extra or {})
    params.update({
        "utm_source": "theclapperboard",
        "utm_medium": "referral",
        "utm_campaign": placement,
    })
    if variant:
        params["utm_content"] = variant
    return f"{SITE['flickle_url']}/?{urlencode(params)}"


def flickle_attrs(placement: str, variant: str = "", extra: dict = None) -> str:
    """href + target + the data attributes script.js reads to log a
    flickle_click event in GA (placement + variant) before leaving."""
    return (f'href="{esc(flickle_href(placement, variant, extra))}" target="_blank" rel="noopener" '
            f'data-flickle="{esc(placement)}" data-variant="{esc(variant)}"')


# Headline copy for the Flickle ads. Picked per page (stable per slug, so a
# page always shows the same line) and reported as utm_content, so over
# time the analytics show which line gets the most clicks. No dashes, no
# hype words: plain, specific, and about the game itself.
FLICKLE_LINES = {
    "default": [
        ("ten-guesses", "Can you find today's mystery movie in 10 guesses?"),
        ("warmer", "Every guess tells you if you're getting warmer. Find today's movie."),
        ("one-movie", "One mystery movie. Ten guesses. How fast can you get it?"),
    ],
    "Movies": [
        ("movies-stories", "You know the stories behind the films. Can you name today's mystery movie?"),
        ("movies-ten", "Can you find today's mystery movie in 10 guesses?"),
    ],
    "Actors": [
        ("actors-knowledge", "Put that movie knowledge to work. Find today's mystery film in 10 guesses."),
        ("actors-ten", "Can you find today's mystery movie in 10 guesses?"),
    ],
    "Games": [
        ("games-real-test", "Warmed up? Today's Flickle is the real test. One movie, 10 guesses."),
        ("games-next", "Liked that? Try today's mystery movie. 10 guesses, new puzzle daily."),
    ],
}


def flickle_line(category: str = "", key: str = "") -> tuple:
    import zlib
    lines = FLICKLE_LINES.get(category) or FLICKLE_LINES["default"]
    return lines[zlib.crc32(key.encode()) % len(lines)] if key else lines[0]


def flickle_board_html() -> str:
    """A small code-drawn Flickle board: two past guesses with coloured
    clue tiles and a third row waiting. It shows how the game works at a
    glance (and stays sharp on any screen) where a photo can only hint.
    No real movie titles, so nothing spoils any day's answer."""
    rows = [
        [("Year", "1994", "↑", "no"), ("Runtime", "142m", "↓", "close"),
         ("Genre", "Drama", "", "no"), ("Box office", "$$", "↑", "close")],
        [("Year", "2008", "↑", "close"), ("Runtime", "128m", "", "yes"),
         ("Genre", "Action", "", "yes"), ("Box office", "$$$", "", "yes")],
    ]
    out = ['<div class="fk-board" aria-hidden="true">',
           '<div class="fk-row fk-head">' + "".join(f"<span>{h}</span>" for h, *_ in rows[0]) + "</div>"]
    for r in rows:
        out.append('<div class="fk-row">' + "".join(
            f'<span class="fk-tile fk-{state}">{val}{f"<i>{arrow}</i>" if arrow else ""}</span>'
            for _, val, arrow, state in r) + "</div>")
    out.append('<div class="fk-row">' + '<span class="fk-tile fk-wait">?</span>' * 4 + "</div>")
    out.append("</div>")
    return "".join(out)


def flickle_cta(context: str = "", big: bool = False, placement: str = "inline",
                category: str = "", key: str = "") -> str:
    """Every Flickle ad on the site (posts, trailer pages, quiz results,
    homepage) comes from here. Driving players to Flickle is the site's
    main job, so these are built to show the game rather than describe it:

    - the compact card shows a mini Flickle board drawn in HTML (two
      guesses with green/yellow/grey clue tiles), so a reader sees the
      mechanic instantly;
    - the big end-of-post card keeps a big mystery-poster picture with
      the same copy underneath.

    The whole card is one link. `placement` and the chosen headline go
    into the UTM tags and the GA click event (see flickle_href)."""
    variant, line = flickle_line(category, key)
    if context:
        variant, line = "custom", context
    headline = esc(line)
    sub = "Each guess shows whether the year, runtime, genre and box office are close. New puzzle every day."
    text_and_button = f"""<div class="flickle-cta-text">
        <p class="flickle-cta-eyebrow">Flickle · the daily movie puzzle</p>
        <p class="flickle-cta-headline">{headline}</p>
        <p class="flickle-cta-sub">{sub}</p>
      </div>
      <span class="flickle-cta-button">Play today's puzzle →</span>"""

    if big:
        return f"""    <a class="flickle-cta flickle-cta-big" {flickle_attrs(placement, variant)}>
      <div class="flickle-cta-image-wrap">
        {mystery_poster_html()}
      </div>
      <div class="flickle-cta-bottom-row">
        {text_and_button}
      </div>
    </a>
"""

    return f"""    <a class="flickle-cta flickle-cta-board" {flickle_attrs(placement, variant)}>
      {flickle_board_html()}
      {text_and_button}
    </a>
"""


def flickle_sticky_bar(placement: str = "sticky", key: str = "") -> str:
    """Slim bar pinned to the bottom of post pages. Hidden until the reader
    has scrolled a third of the way down (script.js), dismissible for the
    rest of the visit. On phones this is the one Flickle prompt that's
    always a thumb's reach away."""
    return f"""  <div class="flickle-sticky" id="flickle-sticky" hidden>
    <a class="flickle-sticky-link" {flickle_attrs(placement, "bar")}>
      <span class="flickle-sticky-tiles" aria-hidden="true"><i class="fk-yes"></i><i class="fk-close"></i><i class="fk-no"></i></span>
      <span class="flickle-sticky-text"><b>Today's mystery movie is live.</b> <span>Can you get it in 10 guesses?</span></span>
      <span class="flickle-sticky-btn">Play</span>
    </a>
    <button class="flickle-sticky-close" type="button" aria-label="Close">×</button>
  </div>
"""


def post_accent_class(p) -> str:
    """Matches the exact same type-detection logic as game_type_pill()/
    opinion_pill() (quiz flag, Games-with-emoji/quote items, opinion flag)
    — reused here to add a colored top-edge accent on the card itself (see
    .post-card-quiz/-trivia/-opinion in the CSS, the same "colored top bar"
    language the emoji/quote game cards already use), so a Quiz or Trivia
    or Our Take piece reads as visually distinct from a plain listicle at
    a skim, not just on close reading of the pill text under the image."""
    if p.get("flickle_answer") or p.get("category") == "Flickle":
        return " post-card-flickle"
    if p.get("quiz"):
        return " post-card-quiz"
    if p.get("poster_guess"):
        return " post-card-poster"
    if p.get("year_guess"):
        return " post-card-year"
    if p.get("category") == "Games" and p.get("items") and clue_kind(p):
        return " post-card-trivia"
    if p.get("opinion"):
        return " post-card-opinion"
    return ""


def post_card(p, root: str, featured: bool = False, compact: bool = False) -> str:
    """`featured` and `compact` reuse the exact same inner markup/classes
    (.post-card-image, .post-card-body, .post-card-title) as a plain card
    — only the outer class list differs — so each variant's actual visual
    behavior lives entirely in CSS (.post-card-featured for the full-width
    desktop breakout, .post-card-compact for the mobile-only horizontal
    row) rather than needing separate rendering logic here."""
    cls = "post-card"
    if featured:
        cls += " post-card-featured"
    if compact:
        cls += " post-card-compact"
    cls += post_accent_class(p)
    return f"""    <a class="{cls}" href="{root}posts/{esc(p['slug'])}/index.html">
      <div class="post-card-image">{cover_html(p)}</div>
      <div class="post-card-body">
        {'<span class="pill pill-new">New</span>' if (p.get('date') or '')[:10] == today_et() else ''}{category_pill(p.get('category', ''))}{game_type_pill(p)}{opinion_pill() if p.get('opinion') else ''}
        <p class="post-card-title">{esc(p['title'])}</p>
      </div>
    </a>
"""


def post_grid_html(posts: list, root: str) -> str:
    """Renders an ordered list of posts as .post-card entries, applying one
    positional rhythm-break that reads differently per viewport to keep a
    long feed from reading as one monotonous run of identical cards.

    Every FEATURED_INTERVAL-th post is "featured"; every other post is
    "compact". The two CSS classes only do anything at opposite ends of the
    viewport range, so the same underlying cycle produces two different
    effects for free:
      - On wide screens, .post-card-featured spans the full grid width
        (CSS that existed fully styled but was never wired up until now)
        and .post-card-compact has no effect there — a normal card.
      - On narrow screens, .post-grid has already collapsed to one column,
        where "full width" looks identical to a normal card, so instead
        .post-card-compact switches to a compact horizontal thumbnail+title
        row there (adapting the same shape already used for the homepage
        hero's small trending items), giving a repeating "1 full-size card,
        then FEATURED_INTERVAL-1 compact rows" pattern down the mobile feed.
        .post-card-featured still renders as an ordinary full-size stacked
        card on mobile (just not compact) — that's what supplies the "1
        full-size" anchor in the cycle.

    FEATURED_INTERVAL is 7 rather than a rounder number like 6, because on
    desktop, with the featured slot always the last of its window, the
    remaining INTERVAL-1 posts need to be a clean multiple of 3 to fill
    complete 3-column rows — 6 isn't (5 regular cards left a dangling short
    row), 7 is (6 regular cards divides into two full rows). An earlier
    version of this also tried preferring whichever post was Quiz/Trivia-
    typed for the featured slot regardless of its position in the window,
    which broke this exact guarantee — visible as a real gap on the live
    homepage — so the position is now unconditional, always the fixed last
    slot, never content-dependent."""
    FEATURED_INTERVAL = 7
    parts = []
    for i, p in enumerate(posts):
        featured = i % FEATURED_INTERVAL == FEATURED_INTERVAL - 1
        compact = not featured
        parts.append(post_card(p, root, featured=featured, compact=compact))
    return "".join(parts)


def share_row(canonical_path: str, title: str, label: str = "Share this", share_text: str = None, row_id: str = None) -> str:
    """Share links for a page, covering the platforms people actually use
    to spread this kind of content (X, Bluesky, Facebook, Reddit, WhatsApp,
    email) plus a one-click Copy Link for anywhere else — Discord,
    Instagram bio, text messages, whatever doesn't have its own
    share-intent URL. `share_text` lets a caller (e.g. a quiz result) put
    custom copy in the tweet/message body while still linking back to the
    same canonical page — falls back to just `title` when not given.

    `row_id` is only needed when the share text can't be known at build
    time — e.g. a score that only exists after someone actually plays a
    round (see the poster-guess/year-guess/trivia game-complete banners).
    Those callers pass generic fallback copy here (so the row works even
    if JS never runs) and script.js finds this row by id once the real
    score is known, then rewrites each link's href in place rather than
    replacing any markup."""
    url_raw = f"{SITE['url']}{canonical_path}"
    url = quote(url_raw, safe="")
    text = quote(share_text or title)
    twitter = f"https://twitter.com/intent/tweet?text={text}&url={url}"
    # Bluesky's compose intent only takes a single "text" param — no
    # separate url field like Twitter's — so the link has to be folded
    # into the same string and the WHOLE thing quoted together, rather
    # than reusing the already-encoded `text`/`url` pieces above.
    bluesky = f"https://bsky.app/intent/compose?text={quote(f'{share_text or title} {url_raw}')}"
    facebook = f"https://www.facebook.com/sharer/sharer.php?u={url}"
    reddit = f"https://www.reddit.com/submit?url={url}&title={text}"
    whatsapp = f"https://api.whatsapp.com/send?text={text}%20{url}"
    email = f"mailto:?subject={quote(title)}&body={text}%20{url}"
    # data-method lets script.js fire a clean "share_click" GA event per
    # button without having to parse aria-label text; the Copy Link button
    # also uses data-url (the plain, non-percent-encoded address) for the
    # actual clipboard write.
    id_attr = f' id="{esc(row_id)}"' if row_id else ""
    return f"""  <div class="share-row"{id_attr}>
    <span class="share-label">{esc(label)}</span>
    <a href="{twitter}" target="_blank" rel="noopener" aria-label="Share on X/Twitter" data-method="twitter">𝕏</a>
    <a href="{bluesky}" target="_blank" rel="noopener" aria-label="Share on Bluesky" data-method="bluesky">🦋</a>
    <a href="{facebook}" target="_blank" rel="noopener" aria-label="Share on Facebook" data-method="facebook">f</a>
    <a href="{reddit}" target="_blank" rel="noopener" aria-label="Share on Reddit" data-method="reddit">r/</a>
    <a href="{whatsapp}" target="_blank" rel="noopener" aria-label="Share on WhatsApp" data-method="whatsapp">💬</a>
    <a href="{email}" aria-label="Share by email" data-method="email">✉</a>
    <button type="button" class="share-copy-btn" data-method="copy" data-url="{esc(url_raw)}" aria-label="Copy link">🔗</button>
  </div>
"""


def reaction_strip(slug: str, prompt: str = "React to this post") -> str:
    buttons = "".join(
        f'<button class="reaction-btn" data-slug="{esc(slug)}" data-reaction="{label}">'
        f'<span class="reaction-emoji">{emoji}</span><span class="reaction-label">{label}</span>'
        f'<span class="reaction-count" data-count="0">0</span></button>'
        for emoji, label in REACTIONS
    )
    return f"""  <div class="reaction-strip">
    <p class="reaction-prompt">{esc(prompt)}</p>
    <div class="reaction-buttons">{buttons}</div>
  </div>
"""


# --------------------------------------------------------------------------
# Page builders
# --------------------------------------------------------------------------

def post_has_trailer(p) -> bool:
    """A post genuinely "is trailer content" if it's not a Games post AND
    any of its listicle items embeds a trailer via trailer_key — i.e. the
    upcoming-movies-with-trailers content angle in generate_post.py, where
    a real trailer is the point of the item. Excludes Games explicitly
    because some guessing games (e.g. guess-the-movie-from-a-quote) also
    embed a trailer_key per item as their own reveal/answer clip — a
    completely different use of the same field, not "trailer content" in
    the sense a visitor asking for more trailers means. Used to bias the
    homepage's top trending slots — see render_home()."""
    if p.get("category") == "Games":
        return False
    return any(item.get("trailer_key") for item in p.get("items", []))


def trending_hero_card(p, root: str, number: int) -> str:
    """The big card in the top-left of the trending grid: image fills the
    whole card, headline + number sit on a dark gradient scrim over the
    bottom of the image — BuzzFeed's classic #1 trending-story treatment."""
    return f"""    <a class="trending-card trending-hero" href="{root}posts/{esc(p['slug'])}/index.html">
      <div class="trending-hero-image">
        {cover_html(p)}
        <div class="trending-hero-scrim">
          <span class="trending-number">{number}</span>
          <p class="trending-hero-title">{esc(p['title'])}</p>
        </div>
      </div>
    </a>
"""


def trending_small_card(p, root: str, number: int) -> str:
    """Cards #2-4 in the trending grid: number badge on the image corner,
    headline sits below the image (not overlaid) — smaller and plainer than
    the hero card, same pattern BuzzFeed uses for its other trending slots."""
    return f"""    <a class="trending-card trending-item" href="{root}posts/{esc(p['slug'])}/index.html">
      <div class="trending-item-image">
        {cover_html(p)}
        <span class="trending-number">{number}</span>
      </div>
      <p class="trending-item-title">{esc(p['title'])}</p>
    </a>
"""


def homepage_trailer_shelf(trailers: list) -> list:
    """The homepage shelf is the first thing under the top stories, so it
    should show films people have heard of. trailers.json is ordered by
    newest trailer, which let tiny releases (concert films, festival
    one-offs) crowd out the big ones. Keep the newest-first order but only
    from the more popular half of the library, English-language first.
    Older trailers.json files have no popularity field: fall back to the
    plain order."""
    if not any(t.get("popularity") for t in trailers):
        return trailers[:HOMEPAGE_TRAILER_SHELF_COUNT]
    scores = sorted((t.get("popularity") or 0 for t in trailers), reverse=True)
    cutoff = scores[min(len(scores) - 1, len(scores) // 3)]  # top third
    big = [t for t in trailers if (t.get("popularity") or 0) >= cutoff]
    english = [t for t in big if t.get("original_language") in ("en", "")]
    rest = [t for t in big if t not in english]
    shelf = (english + rest)[:HOMEPAGE_TRAILER_SHELF_COUNT]
    if len(shelf) < HOMEPAGE_TRAILER_SHELF_COUNT:
        shelf += [t for t in trailers if t not in shelf][: HOMEPAGE_TRAILER_SHELF_COUNT - len(shelf)]
    return shelf


def latest_answer_post(posts):
    return next((p for p in posts if p.get("flickle_answer")), None)


def today_strip(posts, root: str) -> str:
    """The daily reasons to come back, right under the masthead: hints for
    today's Flickle, yesterday's answer, and how much is new today."""
    ans = latest_answer_post(posts)
    new_n = sum(1 for p in posts if (p.get("date") or "")[:10] == today_et())
    ans_html = (f'<a class="today-card today-answer" href="{root}posts/{esc(ans["slug"])}/index.html">'
                f'<b>🟩 Yesterday\'s answer</b><span>Hints first, then the movie →</span></a>') if ans else ""
    new_html = (f'<a class="today-card today-new" href="{root}posts/index.html">'
                f'<b>🆕 New today</b><span>{new_n} new post{"s" if new_n != 1 else ""} →</span></a>') if new_n else ""
    return f"""  <section class="today-strip">
    <a class="today-card today-hints" href="{root}flickle-hints-today/index.html"><b>💡 Stuck on today's Flickle?</b><span>Spoiler-free hints, one at a time →</span></a>
    <a class="today-card today-mini" href="{root}mini/index.html"><b>🧩 Today's Mini</b><span>A 5×5 movie crossword →</span></a>
    {ans_html}
    {new_html}
  </section>"""


def render_home(posts, trailers: list, engagement: dict) -> str:
    root = ""
    # The top hero+small-card treatment is a fixed, prominent slot, not
    # something a visitor toggles. The plain grid below it (everything
    # else) is what the Newest/Trending tabs actually switch between; both
    # tabs pull from the same "rest" set so nothing appears twice or
    # disappears when switching.
    #
    # The hero (slot 1) is always the single newest post — "what just
    # happened" stays true regardless of content type. The 3 small-card
    # slots used to just be the next 3 newest posts, which meant a run of
    # quizzes/games could crowd out trailer-embedded content up here for
    # days even while it kept publishing further down the feed. They now
    # guarantee up to MIN_TRENDING_TRAILERS trailer posts (picking the
    # newest ones), backfilling any remaining slots with the next-newest
    # posts of any type — then re-sorting the chosen set back to
    # newest-first so the slot order still reads as a coherent timeline.
    MIN_TRENDING_TRAILERS = 2
    hero_post = posts[0]
    candidates = posts[1:]
    small_cards_posts = [p for p in candidates if post_has_trailer(p)][:MIN_TRENDING_TRAILERS]
    chosen_slugs = {hero_post["slug"]} | {p["slug"] for p in small_cards_posts}
    for p in candidates:
        if len(small_cards_posts) >= 3:
            break
        if p["slug"] in chosen_slugs:
            continue
        small_cards_posts.append(p)
        chosen_slugs.add(p["slug"])
    small_cards_posts.sort(key=lambda p: candidates.index(p))
    trending = [hero_post] + small_cards_posts
    trending_slugs = {p["slug"] for p in trending}
    rest = [p for p in posts if p["slug"] not in trending_slugs]
    small_cards = "".join(trending_small_card(p, root, i + 2) for i, p in enumerate(trending[1:]))
    trending_html = (
        trending_hero_card(trending[0], root, 1)
        + f'    <div class="trending-items">\n{small_cards}    </div>\n'
    )
    newest_grid = post_grid_html(rest, root)
    trending_grid = post_grid_html(trending_order(rest, engagement), root)
    toggle_html = view_toggle("home", [
        ("newest", "Newest", f'    <div class="post-grid">\n{newest_grid}\n    </div>\n'),
        ("trending", "🔥 Trending", f'    <div class="post-grid">\n{trending_grid}\n    </div>\n'),
    ])
    today = datetime.now().strftime("%m.%d.%y")

    trailers_html = ""
    if trailers:
        cards = "".join(trailer_card(t, root) for t in homepage_trailer_shelf(trailers))
        trailers_html = f"""  <section class="trailer-shelf">
    <h2 class="section-heading">🎥 Latest Trailers</h2>
    <div class="trailer-scroll">
{cards}    </div>
    <a class="see-all-link" href="{root}trailers/index.html">See All Trailers →</a>
  </section>
"""
    # The hero doubles as a movie slate: a ruled "slate info" strip (PROD /
    # SCENE / TAKE / DATE, the same fields printed on a real clapperboard)
    # sits above the headline, with TAKE standing in for the live post count.
    # The slate's headline changes all the time: see slate_items().
    slate = slate_items(posts, rest, trailers, engagement, root)
    pick_html = ""
    if slate:
        first = slate[0]
        slate_json = json.dumps(slate, ensure_ascii=False).replace("</", "<\\/")
        pick_html = (f'<a class="hero-pick" id="slate-pick" href="{esc(first["url"])}">'
                     f'<span class="hero-pick-label">{esc(first["label"])}</span>'
                     f'<span class="hero-pick-title"><span class="hero-pick-text">{esc(first["title"])}</span> <span aria-hidden="true">→</span></span></a>\n'
                     f'    <script type="application/json" id="slate-data">{slate_json}</script>')
    body = f"""  <section class="hero">
    <h1 class="sr-only">{esc(SITE['name'])}: {esc(SITE['tagline'])}</h1>
    <div class="hero-slate-info">
      <span>PROD <strong>{esc(SITE['name'])}</strong></span>
      <span>SCENE <strong>Today</strong></span>
      <span>TAKE <strong>{len(posts):02d}</strong></span>
      <span>DATE <strong>{today}</strong></span>
      <button class="slate-pause" id="slate-pause" type="button" aria-label="Pause the headlines" hidden>❚❚</button>
    </div>
    {pick_html}
  </section>

{today_strip(posts, root)}
  <div class="trending-grid">
{trending_html}
  </div>
  <a class="see-all-link" href="{root}posts/index.html">See All Posts →</a>

{trailers_html}
{flickle_cta(placement="home")}
{toggle_html}"""
    return base_page(
        f"{SITE['name']} — {SITE['tagline']}",
        SITE["description"],
        "/",
        body,
        root,
    )


def render_posts_index(posts, engagement: dict, category: str = None) -> str:
    root = "../" if category is None else "../../"
    title = f"{CATEGORY_EMOJI.get(category, '')} {category}".strip() if category else "All Posts"
    canonical = f"/posts/{CATEGORY_SLUGS[category]}/" if category else "/posts/"
    group_id = f"posts-{CATEGORY_SLUGS[category]}" if category else "posts-all"
    newest_grid = post_grid_html(posts, root)
    trending_grid = post_grid_html(trending_order(posts, engagement), root)
    toggle_html = view_toggle(group_id, [
        ("newest", "Newest", f'    <div class="post-grid">\n{newest_grid}\n    </div>\n'),
        ("trending", "🔥 Trending", f'    <div class="post-grid">\n{trending_grid}\n    </div>\n'),
    ])
    if category == "Flickle":
        body = f"""  <section class="hero">
    <h1>🟩 Flickle answers and tips</h1>
    <p>Yesterday's answer every morning, with hints first so you can still solve it. Stuck on today's? Get <a href="{root}flickle-hints-today/index.html">today's spoiler-free hints</a>. Every recent answer is on the <a href="{root}flickle-answers/index.html">past answers page</a>. New to the game? Start with <a href="{root}how-to-win-at-flickle/index.html">how to win at Flickle</a>.</p>
  </section>

{toggle_html if posts else ""}
{flickle_cta(placement="flickle-section", big=True)}"""
        return base_page(
            f"Flickle Answers and Hints | {SITE['name']}",
            "Yesterday's Flickle answer with hints first, plus tips for winning the daily movie puzzle.",
            canonical, body, root)
    body = f"""  <section class="hero">
    <h1>{esc(title)}</h1>
    <p>{len(posts)} post{"s" if len(posts) != 1 else ""}{f" in {esc(category)}" if category else ""}.</p>
  </section>

{toggle_html}"""
    return base_page(
        f"{esc(title)} | {SITE['name']}",
        f"Every {category.lower() if category else 'post'} post on The Clapperboard.",
        canonical,
        body,
        root,
    )


FLICKLE_GUIDE_STATS = {
    # From the 180 daily puzzles 2026-06-18 to 2026-12-14, read straight from
    # the game with scripts/flickle_answer.py. Refresh by re-running that over
    # a new date range if the game's answer list changes a lot.
    "n": 180, "year_median": 2013, "year_mid50": "2001 and 2019", "share_since_2000": 78,
    "runtime_median": 126, "runtime_mid50": "108 and 143",
    "box_top": "$150M to $500M", "box_top_share": 41, "usa_share": 75, "franchise_share": 49,
    "studios": "Warner Bros. (25), Paramount (19), Marvel Studios (17) and Columbia (13)",
}


def render_flickle_guide() -> str:
    root = "../"
    st = FLICKLE_GUIDE_STATS

    def tile(label, value, state):
        return f'<div class="fg-tile fg-{state}"><span>{esc(label)}</span><b>{esc(value)}</b></div>'

    example = "".join([
        tile("Year", "2008 ↓ earlier", "miss"), tile("Runtime", "152m ↓ shorter", "miss"),
        tile("Title words", "3", "hit"), tile("Genre", "Action", "hit"),
        tile("Director", "Christopher Nolan", "miss"), tile("Cast match", "No shared cast", "miss"),
        tile("Studio", "Warner Bros. Pictures", "miss"), tile("Rating", "PG-13", "hit"),
        tile("Box office", "$1B+ ↓ lower", "miss"), tile("Country", "United Kingdom", "miss"),
    ])
    rows = [
        ("Year", "within 5 years", "Arrow says earlier or later"),
        ("Runtime", "within 10 minutes", "Arrow says longer or shorter"),
        ("Title words", "one word off", "Arrow says more or fewer words"),
        ("Box office", "one band off", "Bands: under $50M, $50M to $150M, $150M to $500M, $500M to $1B, $1B+"),
        ("Rating", "one step off", "G, PG, PG-13, R, NC-17. Arrow says stricter or softer"),
        ("Studio", "same studio family", "Disney, Pixar, Marvel, Lucasfilm and 20th Century are one family. Warner and New Line are another, as are Sony and Columbia"),
        ("Genre", "no yellow", "Every genre you share with the answer turns green"),
        ("Cast", "no yellow", "Green if any actor appears in both films"),
        ("Director, country", "no yellow", "Exact match or nothing"),
    ]
    table = "".join(f"<tr><th>{esc(a)}</th><td>{esc(b)}</td><td>{esc(c)}</td></tr>" for a, b, c in rows)
    body = f"""  <article class="post fg">
    <p class="fa-eyebrow fg-eyebrow">🟩 Flickle guide</p>
    <h1>How to Win at Flickle: The Clues Explained, Plus the Best First Guess</h1>
    <p class="post-dek">What each tile is telling you, how close counts as close, and what {st['n']} real puzzles say about the answers.</p>

    <section class="list-item-text">
      <h2>How Flickle works</h2>
      <p>Flickle gives you one mystery movie a day and ten guesses to find it. Type any film, and the game lays out ten tiles comparing your guess with the answer: year, runtime, number of words in the title, genre, director, cast, studio, rating, box office and country. Green means a match. Yellow means close. Grey means not close. Arrows on the number tiles tell you which way to go.</p>
      <p>Here is a real first guess, <i>The Dark Knight</i>, on the 20 November puzzle:</p>
      <div class="fg-board">{example}</div>
      <p>Seven grey tiles sounds bad, but this guess narrowed things a lot. The answer is an earlier film, shorter than 152 minutes, earned less than $1 billion, has a three-word title, is rated PG-13 and is at least partly an action movie. That rules out most of the list in one move.</p>
    </section>

    <section class="list-item-text">
      <h2>What counts as close</h2>
      <p>Yellow is not a vague hint. Each tile has a fixed range, taken from the game's own rules:</p>
      <div class="fg-table-wrap"><table class="fg-table"><thead><tr><th>Tile</th><th>Yellow means</th><th>Notes</th></tr></thead><tbody>{table}</tbody></table></div>
      <p>So a yellow year with an up arrow means the answer came out 1 to 5 years after your guess. Your next guess should land inside that window, not just "a bit later".</p>
    </section>

    <section class="list-item-text">
      <h2>What the answers usually look like</h2>
      <p>We read the last {st['n']} daily answers straight from the game. A few patterns stand out:</p>
      <ul>
        <li><b>Mostly modern.</b> {st['share_since_2000']}% came out in 2000 or later. The middle year was {st['year_median']}, and half of all answers fell between {st['year_mid50']}.</li>
        <li><b>About two hours.</b> The middle runtime was {st['runtime_median']} minutes, and half ran between {st['runtime_mid50']} minutes.</li>
        <li><b>Hits, not obscurities.</b> The most common box-office band was {st['box_top']} ({st['box_top_share']}% of answers). About half belong to a franchise.</li>
        <li><b>Mostly American.</b> {st['usa_share']}% list the USA as their country, with the UK a distant second.</li>
        <li><b>Big studios.</b> The most frequent were {st['studios']}.</li>
      </ul>
    </section>

    <section class="list-item-text">
      <h2>The best first guess</h2>
      <p>A good opener sits in the middle of all those ranges, so it lights up as many yellow and green tiles as possible. We scored every one of Flickle's 7,600 films against the last {st['n']} answers. The top openers were <b>San Andreas</b> (2015), <b>Ocean's Eight</b> (2018), <b>Jack Reacher: Never Go Back</b> (2016) and <b>The Suicide Squad</b> (2021).</p>
      <p>The difference is large. <i>San Andreas</i> landed within 10 minutes of the answer's runtime 53 times in 180 puzzles. <i>Titanic</i>, at 194 minutes, managed it 3 times. On box office, <i>San Andreas</i> was in or next to the right band 143 times, against 57 for <i>Titanic</i>. A famous film is not automatically a good first guess. A typical one is.</p>
    </section>

    <section class="list-item-text">
      <h2>Five habits that win more games</h2>
      <ol>
        <li><b>Split the range, don't creep.</b> If the year arrow says later and the tile is grey, the answer is at least 6 years on. Jump well past that rather than adding a year at a time.</li>
        <li><b>Use runtime and box office together.</b> They cut the list in different directions, and two yellows on those tiles often leave only a handful of films.</li>
        <li><b>Keep genres you've confirmed.</b> Once a genre is green, every later guess should share it.</li>
        <li><b>Change one thing at a time when you're close.</b> If year and runtime are green but the studio is grey, try the same era and length from a different studio.</li>
        <li><b>Count the title words.</b> It's the easiest tile to ignore and one of the most useful once the field is small.</li>
      </ol>
    </section>

    <section class="list-item-text">
      <h2>Stuck on yesterday's puzzle?</h2>
      <p>Every morning we post <a href="{root}posts/flickle/index.html">yesterday's Flickle answer</a> with three hints first, so you can still solve it in the archive before you look.</p>
    </section>
  </article>
{flickle_cta(placement="guide", big=True)}
"""
    return base_page(
        f"How to Win at Flickle: Clues Explained and the Best First Guess | {SITE['name']}",
        "What every Flickle tile means, exactly how close counts as close, and the best opening guess based on 180 real puzzles.",
        "/how-to-win-at-flickle/", body, root)


def render_flickle_hints_page(hints: dict, answer_slugs: dict) -> str:
    """Hints for the reader's own local day (Flickle picks the puzzle by the
    player's local date). The hints sit base64-encoded in the page so search
    snippets never show them; they open one at a time and the reader's
    progress is remembered for the day."""
    import base64
    root = "../"
    payload = {"dates": {d: v.get("hints", []) for d, v in (hints.get("dates") or {}).items()},
               "answers": answer_slugs}
    blob = base64.b64encode(json.dumps(payload, ensure_ascii=False).encode("utf-8")).decode("ascii")
    body = f"""  <section class="fh-box">
    <p class="fa-eyebrow">💡 Flickle hints · <span id="fh-date">today</span></p>
    <h1 class="fh-title">Today's Flickle hints</h1>
    <p class="fh-intro">Stuck on today's movie? Open one hint at a time. They start gentle and get stronger, and none of them names the film.</p>
    <ol class="fh-list" id="fh-list"><li class="fh-wait">Loading today's hints…</li></ol>
    <div class="fa-ctas">
      <a class="fa-play" {flickle_attrs("hints-page", "today")}>Play today's Flickle →</a>
    </div>
    <p class="fh-after" id="fh-after"></p>
    <p class="fa-guide"><a href="{root}flickle-answers/index.html">Past answers</a> · <a href="{root}how-to-win-at-flickle/index.html">How to win, and the best first guess</a></p>
  </section>
  <script type="application/json" id="fh-data">{blob}</script>
  <script>
  (function () {{
    var data = JSON.parse(decodeURIComponent(escape(atob(document.getElementById("fh-data").textContent.trim()))));
    function key(d) {{ return d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0"); }}
    var now = new Date(), today = key(now), y = new Date(now); y.setDate(y.getDate() - 1);
    var months = ["January","February","March","April","May","June","July","August","September","October","November","December"];
    document.getElementById("fh-date").textContent = months[now.getMonth()] + " " + now.getDate() + ", " + now.getFullYear();
    var hints = data.dates[today] || [], list = document.getElementById("fh-list"), store = "fh-open-" + today;
    var after = document.getElementById("fh-after"), ySlug = data.answers[key(y)];
    after.innerHTML = ySlug ? 'Want yesterday\\'s answer? <a href="{root}posts/' + ySlug + '/index.html">See it here</a>, with hints first.' : "";
    if (!hints.length) {{ list.innerHTML = '<li class="fh-wait">Today\\'s hints are on their way. Check back in a little while.</li>'; return; }}
    var open = 0; try {{ open = parseInt(localStorage.getItem(store) || "0", 10) || 0; }} catch (e) {{}}
    function draw() {{
      list.innerHTML = "";
      hints.forEach(function (h, i) {{
        var li = document.createElement("li");
        if (i < open) {{ li.className = "fh-open"; li.innerHTML = '<span class="fh-n">' + (i + 1) + '</span><span></span>'; li.lastChild.textContent = h; }}
        else {{
          var b = document.createElement("button"); b.type = "button"; b.className = "fh-btn";
          b.textContent = i === open ? (i === hints.length - 1 ? "Show the last hint (almost a giveaway)" : "Show hint " + (i + 1)) : "Hint " + (i + 1);
          b.disabled = i !== open;
          b.onclick = function () {{ open = i + 1; try {{ localStorage.setItem(store, open); }} catch (e) {{}}
            if (window.gtag) gtag("event", "flickle_hint", {{ hint: open }}); draw(); }};
          li.appendChild(b);
        }}
        list.appendChild(li);
      }});
    }}
    draw();
  }})();
  </script>
"""
    return base_page(
        f"Flickle Hints Today: Spoiler-Free Clues | {SITE['name']}",
        "Spoiler-free hints for today's Flickle, the daily movie guessing game. Open them one at a time, from gentle to almost a giveaway.",
        "/flickle-hints-today/", body, root)


MINIS_DIR = Path(__file__).parent / "content" / "minis"


def load_minis() -> dict:
    """content/minis/<date>.json, made with scripts/crossword.py."""
    out = {}
    for f in sorted(MINIS_DIR.glob("*.json")) if MINIS_DIR.exists() else []:
        try:
            m = json.loads(f.read_text())
            out[m["date"]] = {k: m[k] for k in ("grid", "across", "down")}
        except (OSError, ValueError, KeyError):
            continue
    return out


def render_mini_page(minis: dict) -> str:
    """The daily mini crossword. Every puzzle up to a week ahead sits in the
    page (base64, so search snippets don't show answers); assets/mini.js
    picks the one for the reader's own date, as Flickle does."""
    import base64
    root = "../"
    upto = (datetime.now() + timedelta(days=7)).strftime("%Y-%m-%d")
    keep = {d: m for d, m in minis.items() if d <= upto}
    blob = base64.b64encode(json.dumps({"puzzles": keep}, ensure_ascii=False).encode("utf-8")).decode("ascii")
    body = f"""  <section class="mini" id="mini-game">
    <div class="mini-head">
      <h1 class="mini-title">🧩 The Mini</h1>
      <span class="mini-meta"><span id="mini-date">Today</span> · <span class="mini-time" id="mini-time">0:00</span></span>
    </div>
    <div class="mini-play">
      <div class="mini-main">
        <div class="mini-clue-bar" id="mini-clue-bar">
          <button type="button" class="mini-arrow" id="mini-prev" aria-label="Previous clue">‹</button>
          <span class="mini-clue-n"></span>
          <span class="mini-clue-text" id="mini-clue-text"></span>
          <button type="button" class="mini-arrow" id="mini-next" aria-label="Next clue">›</button>
        </div>
        <div class="mini-board"></div>
        <p class="mini-msg" id="mini-msg" aria-live="polite"></p>
        <div class="mini-done" id="mini-done" hidden>
          <p class="mini-done-title" id="mini-done-title"></p>
          <p class="mini-done-streak" id="mini-done-streak"></p>
          <div class="mini-done-ctas">
            <button type="button" class="mini-share" id="mini-share">Share my time</button>
            <a class="mini-flickle" {flickle_attrs("mini-done", "after-mini")}>Next: today's {esc(SITE['flickle_name'])} →</a>
          </div>
          <p class="mini-tomorrow">A new mini comes out every day at midnight.</p>
        </div>
        <div class="mini-kb" id="mini-kb" aria-label="Keyboard"></div>
        <div class="mini-tools">
          <button type="button" id="mini-check">Check</button>
          <button type="button" id="mini-reveal">Reveal</button>
        </div>
      </div>
      <div class="mini-lists">
        <div><h2>Across</h2><ol id="mini-list-across"></ol></div>
        <div><h2>Down</h2><ol id="mini-list-down"></ol></div>
      </div>
    </div>
    <details class="mini-more">
      <summary>Past minis</summary>
      <ol class="mini-archive" id="mini-archive"></ol>
    </details>
    <p class="mini-about">A 5×5 crossword with movie clues, new every day. Tap a square, tap again to switch between across and down.</p>
  </section>
  <script type="application/json" id="mini-data">{blob}</script>
  <script src="{root}assets/mini.js?v={ASSET_VERSION}"></script>
"""
    return base_page(
        f"The Mini: A Daily 5x5 Movie Crossword | {SITE['name']}",
        "A quick daily crossword with movie clues. Five by five, a minute or two, new every day at midnight.",
        "/mini/", body, root)


def render_flickle_archive_page(archive: dict, answer_slugs: dict) -> str:
    root = "../"
    rows = []
    for d in sorted(archive, reverse=True):
        a = archive[d]
        try:
            dt = datetime.strptime(d, "%Y-%m-%d")
            nice = f"{dt:%a} {dt:%b} {dt.day}"
        except ValueError:
            nice = d
        cast = " and ".join((a.get("cast") or [])[:2])
        extra = ". ".join(x for x in [f"Directed by {a['director']}" if a.get("director") else "", f"Starring {cast}" if cast else ""] if x)
        story = (f'<a class="fx-story" href="{root}posts/{esc(answer_slugs[d])}/index.html">The story behind it</a>'
                 if d in answer_slugs else "")
        rows.append(f"""    <li class="fx-row">
      <span class="fx-date">{esc(nice)}</span>
      <details class="fx-ans"><summary>Show answer</summary><p><b>{esc(a.get("title", ""))}</b> ({esc(str(a.get("year") or ""))}). {esc(extra)}.</p></details>
      <span class="fx-links"><a {flickle_attrs("answers-archive", "replay", {"mode": "archive", "date": d})}>Replay</a>{story}</span>
    </li>""")
    body = f"""  <section class="hero">
    <h1>🟩 Past Flickle answers</h1>
    <p>The answers to the last {len(rows)} daily Flickle puzzles. Each one stays hidden until you tap it, so you can replay any day first. Stuck on today's? Try <a href="{root}flickle-hints-today/index.html">today's hints</a>.</p>
  </section>
  <ol class="fx-list">
{chr(10).join(rows)}
  </ol>
{flickle_cta(placement="answers-archive", big=True)}"""
    return base_page(
        f"Past Flickle Answers: The Last 30 Days | {SITE['name']}",
        "Every recent Flickle answer, hidden until you tap it, with a link to replay each puzzle.",
        "/flickle-answers/", body, root)


def render_series_index(posts) -> str:
    root = "../"
    cards = []
    for slug, name, desc, _ in SERIES:
        n = sum(1 for p in posts if post_series(p) and post_series(p)[0] == slug)
        cards.append(f"""    <a class="series-card" href="{root}series/{slug}/index.html">
      <b>{esc(name)}</b><span>{esc(desc)}</span><em>{n} post{"s" if n != 1 else ""} →</em>
    </a>""")
    body = f"""  <section class="hero">
    <h1>📚 Series</h1>
    <p>Our regular columns and collections. Pick one and keep reading.</p>
  </section>
  <div class="series-grid">
{chr(10).join(cards)}
  </div>"""
    return base_page(f"Series | {SITE['name']}", "The Clapperboard's regular columns and collections.", "/series/", body, root)


def render_series_page(series, posts) -> str:
    root = "../../"
    slug, name, desc, _ = series
    grid = post_grid_html(posts, root) if posts else ""
    empty = "" if posts else '  <p class="series-empty">The first one is on its way.</p>'
    body = f"""  <nav class="breadcrumb"><a href="{root}series/index.html">← All Series</a></nav>
  <section class="hero">
    <h1>{esc(name)}</h1>
    <p>{esc(desc)}</p>
  </section>
{empty}
    <div class="post-grid">
{grid}
    </div>"""
    return base_page(f"{name.split(' ', 1)[-1]} | {SITE['name']}", desc, f"/series/{slug}/", body, root)


def render_list_item(item, root: str) -> str:
    """A normal numbered listicle item, supporting one or more side-by-side images.

    Layout note: the number + heading + body text sit in a narrower centered
    column (.list-item-text), while the image(s) run the full width of the
    item — that width contrast is what gives the images visual weight and
    keeps the reading column from feeling packed edge-to-edge."""
    images = item.get("images")
    if not images:
        # Back-compat: a single "image"/"image_alt" pair is still accepted.
        images = [{"url": item["image"], "caption": item.get("image_alt", "")}] if item.get("image") else []

    # A single image displays at its own natural size (no cropping, no
    # letterbox box needed since there's nothing to visually balance it
    # against). Two or more images get wrapped in equal-size, letterboxed
    # boxes — see the .img-box comment in style.css for why.
    multi = len(images) > 1

    def render_figure(img):
        if multi:
            body = f'<div class="img-box"><img src="{esc(img["url"])}" alt="{esc(img.get("caption", ""))}" loading="lazy"></div>'
        else:
            body = f'<img src="{esc(img["url"])}" alt="{esc(img.get("caption", ""))}" loading="lazy">'
        caption = f'<figcaption>{esc(img["caption"])}</figcaption>' if img.get("caption") else ""
        return f"<figure>{body}{caption}</figure>"

    figures = "".join(render_figure(img) for img in images)
    images_html = f'<div class="list-item-images">{figures}</div>' if figures else ""
    trailer = youtube_embed(item.get("trailer_key", ""))

    return f"""  <div class="list-item">
    <div class="list-item-text">
      <span class="list-item-number">{item['number']}</span>
      <h2>{esc(item['heading'])}</h2>
    </div>
    {images_html}
{trailer}
    <div class="list-item-text">
      <p>{esc(item['text'])}</p>
    </div>
  </div>
"""


def youtube_embed(key: str) -> str:
    """A responsive, lazy-loaded YouTube embed. Uses the -nocookie domain
    (no tracking cookies set until the viewer actually presses play) and
    loading="lazy" so it doesn't fetch anything while the <details> reveal
    it lives in is still closed."""
    if not key:
        return ""
    return (
        '<div class="video-embed">'
        f'<iframe src="https://www.youtube-nocookie.com/embed/{esc(key)}" '
        'title="YouTube trailer" loading="lazy" frameborder="0" '
        'allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture" '
        'allowfullscreen></iframe></div>'
    )


def trailer_primary_embed(t: dict) -> str:
    """The single newest trailer/teaser scripts/update_trailers.py found
    for this movie — shown flush at the top of the page exactly like
    before. Any others (see trailer_extra_videos_html) are handled
    separately further down the page rather than stacked here, so a
    heavily-marketed movie with several videos on file doesn't turn into a
    wall of embeds before the title and overview even show up."""
    videos = t.get("videos") or []
    return youtube_embed(videos[0]["key"]) if videos else ""


def trailer_extra_videos_html(t: dict) -> str:
    """Big releases regularly rack up a teaser plus one or more full
    trailers over time — rather than picking just one and losing the rest,
    anything beyond the primary trailer at the top of the page (see
    trailer_primary_embed) gets listed here, each labeled with TMDB's own
    name for that video (e.g. "Official Trailer" vs "Teaser Trailer") so
    it's clear which is which. Renders to nothing for the common
    single-trailer case."""
    videos = (t.get("videos") or [])[1:]
    if not videos:
        return ""
    blocks = "".join(
        f'<div class="trailer-video-block"><p class="trailer-video-label">{esc(v.get("name") or v.get("type") or "Trailer")}</p>{youtube_embed(v["key"])}</div>'
        for v in videos
    )
    return f'<div class="trailer-extra-videos"><p class="trailer-extra-heading">More trailers for this movie</p>{blocks}</div>'


def trailer_card(t: dict, root: str) -> str:
    """A compact card for the homepage's horizontal-scrolling trailer shelf.
    Links straight to that movie's own trailer page (each trailer gets one —
    see render_trailer_page) rather than to YouTube directly, so playing it
    still counts as an on-site pageview and keeps the visitor a click away
    from the rest of the site."""
    image = t.get("backdrop") or t.get("poster", "")
    slug = slugify(t["title"])
    return f"""    <a class="trailer-card" href="{root}trailers/{slug}/index.html">
      <div class="trailer-card-image">
        <img src="{esc(image)}" alt="{esc(t['title'])}" loading="lazy">
        <span class="trailer-card-play">▶</span>
      </div>
      <p class="trailer-card-title">{esc(t['title'])}</p>
      <div class="trailer-card-date">{theater_status_pill(t.get('release_date'), t.get('theatrical', True))}</div>
    </a>
"""


def trailer_index_card(t: dict, root: str) -> str:
    """A card on the /trailers/ listing page. Shares the same card "pop"
    hover (lift + shadow + image zoom) as .post-card so it still feels like
    part of the same site, but is deliberately its own look rather than a
    reused post card: a widescreen 16:9 thumbnail (actual video framing,
    not a 4:3 photo crop), a persistent play badge so it reads as "video"
    at a glance even before hovering, and a mono/uppercase date styled
    after the clapperboard-slate look used in the hero/category nav —
    instead of the gold category pill every post card gets — so a page
    full of trailers doesn't look like it could be mistaken for a page of
    articles."""
    image = t.get("backdrop") or t.get("poster", "")
    slug = slugify(t["title"])
    return f"""    <a class="trailer-index-card" href="{root}trailers/{slug}/index.html">
      <div class="trailer-index-image">
        <img src="{esc(image)}" alt="{esc(t['title'])}" loading="lazy">
        <span class="trailer-index-play">▶</span>
      </div>
      <div class="trailer-index-body">
        <div class="trailer-index-date">{theater_status_pill(t.get('release_date'), t.get('theatrical', True))}</div>
        <p class="trailer-index-title">{esc(t['title'])}</p>
      </div>
    </a>
"""


def render_trailers_page(trailers: list) -> str:
    """The /trailers/ index — a browsable grid of cards (reusing
    .post-grid/.post-card, identical to /posts/), each linking out to that
    movie's own dedicated page where the trailer actually plays. Watching a
    trailer is a separate click/pageview from browsing the list, same as
    reading a post is separate from browsing the post grid.

    "In Theaters Now" and "Coming Soon" represent genuinely different
    visitor intent (what can I watch tonight vs. what should I be excited
    about later) rather than just two orderings of the same list, so this
    is a real filter — not a resort like Newest/Trending — with "All"
    (today's full popularity-ranked mix, unchanged) as the default so
    nobody's existing experience of this page changes unless they
    deliberately pick a narrower tab.

    Released movies are split further into theatrical vs. streaming-only
    (see the `theatrical` field resolved in update_trailers.py) — a movie
    that only ever premiered on a streaming service was never something a
    visitor could "go watch tonight" in the theatrical sense the "In
    Theaters Now" tab promises, so it gets its own honest tab instead of
    just diluting that one with off-topic, often lower-profile titles."""
    root = "../"
    released = [t for t in trailers if not is_upcoming(t.get("release_date", ""))]
    upcoming = [t for t in trailers if is_upcoming(t.get("release_date", ""))]
    theaters = [t for t in released if t.get("theatrical", True)]
    streaming = [t for t in released if not t.get("theatrical", True)]

    def grid(items, empty_message):
        if not items:
            return f'    <p class="trailer-empty">{esc(empty_message)}</p>\n'
        cards = "".join(trailer_index_card(t, root) for t in items)
        return f'    <div class="post-grid">\n{cards}    </div>\n'

    toggle_html = view_toggle("trailers", [
        ("all", "All", grid(trailers, "No trailers on file right now — check back soon.")),
        ("now", "🎬 In Theaters Now", grid(theaters, "Nothing currently in theaters on file right now.")),
        ("streaming", "📺 Streaming Now", grid(streaming, "Nothing streaming-only on file right now.")),
        ("soon", "🍿 Coming Soon", grid(upcoming, "Nothing upcoming on file right now — check back soon.")),
    ])

    body = f"""  <section class="hero">
    <h1>🎥 Latest Movie Trailers</h1>
    <p>The newest trailers for the movies everyone's about to be talking about — check back often, this shelf keeps growing.</p>
  </section>

{toggle_html}
{flickle_cta(placement="trailers")}
"""
    return base_page(
        f"Latest Movie Trailers | {SITE['name']}",
        "The newest trailers for the most-anticipated upcoming movies, all in one place.",
        "/trailers/",
        body,
        root,
    )


def render_trailer_page(t: dict) -> str:
    """A trailer's own dedicated page — one per movie, same URL depth as a
    regular post page (docs/trailers/<slug>/index.html). Reactions and
    share both reuse the exact same components/JS as regular posts (see
    reaction_strip/share_row), keyed to this specific trailer so reacting
    or sharing here is independent of every other trailer's page."""
    root = "../../"
    slug = slugify(t["title"])
    canonical_path = f"/trailers/{slug}/"
    react_slug = f"trailer-{t['id']}"
    share_text = f"🎬 The trailer for \"{t['title']}\" just dropped — watch it:"
    body = f"""  <nav class="breadcrumb"><a href="{root}trailers/index.html">← All Trailers</a></nav>

  <div class="trailer-page-card">
    {trailer_primary_embed(t)}
    <div class="trailer-page-body">
      <div class="trailer-page-date">{theater_status_pill(t.get('release_date'), t.get('theatrical', True))}</div>
      <h1 class="trailer-page-title">{esc(t['title'])}</h1>
      <p class="trailer-page-overview">{esc(t.get('overview', ''))}</p>
{trailer_extra_videos_html(t)}
{share_row(canonical_path, t['title'], label="Share this trailer", share_text=share_text)}
{reaction_strip(react_slug, prompt="React to this trailer")}
    </div>
  </div>

{flickle_cta("Just watched the trailer? See if you can guess today's mystery movie in 10 tries.", big=True, placement="trailer-page")}
"""
    return base_page(
        f"{t['title']} Trailer | {SITE['name']}",
        (t.get("overview") or f"Watch the trailer for {t['title']}.")[:160],
        canonical_path,
        body,
        root,
        image=t.get("backdrop") or t.get("poster", ""),
    )


def clue_choices_html(item, choices) -> str:
    if not choices:
        return ""
    answer = bare_title(item["reveal_title"])
    mark = ' data-correct="true"'
    btns = "".join(
        f'      <button type="button" class="clue-choice"{mark if c == answer else ""}>{esc(c)}</button>\n'
        for c in choices
    )
    return f"""    <div class="clue-choices">
{btns}    </div>
    <p class="clue-status" aria-live="polite"></p>
"""


def clue_choices_for(item, all_titles: list, slug: str) -> list:
    """The right title plus three others from the same game, in an order
    fixed per item (seeded), so rebuilds don't reshuffle every page."""
    answer = bare_title(item["reveal_title"])
    others = sorted({t for t in all_titles if t and t.lower() != answer.lower()})
    if len(others) < 2:
        return []
    rng = random.Random(f"{slug}-{item['number']}")
    picks = rng.sample(others, k=min(3, len(others))) + [answer]
    rng.shuffle(picks)
    return picks


def render_emoji_item(item, root: str, slug: str, post_title: str, choices=None) -> str:
    """A guess-the-movie emoji clue with a native <details> reveal.

    The share row inside the reveal only ever becomes visible once that
    reveal is actually opened (same principle as a quiz result's share
    row only appearing after the quiz is done) — and its copy never
    spoils the answer, just re-poses the same emoji clue as a challenge,
    so whoever it's shared to is enticed to click and try it rather than
    just being told the answer secondhand. Deep-links to this specific
    clue's own anchor on the page rather than just the post's URL."""
    trailer = youtube_embed(item.get("trailer_key", ""))
    anchor_path = f"/posts/{slug}/#item-{item['number']}"
    share_text = f"Can you guess this movie from just the emoji? {item['emoji']} I got it. Bet you can't:"
    return f"""  <div class="list-item clue-item" id="item-{item['number']}">
    <div class="list-item-text">
      <span class="list-item-number">{item['number']}</span>
    </div>
    <div class="emoji-clue">{item['emoji']}</div>
{clue_choices_html(item, choices)}    <details class="reveal" data-item="{item['number']}">
      <summary>{"Not sure? Show the answer" if choices else "Reveal the answer"}</summary>
      <div class="reveal-body">
        <img src="{esc(item['reveal_image'])}" alt="{esc(item['reveal_title'])}" loading="lazy">
        <div>
          <p class="reveal-eyebrow">Answer</p>
          <p class="reveal-title">{esc(item['reveal_title'])}</p>
          <p class="reveal-quote">&ldquo;{esc(item['reveal_text'])}&rdquo;</p>
        </div>
      </div>
{share_row(anchor_path, post_title, label="Challenge a friend", share_text=share_text)}
{trailer}
    </details>
  </div>
"""


def render_pick_item(item, slug: str, post_title: str) -> str:
    """Higher-or-lower and odd-one-out rounds. The options and the right
    answer are written into the post, in the post's own order (no
    shuffle: for higher-or-lower the pair order is part of the puzzle).
    Uses the same .clue-item / .clue-choice / details.reveal markup as the
    emoji and quote games, so scoring, the score card and the next-game
    link all come for free from script.js."""
    kind = item["pick"]
    answer = item["answer"]
    opts = item["options"]
    mark = ' data-correct="true"'
    btns = []
    for o in opts:
        img = f'<img src="{esc(o["image"])}" alt="" loading="lazy">' if o.get("image") else ""
        btns.append(f'      <button type="button" class="clue-choice pick-choice{" pick-has-img" if img else ""}"{mark if o["title"] == answer else ""}>{img}<span>{esc(o["title"])}</span></button>\n')
    cls = "pick-choices pick-two" if len(opts) == 2 else "pick-choices"
    reveal_img = item.get("reveal_image") or next((o.get("image") for o in opts if o["title"] == answer), "")
    img_html = f'<img src="{esc(reveal_img)}" alt="{esc(answer)}" loading="lazy">' if reveal_img else ""
    anchor_path = f"/posts/{slug}/#item-{item['number']}"
    share_text = f'{item["question"]} I got it. Bet you can\'t:'
    return f"""  <div class="list-item clue-item pick-item pick-{esc(kind)}" id="item-{item['number']}">
    <div class="list-item-text">
      <span class="list-item-number">{item['number']}</span>
    </div>
    <p class="pick-question">{esc(item["question"])}</p>
    <div class="{cls}">
{"".join(btns)}    </div>
    <p class="clue-status" aria-live="polite"></p>
    <details class="reveal" data-item="{item['number']}">
      <summary>Not sure? Show the answer</summary>
      <div class="reveal-body">
        {img_html}
        <div>
          <p class="reveal-eyebrow">Answer</p>
          <p class="reveal-title">{esc(answer)}</p>
          <p class="reveal-quote">{esc(item.get("reveal_text", ""))}</p>
        </div>
      </div>
{share_row(anchor_path, post_title, label="Challenge a friend", share_text=share_text)}
    </details>
  </div>
"""


def render_quote_item(item, root: str, slug: str, post_title: str, choices=None) -> str:
    """A guess-the-movie-from-its-quote item — same reveal mechanic (and
    same post-reveal share row, see render_emoji_item) as the emoji format,
    but sized/styled for sentence-length text instead of a few large emoji
    characters."""
    trailer = youtube_embed(item.get("trailer_key", ""))
    anchor_path = f"/posts/{slug}/#item-{item['number']}"
    share_text = f'Can you guess this movie from just one quote? "{item["quote"]}" I got it. Bet you can\'t:'
    return f"""  <div class="list-item clue-item" id="item-{item['number']}">
    <div class="list-item-text">
      <span class="list-item-number">{item['number']}</span>
    </div>
    <blockquote class="quote-clue">&ldquo;{esc(item['quote'])}&rdquo;</blockquote>
{clue_choices_html(item, choices)}    <details class="reveal" data-item="{item['number']}">
      <summary>{"Not sure? Show the answer" if choices else "Reveal the answer"}</summary>
      <div class="reveal-body">
        <img src="{esc(item['reveal_image'])}" alt="{esc(item['reveal_title'])}" loading="lazy">
        <div>
          <p class="reveal-eyebrow">Answer</p>
          <p class="reveal-title">{esc(item['reveal_title'])}</p>
        </div>
      </div>
{share_row(anchor_path, post_title, label="Challenge a friend", share_text=share_text)}
{trailer}
    </details>
  </div>
"""


def render_poster_guess(pg: dict, slug: str, root: str, post_title: str) -> str:
    """Zoomed-poster guessing game. The poster starts heavily zoomed in —
    a CSS custom property (--pg-zoom) driving `transform: scale()` on the
    plain poster image, not a separately-cropped asset — alongside up to
    four multiple-choice title buttons. A wrong pick (script.js) disables
    that button and zooms the poster out one notch, so the puzzle is
    always eventually solvable (choices only ever shrink) rather than
    able to genuinely stump anyone forever. Score is simply how many
    wrong picks it took.

    Originally this also chained straight into a guess-the-year slider
    per movie, but that got split out into its own standalone format (see
    render_year_guess() below) — bundling both into one round added a
    second interaction after the win that not everyone wants, muddied a
    single clean "solved in N tries" score into two different kinds of
    stats, and made for a wordier social pitch than "guess the movie from
    a zoomed poster" on its own.

    Wrong-answer choices are drawn from the OTHER movies already in this
    same post rather than needing any extra API or LLM call — they're
    already thematically related (same post, usually same era/franchise/
    actor), so this is both free to generate and coherent to play. Below
    2 movies in the post this quietly renders with fewer/no choices
    rather than failing to build."""
    movies = pg["movies"]
    total = len(movies)

    blocks = []
    for i, m in enumerate(movies):
        n = i + 1
        others = [o["title"] for j, o in enumerate(movies) if j != i]
        decoys = random.sample(others, k=min(3, len(others)))
        choices = decoys + [m["title"]]
        random.shuffle(choices)
        choice_parts = []
        for c in choices:
            correct_attr = ' data-correct="true"' if c == m["title"] else ""
            choice_parts.append(f'        <button type="button" class="poster-guess-choice"{correct_attr}>{esc(c)}</button>\n')
        choices_html = "".join(choice_parts)
        blocks.append(f'''  <div class="list-item poster-guess-item" id="pg-item-{n}" data-title="{esc(m["title"])}">
    <div class="list-item-text">
      <span class="list-item-number">{n}</span>
    </div>
    <div class="poster-guess-frame">
      <img src="{esc(m["poster"])}" alt="Mystery movie poster" loading="lazy" class="poster-guess-img" style="--pg-zoom: 4.5">
    </div>
    <p class="poster-guess-status" aria-live="polite"></p>
    <div class="poster-guess-choices">
{choices_html}    </div>
  </div>
''')

    intro = f'<p class="quiz-intro">{esc(pg["intro"])}</p>' if pg.get("intro") else ""

    score_share = share_row(
        f"/posts/{slug}/", post_title,
        label="Share your score",
        share_text=f"I just played The Clapperboard's zoomed-poster movie game 🎬",
        row_id="poster-guess-share",
    )

    return f"""  <div class="poster-guess" data-poster-guess="{esc(slug)}">
    {intro}
{"".join(blocks)}    <div class="game-complete" id="game-complete" hidden>
      <p class="game-complete-text">🎬 You cleared all {total}!</p>
      <p class="game-complete-sub" id="poster-guess-summary"></p>
      <a class="game-complete-flickle" {flickle_attrs("game-finish", "poster")}>Ready for a harder one? Play today's Flickle →</a>
{score_share}    </div>
  </div>
"""


def render_year_guess(yg: dict, slug: str, root: str, post_title: str) -> str:
    """Guess-the-release-year mini-game. Standalone sibling to
    render_poster_guess() above (see that function's docstring for why
    they were split apart rather than chained into one round) — this
    format shows the FULL poster/still plus the movie's title (there's
    nothing to identify here, the challenge is purely "how well do you
    know movie chronology") and a single year-guess slider, scored by how
    far off the guess lands rather than flat right/wrong — the same
    spirit as GeoGuessr's distance scoring.

    The slider's range is the exact same wide span on every single round
    (1960 through the current year) — deliberately NOT narrowed anywhere
    near any particular movie's real year, which would just leak the
    answer by making the slider itself a hint."""
    movies = yg["movies"]
    total = len(movies)
    current_year = datetime.now().year
    slider_min = 1960
    mid_year = (slider_min + current_year) // 2

    blocks = []
    for i, m in enumerate(movies):
        n = i + 1
        blocks.append(f'''  <div class="list-item year-guess-item" id="yg-item-{n}" data-year="{m["year"]}">
    <div class="list-item-text">
      <span class="list-item-number">{n}</span>
    </div>
    <div class="year-guess-frame">
      <img src="{esc(m["image"])}" alt="{esc(m["title"])}" loading="lazy">
    </div>
    <p class="year-guess-title">{esc(m["title"])}</p>
    <div class="year-guess-controls">
      <input type="range" class="year-guess-slider" min="{slider_min}" max="{current_year}" value="{mid_year}" step="1">
      <output class="year-guess-output">{mid_year}</output>
    </div>
    <button type="button" class="year-guess-lock">Lock in guess</button>
    <p class="year-guess-result" aria-live="polite" hidden></p>
  </div>
''')

    intro = f'<p class="quiz-intro">{esc(yg["intro"])}</p>' if yg.get("intro") else ""

    score_share = share_row(
        f"/posts/{slug}/", post_title,
        label="Share your score",
        share_text=f"I just guessed movie release years on The Clapperboard 🗓️",
        row_id="year-guess-share",
    )

    return f"""  <div class="year-guess" data-year-guess="{esc(slug)}">
    {intro}
{"".join(blocks)}    <div class="game-complete" id="game-complete" hidden>
      <p class="game-complete-text">🗓️ You guessed all {total}!</p>
      <p class="game-complete-sub" id="year-guess-summary"></p>
      <a class="game-complete-flickle" {flickle_attrs("game-finish", "year")}>Ready for a harder one? Play today's Flickle →</a>
{score_share}    </div>
  </div>
"""


def render_quiz(quiz: dict, slug: str, root: str, quiz_title: str) -> str:
    """A self-scoring 'which character are you' personality quiz. Entirely
    client-side (see the quiz block in assets/script.js). Only one question
    is ever in the DOM's visible flow at a time — a progress bar tracks
    position, and picking an answer auto-advances to the next question —
    so the page never shows all the answer text for every question at once.
    After the last question, the checked-radio tally reveals the matching
    .quiz-result card. Nothing is sent anywhere — no backend, no accounts.

    Every question is expected to offer exactly one answer per possible
    result (see content schema), so however someone answers, the tally stays
    a fair, evenly-weighted count instead of favoring any one outcome.

    Each result card gets its own share row baked in at build time (all
    possible results are known upfront, so there's no need for any
    JS-side URL building) with share copy naming that specific result.
    Sharing links to that result's own dedicated page (see
    render_quiz_result_page) rather than the quiz post itself, so the
    social-media card that unfurls shows that specific character's photo
    instead of the quiz's generic cover image."""
    total = len(quiz["questions"])
    q_blocks = []
    for qi, q in enumerate(quiz["questions"], start=1):
        answers = "".join(
            f'''        <label class="quiz-answer">
          <input type="radio" name="q{qi}" value="{esc(a["result"])}">
          <span class="quiz-answer-badge">{chr(64 + ai)}</span>
          <span class="quiz-answer-text">{esc(a["text"])}</span>
        </label>
'''
            for ai, a in enumerate(q["answers"], start=1)
        )
        active = " active" if qi == 1 else ""
        q_blocks.append(f'''    <fieldset class="quiz-question{active}" data-q="{qi}">
      <legend>{esc(q["question"])}</legend>
      <div class="quiz-answers">
{answers}      </div>
    </fieldset>
''')

    results_html = "".join(f'''    <div class="quiz-result" data-result="{esc(r["key"])}" hidden>
      <img src="{esc(r["image"])}" alt="{esc(r["name"])}" loading="lazy">
      <div class="quiz-result-text">
        <p class="quiz-result-eyebrow">You Got</p>
        <h3 class="quiz-result-name">{esc(r["name"])}</h3>
        <p class="quiz-result-subtitle">{esc(r["subtitle"])}</p>
        <p class="quiz-result-desc">{esc(r["description"])}</p>
        <div class="quiz-result-actions">
{share_row(f"/posts/{slug}/result/{r['key']}/", quiz_title, label="Share your result", share_text=f'I got {r["name"]} on "{quiz_title}"! Take the quiz:')}          <button type="button" class="quiz-retake-btn">↻ Retake The Quiz</button>
        </div>
      </div>
    </div>
''' for r in quiz["results"])

    intro = f'<p class="quiz-intro">{esc(quiz["intro"])}</p>' if quiz.get("intro") else ""

    return f"""  <div class="quiz" data-quiz="{esc(slug)}">
    {intro}
    <div class="quiz-questions">
      <div class="quiz-progress-track"><div class="quiz-progress-fill" style="width: {100 / total:.1f}%"></div></div>
      <p class="quiz-progress-label">Question <span class="quiz-progress-current">1</span> of {total}</p>
{"".join(q_blocks)}    </div>
    <div class="quiz-results" hidden>
{results_html}    </div>
  </div>
"""


def render_quiz_result_page(slug: str, quiz_title: str, r: dict) -> str:
    """A tiny standalone landing page for one specific quiz result — the
    actual target of that result's "Share your result" button (see
    render_quiz above). Its whole reason to exist is the og:image: set to
    this exact result's own photo rather than the quiz's generic cover
    image, so sharing "I got Peter Parker" actually unfurls into a social
    card showing Peter Parker, not a generic quiz thumbnail — the single
    biggest lever for making a shared quiz result actually look enticing to
    click. Visitors who land here from a shared link see the result plus a
    clear, one-click way to go take the quiz themselves."""
    root = "../../../../"
    canonical_path = f"/posts/{slug}/result/{r['key']}/"
    share_text = f'I got {r["name"]} on "{quiz_title}"! Take the quiz:'
    quiz_href = f"{root}posts/{slug}/index.html"

    body = f"""  <nav class="breadcrumb"><a href="{quiz_href}">← Take &quot;{esc(quiz_title)}&quot;</a></nav>

  <div class="quiz-result quiz-result-standalone">
    <img src="{esc(r['image'])}" alt="{esc(r['name'])}" loading="lazy">
    <div class="quiz-result-text">
      <p class="quiz-result-eyebrow">They Got</p>
      <h1 class="quiz-result-name">{esc(r['name'])}</h1>
      <p class="quiz-result-subtitle">{esc(r['subtitle'])}</p>
      <p class="quiz-result-desc">{esc(r['description'])}</p>
      <div class="quiz-result-actions">
{share_row(canonical_path, quiz_title, label="Share this result", share_text=share_text)}
        <a class="quiz-retake-btn" href="{quiz_href}">Take the Quiz →</a>
      </div>
    </div>
  </div>

{flickle_cta("Your result's in. Now try today's mystery movie: 10 guesses to get it.", placement="quiz-result")}
"""
    return base_page(
        f"I got {r['name']}! | {quiz_title} | {SITE['name']}",
        r.get("description") or r.get("subtitle") or f'Take "{quiz_title}" to find out which result you get.',
        canonical_path,
        body,
        root,
        image=r.get("image", ""),
    )


def post_schema(p) -> str:
    data = {
        "@context": "https://schema.org",
        "@type": "Article",
        "headline": p.get("title"),
        "description": p.get("dek", ""),
        "datePublished": p.get("date"),
        "image": p.get("cover_image", ""),
        "author": {"@type": "Organization", "name": SITE["name"]},
    }
    return f'<script type="application/ld+json">{json.dumps(data)}</script>'


MIN_RELATED = 6  # "Keep Reading" always shows at least this many rich cards


_STOP = set("""the and for with that this from what your you are was were have has had just they them their about into than then when who whom which while been being over after before every these those those there here more most some very really still even ever never only also like movie movies film films actor actors actress star stars guess name emoji line lines character characters quiz facts fact behind scenes things thing people iconic classic classics real wild insane secret secrets made make making time times almost actually deep down bet cant can't don't didn't you'll you've won't isn't""".split())

ENGAGEMENT = {}  # set in main(); views per slug, used to break ties in related posts


def _keywords(p) -> set:
    words = re.findall(r"[a-z0-9']+", (p.get("title", "") + " " + p.get("dek", "")).lower())
    return {w for w in words if len(w) > 3 and w not in _STOP}


def _format(p) -> str:
    if p.get("quiz"):
        return "quiz"
    items = p.get("items") or [{}]
    if "pick" in items[0]:
        return items[0]["pick"]
    if "emoji" in items[0]:
        return "emoji"
    if "quote" in items[0]:
        return "quote"
    return "list"


def pick_related_posts(p, posts_by_slug: dict) -> list:
    """The post's own hand-picked `related` list, topped up to MIN_RELATED
    with the posts that share the most with it: words in the title/dek
    (names, franchises, directors), then category, then format. Ties go to
    posts readers actually open (ENGAGEMENT views). Previously the top-up
    was just the newest posts in the same category, so nearly every post
    showed the same six cards."""
    chosen_slugs = [
        r["slug"] for r in p.get("related", [])
        if r.get("slug") in posts_by_slug and r["slug"] != p["slug"]
    ]

    if len(chosen_slugs) < MIN_RELATED:
        already = set(chosen_slugs) | {p["slug"]}
        mine, my_fmt = _keywords(p), _format(p)

        def score(slug):
            q = posts_by_slug[slug]
            shared = len(mine & _keywords(q))
            views = ENGAGEMENT.get(slug, {}).get("views", 0)
            return (
                shared * 3
                + (2 if q.get("category") == p.get("category") else 0)
                + (1 if _format(q) == my_fmt else 0),
                views,
            )

        candidates = sorted((s for s in posts_by_slug if s not in already), key=score, reverse=True)
        chosen_slugs += candidates[: MIN_RELATED - len(chosen_slugs)]

    return [posts_by_slug[s] for s in chosen_slugs[:MIN_RELATED]]


def box_band(v) -> str:
    """Flickle's own box-office bands, so the answer box matches the tile."""
    if not v:
        return ""
    for cap, label in [(50e6, "Under $50M"), (150e6, "$50M to $150M"), (500e6, "$150M to $500M"), (1e9, "$500M to $1B")]:
        if v < cap:
            return label
    return "$1B+"


def flickle_answer_block(p) -> str:
    """Hints-then-answer box at the top of a "yesterday's Flickle answer"
    post. People arrive two ways: players who got stuck (they want a nudge
    before the answer) and players checking what they missed. So three
    hints open one at a time, then the answer with the clue values Flickle
    shows, then two ways back into Flickle: today's puzzle, or replaying
    this one in the archive."""
    a = p["flickle_answer"]
    try:
        d = datetime.strptime(a["date"], "%Y-%m-%d")
        nice = f"{d:%A}, {d:%B} {d.day}, {d.year}"
    except (KeyError, ValueError):
        nice = a.get("date", "")
    genres = ", ".join((a.get("genres") or [])[:3]) or "Film"
    year = a.get("year")
    decade = f"the {str(year)[:3]}0s" if year else "an unknown year"
    cast = a.get("cast") or []
    hint3 = " and ".join(cast[:2]) if cast else "a well-known cast"
    poster = a.get("poster") or ""
    poster_html = f'<img class="fa-poster" src="{esc(poster)}" alt="{esc(a.get("title", ""))} poster" loading="lazy">' if poster else ""
    rows = [("Year", year), ("Runtime", f"{a['runtime']} min" if a.get("runtime") else ""),
            ("Genre", genres), ("Director", a.get("director")), ("Studio", a.get("studio")),
            ("Box office", box_band(a.get("box_office"))), ("Country", a.get("country"))]
    table = "".join(f"<tr><th>{k}</th><td>{esc(str(v))}</td></tr>" for k, v in rows if v)
    return f"""  <section class="fa-box list-item-text">
    <p class="fa-eyebrow">🟩 Flickle answer · {esc(nice)}</p>
    <p class="fa-intro">Still working on this one in the archive? Open the hints one at a time.</p>
    <details class="fa-hint"><summary>Hint 1: genre and decade</summary><p>{esc(genres)}, released in {esc(decade)}.</p></details>
    <details class="fa-hint"><summary>Hint 2: the director</summary><p>Directed by {esc(a.get("director") or "a well-known director")}.</p></details>
    <details class="fa-hint"><summary>Hint 3: the stars</summary><p>Starring {esc(hint3)}.</p></details>
    <details class="fa-answer"><summary>Show the answer</summary>
      <div class="fa-reveal">{poster_html}
        <div>
          <p class="fa-title">{esc(a.get("title", ""))} ({esc(str(year or ""))})</p>
          <table class="fa-clues">{table}</table>
        </div>
      </div>
    </details>
    <div class="fa-ctas">
      <a class="fa-play" {flickle_attrs("answer-post", "today")}>Play today's Flickle →</a>
      <a class="fa-replay" {flickle_attrs("answer-post", "replay", {"mode": "archive", "date": a.get("date", "")})}>Replay this puzzle</a>
    </div>
    <p class="fa-guide">Stuck on today's? <a href="../../flickle-hints-today/index.html">Get today's hints</a> · <a href="../../flickle-answers/index.html">Past answers</a> · <a href="../../how-to-win-at-flickle/index.html">How to win</a></p>
  </section>
"""


def render_post_page(p, posts_by_slug: dict) -> str:
    root = "../../"
    canonical_path = f"/posts/{p['slug']}/"

    trivia_items = [item for item in p.get("items", []) if is_clue_item(item)]
    is_quiz = bool(p.get("quiz"))
    is_poster_guess = bool(p.get("poster_guess"))
    is_year_guess = bool(p.get("year_guess"))
    is_trivia = not is_quiz and not is_poster_guess and not is_year_guess and len(trivia_items) > 0
    is_game = is_quiz or is_trivia or is_poster_guess or is_year_guess

    items_html = []
    if p.get("quiz"):
        items_html.append(render_quiz(p["quiz"], p["slug"], root, p["title"]))
    elif p.get("poster_guess"):
        items_html.append(render_poster_guess(p["poster_guess"], p["slug"], root, p["title"]))
    elif p.get("year_guess"):
        items_html.append(render_year_guess(p["year_guess"], p["slug"], root, p["title"]))
    else:
        # Each item's "number" field is written by generate_post.py at
        # content-generation time (an LLM output, not something computed
        # here) — a numbered list that skips or repeats a number is a real,
        # visible bug that erodes trust the moment a reader notices it, and
        # it HAS happened (a 7-item post that jumped straight from "4" to
        # "6"). Renumbering sequentially at render time, right before
        # dispatch, makes that class of bug structurally impossible from
        # here on regardless of what the source JSON actually contains.
        clue_titles = [bare_title(it.get("reveal_title", "")) for it in p.get("items", []) if "emoji" in it or "quote" in it]
        if p.get("intro") and is_trivia:
            items_html.append(f'<p class="quiz-intro">{esc(p["intro"])}</p>')
        for idx, item in enumerate(p.get("items", []), start=1):
            item["number"] = idx
            if "emoji" in item:
                items_html.append(render_emoji_item(item, root, p["slug"], p["title"], clue_choices_for(item, clue_titles, p["slug"])))
            elif "quote" in item:
                items_html.append(render_quote_item(item, root, p["slug"], p["title"], clue_choices_for(item, clue_titles, p["slug"])))
            elif "pick" in item:
                items_html.append(render_pick_item(item, p["slug"], p["title"]))
            else:
                items_html.append(render_list_item(item, root))

    # A visitor arriving from a social link already knows this is a game —
    # the top CTA (a full "Play Flickle" promo card) used to sit between the
    # cover image and the first clue/question, meaning the actual payoff
    # they clicked for was pushed below an ad-like banner. Skipped here for
    # any game post (quiz or trivia); the bottom CTA ("now go prove it")
    # still runs after the game either way, so nothing is actually lost —
    # it was previously just duplicated in the one spot doing the most harm.
    top_cta = "" if (is_game or p.get("flickle_answer")) else flickle_cta(placement="post-inline", category=p.get("category", ""), key=p["slug"])
    answer_html = flickle_answer_block(p) if p.get("flickle_answer") else ""

    # Trivia-format games (unlike the quiz, which already has its own
    # progress bar) are a flat list with nothing pulling a visitor from clue
    # 1 toward clue N — no sense that anything is "in progress" or worth
    # finishing. This adds a small running counter (updated client-side in
    # script.js's reveal listener, which already fires once per opened
    # <details>) and a one-time completion message once every clue in the
    # post has been opened. Quiz posts are excluded — they already have an
    # equivalent mechanic — and plain listicles have nothing to count.
    progress_html = ""
    complete_html = ""
    if is_trivia:
        total = len(trivia_items)
        progress_html = f"""  <div class="list-item-text">
    <div class="game-progress" id="game-progress" data-total="{total}">
      Score <span class="game-progress-score">0</span> &middot; <span class="game-progress-count">0</span> / {total} played
    </div>
  </div>
"""
        trivia_share = share_row(
            canonical_path, p["title"],
            label="Share your score",
            share_text=f"I just played \"{p['title']}\" on The Clapperboard 🎬",
            row_id="trivia-complete-share",
        )
        nxt = next_clue_game(p, posts_by_slug)
        next_html = f"""    <a class="game-next" href="{root}posts/{esc(nxt['slug'])}/index.html" data-next="{esc(nxt['slug'])}">
      <span class="game-next-eyebrow">Next game</span>
      <span class="game-next-title">{esc(nxt['title'])} →</span>
    </a>
""" if nxt else ""
        complete_html = f"""  <div class="game-complete clue-complete" id="game-complete" data-title="{esc(p['title'])}" hidden>
    <p class="game-complete-eyebrow">Final score</p>
    <p class="game-complete-score"><span id="clue-final-score">0</span>/{total}</p>
    <p class="game-complete-grid" id="clue-final-grid" aria-hidden="true"></p>
    <p class="game-complete-sub" id="clue-final-verdict"></p>
{trivia_share}{next_html}    <a class="game-complete-flickle" {flickle_attrs("game-finish", "trivia")}>Want a harder one? Play today's Flickle →</a>
  </div>
"""

    related_posts = pick_related_posts(p, posts_by_slug)
    related_html = ""
    if related_posts:
        cards = "".join(post_card(rp, root, compact=True) for rp in related_posts)
        related_html = f"""  <section>
    <h2 class="section-heading">Keep Reading</h2>
    <div class="post-grid related-grid">{cards}</div>
  </section>
"""

    sources_html = ""
    if p.get("sources"):
        items = "".join(
            f'<li><a href="{esc(s["url"])}" target="_blank" rel="noopener">{esc(s["title"])}</a></li>'
            for s in p["sources"]
        )
        sources_html = f"""  <section>
    <h2 class="section-heading section-heading-small">Sources</h2>
    <ul class="sources-list">{items}</ul>
  </section>
"""

    meta_line = f"""    <p class="post-meta">By {esc(SITE['name'])} Staff · {esc(pretty_date(p.get('date')))} · {read_minutes(p)} min read</p>
"""

    ser = post_series(p)
    ser_html = f' <a class="series-chip" href="{root}series/{ser[0]}/index.html">From the series: {esc(ser[1])} →</a>' if ser else ""
    # Tells script.js which game format this page is, so every game sends
    # the same game_start / game_finish events (GA reads them per format).
    game_fmt = ("poster" if is_poster_guess else "year" if is_year_guess else _format(p)) if is_game else ""
    game_meta = f'<span id="game-meta" data-format="{game_fmt}" hidden></span>' if is_game else ""
    body = f"""  {game_meta}<nav class="breadcrumb"><a href="{root}posts/index.html">← All Posts</a>{ser_html}</nav>

  <div class="post-header">
    <div class="list-item-text">
      {category_pill(p.get('category', ''))}{game_type_pill(p)}{opinion_pill() if p.get('opinion') else ''}
      <h1>{esc(p['title'])}</h1>
      <p class="post-dek">{esc(p.get('dek', ''))}</p>
{meta_line}
    </div>
    <div class="post-cover">{cover_html(p, page=True)}</div>
    <div class="list-item-text">
{share_row(canonical_path, p['title'])}
    </div>
  </div>

{answer_html}
{progress_html}
{"".join(items_html[:1])}
{top_cta}
{"".join(items_html[1:])}

{complete_html}

{flickle_cta(big=True, placement="post-end", category=p.get("category", ""), key=p["slug"] + "-end")}

{reaction_strip(p['slug'])}

  <div class="list-item-text post-bottom-share">
{share_row(canonical_path, p['title'], label="Enjoyed this? Share it")}
  </div>

  <div class="list-item-text">
{related_html}
{sources_html}
{flickle_sticky_bar(key=p["slug"])}
  </div>
"""
    return base_page(
        f"{p['title']} | {SITE['name']}",
        p.get("dek", ""),
        canonical_path,
        body,
        root,
        image=f"{SITE['url']}/{GAME_SHARE_IMAGE}" if is_clue_game(p) else p.get("cover_image", ""),
        schema=post_schema(p),
    )


# --------------------------------------------------------------------------
# Build
# --------------------------------------------------------------------------

def main():
    global HAS_TRAILERS

    posts = load_posts()
    if not posts:
        print("No posts found in content/posts/ — nothing to build.")
        return

    trailers = load_trailers()
    HAS_TRAILERS = bool(trailers)
    engagement = load_engagement()
    ENGAGEMENT.update(engagement)

    if OUT_DIR.exists():
        shutil.rmtree(OUT_DIR)
    OUT_DIR.mkdir(parents=True)

    shutil.copytree(ASSETS_DIR, OUT_DIR / "assets")
    write_mystery_movies(OUT_DIR)

    # docs/ is wiped and rebuilt from scratch on every run (including the
    # automated one that runs 3x/day), so GitHub Pages' custom-domain CNAME
    # file has to be re-written here every time too — otherwise the very
    # next automated rebuild would silently delete it and break the domain.
    domain = SITE["url"].replace("https://", "").replace("http://", "")
    (OUT_DIR / "CNAME").write_text(domain + "\n")

    (OUT_DIR / "index.html").write_text(render_home(posts, trailers, engagement))

    if trailers:
        trailers_dir = OUT_DIR / "trailers"
        trailers_dir.mkdir()
        (trailers_dir / "index.html").write_text(render_trailers_page(trailers))
        for t in trailers:
            t_dir = trailers_dir / slugify(t["title"])
            t_dir.mkdir(exist_ok=True)
            (t_dir / "index.html").write_text(render_trailer_page(t))

    posts_dir = OUT_DIR / "posts"
    posts_dir.mkdir()
    (posts_dir / "index.html").write_text(render_posts_index(posts, engagement))

    for category, slug in CATEGORY_SLUGS.items():
        cat_posts = [p for p in posts if p.get("category") == category]
        if not cat_posts and category != "Flickle":
            continue
        cat_dir = posts_dir / slug
        cat_dir.mkdir(exist_ok=True)
        (cat_dir / "index.html").write_text(render_posts_index(cat_posts, engagement, category=category))

    posts_by_slug = {p["slug"]: p for p in posts}
    for p in posts:
        page_dir = posts_dir / p["slug"]
        page_dir.mkdir(exist_ok=True)
        (page_dir / "index.html").write_text(render_post_page(p, posts_by_slug))

        if p.get("quiz"):
            results_dir = page_dir / "result"
            results_dir.mkdir(exist_ok=True)
            for r in p["quiz"]["results"]:
                r_dir = results_dir / r["key"]
                r_dir.mkdir(exist_ok=True)
                (r_dir / "index.html").write_text(render_quiz_result_page(p["slug"], p["title"], r))

    for old_slug, target in load_redirects().items():
        rdir = posts_dir / old_slug
        rdir.mkdir(exist_ok=True)
        (rdir / "index.html").write_text(redirect_page(target))

    guide_dir = OUT_DIR / "how-to-win-at-flickle"
    guide_dir.mkdir(exist_ok=True)
    (guide_dir / "index.html").write_text(render_flickle_guide())

    answer_slugs = {p["flickle_answer"]["date"]: p["slug"] for p in posts
                    if p.get("flickle_answer") and p["flickle_answer"].get("date")}
    hints = load_json_file(FLICKLE_HINTS_PATH, {})
    hdir = OUT_DIR / "flickle-hints-today"
    hdir.mkdir(exist_ok=True)
    (hdir / "index.html").write_text(render_flickle_hints_page(hints, answer_slugs))
    archive = load_json_file(FLICKLE_ARCHIVE_PATH, {})
    if archive:
        adir = OUT_DIR / "flickle-answers"
        adir.mkdir(exist_ok=True)
        (adir / "index.html").write_text(render_flickle_archive_page(archive, answer_slugs))

    minis = load_minis()
    if minis:
        mdir = OUT_DIR / "mini"
        mdir.mkdir(exist_ok=True)
        (mdir / "index.html").write_text(render_mini_page(minis))

    sdir = OUT_DIR / "series"
    sdir.mkdir(exist_ok=True)
    (sdir / "index.html").write_text(render_series_index(posts))
    for ser in SERIES:
        ser_posts = [p for p in posts if post_series(p) and post_series(p)[0] == ser[0]]
        (sdir / ser[0]).mkdir(exist_ok=True)
        (sdir / ser[0] / "index.html").write_text(render_series_page(ser, ser_posts))

    (OUT_DIR / ".nojekyll").write_text("")

    # lastmod = when a page's content really changed. Listing pages change
    # whenever a post is added, so they get the newest post's date; each post
    # gets its own publish date. (Stamping every URL with today's date on
    # every rebuild taught search engines to ignore lastmod entirely.)
    today = datetime.now().strftime("%Y-%m-%d")
    newest = max((p.get("date", "") for p in posts), default=today) or today
    dated = [("/", newest), ("/posts/", newest)]
    for category, slug in CATEGORY_SLUGS.items():
        cat_dates = [p.get("date", "") for p in posts if p.get("category") == category]
        dated.append((f"/posts/{slug}/", max(cat_dates, default=newest) or newest))
    dated += [(f"/posts/{p['slug']}/", p.get("updated") or p.get("date") or newest) for p in posts]
    dated.append(("/how-to-win-at-flickle/", "2026-12-16"))
    dated.append(("/flickle-hints-today/", today))
    if archive:
        dated.append(("/flickle-answers/", max(archive)))
    if minis:
        dated.append(("/mini/", today))
    dated.append(("/series/", newest))
    dated += [(f"/series/{ser[0]}/", newest) for ser in SERIES]
    if trailers:
        # Trailer pages are refreshed from TMDB on every run.
        dated.append(("/trailers/", today))
        dated += [(f"/trailers/{slugify(t['title'])}/", today) for t in trailers]
    sitemap_entries = "\n".join(
        f"  <url><loc>{SITE['url']}{u}</loc><lastmod>{d[:10]}</lastmod></url>" for u, d in dated
    )
    (OUT_DIR / "sitemap.xml").write_text(f"""<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
{sitemap_entries}
</urlset>
""")

    (OUT_DIR / "robots.txt").write_text(f"""User-agent: *
Allow: /

Sitemap: {SITE['url']}/sitemap.xml
""")

    print(f"Built {len(posts)} posts + homepage + index into {OUT_DIR}")
    print(f"Double-click {OUT_DIR / 'index.html'} to preview — no server needed.")


if __name__ == "__main__":
    main()
