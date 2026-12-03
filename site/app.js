/* kunji website: theme toggle, mobile menu, copy buttons, live stats, terminal demo. */
(function () {
  "use strict";
  var root = document.documentElement;
  var THEME_KEY = "starlight-theme"; // same key as the docs, so both stay in sync

  // Theme -----------------------------------------------------------------------
  function setTheme(theme) {
    root.dataset.theme = theme;
    try { localStorage.setItem(THEME_KEY, theme); } catch (e) {}
    document.querySelectorAll(".theme-btn").forEach(function (b) {
      b.setAttribute("aria-pressed", theme === "dark" ? "true" : "false");
    });
  }
  document.querySelectorAll(".theme-btn").forEach(function (btn) {
    btn.setAttribute("aria-pressed", root.dataset.theme === "dark" ? "true" : "false");
    btn.addEventListener("click", function () {
      setTheme(root.dataset.theme === "dark" ? "light" : "dark");
    });
  });

  // Header: shadow line when scrolled, mobile menu --------------------------------
  var header = document.querySelector(".site-header");
  if (header) {
    var onScroll = function () { header.classList.toggle("scrolled", window.scrollY > 4); };
    window.addEventListener("scroll", onScroll, { passive: true });
    onScroll();
    var menuBtn = header.querySelector(".menu-btn");
    var close = function () { header.classList.remove("open"); if (menuBtn) menuBtn.setAttribute("aria-expanded", "false"); };
    if (menuBtn) {
      menuBtn.addEventListener("click", function () {
        var open = !header.classList.contains("open");
        header.classList.toggle("open", open);
        menuBtn.setAttribute("aria-expanded", open ? "true" : "false");
      });
      header.querySelectorAll(".nav a").forEach(function (a) { a.addEventListener("click", close); });
      document.addEventListener("keydown", function (e) { if (e.key === "Escape") close(); });
    }
  }

  // Install command: macOS/Linux or Windows tab (Windows visitors get Windows first) ------
  var osTabs = document.querySelectorAll(".install-os [data-os]");
  function showOs(os) {
    osTabs.forEach(function (t) { t.setAttribute("aria-selected", t.getAttribute("data-os") === os ? "true" : "false"); });
    document.querySelectorAll("[data-os-panel]").forEach(function (p) { p.hidden = p.getAttribute("data-os-panel") !== os; });
  }
  osTabs.forEach(function (t) { t.addEventListener("click", function () { showOs(t.getAttribute("data-os")); }); });
  if (osTabs.length && /Win/i.test(navigator.userAgent || "")) showOs("win");

  // Copy buttons -------------------------------------------------------------------
  document.querySelectorAll("[data-copy]").forEach(function (btn) {
    var label = btn.textContent;
    btn.addEventListener("click", function () {
      var text = btn.getAttribute("data-copy");
      var done = function () { btn.textContent = btn.getAttribute("data-copied") || "Copied"; setTimeout(function () { btn.textContent = label; }, 1600); };
      if (navigator.clipboard && window.isSecureContext) {
        navigator.clipboard.writeText(text).then(done, function () { fallback(text); done(); });
      } else { fallback(text); done(); }
    });
  });
  function fallback(text) {
    var t = document.createElement("textarea");
    t.value = text; t.setAttribute("readonly", ""); t.style.position = "absolute"; t.style.left = "-9999px";
    document.body.appendChild(t); t.select();
    try { document.execCommand("copy"); } catch (e) {}
    document.body.removeChild(t);
  }

  // Live GitHub stars and latest version (silent on failure) -------------------------
  function cached(key, url, pick, done) {
    try { var hit = sessionStorage.getItem(key); if (hit) return done(hit); } catch (e) {}
    fetch(url, { headers: { Accept: "application/json" } })
      .then(function (r) { return r.ok ? r.json() : Promise.reject(); })
      .then(function (d) { var v = pick(d); if (v == null) return; try { sessionStorage.setItem(key, v); } catch (e) {} done(String(v)); })
      .catch(function () {});
  }
  cached("kunji-stars", "https://api.github.com/repos/testwithsuraj/kunji", function (d) { return d.stargazers_count; }, function (n) {
    document.querySelectorAll("[data-stars]").forEach(function (el) {
      el.querySelector("[data-stars-count]").textContent = Number(n) >= 1000 ? (Number(n) / 1000).toFixed(1) + "k" : n;
      el.hidden = false;
    });
  });
  cached("kunji-version", "https://pypi.org/pypi/kunji/json", function (d) { return d.info && d.info.version; }, function (v) {
    document.querySelectorAll("[data-version]").forEach(function (el) {
      el.textContent = (el.getAttribute("data-version") || "Version") + " " + v;
    });
  });

  // Terminal demo: one short chat, replayed in a loop --------------------------------------
  var screen = document.getElementById("screen");
  if (!screen) return;
  var reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  function strip(title, head, row) {
    var h = head.map(function (c) { return "<th" + (c.opt ? ' class="opt"' : "") + ">" + c.t + "</th>"; }).join("");
    var r = row.map(function (c) { return "<td" + (c.cls ? ' class="' + c.cls + '"' : "") + ">" + c.t + "</td>"; }).join("");
    return '<div class="strip"><span class="chip">' + title + "</span><table><tr>" + h + "</tr><tr>" + r + "</tr></table></div>";
  }
  var gap = '<div class="gap"></div>';
  var STEPS = [
    { sh: "kunji chat -m anthropic:claude-sonnet" },
    { you: "write a regex for an Indian PIN code" },
    { stream: "^[1-9][0-9]{5}$ (six digits, and the first one can't be 0.)" },
    { html: '<p class="ln dim ans">claude-sonnet · 19 in · 18 out · $0.0003 · 0.9s</p>' + gap, wait: 500 },
    { you: "/cost" },
    { html: strip("Cost", [{ t: "Session" }, { t: "Today" }, { t: "Price / 1M", opt: 1 }],
        [{ t: "$0.0003" }, { t: "$0.12" }, { t: "$3 in · $15 out", cls: "opt" }]), wait: 1400 },
  ];

  var run = 0, visible = true;

  function el(html) { var d = document.createElement("div"); d.innerHTML = html; return Array.prototype.slice.call(d.childNodes); }
  function sleep(ms, id) { return new Promise(function (r) { setTimeout(function () { r(id === run); }, ms); }); }
  function line(cls, text) { var p = document.createElement("p"); p.className = "ln " + cls; p.textContent = text || ""; screen.appendChild(p); return p; }

  function renderStatic() {
    screen.innerHTML = "";
    STEPS.forEach(function (s) {
      if (s.html) el(s.html).forEach(function (n) { screen.appendChild(n); });
      if (s.sh) line("sh", s.sh);
      if (s.you) line("you", s.you);
      if (s.stream) line("ans", s.stream);
    });
  }

  async function play() {
    var id = ++run;
    if (reduce) { renderStatic(); return; }
    screen.innerHTML = "";
    for (var s = 0; s < STEPS.length; s++) {
      var st = STEPS[s];
      while (!visible) { if (!(await sleep(300, id))) return; }
      if (st.html) { el(st.html).forEach(function (n) { screen.appendChild(n); }); if (!(await sleep(st.wait || 300, id))) return; }
      if (st.sh || st.you) {
        var text = st.sh || st.you, p = line(st.sh ? "sh" : "you", "");
        for (var c = 1; c <= text.length; c++) { p.textContent = text.slice(0, c); if (!(await sleep(text.length > 60 ? 14 : 34, id))) return; }
        if (!(await sleep(350, id))) return;
      }
      if (st.stream) {
        var a = line("ans", ""), words = st.stream.split(" ");
        for (var w = 1; w <= words.length; w++) { a.textContent = words.slice(0, w).join(" "); if (!(await sleep(60, id))) return; }
      }
    }
    line("you", "").innerHTML = '<span class="caret">&nbsp;</span>';
    if (await sleep(4000, id)) play();
  }

  if ("IntersectionObserver" in window) {
    new IntersectionObserver(function (entries) { visible = entries[0].isIntersecting; }).observe(screen);
  }
  var pauseBtn = document.querySelector("[data-pause]");
  if (pauseBtn) {
    if (reduce) pauseBtn.hidden = true;
    var paused = false;
    pauseBtn.addEventListener("click", function () {
      paused = !paused;
      pauseBtn.textContent = pauseBtn.getAttribute(paused ? "data-play" : "data-pause");
      if (paused) { run++; renderStatic(); } else { play(); }
    });
  }
  play();
})();
