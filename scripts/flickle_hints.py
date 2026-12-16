"""Write the data behind two Flickle pages, run in GitHub Actions before build_site.py:

content/flickle_hints.json   - spoiler-light hints for every puzzle date that has
                               started somewhere in the world (the page picks the
                               reader's own local date, like Flickle does). Never
                               the title.
content/flickle_archive.json - the answers for the last 30 puzzles that have ended
                               everywhere (for /flickle-answers/). Entries are kept,
                               so each run only works out the new ones.

Uses the same picker as scripts/flickle_answer.py (Flickle's own code). If
flickle.io can't be reached, both files are left as they are and the build
carries on.
"""
import json, sys, urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from flickle_answer import answer_for  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
HINTS_PATH = ROOT / "content" / "flickle_hints.json"
ARCHIVE_PATH = ROOT / "content" / "flickle_archive.json"
ARCHIVE_DAYS = 30


def box_band(v):
    if not v:
        return None
    m = v / 1e6
    if m < 50: return "under $50 million"
    if m < 150: return "$50 to $150 million"
    if m < 500: return "$150 to $500 million"
    if m < 1000: return "$500 million to $1 billion"
    return "over $1 billion"


def hints_for(a: dict) -> list:
    """Five hints, gentlest first. The last one is close to a giveaway."""
    year = a.get("year") or 0
    genres = ", ".join((a.get("genres") or [])[:2])
    h = [f"Released in the {year // 10 * 10}s" + (f". Genre: {genres}." if genres else ".")]
    made = []
    if a.get("country"): made.append(f"Made in {a['country']}")
    if a.get("studio"): made.append(f"by {a['studio']}")
    rt = a.get("runtime")
    second = " ".join(made)
    if rt:
        second = (second + ". " if second else "") + f"Runs {rt // 60}h {rt % 60:02d}m."
    h.append(second or "A studio film.")
    band = box_band(a.get("box_office"))
    franchise = "Part of a franchise." if a.get("franchise") else "Not part of a franchise."
    h.append((f"Box office: {band}. " if band else "") + franchise)
    if a.get("director"): h.append(f"Directed by {a['director']}.")
    cast = a.get("cast") or []
    if cast: h.append(f"Stars {cast[0]}" + (f" and {cast[1]}." if len(cast) > 1 else "."))
    words = len((a.get("title") or "").split())
    h.append(f"The title has {words} word{'s' if words != 1 else ''} and starts with “{(a.get('title') or '?')[0]}”.")
    return h


def main():
    if len(sys.argv) > 1:  # local testing: a saved copy of the page
        html = open(sys.argv[1], encoding="utf-8").read()
    else:
      try:
        req = urllib.request.Request("https://flickle.io/", headers={"User-Agent": "clapperboard-bot"})
        html = urllib.request.urlopen(req, timeout=60).read().decode("utf-8")
      except Exception as e:
        print(f"flickle_hints: could not load flickle.io ({e}); leaving data as is")
        return

    now = datetime.now(timezone.utc)
    today = now.date()

    # Hints: a date D is live somewhere from D-1 10:00 UTC (UTC+14) to D+1 12:00 UTC (UTC-12).
    hints = {}
    for off in (-1, 0, 1):
        d = today + timedelta(days=off)
        start = datetime(d.year, d.month, d.day, tzinfo=timezone.utc) - timedelta(hours=14)
        if now < start:
            continue
        key = d.isoformat()
        try:
            a = answer_for(key, html)
        except SystemExit as e:
            print(f"flickle_hints: {key}: {e}")
            continue
        hints[key] = {"hints": hints_for(a)}
    if hints:
        HINTS_PATH.write_text(json.dumps({"generated": now.isoformat(timespec="seconds"),
                                          "dates": hints}, indent=1, ensure_ascii=False) + "\n")

    # Archive: dates that have ended everywhere (D+1 12:00 UTC has passed).
    archive = json.loads(ARCHIVE_PATH.read_text()) if ARCHIVE_PATH.exists() else {}
    newest_ended = (now - timedelta(hours=12) - timedelta(days=1)).date()
    wanted = [(newest_ended - timedelta(days=i)).isoformat() for i in range(ARCHIVE_DAYS)]
    for key in wanted:
        if key in archive:
            continue
        try:
            a = answer_for(key, html)
        except SystemExit as e:
            print(f"flickle_hints: archive {key}: {e}")
            continue
        archive[key] = {k: a.get(k) for k in ("title", "year", "director", "cast", "genres", "runtime", "studio")}
        archive[key]["cast"] = (archive[key]["cast"] or [])[:2]
    archive = {k: archive[k] for k in sorted(archive, reverse=True)[:ARCHIVE_DAYS]}
    ARCHIVE_PATH.write_text(json.dumps(archive, indent=1, ensure_ascii=False) + "\n")
    print(f"flickle_hints: hints for {sorted(hints)}; archive has {len(archive)} days")


if __name__ == "__main__":
    main()
