// Fires a GA4 custom event if the Google tag loaded (it can fail silently
// under ad blockers or with analytics consent declined, which is fine —
// every call site here is best-effort engagement data, never anything the
// site depends on functioning). GA already auto-attaches page_location to
// every event, so callers don't need to pass which page this happened on.
function trackEvent(name, params) {
  if (typeof gtag === "function") gtag("event", name, params || {});
  // Every game type also sends one shared game_finish event, so GA can
  // compare formats like for like (scripts/fetch_engagement.py reads it).
  var FINISH = { game_completed: 1, poster_guess_completed: 1, year_guess_completed: 1, quiz_completed: 1 };
  if (FINISH[name]) {
    var meta = document.getElementById("game-meta");
    var p = params || {};
    var out = { game_format: meta ? meta.getAttribute("data-format") : "" };
    if (p.total !== undefined) out.total = p.total;
    if (p.score !== undefined) out.score = p.score;
    if (typeof gtag === "function") gtag("event", "game_finish", out);
  }
}

// game_start: the first tap or answer in any game on the page, once.
// game_next_click: the "next game" link on a score card.
(function () {
  var meta = document.getElementById("game-meta");
  if (!meta) return;
  var fmt = meta.getAttribute("data-format");
  var started = false;
  function start(e) {
    if (started) return;
    var t = e.target;
    if (!t || !t.closest) return;
    if (!t.closest("button, input")) return;
    if (!t.closest(".clue-item, .quiz, .poster-guess-item, .poster-guess-choices, .year-guess-item, .year-guess-controls, [class*='poster-guess'], [class*='year-guess']")) return;
    started = true;
    trackEvent("game_start", { game_format: fmt });
  }
  document.addEventListener("click", start, true);
  document.addEventListener("change", start, true);
  document.addEventListener("click", function (e) {
    var a = e.target && e.target.closest ? e.target.closest(".game-next") : null;
    if (a) trackEvent("game_next_click", { game_format: fmt });
  }, true);
})();

// Rewrites an existing share_row() (see build_site.py) in place once a
// personalized score is known — e.g. "averaged 2.3 years off" — rather
// than building the row from scratch. build_site.py already bakes in a
// working share row with generic fallback copy (so sharing still works
// even if this never runs), including the real canonical page URL on the
// Copy Link button's data-url; this just reads that URL back out and
// rebuilds the other five links' hrefs around the new text, mirroring
// the exact same URL formats as the Python share_row() function.
function refreshShareText(rowId, text) {
  var row = document.getElementById(rowId);
  if (!row) return;
  var copyBtn = row.querySelector('[data-method="copy"]');
  var urlRaw = copyBtn && copyBtn.getAttribute("data-url");
  if (!urlRaw) return;

  var url = encodeURIComponent(urlRaw);
  var textEnc = encodeURIComponent(text);
  var hrefs = {
    twitter: "https://twitter.com/intent/tweet?text=" + textEnc + "&url=" + url,
    // Bluesky's compose intent takes one combined "text" field, no
    // separate url param — same quirk as the Python version.
    bluesky: "https://bsky.app/intent/compose?text=" + encodeURIComponent(text + " " + urlRaw),
    facebook: "https://www.facebook.com/sharer/sharer.php?u=" + url,
    reddit: "https://www.reddit.com/submit?url=" + url + "&title=" + textEnc,
    whatsapp: "https://api.whatsapp.com/send?text=" + textEnc + "%20" + url,
    email: "mailto:?subject=" + textEnc + "&body=" + textEnc + "%20" + url,
  };

  Object.keys(hrefs).forEach(function (method) {
    var el = row.querySelector('[data-method="' + method + '"]');
    if (el) el.setAttribute("href", hrefs[method]);
  });
}

