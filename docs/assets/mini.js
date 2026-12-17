/* The Clapperboard Mini: a daily 5x5 movie crossword.
   Puzzles come from #mini-data (base64 JSON written by build_site.py).
   The reader's own local date picks the puzzle, like Flickle. Progress,
   times and the streak live in localStorage. Phone first: an on-screen
   keyboard (no native keyboard popping over the grid), big tap targets. */
(function () {
  var el = document.getElementById("mini-data");
  if (!el) return;
  var DATA = JSON.parse(decodeURIComponent(escape(atob(el.textContent.trim()))));
  var MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  function key(d) { return d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0"); }
  function nice(iso) { var p = iso.split("-"); return MONTHS[+p[1] - 1] + " " + (+p[2]); }
  function store(k, v) { try { if (v === undefined) return JSON.parse(localStorage.getItem(k) || "null"); localStorage.setItem(k, JSON.stringify(v)); } catch (e) { return null; } }
  function ga(name, params) { if (window.gtag) gtag("event", name, params || {}); }

  var today = key(new Date());
  var dates = Object.keys(DATA.puzzles).filter(function (d) { return d <= today; }).sort();
  if (!dates.length) { document.getElementById("mini-game").innerHTML = '<p class="mini-wait">The first mini arrives soon. Check back tomorrow.</p>'; return; }
  var want = (location.search.match(/[?&]d=(\d{4}-\d{2}-\d{2})/) || [])[1];
  var date = want && dates.indexOf(want) >= 0 ? want : dates[dates.length - 1];
  var isToday = date === today;
  var P = DATA.puzzles[date];
  var N = 5;
  var grid = P.grid.map(function (r) { return r.split(""); });
  var entries = [];
  ["across", "down"].forEach(function (dir) {
    P[dir].forEach(function (e) {
      var cells = [];
      for (var i = 0; i < e.answer.length; i++) cells.push(dir === "across" ? [e.row, e.col + i] : [e.row + i, e.col]);
      entries.push({ dir: dir, n: e.n, clue: e.clue, answer: e.answer, cells: cells });
    });
  });
  var nums = {};
  entries.forEach(function (e) { nums[e.cells[0].join(",")] = e.n; });

  var SAVE = "mini-" + date;
  var st = store(SAVE) || { fill: {}, secs: 0, solved: false, revealed: false, started: false };
  var cur = { r: 0, c: 0, dir: "across" };
  var wrong = {};
  var timer = null;

  // ---------- build the DOM ----------
  var root = document.getElementById("mini-game");
  document.getElementById("mini-date").textContent = (isToday ? "Today, " : "") + nice(date);
  var gridEl = document.createElement("div"); gridEl.className = "mini-grid"; gridEl.setAttribute("role", "grid");
  var cellEls = {};
  for (var r = 0; r < N; r++) for (var c = 0; c < N; c++) {
    var d = document.createElement("div");
    var k = r + "," + c;
    if (grid[r][c] === "#") { d.className = "mini-cell mini-block"; }
    else {
      d.className = "mini-cell"; d.setAttribute("role", "gridcell");
      d.innerHTML = (nums[k] ? '<span class="mini-num">' + nums[k] + "</span>" : "") + '<span class="mini-letter"></span>';
      (function (rr, cc) { d.addEventListener("click", function () { tap(rr, cc); }); })(r, c);
      cellEls[k] = d;
    }
    gridEl.appendChild(d);
  }
  var bar = document.getElementById("mini-clue-bar");
  var barText = document.getElementById("mini-clue-text");
  var timeEl = document.getElementById("mini-time");
  root.querySelector(".mini-board").appendChild(gridEl);

  // clue lists
  ["across", "down"].forEach(function (dir) {
    var ol = document.getElementById("mini-list-" + dir);
    entries.filter(function (e) { return e.dir === dir; }).forEach(function (e) {
      var li = document.createElement("li");
      li.innerHTML = "<b>" + e.n + "</b><span></span>"; li.lastChild.textContent = e.clue;
      li.addEventListener("click", function () { cur = { r: e.cells[0][0], c: e.cells[0][1], dir: dir }; firstEmpty(e); draw(); });
      e.li = li; ol.appendChild(li);
    });
  });

  // on-screen keyboard
  var kb = document.getElementById("mini-kb");
  ["QWERTYUIOP", "ASDFGHJKL", "ZXCVBNM⌫"].forEach(function (row) {
    var div = document.createElement("div"); div.className = "mini-kb-row";
    row.split("").forEach(function (ch) {
      var b = document.createElement("button"); b.type = "button"; b.className = "mini-key" + (ch === "⌫" ? " mini-key-wide" : "");
      b.textContent = ch; b.setAttribute("aria-label", ch === "⌫" ? "Delete" : ch);
      b.addEventListener("click", function () { ch === "⌫" ? back() : type(ch); });
      div.appendChild(b);
    });
    kb.appendChild(div);
  });

  // ---------- state helpers ----------
  function open(r, c) { return r >= 0 && c >= 0 && r < N && c < N && grid[r][c] !== "#"; }
  function entryAt(r, c, dir) {
    return entries.filter(function (e) { return e.dir === dir && e.cells.some(function (x) { return x[0] === r && x[1] === c; }); })[0];
  }
  function curEntry() { return entryAt(cur.r, cur.c, cur.dir) || entryAt(cur.r, cur.c, cur.dir === "across" ? "down" : "across"); }
  function firstEmpty(e) {
    for (var i = 0; i < e.cells.length; i++) if (!st.fill[e.cells[i].join(",")]) { cur.r = e.cells[i][0]; cur.c = e.cells[i][1]; return; }
  }
  function allFilled() { return Object.keys(cellEls).every(function (k) { return st.fill[k]; }); }
  function allRight() { return Object.keys(cellEls).every(function (k) { var p = k.split(","); return st.fill[k] === grid[p[0]][p[1]]; }); }
  function save() { store(SAVE, st); }

  function fmt(s) { return Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0"); }
  function startTimer() {
    if (st.solved || timer) return;
    if (!st.started) { st.started = true; ga("game_start", { game_format: "mini", mini_date: date }); }
    timer = setInterval(function () { if (document.hidden) return; st.secs++; timeEl.textContent = fmt(st.secs); if (st.secs % 5 === 0) save(); }, 1000);
  }
  function stopTimer() { clearInterval(timer); timer = null; }

  // ---------- input ----------
  function tap(r, c) {
    if (st.solved) return;
    if (cur.r === r && cur.c === c) cur.dir = cur.dir === "across" ? "down" : "across";
    else { cur.r = r; cur.c = c; if (!entryAt(r, c, cur.dir)) cur.dir = cur.dir === "across" ? "down" : "across"; }
    draw();
  }
  function step(delta) {
    var e = curEntry(); if (!e) return;
    var i = e.cells.findIndex(function (x) { return x[0] === cur.r && x[1] === cur.c; }) + delta;
    if (i >= 0 && i < e.cells.length) { cur.r = e.cells[i][0]; cur.c = e.cells[i][1]; }
  }
  function nextWord(delta) {
    var e = curEntry(); var order = entries.slice();
    var i = order.indexOf(e);
    var n = order[(i + delta + order.length) % order.length];
    cur.dir = n.dir; cur.r = n.cells[0][0]; cur.c = n.cells[0][1]; firstEmpty(n);
  }
  function type(ch) {
    if (st.solved) return;
    startTimer();
    var k = cur.r + "," + cur.c;
    st.fill[k] = ch; delete wrong[k];
    var e = curEntry();
    var i = e.cells.findIndex(function (x) { return x[0] === cur.r && x[1] === cur.c; });
    // jump to the next empty square in this word, else the next word
    var moved = false;
    for (var j = i + 1; j < e.cells.length; j++) if (!st.fill[e.cells[j].join(",")]) { cur.r = e.cells[j][0]; cur.c = e.cells[j][1]; moved = true; break; }
    if (!moved && !allFilled()) {
      var start = entries.indexOf(e);
      for (var t = 1; t <= entries.length; t++) {
        var n = entries[(start + t) % entries.length];
        if (n.cells.some(function (x) { return !st.fill[x.join(",")]; })) { cur.dir = n.dir; cur.r = n.cells[0][0]; cur.c = n.cells[0][1]; firstEmpty(n); break; }
      }
    }
    save(); draw(); finishCheck();
  }
  function back() {
    if (st.solved) return;
    var k = cur.r + "," + cur.c;
    if (st.fill[k]) { delete st.fill[k]; }
    else { step(-1); delete st.fill[cur.r + "," + cur.c]; }
    delete wrong[cur.r + "," + cur.c];
    save(); draw();
  }
  document.addEventListener("keydown", function (ev) {
    if (ev.metaKey || ev.ctrlKey || ev.altKey) return;
    var t = ev.target; if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA")) return;
    var k = ev.key;
    if (/^[a-zA-Z]$/.test(k)) { type(k.toUpperCase()); ev.preventDefault(); }
    else if (k === "Backspace") { back(); ev.preventDefault(); }
    else if (k === "Tab" || k === "Enter") { nextWord(ev.shiftKey ? -1 : 1); draw(); ev.preventDefault(); }
    else if (k === " ") { cur.dir = cur.dir === "across" ? "down" : "across"; if (!entryAt(cur.r, cur.c, cur.dir)) cur.dir = cur.dir === "across" ? "down" : "across"; draw(); ev.preventDefault(); }
    else if (k.indexOf("Arrow") === 0) {
      var dr = k === "ArrowDown" ? 1 : k === "ArrowUp" ? -1 : 0, dc = k === "ArrowRight" ? 1 : k === "ArrowLeft" ? -1 : 0;
      var dir = dc ? "across" : "down";
      if (cur.dir !== dir && entryAt(cur.r, cur.c, dir)) cur.dir = dir;
      else { var r = cur.r + dr, c = cur.c + dc; while (r >= 0 && c >= 0 && r < N && c < N && !open(r, c)) { r += dr; c += dc; } if (open(r, c)) { cur.r = r; cur.c = c; } }
      draw(); ev.preventDefault();
    }
  });
  document.getElementById("mini-prev").addEventListener("click", function () { nextWord(-1); draw(); });
  document.getElementById("mini-next").addEventListener("click", function () { nextWord(1); draw(); });
  bar.addEventListener("click", function (ev) { if (ev.target.closest("button")) return; cur.dir = cur.dir === "across" ? "down" : "across"; if (!entryAt(cur.r, cur.c, cur.dir)) cur.dir = cur.dir === "across" ? "down" : "across"; draw(); });

  // check / reveal: reveal asks for a second tap instead of a dialog
  var checkBtn = document.getElementById("mini-check"), revealBtn = document.getElementById("mini-reveal");
  checkBtn.addEventListener("click", function () {
    if (st.solved) return;
    var n = 0;
    Object.keys(cellEls).forEach(function (k) { var p = k.split(","); if (st.fill[k] && st.fill[k] !== grid[p[0]][p[1]]) { wrong[k] = 1; n++; } });
    msg(n ? n + (n === 1 ? " square is" : " squares are") + " wrong, marked in red." : (allFilled() ? "" : "Everything so far is right."));
    draw();
  });
  var revealArmed = false;
  revealBtn.addEventListener("click", function () {
    if (st.solved) return;
    if (!revealArmed) { revealArmed = true; revealBtn.textContent = "Sure? Tap again"; setTimeout(function () { revealArmed = false; revealBtn.textContent = "Reveal"; }, 3000); return; }
    Object.keys(cellEls).forEach(function (k) { var p = k.split(","); st.fill[k] = grid[p[0]][p[1]]; });
    st.revealed = true; wrong = {}; finish();
  });

  var msgEl = document.getElementById("mini-msg");
  function msg(t) { msgEl.textContent = t || ""; }

  function finishCheck() {
    if (!allFilled()) { msg(""); return; }
    if (allRight()) finish();
    else msg("Not quite. Something's off. Try Check to find it.");
  }
  function finish() {
    st.solved = true; stopTimer(); save();
    if (!st.revealed && isToday) {
      var s = store("mini-streak") || { last: "", count: 0, best: 0 };
      var y = new Date(); y.setDate(y.getDate() - 1);
      if (s.last !== today) { s.count = s.last === key(y) ? s.count + 1 : 1; s.last = today; s.best = Math.max(s.best || 0, s.count); store("mini-streak", s); }
    }
    ga("game_finish", { game_format: "mini", mini_date: date, seconds: st.secs, revealed: st.revealed ? 1 : 0 });
    draw(); showDone();
    var done = document.getElementById("mini-done");
    if (done.scrollIntoView) setTimeout(function () { done.scrollIntoView({ behavior: "smooth", block: "nearest" }); }, 150);
  }

  function showDone() {
    var done = document.getElementById("mini-done");
    var s = store("mini-streak") || { count: 0 };
    var streakOn = s.last === today && s.count > 0;
    document.getElementById("mini-done-title").textContent = st.revealed ? "Revealed. There's always tomorrow." : "Solved in " + fmt(st.secs)+ "!";
    document.getElementById("mini-done-streak").textContent = st.revealed ? "Revealed puzzles don't count toward your streak." :
      (isToday && streakOn ? (s.count > 1 ? "🔥 " + s.count + "-day streak. Keep it going tomorrow." : "🔥 Day 1 of your streak. Come back tomorrow for day 2.") : "");
    done.hidden = false;
    msg("");
  }
  document.getElementById("mini-share").addEventListener("click", function () {
    var text = "🎬 The Clapperboard Mini, " + nice(date) + "\n" + (st.revealed ? "I needed a reveal 🙈" : "Solved in " + fmt(st.secs) + " ⏱️") + "\n" + location.origin + "/mini/";
    ga("share", { method: navigator.share ? "native" : "copy", content_type: "mini" });
    if (navigator.share) navigator.share({ text: text }).catch(function () {});
    else if (navigator.clipboard) navigator.clipboard.writeText(text).then(function () { var b = document.getElementById("mini-share"); b.textContent = "Copied!"; setTimeout(function () { b.textContent = "Share my time"; }, 2000); });
  });

  // ---------- drawing ----------
  function draw() {
    var e = curEntry();
    var inWord = {};
    if (e) e.cells.forEach(function (x) { inWord[x.join(",")] = 1; });
    Object.keys(cellEls).forEach(function (k) {
      var d = cellEls[k], p = k.split(",");
      d.querySelector(".mini-letter").textContent = st.fill[k] || "";
      d.classList.toggle("mini-word", !st.solved && !!inWord[k]);
      d.classList.toggle("mini-cur", !st.solved && +p[0] === cur.r && +p[1] === cur.c);
      d.classList.toggle("mini-wrong", !!wrong[k]);
      d.classList.toggle("mini-solved", st.solved);
    });
    if (e) {
      bar.querySelector(".mini-clue-n").textContent = e.n + (e.dir === "across" ? "A" : "D");
      barText.textContent = e.clue;
      entries.forEach(function (x) { x.li.classList.toggle("mini-li-on", x === e); x.li.classList.toggle("mini-li-cross", x !== e && x.cells.some(function (c) { return c[0] === cur.r && c[1] === cur.c; })); });
    }
    timeEl.textContent = fmt(st.secs);
    root.classList.toggle("is-solved", st.solved);
  }

  // first open square of 1-Across
  var first = entries[0]; cur = { r: first.cells[0][0], c: first.cells[0][1], dir: first.dir };
  if (!st.solved) firstEmpty(first);
  draw();
  if (st.solved) showDone();
  else if (st.started) startTimer();

  // archive: past puzzles up to today
  var arch = document.getElementById("mini-archive");
  if (arch) {
    var past = dates.slice().reverse().slice(0, 30);
    arch.innerHTML = past.map(function (d) {
      var s = store("mini-" + d);
      var badge = s && s.solved ? (s.revealed ? " · revealed" : " · ✅ " + fmt(s.secs)) : "";
      return '<li><a href="?d=' + d + '"' + (d === date ? ' aria-current="page"' : "") + ">" + (d === today ? "Today" : nice(d)) + "</a><span>" + badge + "</span></li>";
    }).join("");
  }
})();
