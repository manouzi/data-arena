/* Portail Data Arena — comportements (Agent 4). Script classique : fonctionne en file:// comme en http.
 * Thème clair/sombre (clé da.theme, partagée avec l'application), niveau de lecture mémorisé (da.level),
 * temps de lecture, table des matières active, infobulles du glossaire, recherche locale plein texte. */
(function () {
  "use strict";
  var root = document.documentElement;
  var ROOT = document.body.getAttribute("data-root") || "";
  function store(k, v) { try { if (v === undefined) return localStorage.getItem(k); localStorage.setItem(k, v); } catch (e) { return null; } }

  // ---------------------------------------------------------------- thème
  var tbtn = document.querySelector(".theme-toggle");
  if (tbtn) {
    var sync = function () { tbtn.setAttribute("aria-pressed", root.getAttribute("data-theme") === "dark" ? "true" : "false"); };
    sync();
    tbtn.addEventListener("click", function () {
      var next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
      root.setAttribute("data-theme", next); store("da.theme", next); sync();
    });
  }

  // ---------------------------------------------------------------- menu des espaces (petits écrans)
  var mbtn = document.querySelector(".masthead__menu"), snav = document.getElementById("spaces-nav");
  if (mbtn && snav) mbtn.addEventListener("click", function () { var o = snav.classList.toggle("open"); mbtn.setAttribute("aria-expanded", o ? "true" : "false"); });

  // ---------------------------------------------------------------- niveaux de lecture
  var doc = document.querySelector(".doc");
  var sw = document.querySelector(".level-switch");
  function applyLevel(level) {
    if (!doc) return;
    var present = sw ? (sw.getAttribute("data-levels") || "").split(" ").filter(Boolean) : [];
    var shown = level;
    var note = doc.querySelector(".level-missing");
    if (level !== "tout" && present.length && present.indexOf(level) < 0) {
      // la page n'a pas ce niveau : on montre le plus proche, et on le dit
      var order = ["directeur", "apprenant", "architecte"];
      var i = order.indexOf(level);
      shown = present.slice().sort(function (a, b) { return Math.abs(order.indexOf(a) - i) - Math.abs(order.indexOf(b) - i); })[0];
      if (note) { note.hidden = false; note.textContent = "Cette page n'a pas de version « " + level + " » : version « " + shown + " » affichée."; }
    } else if (note) note.hidden = true;
    root.setAttribute("data-level", shown);
    if (sw) Array.prototype.forEach.call(sw.querySelectorAll("input"), function (inp) { inp.checked = inp.value === level; });
    var mins = {};
    try { mins = JSON.parse(doc.getAttribute("data-minutes") || "{}"); } catch (e) {}
    var rt = doc.querySelector(".reading-time");
    if (rt) rt.textContent = "Lecture : " + (mins[shown] || mins.tout || 1) + " min" + (shown !== "tout" && mins[shown] ? " (niveau " + shown + ")" : "");
    Array.prototype.forEach.call(document.querySelectorAll(".toc li[data-level]"), function (li) {
      li.hidden = shown !== "tout" && li.getAttribute("data-level") !== shown;
    });
  }
  if (doc && doc.getAttribute("data-levels-on") === "true") {
    applyLevel(store("da.level") || "apprenant");
    if (sw) sw.addEventListener("change", function (e) { if (e.target.name === "level") { store("da.level", e.target.value); applyLevel(e.target.value); } });
  } else if (doc) {
    root.setAttribute("data-level", "tout");
  }

  // ---------------------------------------------------------------- table des matières active
  var tocLinks = document.querySelectorAll(".toc a");
  if (tocLinks.length && "IntersectionObserver" in window) {
    var map = {};
    Array.prototype.forEach.call(tocLinks, function (a) { map[a.getAttribute("href").slice(1)] = a; });
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (en) {
        if (en.isIntersecting) {
          Array.prototype.forEach.call(tocLinks, function (a) { a.removeAttribute("aria-current"); });
          var a = map[en.target.id]; if (a) a.setAttribute("aria-current", "true");
        }
      });
    }, { rootMargin: "0px 0px -70% 0px" });
    Object.keys(map).forEach(function (id) { var h = document.getElementById(id); if (h) io.observe(h); });
  }

  // ---------------------------------------------------------------- glossaire : infobulles
  function norm(s) { return String(s || "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase().trim(); }
  var G = {};
  (window.DA_GLOSSARY || []).forEach(function (g) { G[norm(g.term)] = g; (g.aliases || []).forEach(function (a) { G[norm(a)] = g; }); });
  var tip = null;
  function showTip(el) {
    var key = el.getAttribute("data-term") || el.textContent;
    var g = G[norm(key)];
    if (!g) return;
    hideTip();
    tip = document.createElement("div");
    tip.className = "tooltip gloss-tip"; tip.setAttribute("role", "tooltip"); tip.id = "gloss-tip";
    var b = document.createElement("b"); b.textContent = g.term;
    tip.appendChild(b); tip.appendChild(document.createTextNode(" — " + g.definition));
    document.body.appendChild(tip);
    var r = el.getBoundingClientRect();
    var left = Math.min(window.scrollX + r.left, window.scrollX + document.documentElement.clientWidth - tip.offsetWidth - 12);
    tip.style.left = Math.max(8, left) + "px";
    tip.style.top = (window.scrollY + r.bottom + 8) + "px";
    el.setAttribute("aria-describedby", "gloss-tip");
  }
  function hideTip() { if (tip) { tip.remove(); tip = null; } }
  Array.prototype.forEach.call(document.querySelectorAll("dfn[data-term], a.term, abbr.term"), function (el) {
    var g = G[norm(el.getAttribute("data-term") || el.textContent)];
    if (!g) { el.classList.add("term--unknown"); return; }
    el.classList.add("term");
    if (el.tagName === "A" && !el.getAttribute("href")) el.setAttribute("href", ROOT + "glossaire.html#" + g.id);
    if (el.tagName !== "A") el.setAttribute("tabindex", "0");
    el.addEventListener("mouseenter", function () { showTip(el); });
    el.addEventListener("mouseleave", hideTip);
    el.addEventListener("focus", function () { showTip(el); });
    el.addEventListener("blur", hideTip);
  });
  document.addEventListener("keydown", function (e) { if (e.key === "Escape") hideTip(); });

  // ---------------------------------------------------------------- recherche locale
  var q = document.getElementById("q"), box = document.getElementById("search-results");
  var IDX = (window.DA_SEARCH || []).map(function (d) {
    return { d: d, t: norm(d.t), s: norm(d.s), h: norm((d.h || []).join(" ")), g: norm((d.g || []).join(" ")), x: norm(d.x) };
  });
  function search(query) {
    var terms = norm(query).split(/\s+/).filter(function (w) { return w.length > 1; });
    if (!terms.length) return [];
    var out = [];
    IDX.forEach(function (it) {
      var score = 0, all = true;
      terms.forEach(function (w) {
        var s = 0;
        if (it.t.indexOf(w) >= 0) s += 10;
        if (it.g.indexOf(w) >= 0) s += 6;
        if (it.h.indexOf(w) >= 0) s += 4;
        if (it.s.indexOf(w) >= 0) s += 3;
        if (it.x.indexOf(w) >= 0) s += 1;
        if (!s) all = false;
        score += s;
      });
      if (all && score) out.push({ it: it, score: score });
    });
    return out.sort(function (a, b) { return b.score - a.score; }).slice(0, 12);
  }
  function snippet(it, terms) {
    var x = it.d.x || it.d.s || "";
    var nx = norm(x), pos = -1;
    terms.some(function (w) { pos = nx.indexOf(w); return pos >= 0; });
    if (pos < 0) return it.d.s || x.slice(0, 140);
    var start = Math.max(0, pos - 60);
    return (start ? "… " : "") + x.slice(start, start + 160) + " …";
  }
  var active = -1;
  function render(results, query) {
    box.innerHTML = "";
    active = -1;
    if (!query.trim()) { box.hidden = true; q.setAttribute("aria-expanded", "false"); return; }
    var terms = norm(query).split(/\s+/).filter(Boolean);
    if (!results.length) {
      var p = document.createElement("p"); p.className = "search-empty"; p.textContent = "Aucun résultat pour « " + query + " ». Essayez un mot plus court ou un synonyme.";
      box.appendChild(p);
    }
    results.forEach(function (r, i) {
      var a = document.createElement("a");
      a.href = ROOT + r.it.d.u; a.className = "search-hit"; a.setAttribute("role", "option"); a.id = "hit-" + i;
      var sp = document.createElement("span"); sp.className = "search-hit__space"; sp.textContent = r.it.d.sp;
      var t = document.createElement("span"); t.className = "search-hit__title"; t.textContent = r.it.d.t;
      var s = document.createElement("span"); s.className = "search-hit__snip"; s.textContent = snippet(r.it, terms);
      a.appendChild(sp); a.appendChild(t); a.appendChild(s);
      box.appendChild(a);
    });
    box.hidden = false; q.setAttribute("aria-expanded", "true");
  }
  if (q && box) {
    q.addEventListener("input", function () { render(search(q.value), q.value); });
    q.addEventListener("keydown", function (e) {
      var hits = box.querySelectorAll(".search-hit");
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        if (!hits.length) return;
        active = (active + (e.key === "ArrowDown" ? 1 : -1) + hits.length) % hits.length;
        Array.prototype.forEach.call(hits, function (h, i) { h.setAttribute("aria-selected", i === active ? "true" : "false"); });
        q.setAttribute("aria-activedescendant", hits[active].id);
        hits[active].scrollIntoView({ block: "nearest" });
      } else if (e.key === "Enter" && active >= 0 && hits[active]) { e.preventDefault(); location.href = hits[active].href; }
      else if (e.key === "Escape") { q.value = ""; render([], ""); q.blur(); }
    });
    document.addEventListener("click", function (e) { if (!box.contains(e.target) && e.target !== q) { box.hidden = true; q.setAttribute("aria-expanded", "false"); } });
    document.addEventListener("keydown", function (e) {
      if (e.key === "/" && document.activeElement && !/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)) { e.preventDefault(); q.focus(); }
    });
  }
})();