// Reaction buttons on post pages. This is intentionally a purely local,
// per-visitor counter (stored in this browser's localStorage) — it does NOT
// simulate or fake shared/global engagement numbers. Each button just
// tracks whether *you* clicked it, so refreshing doesn't lose your reaction
// but it's not pretending to show what anyone else thinks.
(function () {
  var buttons = document.querySelectorAll(".reaction-btn");
  if (!buttons.length) return;

  buttons.forEach(function (btn) {
    var slug = btn.getAttribute("data-slug");
    var reaction = btn.getAttribute("data-reaction");
    var key = "clapperboard-reaction:" + slug + ":" + reaction;
    var countEl = btn.querySelector(".reaction-count");

    var stored = parseInt(localStorage.getItem(key) || "0", 10);
    if (stored > 0) {
      countEl.textContent = stored;
      btn.classList.add("reacted");
    }

    btn.addEventListener("click", function () {
      var current = parseInt(localStorage.getItem(key) || "0", 10);
      var next = btn.classList.contains("reacted") ? 0 : current + 1;
      localStorage.setItem(key, next);
      countEl.textContent = next;
      btn.classList.toggle("reacted", next > 0);
      trackEvent("reaction_click", { reaction: reaction, active: next > 0 });
    });
  });
})();

// Share buttons — regular per-post share rows, the ones baked into each
// quiz result card, and the ones inside each Games reveal. A single
// delegated listener covers all of them, distinguishing context (and
// pulling out which quiz result was being shown, if any) by walking up the
// DOM from whatever was clicked. The selector covers both <a> links (X,
// Facebook, Reddit, WhatsApp, email) and the Copy Link <button>.
(function () {
  var shareEls = document.querySelectorAll(".share-row a[data-method], .share-row button[data-method]");
  if (!shareEls.length) return;

  shareEls.forEach(function (el) {
    el.addEventListener("click", function () {
      var quizResult = el.closest(".quiz-result");
      trackEvent("share_click", {
        method: el.getAttribute("data-method"),
        context: quizResult ? "quiz_result" : "post",
        result: quizResult ? quizResult.getAttribute("data-result") : undefined,
      });

      // Copy Link is the one share "method" that isn't just a plain link
      // navigation — it needs to actually write to the clipboard and give
      // the person some visible confirmation it worked.
      if (el.getAttribute("data-method") === "copy") {
        var url = el.getAttribute("data-url");
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(url).then(function () {
            var original = el.textContent;
            el.textContent = "✓";
            window.setTimeout(function () {
              el.textContent = original;
            }, 1500);
          });
        }
      }
    });
  });
})();

// Newest/Trending toggle. build_site.py renders both orderings of a post
// list fully into the page at build time (see view_toggle() there); this
// just shows one and hides the other. Generic across however many toggle
// groups end up on a page (homepage, All Posts, each category page — never
// more than one per page today, but nothing here assumes that).
(function () {
  var groups = document.querySelectorAll(".view-toggle-group");
  if (!groups.length) return;

  groups.forEach(function (group) {
    var buttons = group.querySelectorAll(".view-toggle-btn");
    var panels = group.querySelectorAll("[data-view-panel]");

    buttons.forEach(function (btn) {
      btn.addEventListener("click", function () {
        var target = btn.getAttribute("data-view");
        buttons.forEach(function (b) { b.classList.toggle("active", b === btn); });
        panels.forEach(function (p) {
          p.hidden = p.getAttribute("data-view-panel") !== target;
        });
        trackEvent("view_toggle", { view: target, group: group.getAttribute("data-toggle-group") });
      });
    });
  });
})();

