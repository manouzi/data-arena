/* Data Arena — laboratoire : expérience guidée « prédire, puis simuler » (Agent 6).
   Script classique (fonctionne en file://), sans dépendance. Données : window.DA_LAB[id], écrites par
   tools/lab_precompute.py dans assets/lab-data/<id>.js (médiane et p10–p90 sur toutes les graines).

   <div class="lab" data-lab="saturation"></div>     une expérience
   <div data-lab-home></div>                          accueil : liste des expériences et vos prédictions
   Tout élément de la page marqué [data-lab-reveal] est masqué jusqu'à la révélation du résultat. */
(function () {
  "use strict";
  var STORE = "da.lab.v1";
  var NS = "http://www.w3.org/2000/svg";

  // ------------------------------------------------------------------ utilitaires
  function el(tag, attrs, html) {
    var e = document.createElement(tag);
    if (attrs) for (var k in attrs) { if (attrs[k] !== null && attrs[k] !== undefined) e.setAttribute(k, attrs[k]); }
    if (html !== undefined) e.innerHTML = html;
    return e;
  }
  function svg(tag, attrs, text) {
    var e = document.createElementNS(NS, tag);
    for (var k in attrs) e.setAttribute(k, attrs[k]);
    if (text !== undefined) e.textContent = text;
    return e;
  }
  function esc(s) { return String(s).replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; }); }
  function num(x, nd) { return Number(x).toLocaleString("fr-FR", { minimumFractionDigits: nd, maximumFractionDigits: nd }); }
  function fmt(x, unit, delta) {
    if (x === null || x === undefined || !isFinite(x)) return "n.d.";
    var s = delta ? (x > 0 ? "+ " : x < 0 ? "− " : "± ") : (x < 0 ? "−" : "");
    var a = Math.abs(x);
    if (unit === "%") return s + num(a, 1) + (delta ? " pt" + (a >= 2 ? "s" : "") : " %");
    if (unit === "ratio") return s + num(a * 100, 0) + (delta ? " pts" : " %");
    if (unit === "lignes" || unit === "h/mois" || unit === "personnes") return s + num(a, 0) + " " + unit;
    if (unit.indexOf("€") === 0) return s + num(a, 0) + " " + unit;
    return s + num(a, 2) + (unit ? " " + unit : "");
  }
  function bare(x, unit, delta) { // nombre sans unité, pour les intervalles
    var f = fmt(x, unit, delta); return f.replace(/\u00a0(pts?|%|lignes|personnes|h\/mois|€\/mois)$/, "");
  }
  function rng(lo, hi, unit, delta) {
    var u = unit === "ratio" ? (delta ? "pts" : "%") : unit === "%" ? (delta ? "pts" : "%") : unit;
    return bare(lo, unit, delta) + (delta ? " à " : "–") + bare(hi, unit, delta) + "\u00a0" + u;
  }
  function better(key) { // sens souhaité d'un indicateur : 1 monter, -1 baisser, 0 neutre
    if (/^otd/.test(key)) return 1;
    if (/backlog|absenteeism|cost|overtime/.test(key)) return -1;
    return 0;
  }
  function scaleOf(unit) { return unit === "ratio" ? 100 : 1; }
  function unitLabel(unit) { return unit === "ratio" ? "%" : unit; }
  var MOIS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."];
  function dfr(iso) { var p = iso.split("-"); return (+p[2]) + " " + MOIS[+p[1] - 1]; }
  function load() { try { return JSON.parse(localStorage.getItem(STORE) || "{}"); } catch (e) { return {}; } }
  function save(id, rec) { try { var all = load(); all[id] = rec; localStorage.setItem(STORE, JSON.stringify(all)); } catch (e) { /* stockage indisponible */ } }
  function variant(d, id) { for (var i = 0; i < d.variants.length; i++) if (d.variants[i].id === id) return d.variants[i]; return null; }
  function ind(d, key) { for (var i = 0; i < d.indicators.length; i++) if (d.indicators[i].key === key) return d.indicators[i]; return { key: key, label: key, unit: "" }; }

  // ------------------------------------------------------------------ style (jetons du design system uniquement)
  function injectStyle() {
    if (document.getElementById("sim-experience-style")) return;
    var css = [
      ".lab{font-family:var(--font-sans);font-size:var(--text-md);line-height:var(--leading-normal);margin:var(--space-6) 0}",
      ".lab__q{font-family:var(--font-serif);font-size:var(--text-2xl);line-height:var(--leading-snug);font-weight:600;margin:0 0 var(--space-2)}",
      ".lab__meta{color:var(--fg-3);font:500 var(--text-xs) var(--font-mono);letter-spacing:var(--tracking-label);text-transform:uppercase;margin:0 0 var(--space-5)}",
      ".lab__step{border-top:1px solid var(--border);padding:var(--space-5) 0 var(--space-2)}",
      ".lab__step>h3{font-family:var(--font-sans);font-size:var(--text-xs);font-weight:600;letter-spacing:var(--tracking-label);text-transform:uppercase;color:var(--accent);margin:0 0 var(--space-3)}",
      ".lab__step p{margin:0 0 var(--space-3)} .lab__step ul,.lab__step ol{margin:0 0 var(--space-3);padding-left:1.3em} .lab__step li+li{margin-top:var(--space-1)}",
      "ul.lab__variants{display:grid;gap:var(--space-2);margin:var(--space-3) 0;padding:0;list-style:none}",
      ".lab__variants li{padding:var(--space-2) var(--space-3);background:var(--surface);border:1px solid var(--border);border-radius:var(--radius-2);font-size:var(--text-sm)}",
      ".lab__variants b{display:block;color:var(--fg)}",
      ".lab__choices{display:grid;gap:var(--space-2);margin:var(--space-3) 0}",
      ".lab__choice{display:flex;gap:var(--space-3);align-items:flex-start;text-align:left;width:100%;padding:var(--space-3) var(--space-4);background:var(--surface);border:1px solid var(--border-strong);border-radius:var(--radius-2);font:inherit;color:var(--fg);cursor:pointer}",
      ".lab__choice:hover{background:var(--surface-hover)} .lab__choice:focus-visible{outline:2px solid var(--focus);outline-offset:2px}",
      ".lab__choice[aria-pressed=true]{border-color:var(--accent);background:var(--accent-soft);box-shadow:inset 3px 0 0 var(--accent)}",
      ".lab__choice .k{font:600 var(--text-xs) var(--font-mono);color:var(--fg-3);padding-top:2px}",
      ".lab__slider{display:flex;align-items:center;gap:var(--space-4);margin:var(--space-3) 0}",
      ".lab__slider input{flex:1;accent-color:var(--accent)}",
      ".lab__slider output{font:600 var(--text-2xl) var(--font-serif);min-width:5ch;text-align:right;font-variant-numeric:tabular-nums}",
      ".lab__actions{display:flex;gap:var(--space-3);align-items:center;flex-wrap:wrap;margin:var(--space-4) 0 var(--space-2)}",
      ".lab__verdict{border:1px solid var(--border);border-left:3px solid var(--accent);background:var(--surface);padding:var(--space-4) var(--space-5);border-radius:0 var(--radius-2) var(--radius-2) 0;margin:0 0 var(--space-4)}",
      ".lab__verdict.is-good{border-left-color:var(--good)} .lab__verdict.is-bad{border-left-color:var(--warn)}",
      ".lab__verdict .tag{display:inline-block;font:600 var(--text-xs) var(--font-mono);letter-spacing:var(--tracking-label);text-transform:uppercase;margin-bottom:var(--space-2)}",
      ".lab__verdict.is-good .tag{color:var(--good)} .lab__verdict.is-bad .tag{color:var(--warn)}",
      ".lab__tabs{display:flex;flex-wrap:wrap;gap:var(--space-2);margin:0 0 var(--space-3)}",
      ".lab__tab{font:500 var(--text-sm) var(--font-sans);padding:var(--space-1) var(--space-3);border:1px solid var(--border-strong);border-radius:var(--radius-pill);background:var(--surface);color:var(--fg-2);cursor:pointer}",
      ".lab__tab[aria-pressed=true]{background:var(--accent);border-color:var(--accent);color:var(--on-accent)}",
      ".lab__tab:focus-visible{outline:2px solid var(--focus);outline-offset:2px}",
      ".lab__row{display:flex;gap:var(--space-3);align-items:center;flex-wrap:wrap;margin:0 0 var(--space-2);font-size:var(--text-sm);color:var(--fg-2)}",
      ".lab__row select{font:inherit;padding:2px var(--space-2);border:1px solid var(--border-strong);border-radius:var(--radius-1);background:var(--surface);color:var(--fg)}",
      ".lab-chart{position:relative;margin:var(--space-2) 0 var(--space-4)} .lab-chart svg{width:100%;height:auto;display:block;overflow:visible}",
      ".lab-chart .g line{stroke:var(--chart-grid)} .lab-chart .ax{fill:var(--fg-3);font:400 12px var(--font-mono)}",
      ".lab-chart .ttl{fill:var(--fg-2);font:600 13px var(--font-sans)}",
      ".lab-chart .s-base{stroke:var(--series-2);stroke-width:2;fill:none;stroke-dasharray:6 4} .lab-chart .b-base{fill:var(--series-2);opacity:.13}",
      ".lab-chart .s-var{stroke:var(--series-1);stroke-width:2.5;fill:none} .lab-chart .b-var{fill:var(--series-1);opacity:.16}",
      ".lab-chart .lbl-base{fill:var(--series-2);font:600 12px var(--font-sans)} .lab-chart .lbl-var{fill:var(--series-1);font:600 12px var(--font-sans)}",
      ".lab-chart .ann line{stroke:var(--chart-event);stroke-dasharray:3 4} .lab-chart .ann text{fill:var(--chart-event);font:500 12px var(--font-sans);paint-order:stroke;stroke:var(--bg);stroke-width:4px;stroke-linejoin:round}",
      ".lab-chart .ann circle{fill:var(--chart-event)} .lab-chart .pred line{stroke:var(--bad);stroke-width:2} .lab-chart .pred text{fill:var(--bad);font:600 12px var(--font-sans)}",
      ".lab-chart .pred text,.lab-chart .lbl-base,.lab-chart .lbl-var{paint-order:stroke;stroke:var(--bg);stroke-width:4px;stroke-linejoin:round}",
      ".lab-chart .cross{stroke:var(--fg-3)} .lab-chart .dot-var{fill:var(--series-1)} .lab-chart .dot-base{fill:var(--series-2)}",
      ".lab-tip{position:absolute;pointer-events:none;background:var(--fg);color:var(--bg);font-size:var(--text-xs);line-height:1.45;padding:var(--space-2) var(--space-3);border-radius:var(--radius-2);white-space:nowrap;z-index:5}",
      ".lab-table{width:100%;border-collapse:collapse;font-size:var(--text-sm);font-variant-numeric:tabular-nums;margin:var(--space-2) 0 var(--space-4)}",
      ".lab-table th,.lab-table td{text-align:right;padding:var(--space-2) var(--space-3);border-bottom:1px solid var(--border);vertical-align:top}",
      ".lab-table th:first-child,.lab-table td:first-child{text-align:left} .lab-table thead th{border-bottom:1px solid var(--fg);font-weight:650}",
      ".lab-matrix td.worst{font-weight:650;color:var(--bad)} .lab-matrix td.worst .rng{color:var(--bad)}",
      ".lab-table .rng{display:block;color:var(--fg-3);font-size:var(--text-xs)} .lab-table .up{color:var(--good)} .lab-table .down{color:var(--bad)}",
      ".lab-rank{display:grid;grid-template-columns:minmax(0,15rem) 1fr 1fr;gap:var(--space-2) var(--space-3);align-items:center;font-size:var(--text-sm);margin:var(--space-3) 0 var(--space-4)}",
      ".lab-rank .h{font:600 var(--text-xs) var(--font-mono);color:var(--fg-3);letter-spacing:var(--tracking-label);text-transform:uppercase}",
      ".lab-rank .bar{position:relative;height:22px;background:var(--surface-2);border-radius:var(--radius-1)}",
      ".lab-rank .bar span{position:absolute;top:0;bottom:0;left:0;background:var(--series-1);border-radius:var(--radius-1)} .lab-rank .bar.neg span{background:var(--bad)}",
      ".lab-rank .bar em{position:absolute;right:6px;top:2px;font-style:normal;font-size:var(--text-xs);font-variant-numeric:tabular-nums;color:var(--fg)}",
      ".lab-rank .mine{font-weight:650} .lab-rank .mine::after{content:' ← votre choix';color:var(--accent);font-weight:500}",
      ".lab__note{color:var(--fg-3);font-size:var(--text-sm)}",
      ".lab__notes{font-size:var(--text-xs);color:var(--chart-event);margin:var(--space-1) 0 0;padding-left:1.4em}",
      ".lab-scroll{overflow-x:auto;-webkit-overflow-scrolling:touch}",
      ".lab__legend{font-size:var(--text-xs);color:var(--fg-2);margin:0 0 var(--space-1)} .lab__legend .sw{display:inline-block;width:18px;height:0;border-top:2.5px solid var(--series-1);vertical-align:middle;margin:0 4px 0 8px} .lab__legend .sw-base{border-top:2px dashed var(--series-2)}",
      "ol.lab-home{display:grid;gap:var(--space-3);margin:var(--space-5) 0 var(--space-3);padding:0;list-style:none}",
      ".lab-home li{display:grid;grid-template-columns:2.5rem 1fr auto;gap:var(--space-3);align-items:baseline;padding:var(--space-4);background:var(--surface);border:1px solid var(--border);border-radius:var(--radius-2)}",
      ".lab-home .n{font:600 var(--text-xl) var(--font-serif);color:var(--fg-3)} .lab-home a{font-weight:650;font-size:var(--text-lg)}",
      ".lab-home .q{display:block;color:var(--fg-2);font-size:var(--text-sm);margin-top:var(--space-1)} .lab-home .st{font:500 var(--text-xs) var(--font-mono);color:var(--fg-3);text-align:right;white-space:nowrap}",
      ".lab-home .st.ok{color:var(--good)} .lab-home .st.ko{color:var(--warn)}",
      "@media (max-width:640px){.lab-rank{grid-template-columns:1fr}.lab-rank .h{display:none}.lab-home li{grid-template-columns:1fr}.lab-home .n{display:none}}"
    ].join("\n");
    var s = el("style", { id: "sim-experience-style" });
    s.textContent = css;
    document.head.appendChild(s);
  }

  // ------------------------------------------------------------------ graphique temporel
  function timeChart(box, d, key, vid, opts) {
    box.innerHTML = "";
    var I = ind(d, key), sc = scaleOf(I.unit);
    var B = variant(d, "baseline"), V = variant(d, vid);
    var cw = box.clientWidth || 760, narrow = cw < 560;
    var W = narrow ? Math.max(320, cw) : 760, H = narrow ? 260 : 300, m = { l: 44, r: narrow ? 12 : 150, t: 28, b: 34 };
    var iw = W - m.l - m.r, ih = H - m.t - m.b;
    var n = d.dates_week.length;
    var sets = [B.weekly[key], V.weekly[key]];
    var lo = Infinity, hi = -Infinity;
    sets.forEach(function (s) { ["p10", "p90", "p50"].forEach(function (q) { s[q].forEach(function (v) { if (v !== null) { lo = Math.min(lo, v * sc); hi = Math.max(hi, v * sc); } }); }); });
    if (opts && opts.pred !== undefined && opts.predKey === key) { lo = Math.min(lo, opts.pred); hi = Math.max(hi, opts.pred); }
    var pad = (hi - lo) * 0.08 || 1; lo -= pad; hi += pad;
    if (I.unit === "%" && hi > 100) hi = 100;
    if (lo < 0 && I.unit !== "%" ) lo = Math.min(0, lo);
    var x = function (i) { return m.l + (n === 1 ? 0 : i * iw / (n - 1)); };
    var y = function (v) { return m.t + ih - (v - lo) / (hi - lo) * ih; };
    var s = svg("svg", { viewBox: "0 0 " + W + " " + H, role: "img", "aria-label": I.label + " : " + B.label + " et " + V.label + ", médiane par semaine et intervalle p10–p90" });
    s.appendChild(svg("text", { x: m.l, y: 14, "class": "ttl" }, I.label + (narrow ? "" : " (" + unitLabel(I.unit) + ", moyenne de la semaine)")));
    var g = svg("g", { "class": "g" }), ticks = niceTicks(lo, hi, 5);
    ticks.forEach(function (t) {
      g.appendChild(svg("line", { x1: m.l, x2: m.l + iw, y1: y(t), y2: y(t) }));
      s.appendChild(svg("text", { x: m.l - 8, y: y(t) + 4, "text-anchor": "end", "class": "ax" }, num(t, Math.abs(hi - lo) < 5 ? 1 : 0)));
    });
    s.insertBefore(g, s.firstChild.nextSibling);
    var lastM = "";
    d.dates_week.forEach(function (dt, i) {
      var mo = dt.slice(0, 7);
      if (mo !== lastM) { lastM = mo; s.appendChild(svg("text", { x: x(i), y: H - 10, "class": "ax" }, MOIS[+dt.slice(5, 7) - 1])); }
    });
    function band(w, cls) {
      var up = [], dn = [];
      for (var i = 0; i < n; i++) { if (w.p90[i] !== null && w.p10[i] !== null) { up.push(x(i) + "," + y(w.p90[i] * sc)); dn.unshift(x(i) + "," + y(w.p10[i] * sc)); } }
      if (up.length) s.appendChild(svg("polygon", { points: up.concat(dn).join(" "), "class": cls }));
    }
    function line(w, cls) {
      var dd = "", pen = false;
      for (var i = 0; i < n; i++) { var v = w.p50[i]; if (v === null) { pen = false; continue; } dd += (pen ? "L" : "M") + x(i).toFixed(1) + "," + y(v * sc).toFixed(1); pen = true; }
      s.appendChild(svg("path", { d: dd, "class": cls }));
    }
    var same = vid === "baseline";
    band(B.weekly[key], "b-base"); if (!same) band(V.weekly[key], "b-var");
    line(B.weekly[key], "s-base"); if (!same) line(V.weekly[key], "s-var");
    // libellés directs en bout de courbe, écartés s'ils se chevauchent
    var yb = y(lastVal(B.weekly[key].p50) * sc), yv = y(lastVal(V.weekly[key].p50) * sc);
    if (!same && Math.abs(yb - yv) < 28) { if (yb < yv) { yb -= (28 - (yv - yb)) / 2; yv = yb + 28; } else { yv -= (28 - (yb - yv)) / 2; yb = yv + 28; } }
    if (!narrow) {
      wrapLabel(s, m.l + iw + 8, yb, B.label, "lbl-base");
      if (!same) wrapLabel(s, m.l + iw + 8, yv, V.label, "lbl-var");
    }
    // moments clés (en mode étroit : repères numérotés, libellés sous le graphique)
    var notes = [];
    (d.chart.annotations || []).forEach(function (a, k) {
      if (a.variants && a.variants.indexOf(vid) < 0) return;
      var i = d.dates_week.indexOf(a.x); if (i < 0) return;
      var ga = svg("g", { "class": "ann" });
      ga.appendChild(svg("line", { x1: x(i), x2: x(i), y1: m.t + 4, y2: m.t + ih }));
      if (narrow) {
        notes.push(a.label);
        ga.appendChild(svg("circle", { cx: x(i), cy: m.t + 8, r: 8 }));
        ga.appendChild(svg("text", { x: x(i), y: m.t + 12, "text-anchor": "middle", style: "fill:var(--bg);stroke:none;font-weight:700" }, String(notes.length)));
      } else {
        var tx = x(i) + 6, anchor = "start";
        if (x(i) > m.l + iw * 0.62) { tx = x(i) - 6; anchor = "end"; }
        ga.appendChild(svg("text", { x: tx, y: m.t + 14 + k * 16, "text-anchor": anchor }, a.label));
      }
      s.appendChild(ga);
    });
    // infobulle
    var cross = svg("line", { "class": "cross", x1: 0, x2: 0, y1: m.t, y2: m.t + ih, visibility: "hidden" });
    s.appendChild(cross);
    var hit = svg("rect", { x: m.l, y: m.t, width: iw, height: ih, fill: "transparent" });
    s.appendChild(hit);
    if (narrow) box.appendChild(el("p", { "class": "lab__legend" }, '<span class="sw sw-base"></span>' + esc(B.label) + (same ? "" : ' <span class="sw sw-var"></span>' + esc(V.label))));
    box.appendChild(s);
    if (notes.length) box.appendChild(el("ol", { "class": "lab__notes" }, notes.map(function (t) { return "<li>" + esc(t) + "</li>"; }).join("")));
    var tip = el("div", { "class": "lab-tip", hidden: "" }); box.appendChild(tip);
    function move(ev) {
      var r = s.getBoundingClientRect(), px = (ev.clientX - r.left) * W / r.width;
      var i = Math.max(0, Math.min(n - 1, Math.round((px - m.l) / iw * (n - 1))));
      cross.setAttribute("x1", x(i)); cross.setAttribute("x2", x(i)); cross.setAttribute("visibility", "visible");
      var bv = B.weekly[key].p50[i], vv = V.weekly[key].p50[i];
      tip.innerHTML = "Semaine du " + dfr(d.dates_week[i]) + "<br><b>" + esc(B.label) + "</b> : " + fmt(bv, I.unit) + (same ? "" : "<br><b>" + esc(V.label) + "</b> : " + fmt(vv, I.unit));
      tip.hidden = false;
      var left = x(i) / W * r.width; tip.style.left = Math.min(left + 12, r.width - tip.offsetWidth - 4) + "px"; tip.style.top = "30px";
    }
    hit.addEventListener("mousemove", move);
    hit.addEventListener("mouseleave", function () { tip.hidden = true; cross.setAttribute("visibility", "hidden"); });
  }
  function lastVal(a) { for (var i = a.length - 1; i >= 0; i--) if (a[i] !== null) return a[i]; return 0; }
  function wrapLabel(s, x0, y0, text, cls) {
    var words = text.split(" "), lines = [""], maxc = 21;
    words.forEach(function (w) { var cur = lines[lines.length - 1]; if ((cur + " " + w).trim().length > maxc && cur) lines.push(w); else lines[lines.length - 1] = (cur + " " + w).trim(); });
    lines = lines.slice(0, 4);
    var t = svg("text", { x: x0, y: y0 - (lines.length - 1) * 7 + 4, "class": cls });
    lines.forEach(function (ln, i) { var sp = svg("tspan", { x: x0, dy: i ? 14 : 0 }, ln); t.appendChild(sp); });
    s.appendChild(t);
  }
  function niceTicks(lo, hi, n) {
    var span = hi - lo, step = Math.pow(10, Math.floor(Math.log10(span / n))), err = span / n / step;
    if (err >= 7.5) step *= 10; else if (err >= 3.5) step *= 5; else if (err >= 1.5) step *= 2;
    var out = [], t = Math.ceil(lo / step) * step;
    for (; t <= hi + 1e-9; t += step) out.push(+t.toFixed(6));
    return out;
  }

  // ------------------------------------------------------------------ balayage (indicateur en fonction d'un levier)
  function sweepChart(box, d, key, pred) {
    var sw = d.sweep, I = ind(d, key), sc = scaleOf(I.unit);
    var S = sw.summary[key], xs = sw.x, n = xs.length;
    var cw = box.clientWidth || 760, narrow = cw < 560;
    var W = narrow ? Math.max(320, cw) : 760, H = narrow ? 260 : 300, m = { l: 44, r: 16, t: 28, b: 40 }, iw = W - m.l - m.r, ih = H - m.t - m.b;
    var lo = Infinity, hi = -Infinity;
    ["p10", "p50", "p90"].forEach(function (q) { S[q].forEach(function (v) { if (v !== null) { lo = Math.min(lo, v * sc); hi = Math.max(hi, v * sc); } }); });
    if (I.unit === "%") { lo = Math.max(0, Math.floor(lo / 10) * 10); hi = Math.min(100, Math.ceil(hi / 10) * 10); }
    var x0 = xs[0], x1 = xs[n - 1];
    var x = function (v) { return m.l + (v - x0) / (x1 - x0) * iw; };
    var y = function (v) { return m.t + ih - (v - lo) / (hi - lo) * ih; };
    var s = svg("svg", { viewBox: "0 0 " + W + " " + H, role: "img", "aria-label": I.label + " en fonction de : " + sw.label + " (médiane et p10–p90 de " + d.seeds.length + " saisons simulées)" });
    s.appendChild(svg("text", { x: m.l, y: 14, "class": "ttl" }, narrow ? I.label + " selon le volume" : I.label + " (" + unitLabel(I.unit) + ", moyenne sur six mois) selon le volume"));
    var g = svg("g", { "class": "g" });
    niceTicks(lo, hi, 5).forEach(function (t) { g.appendChild(svg("line", { x1: m.l, x2: m.l + iw, y1: y(t), y2: y(t) })); s.appendChild(svg("text", { x: m.l - 8, y: y(t) + 4, "text-anchor": "end", "class": "ax" }, num(t, 0))); });
    s.appendChild(g);
    xs.forEach(function (v) { if (Math.abs(v * 10 - Math.round(v * 10)) < 1e-6 && (!narrow || Math.round(v * 10) % 2 === 0)) s.appendChild(svg("text", { x: x(v), y: H - 18, "text-anchor": "middle", "class": "ax" }, "× " + num(v, 1))); });
    s.appendChild(svg("text", { x: m.l + iw, y: H - 2, "text-anchor": "end", "class": "ax" }, sw.label));
    var up = [], dn = [], dd = "";
    for (var i = 0; i < n; i++) { up.push(x(xs[i]) + "," + y(S.p90[i] * sc)); dn.unshift(x(xs[i]) + "," + y(S.p10[i] * sc)); dd += (i ? "L" : "M") + x(xs[i]).toFixed(1) + "," + y(S.p50[i] * sc).toFixed(1); }
    s.appendChild(svg("polygon", { points: up.concat(dn).join(" "), "class": "b-var" }));
    s.appendChild(svg("path", { d: dd, "class": "s-var" }));
    for (i = 0; i < n; i++) s.appendChild(svg("circle", { cx: x(xs[i]), cy: y(S.p50[i] * sc), r: 3, "class": "dot-var" }));
    (d.chart.sweep_annotations || []).forEach(function (a, k) {
      var ga = svg("g", { "class": "ann" });
      ga.appendChild(svg("line", { x1: x(a.x), x2: x(a.x), y1: m.t + 4, y2: m.t + ih }));
      var right = x(a.x) > m.l + iw * 0.6;
      ga.appendChild(svg("text", { x: x(a.x) + (right ? -6 : 6), y: m.t + ih - 10 - k * 16, "text-anchor": right ? "end" : "start" }, a.label));
      s.appendChild(ga);
    });
    if (pred && pred.key === key && pred.x !== undefined) {
      var gp = svg("g", { "class": "pred" });
      gp.appendChild(svg("line", { x1: x(pred.x) - 10, x2: x(pred.x) + 10, y1: y(pred.value), y2: y(pred.value) }));
      gp.appendChild(svg("text", { x: x(pred.x) + 14, y: y(pred.value) + 4 }, "votre prédiction"));
      s.appendChild(gp);
    }
    box.innerHTML = ""; box.appendChild(s);
  }

  // ------------------------------------------------------------------ tableau de synthèse
  function summaryTable(d, vid, win) {
    var B = variant(d, "baseline"), V = variant(d, vid);
    var h = '<div class="lab-scroll"><table class="lab-table"><thead><tr><th>Indicateur (six mois)</th><th>' + esc(B.label) + "</th><th>" + esc(V.label) + "</th><th>Écart apparié</th></tr></thead><tbody>";
    d.indicators.forEach(function (I) {
      var b = B.summary[win][I.key], v = V.summary[win][I.key], dl = V.delta[win][I.key];
      var tiny = I.unit === "%" ? 0.05 : I.unit === "ratio" ? 0.005 : 0.5;
      var sg = Math.abs(dl.p50) < tiny ? 0 : better(I.key) * (dl.p50 > 0 ? 1 : -1), cls = sg > 0 ? "up" : sg < 0 ? "down" : "";
      h += "<tr><td>" + esc(I.label) + "</td><td>" + fmt(b.p50, I.unit) + '<span class="rng">' + rng(b.p10, b.p90, I.unit) + "</span></td><td>" + fmt(v.p50, I.unit) + '<span class="rng">' + rng(v.p10, v.p90, I.unit) + '</span></td><td class="' + cls + '">' + (vid === "baseline" ? "—" : fmt(dl.p50, I.unit, true) + '<span class="rng">' + rng(dl.p10, dl.p90, I.unit, true) + "</span>") + "</td></tr>";
    });
    return h + '</tbody></table></div><p class="lab__note">Médiane de ' + d.seeds.length + " saisons simulées ; en petit, l'intervalle p10–p90 (huit saisons sur dix s'y trouvent). L'écart apparié compare chaque saison à elle-même, mêmes tirages, avant et après la décision. En vert : l'indicateur évolue dans le sens souhaité ; en rouge : dans le sens contraire ; l'utilisation n'est pas colorée, car ni sa hausse ni sa baisse ne sont bonnes en soi. Au-delà de 100 %, elle inclut les heures supplémentaires.</p>";
  }

  // ------------------------------------------------------------------ matrice variantes × indicateurs (chart.bars)
  function matrix(d) {
    var keys = d.chart.bars, win = d.summary_window || "all", hl = d.chart.highlight_min || [];
    var h = '<div class="lab-scroll"><table class="lab-table lab-matrix"><thead><tr><th>Situation (médiane sur six mois)</th>' + keys.map(function (k) { return "<th>" + esc(ind(d, k).label) + "</th>"; }).join("") + "</tr></thead><tbody>";
    d.variants.forEach(function (v) {
      var worst = null;
      hl.forEach(function (k) { var x = v.summary[win][k].p50; if (worst === null || x < v.summary[win][worst].p50) worst = k; });
      h += "<tr><td>" + esc(v.label) + "</td>" + keys.map(function (k) {
        var I = ind(d, k), x = v.summary[win][k].p50;
        return "<td" + (k === worst ? ' class="worst"' : "") + ">" + fmt(x, I.unit) + (k === worst ? '<span class="rng">le plus en retard</span>' : "") + "</td>";
      }).join("") + "</tr>";
    });
    return h + "</tbody></table></div>";
  }

  // ------------------------------------------------------------------ classement (type pick_variant)
  function ranking(d, crit, mine) {
    var win = d.summary_window || "all", I = ind(d, crit.indicator), B = variant(d, "baseline");
    var rows = d.variants.filter(function (v) { return v.id !== "baseline"; }).map(function (v) {
      return { v: v, med: v.delta[win][I.key].p50, low: v.summary[win][I.key].p10 - B.summary[win][I.key].p10 };
    });
    var key = crit.stat === "p10" ? "low" : "med";
    rows.sort(function (a, b) { return b[key] - a[key]; });
    var mx = Math.max.apply(null, rows.map(function (r) { return Math.max(Math.abs(r.med), Math.abs(r.low)); })) || 1;
    var h = '<div class="lab-rank"><span class="h">Intervention</span><span class="h">Gain médian</span><span class="h">Gain sur la saison difficile (p10)</span>';
    rows.forEach(function (r) {
      h += '<span class="' + (r.v.id === mine ? "mine" : "") + '">' + esc(r.v.label) + "</span>";
      [r.med, r.low].forEach(function (val) {
        h += '<span class="bar' + (val < 0 ? " neg" : "") + '" role="img" aria-label="' + fmt(val, I.unit, true) + '"><span style="width:' + (Math.abs(val) / mx * 72).toFixed(1) + '%"></span><em>' + fmt(val, I.unit, true) + "</em></span>";
      });
    });
    return { html: h + "</div>", best: rows[0].v };
  }

  // ------------------------------------------------------------------ expérience
  function mount(root) {
    var id = root.getAttribute("data-lab"), d = (window.DA_LAB || {})[id];
    if (!d) { root.innerHTML = '<div class="state state--error"><p class="state__title">Données de l\'expérience absentes</p><p class="state__body">Lancez <code>uv run python tools/lab_precompute.py ' + esc(id) + "</code> puis reconstruisez le portail.</p></div>"; return; }
    root.classList.add("lab");
    var P = d.prediction, typ = P.type || "choice", rec = load()[id], choice = null, value = null;
    var others = d.variants.filter(function (v) { return v.id !== "baseline"; });
    var h = '<p class="lab__q">' + esc(d.question) + "</p>";
    h += '<p class="lab__meta">' + "Expérience : ≈ " + d.duration_min + " min (texte de la page non compris) · modèle « entrepôt école » · " + d.seeds.length + " saisons simulées · " + d.concepts.map(esc).join(" · ") + "</p>";
    h += '<section class="lab__step"><h3>1 · La situation</h3>' + d.setup_html + '<ul class="lab__variants"><li><b>' + esc(variant(d, "baseline").label) + "</b>Situation de référence.</li>" + others.map(function (v) { return "<li><b>" + esc(v.label) + "</b>" + (v.description_html || "").replace(/<\/?p>/g, "") + "</li>"; }).join("") + "</ul></section>";
    h += '<section class="lab__step lab__predict"><h3>2 · Votre prédiction, avant de voir le résultat</h3>' + P.prompt_html + '<div class="lab__input"></div><div class="lab__actions"><button type="button" class="btn btn--primary lab__go" disabled>Révéler le résultat</button><button type="button" class="btn btn--ghost btn--sm lab__skip">Voir sans prédire</button></div><p class="lab__note">Écrire une prédiction, même fausse, rend le résultat plus mémorable (effet de test). Votre réponse reste dans ce navigateur.</p></section>';
    h += '<section class="lab__step lab__result" hidden><h3>3 · Ce que donne le moteur</h3><div class="lab__verdict"></div><div class="lab-chart lab__sweep"></div><div class="lab__tabs" role="group" aria-label="Variante affichée"></div><div class="lab__row"><label>Indicateur <select class="lab__ind"></select></label></div><div class="lab-chart lab__chart"></div><div class="lab__rank"></div><div class="lab__matrix"></div><div class="lab__table"></div></section>';
    h += '<section class="lab__step lab__understand" hidden><h3>4 · Que regarder</h3>' + d.observe_html + "</section>";
    h += '<section class="lab__step lab__understand" hidden><h3>5 · Ce qui s\'est passé, et pourquoi</h3>' + d.explanation_html + "</section>";
    h += '<section class="lab__step lab__understand" hidden><h3>6 · Ce que le modèle simplifie</h3>' + d.model_limits_html + '</section>';
    h += '<section class="lab__step lab__understand" hidden><h3>7 · Et chez vous ?</h3>' + d.transfer_question_html + "</section>";
    root.innerHTML = h;
    var q = function (sel) { return root.querySelector(sel); };
    var go = q(".lab__go"), input = q(".lab__input");

    if (typ === "number") {
      var N = P.number, I0 = ind(d, N.indicator);
      value = rec && rec.value !== undefined ? rec.value : N["default"];
      input.innerHTML = '<div class="lab__slider"><input type="range" min="' + N.min + '" max="' + N.max + '" step="' + N.step + '" value="' + value + '" aria-label="Votre prédiction : ' + esc(I0.label) + '"><output>' + num(value, 0) + " " + unitLabel(I0.unit) + "</output></div>";
      var r = input.querySelector("input"), o = input.querySelector("output");
      r.addEventListener("input", function () { value = +r.value; o.textContent = num(value, 0) + " " + unitLabel(I0.unit); go.disabled = false; });
      go.disabled = false;
    } else {
      var opts = typ === "pick_variant" ? others.map(function (v) { return { id: v.id, label: v.label }; }) : P.choices;
      input.innerHTML = '<div class="lab__choices" role="group">' + opts.map(function (c, i) { return '<button type="button" class="lab__choice" aria-pressed="false" data-id="' + esc(c.id) + '"><span class="k">' + String.fromCharCode(65 + i) + "</span><span>" + esc(c.label) + "</span></button>"; }).join("") + "</div>";
      Array.prototype.forEach.call(input.querySelectorAll(".lab__choice"), function (b) {
        b.addEventListener("click", function () {
          choice = b.getAttribute("data-id");
          Array.prototype.forEach.call(input.querySelectorAll(".lab__choice"), function (x) { x.setAttribute("aria-pressed", x === b ? "true" : "false"); });
          go.disabled = false;
        });
      });
      if (rec && rec.choice) { var pre = input.querySelector('[data-id="' + rec.choice + '"]'); if (pre) pre.click(); }
    }
    go.addEventListener("click", function () { reveal(true); });
    q(".lab__skip").addEventListener("click", function () { reveal(false); });

    var curVar = d.chart.default_variant || others[0].id, curKey = d.chart.primary || d.indicators[0].key;
    function reveal(withPred) {
      var win = d.summary_window || "all", ver = q(".lab__verdict"), ok = null, html = "";
      if (!withPred) {
        html = '<span class="tag">Sans prédiction</span><p>Vous avez choisi de voir le résultat directement. Vous pourrez revenir prédire plus tard : la réponse ne change pas, mais votre regard, si.</p>';
      } else if (typ === "number") {
        var V = variant(d, P.number.variant), I = ind(d, P.number.indicator), s = V.summary[win][I.key];
        var actual = s.p50 * scaleOf(I.unit), gap = value - actual, inside = value >= s.p10 * scaleOf(I.unit) && value <= s.p90 * scaleOf(I.unit);
        ok = Math.abs(gap) <= 2.5;
        html = '<span class="tag">' + (ok ? "Prédiction juste" : "Écart de " + num(Math.abs(gap), 1) + " pts") + "</span><p>Vous aviez prédit <b>" + num(value, 0) + " " + unitLabel(I.unit) + "</b> pour « " + esc(V.label) + " ». Le moteur donne <b>" + fmt(s.p50, I.unit) + "</b> en médiane, entre " + fmt(s.p10, I.unit) + " et " + fmt(s.p90, I.unit) + " selon les saisons. " + (inside ? "Votre valeur est dans la plage des saisons simulées." : gap > 0 ? "Votre intuition était plus optimiste que toutes les saisons simulées, sauf une sur dix au plus." : "Votre intuition était plus pessimiste que la plupart des saisons simulées.") + "</p>";
        curVar = P.number.variant; curKey = I.key;
      } else if (typ === "pick_variant") {
        var R = ranking(d, P.criterion, choice), best = R.best;
        ok = best.id === choice;
        html = '<span class="tag">' + (ok ? "Prédiction juste" : "Le moteur en désigne une autre") + "</span><p>Vous aviez choisi <b>" + esc(variant(d, choice).label) + "</b>. Sur le critère retenu (saison difficile, p10), l'intervention la plus efficace est <b>" + esc(best.label) + "</b>.</p>";
        curVar = choice;
      } else {
        var mine = null, truth = null;
        P.choices.forEach(function (c) { if (c.id === choice) mine = c; if (c.true) truth = c; });
        ok = !!(mine && mine.true);
        html = '<span class="tag">' + (ok ? "Prédiction juste" : "Prédiction démentie") + "</span><p>Vous aviez répondu : <b>" + esc(mine.label) + "</b>." + (ok ? "" : " Le moteur donne raison à : <b>" + esc(truth ? truth.label : "aucune des réponses") + "</b>.") + "</p>" + (truth ? truth.feedback_html : "");
      }
      ver.className = "lab__verdict" + (ok === true ? " is-good" : ok === false ? " is-bad" : "");
      ver.innerHTML = html;
      if (withPred) save(id, { choice: choice, value: value, ok: ok, at: new Date().toISOString().slice(0, 10) });
      q(".lab__result").hidden = false;
      Array.prototype.forEach.call(root.querySelectorAll(".lab__understand"), function (x) { x.hidden = false; });
      Array.prototype.forEach.call(document.querySelectorAll("[data-lab-reveal]"), function (x) { x.hidden = false; });
      if (d.sweep) {
        var sb = q(".lab__sweep");
        var pv = (withPred && typ === "number") ? { key: P.number.indicator, value: value, x: (variant(d, P.number.variant).overrides || {})[d.sweep.lever] } : null;
        lastPred = pv;
        sweepChart(sb, d, d.sweep.indicators[0], pv);
        var cap = el("p", { "class": "lab__note" }, "Chaque point : médiane de " + d.seeds.length + " saisons simulées à ce volume ; la bande couvre huit saisons sur dix. Plus bas : la même chose dans le temps, semaine par semaine.");
        sb.insertAdjacentElement("afterend", cap);
      }
      if (typ === "pick_variant") q(".lab__rank").innerHTML = ranking(d, P.criterion, choice).html + '<p class="lab__note">Gain médian : écart apparié médian sur ' + d.seeds.length + " saisons. Saison difficile : écart entre les p10 (la saison qui fait pire que neuf sur dix), avec et sans l'intervention.</p>";
      if (d.chart.bars) q(".lab__matrix").innerHTML = matrix(d);
      buildTabs(); draw();
      q(".lab__result").scrollIntoView({ behavior: "smooth", block: "start" });
      q(".lab__predict .lab__actions").hidden = true;
    }
    function buildTabs() {
      var t = q(".lab__tabs"); t.innerHTML = "";
      others.forEach(function (v) {
        var b = el("button", { type: "button", "class": "lab__tab", "aria-pressed": v.id === curVar ? "true" : "false" }, esc(v.label));
        b.addEventListener("click", function () { curVar = v.id; buildTabs(); draw(); });
        t.appendChild(b);
      });
      var sel = q(".lab__ind"); sel.innerHTML = "";
      d.indicators.forEach(function (I) { if (I.chart === false) return; var o = el("option", { value: I.key }, esc(I.label)); if (I.key === curKey) o.selected = true; sel.appendChild(o); });
      sel.onchange = function () { curKey = sel.value; draw(); };
    }
    var rz = null;
    window.addEventListener("resize", function () { if (q(".lab__result").hidden) return; clearTimeout(rz); rz = setTimeout(function () { draw(); if (d.sweep) sweepChart(q(".lab__sweep"), d, d.sweep.indicators[0], lastPred); }, 150); });
    var lastPred = null;
    function draw() {
      timeChart(q(".lab__chart"), d, curKey, curVar, { pred: typ === "number" ? value : undefined, predKey: typ === "number" ? P.number.indicator : null });
      q(".lab__table").innerHTML = summaryTable(d, curVar, d.summary_window || "all");
    }
  }

  // ------------------------------------------------------------------ accueil du laboratoire
  function mountHome(root) {
    var all = window.DA_LAB || {}, rec = load();
    var list = Object.keys(all).map(function (k) { return all[k]; });
    var order = (root.getAttribute("data-order") || "").split(",");
    list.sort(function (a, b) { return order.indexOf(a.id) - order.indexOf(b.id); });
    var done = 0, good = 0;
    var h = '<ol class="lab-home">';
    list.forEach(function (d, i) {
      var r = rec[d.id], st = "à faire", cls = "";
      if (r && r.ok !== null && r.ok !== undefined) { done++; if (r.ok) { good++; st = "prédiction juste · " + r.at; cls = "ok"; } else { st = "prédiction démentie · " + r.at; cls = "ko"; } }
      h += '<li><span class="n">' + (i + 1) + '</span><span><a href="' + esc(d.id) + '.html">' + esc(d.title) + '</a><span class="q">' + esc(d.question) + " · " + d.duration_min + ' min</span></span><span class="st ' + cls + '">' + st + "</span></li>";
    });
    h += "</ol>";
    h += '<p class="lab__note">' + (done ? "Vos prédictions dans ce navigateur : " + good + " juste" + (good > 1 ? "s" : "") + " sur " + done + ". Ce score de calibration est le seul qu'on ne peut pas tricher : il mesure l'écart entre votre intuition et le modèle." : "Aucune prédiction enregistrée dans ce navigateur pour l'instant.") + "</p>";
    root.innerHTML = h;
  }

  function init() {
    injectStyle();
    Array.prototype.forEach.call(document.querySelectorAll("[data-lab-reveal]"), function (x) { x.hidden = true; });
    Array.prototype.forEach.call(document.querySelectorAll("[data-lab]"), mount);
    Array.prototype.forEach.call(document.querySelectorAll("[data-lab-home]"), mountHome);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init); else init();
})();
