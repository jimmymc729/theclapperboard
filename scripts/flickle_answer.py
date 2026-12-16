"""Work out the Flickle daily answer for a given date by running Flickle's
own picker code (taken from the live https://flickle.io page) in a small
JavaScript engine, with a stand-in browser and the clock set to that date.

Usage: python scripts/flickle_answer.py 2026-12-15 [--html path/to/index.html]
       python scripts/flickle_answer.py yesterday
Prints JSON: {"date", "title", "year", "director", "cast", "genres", "runtime", "studio",
       "box_office", "country", "franchise"}

Flickle uses each player's local date, so a day's puzzle is still live
somewhere until that date has ended in the last time zone (UTC-12). The
script refuses any date that hasn't fully ended everywhere, so a published
answer can never spoil a puzzle someone is still playing.

Checked against the real game: 2026-12-15 gave Stepmom (1998), which solved
that day's archive puzzle on the first guess. If Flickle's code changes so
the daily-answer line can't be found, it exits with an error instead of
guessing.
"""
import argparse, json, re, sys, urllib.request

STUBS = r"""
var __H = { get: function (t, k) {
    if (k === Symbol.toPrimitive) return function () { return ""; };
    if (k === "length") return 0;
    if (k === "then") return undefined;
    if (k in t) return t[k];
    return __P; },
  apply: function () { return __P; }, construct: function () { return __P; },
  set: function () { return true; } };
var __P = new Proxy(function () {}, __H);
var __FAKE_NOW = __FAKE_NOW_MS__;
var __RealDate = Date;
function FakeDate(a, b, c, d, e, f, g) {
  if (!(this instanceof FakeDate)) return new __RealDate(__FAKE_NOW).toString();
  var n = arguments.length;
  if (n === 0) return new __RealDate(__FAKE_NOW);
  if (n === 1) return new __RealDate(a);
  return new __RealDate(a, b, c === undefined ? 1 : c, d || 0, e || 0, f || 0, g || 0);
}
FakeDate.prototype = __RealDate.prototype;
FakeDate.now = function () { return __FAKE_NOW; };
FakeDate.UTC = __RealDate.UTC; FakeDate.parse = __RealDate.parse;
Date = FakeDate;
var localStorage = { getItem: function () { return null; }, setItem: function () {}, removeItem: function () {} };
var sessionStorage = localStorage;
var location = { search: "", href: "https://flickle.io/", hostname: "flickle.io", pathname: "/", origin: "https://flickle.io", protocol: "https:" };
function URLSearchParams() {} URLSearchParams.prototype.get = function () { return null; };
URLSearchParams.prototype.has = function () { return false; };
var document = __P, navigator = { userAgent: "", language: "en-US" }, screen = { width: 1280, height: 800 };
var window = globalThis; window.location = location; window.localStorage = localStorage;
window.matchMedia = function () { return { matches: false, addEventListener: function () {}, addListener: function () {} }; };
window.addEventListener = function () {}; window.innerWidth = 1280; window.innerHeight = 800;
var fetch = function () { return new Promise(function () {}); };
var setTimeout = function () { return 0; }, clearTimeout = function () {}, setInterval = function () { return 0; }, clearInterval = function () {};
var requestAnimationFrame = function () { return 0; };
var gtag = function () {}; var dataLayer = [];
var console = { log: function () {}, warn: function () {}, error: function () {}, info: function () {} };
var Image = function () { return __P; }; var IntersectionObserver = function () { return __P; };
var ResizeObserver = IntersectionObserver; var MutationObserver = IntersectionObserver;
var FLICKLE_FACTS = window.FLICKLE_FACTS || {};
"""

def main_script(html: str) -> str:
    blocks = re.findall(r"<script>(.*?)</script>", html, re.S)
    for b in blocks:
        if "function pickWeightedMovie" in b:
            return b
    sys.exit("Flickle page changed: could not find pickWeightedMovie")

NODE_RUNNER = r"""
const vm = require("vm"), fs = require("fs");
const src = JSON.parse(fs.readFileSync(0, "utf8"));
const ctx = vm.createContext({});
vm.runInContext(src.prelude, ctx);
try { vm.runInContext(src.code, ctx, { timeout: 120000 }); }
catch (e) { if (!String(e && e.message).includes("__FLICKLE_DONE__")) throw e; }
process.stdout.write(String(vm.runInContext("globalThis.__ANSWER", ctx)));
"""