// Guess-the-movie games (emoji clue / famous quote). Fires once per reveal
// — the <details> "toggle" event covers both click and keyboard activation.
// Also drives the "X / N revealed" progress counter and end-of-post
// completion message (see .game-progress/.game-complete in build_site.py
// and their CSS) when those elements exist on the page — they only get
// rendered for trivia-format posts, so this is a no-op everywhere else
// (quiz pages, plain listicles) since the querySelector calls just come
// back empty.
(function () {
  var reveals = document.querySelectorAll("details.reveal");
  if (!reveals.length) return;

  // Emoji and quote clue games. Each clue gets one pick from four titles
  // (or "Show the answer", which counts as a miss). The score, a row of
  // squares and a verdict appear once every clue is played, with a share
  // row and a link to the next game.
  var progressEl = document.getElementById("game-progress");
  var countEl = progressEl ? progressEl.querySelector(".game-progress-count") : null;
  var scoreEl = progressEl ? progressEl.querySelector(".game-progress-score") : null;
  var completeEl = document.getElementById("game-complete");
  var total = progressEl ? parseInt(progressEl.getAttribute("data-total") || "0", 10) : 0;
  var results = {}; // item number -> true (right) / false (wrong or skipped)
  var played = 0, score = 0, finished = false;

  function verdict(s, t) {
    var r = t ? s / t : 0;
    if (r === 1) return "Perfect score. You've clearly seen these more than once.";
    if (r >= 0.75) return "Strong showing. Movie night is safe with you.";
    if (r >= 0.5) return "Not bad. A rewatch or two and you'd ace it.";
    return "Rough one. Good news: every one of these is worth a watch.";
  }

  function record(item, correct) {
    if (!item || item in results) return;
    results[item] = correct;
    played++;
    if (correct) score++;
    if (countEl) countEl.textContent = played;
    if (scoreEl) scoreEl.textContent = score;
    trackEvent("clue_guess", { item: item, correct: correct });
    if (!finished && total && played >= total && completeEl) finish();
  }

  function finish() {
    finished = true;
    var keys = Object.keys(results).sort(function (a, b) { return a - b; });
    var grid = keys.map(function (k) { return results[k] ? "🟩" : "🟥"; }).join("");
    document.getElementById("clue-final-score").textContent = score;
    document.getElementById("clue-final-grid").textContent = grid;
    document.getElementById("clue-final-verdict").textContent = verdict(score, total);
    refreshShareText("trivia-complete-share",
      "I got " + score + "/" + total + " on \"" + (completeEl.getAttribute("data-title") || "") + "\" " + grid + " Can you beat it?");
    completeEl.hidden = false;
    trackEvent("game_completed", { total: total, score: score });
  }

  reveals.forEach(function (details) {
    var item = details.getAttribute("data-item") || undefined;
    var wrap = details.closest(".clue-item");
    var buttons = wrap ? Array.prototype.slice.call(wrap.querySelectorAll(".clue-choice")) : [];
    var status = wrap ? wrap.querySelector(".clue-status") : null;

    function lock(picked) {
      buttons.forEach(function (b) {
        b.disabled = true;
        if (b.getAttribute("data-correct") === "true") b.classList.add("clue-correct");
        else if (b === picked) b.classList.add("clue-wrong");
        else b.classList.add("clue-faded");
      });
    }

    buttons.forEach(function (btn) {
      btn.addEventListener("click", function () {
        if (btn.disabled) return;
        var correct = btn.getAttribute("data-correct") === "true";
        lock(btn);
        if (status) {
          status.textContent = correct ? "Got it!" : "Not this time.";
          status.className = "clue-status " + (correct ? "is-right" : "is-wrong");
        }
        record(item, correct);
        details.open = true;
      });
    });

    details.addEventListener("toggle", function () {
      if (!details.open) return;
      trackEvent("game_reveal", { item: item });
      if (item && !(item in results)) {
        // Opened "Show the answer" without picking: a miss.
        lock(null);
        if (status) { status.textContent = "Skipped."; status.className = "clue-status is-wrong"; }
        record(item, false);
      }
    });
  });
})();

// Zoomed-poster guessing game (see render_poster_guess() in build_site.py
// and its CSS). Pick the right title out of a shrinking set of
// multiple-choice buttons while the poster zooms out one notch per wrong
// pick — always eventually solvable since choices only ever shrink.
// Originally this also chained into a guess-the-year slider per movie;
// that's now its own standalone format below (render_year_guess() /
// .year-guess-item), since bundling both into one round added a second
// interaction after the win, muddied one clean "solved in N tries" score
// into two different kinds of stats, and made for a wordier social pitch.
(function () {
  var items = document.querySelectorAll(".poster-guess-item");
  if (!items.length) return;

  var completeEl = document.getElementById("game-complete");
  var summaryEl = document.getElementById("poster-guess-summary");
  var total = items.length;
  var finishedCount = 0;
  var totalReveals = 0;

  items.forEach(function (item) {
    var img = item.querySelector(".poster-guess-img");
    var statusEl = item.querySelector(".poster-guess-status");
    var choiceButtons = Array.prototype.slice.call(item.querySelectorAll(".poster-guess-choice"));
    var realTitle = item.getAttribute("data-title");

    var reveals = 0;
    var startZoom = 4.5;
    var endZoom = 1;
    var stepsTotal = choiceButtons.length - 1;

    // Linear interpolation from startZoom down to endZoom over however
    // many wrong guesses this particular round actually has available
    // (choiceButtons.length varies — posts with fewer than 4 movies in
    // them produce fewer decoys, so this can't assume exactly 3 steps).
    function zoomFor(step) {
      if (stepsTotal <= 0) return endZoom;
      var frac = Math.min(step / stepsTotal, 1);
      return startZoom - frac * (startZoom - endZoom);
    }

    choiceButtons.forEach(function (btn) {
      btn.addEventListener("click", function () {
        if (btn.disabled) return;

        if (btn.getAttribute("data-correct") === "true") {
          choiceButtons.forEach(function (b) { b.disabled = true; });
          btn.classList.add("poster-guess-correct");
          if (img) img.style.setProperty("--pg-zoom", "1");
          statusEl.textContent = reveals === 0
            ? "Got it on the first look — " + realTitle + "!"
            : "Solved in " + (reveals + 1) + " tries — " + realTitle;
          totalReveals += reveals;
          trackEvent("poster_guess_title", { reveals: reveals, title: realTitle });

          finishedCount++;
          if (finishedCount >= total && completeEl) {
            completeEl.hidden = false;
            if (summaryEl) {
              var avgReveals = (totalReveals / total).toFixed(1);
              summaryEl.textContent = "Averaged " + avgReveals + " reveals per movie.";
              refreshShareText("poster-guess-share", "I averaged " + avgReveals + " reveals per movie on The Clapperboard's zoomed poster game 🎬 Think you can beat it?");
            }
            trackEvent("poster_guess_completed", { total: total });
          }
        } else {
          btn.disabled = true;
          btn.classList.add("poster-guess-wrong");
          reveals++;
          if (img) img.style.setProperty("--pg-zoom", String(zoomFor(reveals)));
        }
      });
    });
  });
})();

// Guess-the-release-year game (see render_year_guess() in build_site.py
// and its CSS). Standalone sibling to the poster-guess game above — one
// slider per movie, scored by how far the guess lands from the real
// year, no reveal/identification step involved.
(function () {
  var items = document.querySelectorAll(".year-guess-item");
  if (!items.length) return;

  var completeEl = document.getElementById("game-complete");
  var summaryEl = document.getElementById("year-guess-summary");
  var total = items.length;
  var finishedCount = 0;
  var totalDiff = 0;

  items.forEach(function (item) {
    var slider = item.querySelector(".year-guess-slider");
    var output = item.querySelector(".year-guess-output");
    var lockBtn = item.querySelector(".year-guess-lock");
    var resultEl = item.querySelector(".year-guess-result");
    var realYear = parseInt(item.getAttribute("data-year"), 10);

    if (slider && output) {
      slider.addEventListener("input", function () {
        output.textContent = slider.value;
      });
    }

    if (lockBtn && slider) {
      lockBtn.addEventListener("click", function () {
        if (lockBtn.disabled) return;
        lockBtn.disabled = true;
        slider.disabled = true;

        var guess = parseInt(slider.value, 10);
        var diff = Math.abs(guess - realYear);
        resultEl.textContent = diff === 0
          ? "Nailed it exactly — " + realYear + "!"
          : "You guessed " + guess + " — it was actually " + realYear + " (off by " + diff + ").";
        resultEl.hidden = false;
        totalDiff += diff;
        trackEvent("year_guess_answer", { diff: diff, year: realYear });

        finishedCount++;
        if (finishedCount >= total && completeEl) {
          completeEl.hidden = false;
          if (summaryEl) {
            var avgDiff = (totalDiff / total).toFixed(1);
            summaryEl.textContent = "Averaged " + avgDiff + " years off per guess.";
            refreshShareText("year-guess-share", "I averaged " + avgDiff + " years off guessing movie release years on The Clapperboard 🗓️ Can you do better?");
          }
          trackEvent("year_guess_completed", { total: total });
        }
      });
    }
  });
})();