def run_in_node(prelude: str, code: str) -> str:
    """Same as the quickjs path, in Node's vm (a fresh global like quickjs).
    Used where the quickjs wheel isn't available (e.g. Python 3.13)."""
    import shutil, subprocess
    node = shutil.which("node")
    if not node:
        sys.exit("Neither the quickjs package nor node is available to run Flickle's code")
    r = subprocess.run([node, "-e", NODE_RUNNER], input=json.dumps({"prelude": prelude, "code": code}),
                       capture_output=True, text=True, timeout=180)
    if r.returncode != 0 or not r.stdout.strip():
        sys.exit("node could not run Flickle's code: " + r.stderr[-800:])
    return r.stdout

def answer_for(date_key: str, html: str) -> dict:
    try:
        import quickjs
    except ImportError:
        quickjs = None
    y, m, d = map(int, date_key.split("-"))
    code = main_script(html)
    # The picker's name changes now and then (pickWeightedMovie, then pickDailyAnswer with a
    # schedule of locked answers in Dec 2026), so accept any function call here. Running the
    # page's own picker keeps scheduled answers right.
    marker = re.search(r"const answer = customMode \? customMovie : [A-Za-z_$][\w$]*\([^;]*\);", code)
    if not marker:
        sys.exit("Flickle page changed: could not find the daily answer line")
    capture = ('globalThis.__ANSWER = JSON.stringify({key: puzzleKey, mode: gameMode, movie: answer});'
               'throw new Error("__FLICKLE_DONE__");')
    code = code[:marker.end()] + capture + code[marker.end():]
    # noon local (the engine runs in this machine's time zone; noon keeps the date safe)
    prelude = f"var __Y={y},__M={m - 1},__D={d};" + STUBS.replace(
        "__FAKE_NOW_MS__", "new Date(__Y,__M,__D,12,0,0).getTime()")
    if quickjs is None:
        out = json.loads(run_in_node(prelude, code))
    else:
        ctx = quickjs.Context()
        ctx.set_memory_limit(1024 * 1024 * 1024)
        ctx.set_time_limit(120)
        ctx.eval(prelude)
        try:
            ctx.eval(code)
        except Exception as e:
            if "__FLICKLE_DONE__" not in str(e):
                raise
        out = json.loads(ctx.eval("globalThis.__ANSWER"))
    if out["key"] != date_key or out["mode"] != "daily":
        sys.exit(f"Unexpected puzzle key/mode: {out['key']} {out['mode']}")
    mv = out["movie"]
    return {"date": date_key, "title": mv.get("title"), "year": mv.get("year"),
            "director": mv.get("director"), "cast": mv.get("cast", [])[:5],
            "genres": mv.get("genres"), "runtime": mv.get("runtime"), "studio": mv.get("studio"),
            "box_office": mv.get("boxOffice"), "country": mv.get("country"),
            "franchise": mv.get("franchise") or None}

def resolve_date(text: str) -> str:
    from datetime import datetime, timedelta, timezone
    now = datetime.now(timezone.utc)
    if text == "yesterday":
        # "Yesterday" for the last time zone: the newest date that has ended everywhere.
        text = (now - timedelta(hours=12) - timedelta(days=1)).strftime("%Y-%m-%d")
    day = datetime.strptime(text, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    ended_everywhere = day + timedelta(days=1, hours=12)  # midnight at UTC-12
    if now < ended_everywhere:
        sys.exit(f"{text} is still being played somewhere (ends everywhere at "
                 f"{ended_everywhere:%Y-%m-%d %H:%M} UTC). Refusing to reveal it.")
    return text


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("date", help="YYYY-MM-DD or 'yesterday'")
    ap.add_argument("--html")
    a = ap.parse_args()
    a.date = resolve_date(a.date)
    if a.html:
        html = open(a.html, encoding="utf-8").read()
    else:
        req = urllib.request.Request("https://flickle.io/", headers={"User-Agent": "clapperboard-bot"})
        html = urllib.request.urlopen(req, timeout=60).read().decode("utf-8")
    print(json.dumps(answer_for(a.date, html), ensure_ascii=False))