// "Which character are you" personality quizzes. Entirely client-side and
// generic across every quiz post — it just reads whatever .quiz-question /
// .quiz-result markup build_site.py generated for that page. Nothing here
// is sent anywhere; the tally only ever lives in the visitor's own browser.
//
// Only one question is ever shown at a time (the rest sit at display:none
// via the .active class) — picking an answer auto-advances to the next
// question after a short pause, and the last answer triggers scoring
// directly. This is what keeps the page from dumping all of a quiz's
// questions and answer text on the visitor at once.
(function () {
  var quizzes = document.querySelectorAll(".quiz");
  if (!quizzes.length) return;

  // Answer order (and therefore which letter badge lands on which result)
  // is shuffled fresh on every page load. build_site.py always writes the
  // same fixed order, so without this, a given letter would map to the
  // same character on every single question — reshuffling here is what
  // keeps the quiz from being reverse-engineerable at a glance.
  function shuffleAnswers(fieldset) {
    var container = fieldset.querySelector(".quiz-answers");
    var answers = Array.prototype.slice.call(container.querySelectorAll(".quiz-answer"));
    for (var i = answers.length - 1; i > 0; i--) {
      var j = Math.floor(Math.random() * (i + 1));
      var tmp = answers[i];
      answers[i] = answers[j];
      answers[j] = tmp;
    }
    answers.forEach(function (answer, i) {
      container.appendChild(answer); // re-insert in shuffled order
      var badge = answer.querySelector(".quiz-answer-badge");
      if (badge) badge.textContent = String.fromCharCode(65 + i); // A, B, C...
    });
  }

  quizzes.forEach(function (quiz) {
    var questionsWrap = quiz.querySelector(".quiz-questions");
    var resultsWrap = quiz.querySelector(".quiz-results");
    var fieldsets = Array.prototype.slice.call(quiz.querySelectorAll(".quiz-question"));
    var results = quiz.querySelectorAll(".quiz-result");
    var progressFill = quiz.querySelector(".quiz-progress-fill");
    var progressCurrent = quiz.querySelector(".quiz-progress-current");
    var total = fieldsets.length;
    var quizSlug = quiz.getAttribute("data-quiz");

    fieldsets.forEach(shuffleAnswers);

    function goToQuestion(index) {
      fieldsets.forEach(function (fs, i) {
        fs.classList.toggle("active", i === index);
      });
      if (progressFill) progressFill.style.width = (((index + 1) / total) * 100) + "%";
      if (progressCurrent) progressCurrent.textContent = index + 1;
    }

    function tallyAndShowResult() {
      var tally = {};
      fieldsets.forEach(function (fs) {
        var checked = fs.querySelector("input:checked");
        if (checked) tally[checked.value] = (tally[checked.value] || 0) + 1;
      });

      var winner = null;
      var winnerCount = -1;
      Object.keys(tally).forEach(function (key) {
        if (tally[key] > winnerCount) {
          winner = key;
          winnerCount = tally[key];
        }
      });
      if (!winner) return;

      results.forEach(function (r) {
        r.hidden = r.getAttribute("data-result") !== winner;
      });
      questionsWrap.hidden = true;
      resultsWrap.hidden = false;
      quiz.scrollIntoView({ behavior: "smooth", block: "start" });
      trackEvent("quiz_completed", { quiz: quizSlug, result: winner });
    }

    fieldsets.forEach(function (fs, index) {
      fs.querySelectorAll('input[type="radio"]').forEach(function (input) {
        input.addEventListener("change", function () {
          if (index === 0) trackEvent("quiz_start", { quiz: quizSlug });
          trackEvent("quiz_question_answered", { quiz: quizSlug, question: index + 1 });

          window.setTimeout(function () {
            if (index < total - 1) {
              goToQuestion(index + 1);
            } else {
              tallyAndShowResult();
            }
          }, 320);
        });
      });
    });

    quiz.querySelectorAll(".quiz-retake-btn").forEach(function (btn) {
      btn.addEventListener("click", function () {
        trackEvent("quiz_retake", { quiz: quizSlug });
        fieldsets.forEach(function (fs) {
          fs.querySelectorAll("input:checked").forEach(function (input) {
            input.checked = false;
          });
        });
        resultsWrap.hidden = true;
        questionsWrap.hidden = false;
        goToQuestion(0);
        quiz.scrollIntoView({ behavior: "smooth", block: "start" });
      });
    });
  });
})();


// Flickle clicks. Every Flickle link carries data-flickle (where on the
// page it sits) and data-variant (which headline it showed); this logs a
// flickle_click event in GA so the placements can be compared. The link
// opens in a new tab, and the beacon transport means the event still gets
// sent even as the browser switches away.
document.addEventListener("click", function (e) {
  var a = e.target.closest && e.target.closest("a[data-flickle]");
  if (!a) return;
  trackEvent("flickle_click", {
    placement: a.getAttribute("data-flickle"),
    variant: a.getAttribute("data-variant") || "",
    transport_type: "beacon",
  });
});

// Sticky Flickle bar on post pages: slides up once the reader is a third
// of the way down, stays out of the way of the end-of-post Flickle card
// (it hides while that card is on screen), and the x hides it for the
// rest of the visit.
(function () {
  var bar = document.getElementById("flickle-sticky");
  if (!bar) return;
  var KEY = "clapperboard-flickle-bar-closed";
  try { if (sessionStorage.getItem(KEY)) return; } catch (err) {}

  var bigCard = document.querySelector(".flickle-cta-big");
  var bigVisible = false;
  if (bigCard && "IntersectionObserver" in window) {
    new IntersectionObserver(function (entries) {
      bigVisible = entries[0].isIntersecting;
      update();
    }).observe(bigCard);
  }

  var closed = false;
  function update() {
    if (closed) return;
    var doc = document.documentElement;
    var progress = (window.scrollY + window.innerHeight) / doc.scrollHeight;
    var show = window.scrollY > window.innerHeight * 0.6 && progress > 0.33 && !bigVisible;
    if (show && !bar.classList.contains("show")) {
      bar.hidden = false;
      bar.classList.add("show");
      if (!bar.dataset.logged) { bar.dataset.logged = "1"; trackEvent("flickle_bar_shown", {}); }
    } else if (!show) {
      bar.classList.remove("show");
    }
  }
  window.addEventListener("scroll", update, { passive: true });

  bar.querySelector(".flickle-sticky-close").addEventListener("click", function () {
    closed = true;
    bar.classList.remove("show");
    try { sessionStorage.setItem(KEY, "1"); } catch (err) {}
    trackEvent("flickle_bar_closed", {});
  });
})();

// Homepage slate: one headline at a time from the list in #slate-data.
// Every visit opens on one this reader hasn't seen, then it changes every
// few seconds. Seen headlines are remembered on the device until the whole
// list has had a turn. It waits while the reader is pointing at it, while
// the tab is in the background, and when paused; readers who ask for
// reduced motion get a new headline per visit but no rotation.
(function () {
  var link = document.getElementById("slate-pick");
  var data = document.getElementById("slate-data");
  if (!link || !data) return;
  var items;
  try { items = JSON.parse(data.textContent); } catch (err) { return; }
  if (!items || items.length < 2) return;

  var KEY = "clapperboard-slate-seen";
  var EVERY = 7000;
  var label = link.querySelector(".hero-pick-label");
  var title = link.querySelector(".hero-pick-text");
  var button = document.getElementById("slate-pause");
  var seen = [];
  try { seen = JSON.parse(localStorage.getItem(KEY)) || []; } catch (err) {}
  if (!Array.isArray(seen)) seen = [];
  var current = null;

  function pick() {
    var fresh = items.filter(function (i) { return seen.indexOf(i.url) < 0; });
    if (!fresh.length) {
      seen = [];
      fresh = items.filter(function (i) { return i !== current; });
    }
    var other = fresh.filter(function (i) { return !current || i.kind !== current.kind; });
    var pool = other.length ? other : fresh;
    return pool[Math.floor(Math.random() * pool.length)];
  }

  function labelFor(item) {
    if (!item.opens) return item.label;
    var d = item.opens.split("-");
    var now = new Date();
    var days = Math.round((new Date(+d[0], d[1] - 1, +d[2]) - new Date(now.getFullYear(), now.getMonth(), now.getDate())) / 864e5);
    if (days > 60 || isNaN(days)) return item.label;
    if (days > 1) return "Opens in " + days + " days: watch the trailer";
    if (days === 1) return "Opens tomorrow: watch the trailer";
    if (days === 0) return "Opens today: watch the trailer";
    return item.label;
  }

  function show(item) {
    current = item;
    link.href = item.url;
    label.textContent = labelFor(item);
    title.textContent = item.title;
    seen.push(item.url);
    try { localStorage.setItem(KEY, JSON.stringify(seen.slice(-200))); } catch (err) {}
  }

  show(pick());
  link.addEventListener("click", function () {
    trackEvent("slate_click", { slate_kind: current.kind, transport_type: "beacon" });
  });

  if (window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  var paused = false, held = false;
  setInterval(function () {
    if (paused || held || document.hidden) return;
    link.classList.add("is-changing");
    setTimeout(function () {
      // A pointer that arrived mid-fade keeps the headline it aimed at.
      if (!held) show(pick());
      link.classList.remove("is-changing");
    }, 280);
  }, EVERY);
  ["mouseenter", "focus", "touchstart"].forEach(function (n) {
    link.addEventListener(n, function () { held = true; }, { passive: true });
  });
  ["mouseleave", "blur", "touchend", "touchcancel"].forEach(function (n) {
    link.addEventListener(n, function () { held = false; }, { passive: true });
  });
  if (button) {
    button.hidden = false;
    button.addEventListener("click", function () {
      paused = !paused;
      button.textContent = paused ? "▶" : "❚❚";
      button.setAttribute("aria-label", paused ? "Resume the headlines" : "Pause the headlines");
    });
  }
})();

// Flickle's mystery poster: every copy on the page gets its own movie, a
// blurred poster with that movie's real facts, and each visit brings ones
// this reader hasn't seen until the whole list has had a turn.
(function () {
  var cards = [].slice.call(document.querySelectorAll(".mp"));
  var me = document.querySelector('script[src*="assets/script.js"]');
  if (!cards.length || !me || !window.fetch) return;
  var KEY = "clapperboard-mystery-seen";
  var seen = [];
  try { seen = JSON.parse(localStorage.getItem(KEY)) || []; } catch (err) {}
  if (!Array.isArray(seen)) seen = [];

  function fill(card, m) {
    function set(k, v) {
      var b = card.querySelector(".mp-" + k + " b");
      b.textContent = v;
      b.classList.toggle("is-long", String(v).length > 6);
    }
    var img = new Image();
    img.alt = "";
    img.onload = function () {
      var frame = card.querySelector(".mp-poster");
      frame.insertBefore(img, frame.firstChild);
      set("year", m.y); set("rating", m.r); set("genre", m.g); set("runtime", m.t + "m");
      card.classList.add("has-movie");
      card.setAttribute("aria-label", "Guess the movie: " + m.y + ", rated " + m.r + ", " + m.g + ", " + m.t + " minutes");
    };
    img.src = "https://image.tmdb.org/t/p/w185" + m.p;
  }

  fetch(me.src.replace("script.js", "mystery-movies.json")).then(function (r) { return r.json(); }).then(function (all) {
    var used = [];
    function next() {
      var fresh = all.filter(function (m) { return seen.indexOf(m.p) < 0 && used.indexOf(m.p) < 0; });
      if (!fresh.length) {
        seen = [];
        fresh = all.filter(function (m) { return used.indexOf(m.p) < 0; });
        if (!fresh.length) fresh = all;
      }
      var m = fresh[Math.floor(Math.random() * fresh.length)];
      used.push(m.p); seen.push(m.p);
      try { localStorage.setItem(KEY, JSON.stringify(seen.slice(-300))); } catch (err) {}
      return m;
    }
    // Only cards the reader actually reaches use up a movie.
    if (!("IntersectionObserver" in window)) { cards.forEach(function (c) { fill(c, next()); }); return; }
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (e) {
        if (!e.isIntersecting) return;
        io.unobserve(e.target);
        fill(e.target, next());
      });
    }, { rootMargin: "300px" });
    cards.forEach(function (c) { io.observe(c); });
  }).catch(function () {});
})();
