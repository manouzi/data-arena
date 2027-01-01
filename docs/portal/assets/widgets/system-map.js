/* Vue système interactive (Agent 4) — widget partagé par le portail et l'application.
 * Script classique (pas de module ES) pour fonctionner aussi en file://. Aucune dépendance.
 *
 *   var map = DASystemMap.mount(element, data, { level: 0, maxLevel: 2, title: "…" });
 *   map.update(data, { maxLevel }) ; map.destroy()
 *
 * data = { nodes:[{id,label,kind,level,summary,inputs[],outputs[],depends_on[],if_changed}],
 *          edges:[{from,to,label,kind,polarity?,level}] }   (format de system-view.json, CONTRACTS §5)
 * Les nœuds sont de vrais boutons HTML (focus, clavier, lecteurs d'écran) posés sur un calque SVG qui trace les liens.
 */
(function (global) {
  "use strict";
  var KINDS = [
    ["external", "Externes"], ["actor", "Acteurs"], ["department", "Départements"], ["process", "Processus"],
    ["stock", "Stocks"], ["flow", "Flux"], ["system", "Systèmes"]
  ];
  var KIND_LABEL = { external: "externe", actor: "acteur", department: "département", process: "processus", stock: "stock", flow: "flux", system: "système" };
  var EDGE = {
    data: { label: "données", color: "var(--series-1)", dash: "" },
    material: { label: "matière", color: "var(--series-2)", dash: "" , width: 3 },
    money: { label: "argent", color: "var(--series-3)", dash: "7 4" },
    information: { label: "information", color: "var(--fg-3)", dash: "2 4" },
    causal: { label: "causal", color: "var(--series-4)", dash: "10 3 2 3" }
  };
  var LEVELS = ["Vue d'ensemble", "Fonctionnement détaillé", "Boucles causales"];

  var CSS = "" +
    ".sm{font-family:var(--font-sans,system-ui);color:var(--fg);--sm-node-w:132px}" +
    ".sm__bar{display:flex;flex-wrap:wrap;gap:12px 24px;align-items:center;margin-bottom:12px;font-size:14px}" +
    ".sm__bar fieldset{border:0;margin:0;padding:0;display:flex;gap:6px 14px;flex-wrap:wrap;align-items:center}" +
    ".sm__bar legend{float:left;margin-right:8px;font:500 12px var(--font-mono,monospace);letter-spacing:.08em;text-transform:uppercase;color:var(--fg-3)}" +
    ".sm__bar label{display:inline-flex;gap:6px;align-items:center;cursor:pointer;color:var(--fg-2)}" +
    ".sm__bar label.is-locked{opacity:.5;cursor:not-allowed}" +
    ".sm__sw{display:inline-block;width:22px;height:0;border-top:2px solid}" +
    ".sm__body{display:grid;grid-template-columns:minmax(0,1fr) 280px;gap:20px;align-items:start}" +
    ".sm{container-type:inline-size}" +
    "@container (max-width:1180px){.sm__body{grid-template-columns:1fr}}" +
    "@media (max-width:900px){.sm__body{grid-template-columns:1fr}}" +
    ".sm__canvas{position:relative;overflow-x:auto;border:1px solid var(--border);border-radius:var(--radius-2,4px);background:var(--surface);padding:16px 104px 16px 16px}" +
    ".sm__cols{position:relative;z-index:1;display:grid;grid-auto-flow:column;grid-auto-columns:minmax(var(--sm-node-w),1fr);gap:32px;min-width:min-content}" +
    ".sm__col{display:flex;flex-direction:column;gap:14px;justify-content:center}" +
    ".sm__colh{font:500 12px var(--font-mono,monospace);letter-spacing:.08em;text-transform:uppercase;color:var(--fg-3);margin-bottom:4px}" +
    ".sm__node{appearance:none;text-align:left;width:100%;min-height:44px;padding:8px 12px;border:1px solid var(--border-strong);border-radius:var(--radius-2,4px);background:var(--bg);color:var(--fg);font:600 14px/1.25 var(--font-sans,system-ui);cursor:pointer;transition:opacity 120ms,border-color 120ms,box-shadow 120ms}" +
    ".sm__node small{display:block;font:400 12px var(--font-mono,monospace);color:var(--fg-3);margin-top:2px}" +
    ".sm__node:hover{border-color:var(--accent)}" +
    ".sm__node[aria-pressed=true]{border-color:var(--accent);box-shadow:0 0 0 2px var(--accent) inset;background:var(--accent-soft)}" +
    ".sm__node.is-dim{opacity:.32}" +
    ".sm__node.is-new{border-style:dashed}" +
    ".sm__node[data-kind=external]{border-radius:22px}" +
    ".sm__node[data-kind=stock]{border-width:1px 1px 4px}" +
    ".sm__node[data-kind=actor]{border-left-width:4px}" +
    ".sm__svg{position:absolute;left:0;top:0;z-index:0;pointer-events:none;overflow:visible}" +
    ".sm__svg path{fill:none;transition:opacity 120ms}" +
    ".sm__svg .is-dim{opacity:.12}" +
    ".sm__svg text{font:500 12px var(--font-sans,system-ui);fill:var(--fg)}" +
    ".sm__svg .lbl-bg{fill:var(--surface);stroke:none}" +
    ".sm__detail{border-top:2px solid var(--fg);padding-top:12px;font-size:15px;line-height:1.5}" +
    ".sm__detail h3{font:600 22px/1.2 var(--font-serif,Georgia);margin:4px 0 8px}" +
    ".sm__detail h4{font:500 12px var(--font-mono,monospace);letter-spacing:.08em;text-transform:uppercase;color:var(--fg-3);margin:16px 0 6px}" +
    ".sm__detail ul{margin:0;padding-left:1.1em}.sm__detail li{margin:2px 0}" +
    ".sm__detail .sm__if{border-left:3px solid var(--warn);background:var(--warn-soft);padding:8px 12px;margin-top:6px}" +
    ".sm__detail button.sm__link{appearance:none;border:0;background:none;padding:0;color:var(--accent);text-decoration:underline;text-underline-offset:.18em;cursor:pointer;font:inherit}" +
    ".sm__kind{font:500 12px var(--font-mono,monospace);letter-spacing:.08em;text-transform:uppercase;color:var(--accent)}" +
    ".sm__empty{color:var(--fg-2)}" +
    ".sm__sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}";

  function injectCss() {
    if (document.getElementById("da-sysmap-css")) return;
    var s = document.createElement("style");
    s.id = "da-sysmap-css";
    s.textContent = CSS;
    document.head.appendChild(s);
  }
  function el(tag, attrs, children) {
    var e = document.createElement(tag);
    if (attrs) Object.keys(attrs).forEach(function (k) {
      if (k === "text") e.textContent = attrs[k];
      else if (k.slice(0, 2) === "on") e.addEventListener(k.slice(2), attrs[k]);
      else if (attrs[k] !== null && attrs[k] !== undefined && attrs[k] !== false) e.setAttribute(k, attrs[k]);
    });
    (children || []).forEach(function (c) { if (c) e.appendChild(typeof c === "string" ? document.createTextNode(c) : c); });
    return e;
  }
  function svg(tag, attrs) {
    var e = document.createElementNS("http://www.w3.org/2000/svg", tag);
    Object.keys(attrs || {}).forEach(function (k) { if (attrs[k] !== null && attrs[k] !== undefined) e.setAttribute(k, attrs[k]); });
    return e;
  }

  function mount(container, data, opts) {
    injectCss();
    opts = opts || {};
    var state = {
      data: data || { nodes: [], edges: [] },
      maxLevel: opts.maxLevel != null ? opts.maxLevel : 2,
      level: opts.level != null ? opts.level : 0,
      kinds: Object.keys(EDGE).reduce(function (o, k) { o[k] = true; return o; }, {}),
      selected: null
    };
    var root = el("div", { class: "sm" });
    container.innerHTML = "";
    container.appendChild(root);
    var ro = null;

    function visible() {
      var nodes = state.data.nodes.filter(function (n) { return (n.level || 0) <= state.level; });
      var ids = {}; nodes.forEach(function (n) { ids[n.id] = n; });
      var edges = state.data.edges.filter(function (e) { return (e.level || 0) <= state.level && ids[e.from] && ids[e.to] && state.kinds[e.kind || "information"]; });
      return { nodes: nodes, edges: edges, byId: ids };
    }

    // Ordonnancement dans chaque colonne : heuristique du barycentre (réduit les croisements).
    function columns(v) {
      var cols = KINDS.map(function (k) { return { kind: k[0], label: k[1], nodes: v.nodes.filter(function (n) { return (n.kind || "system") === k[0]; }) }; })
        .filter(function (c) { return c.nodes.length; });
      var pos = {};
      function index() { cols.forEach(function (c) { c.nodes.forEach(function (n, i) { pos[n.id] = i / Math.max(1, c.nodes.length - 1); }); }); }
      index();
      for (var pass = 0; pass < 4; pass++) {
        cols.forEach(function (c) {
          c.nodes.sort(function (a, b) {
            function bary(n) {
              var ns = v.edges.filter(function (e) { return e.from === n.id || e.to === n.id; }).map(function (e) { return pos[e.from === n.id ? e.to : e.from]; });
              return ns.length ? ns.reduce(function (x, y) { return x + y; }, 0) / ns.length : pos[n.id];
            }
            return bary(a) - bary(b);
          });
        });
        index();
      }
      return cols;
    }

    function neighbours(v, id) {
      var s = {}; s[id] = true;
      v.edges.forEach(function (e) { if (e.from === id) s[e.to] = true; if (e.to === id) s[e.from] = true; });
      return s;
    }

    function render() {
      root.innerHTML = "";
      var v = visible();
      // ---- barre : niveaux + filtres de liens
      var bar = el("div", { class: "sm__bar" });
      var lv = el("fieldset", {}, [el("legend", { text: "Niveau" })]);
      LEVELS.forEach(function (name, i) {
        var locked = i > state.maxLevel;
        var inp = el("input", { type: "radio", name: "sm-level-" + uid, value: i, checked: i === state.level ? "checked" : null, disabled: locked ? "disabled" : null,
          onchange: function () { state.level = i; state.selected = null; render(); } });
        lv.appendChild(el("label", { class: locked ? "is-locked" : "", title: locked ? "Se débloque en progressant dans la mission" : "" }, [inp, (i) + " · " + name + (locked ? " (verrouillé)" : "")]));
      });
      bar.appendChild(lv);
      var fk = el("fieldset", {}, [el("legend", { text: "Liens" })]);
      Object.keys(EDGE).forEach(function (k) {
        if (!state.data.edges.some(function (e) { return (e.kind || "information") === k; })) return;
        var inp = el("input", { type: "checkbox", checked: state.kinds[k] ? "checked" : null, onchange: function (ev) { state.kinds[k] = ev.target.checked; render(); } });
        var sw = el("span", { class: "sm__sw", style: "border-top-color:" + EDGE[k].color + ";border-top-style:" + (EDGE[k].dash ? "dashed" : "solid") + (EDGE[k].width ? ";border-top-width:" + EDGE[k].width + "px" : "") });
        fk.appendChild(el("label", {}, [inp, sw, EDGE[k].label]));
      });
      bar.appendChild(fk);
      root.appendChild(bar);

      var body = el("div", { class: "sm__body" });
      var canvas = el("div", { class: "sm__canvas" });
      var colsEl = el("div", { class: "sm__cols", role: "group", "aria-label": (opts.title || "Vue système") + " : " + v.nodes.length + " éléments, " + v.edges.length + " liens" });
      var nb = state.selected ? neighbours(v, state.selected) : null;
      var nodeEls = {};
      columns(v).forEach(function (c) {
        var col = el("div", { class: "sm__col" }, [el("div", { class: "sm__colh", text: c.label })]);
        c.nodes.forEach(function (n) {
          var b = el("button", {
            type: "button", class: "sm__node" + (nb && !nb[n.id] ? " is-dim" : "") + ((n.level || 0) > 0 && (n.level || 0) === state.level ? " is-new" : ""),
            "data-kind": n.kind || "system", "data-id": n.id, "aria-pressed": state.selected === n.id ? "true" : "false",
            onclick: function () { state.selected = state.selected === n.id ? null : n.id; render(); focusNode(n.id); }
          }, [n.label, el("small", { text: KIND_LABEL[n.kind] || n.kind || "" })]);
          nodeEls[n.id] = b;
          col.appendChild(b);
        });
        colsEl.appendChild(col);
      });
      var layer = svg("svg", { class: "sm__svg", "aria-hidden": "true" });
      var defs = svg("defs");
      Object.keys(EDGE).forEach(function (k) {
        var m = svg("marker", { id: "sm-arrow-" + uid + "-" + k, viewBox: "0 0 10 10", refX: 9, refY: 5, markerWidth: 7, markerHeight: 7, orient: "auto-start-reverse" });
        m.appendChild(svg("path", { d: "M0,1 L9,5 L0,9 z", fill: EDGE[k].color }));
        defs.appendChild(m);
      });
      layer.appendChild(defs);
      canvas.appendChild(layer);
      canvas.appendChild(colsEl);
      body.appendChild(canvas);
      body.appendChild(detail(v));
      root.appendChild(body);

      function draw() {
        while (layer.childNodes.length > 1) layer.removeChild(layer.lastChild);
        var cb = canvas.getBoundingClientRect();
        layer.setAttribute("width", canvas.scrollWidth);
        layer.setAttribute("height", canvas.scrollHeight);
        var labels = [];
        v.edges.forEach(function (e) {
          var a = nodeEls[e.from], b = nodeEls[e.to];
          if (!a || !b) return;
          var ra = a.getBoundingClientRect(), rb = b.getBoundingClientRect();
          var ox = -cb.left + canvas.scrollLeft, oy = -cb.top + canvas.scrollTop;
          var x1, y1 = ra.top + ra.height / 2 + oy, x2, y2 = rb.top + rb.height / 2 + oy, d;
          if (Math.abs(ra.left - rb.left) < 4) { // même colonne : arc sur la droite
            x1 = ra.right + ox; x2 = rb.right + ox;
            var bulge = 36 + Math.abs(y2 - y1) * 0.15;
            d = "M" + x1 + "," + y1 + " C" + (x1 + bulge) + "," + y1 + " " + (x2 + bulge) + "," + y2 + " " + x2 + "," + y2;
          } else if (ra.left < rb.left) {
            x1 = ra.right + ox; x2 = rb.left + ox;
            var dx = (x2 - x1) / 2;
            d = "M" + x1 + "," + y1 + " C" + (x1 + dx) + "," + y1 + " " + (x2 - dx) + "," + y2 + " " + x2 + "," + y2;
          } else {
            x1 = ra.left + ox; x2 = rb.right + ox;
            var dx2 = (x1 - x2) / 2;
            d = "M" + x1 + "," + y1 + " C" + (x1 - dx2) + "," + (y1 + 18) + " " + (x2 + dx2) + "," + (y2 + 18) + " " + x2 + "," + y2;
          }
          var st = EDGE[e.kind || "information"] || EDGE.information;
          var on = state.selected && (e.from === state.selected || e.to === state.selected);
          var p = svg("path", { d: d, stroke: st.color, "stroke-width": (st.width || 2) + (on ? 0.5 : 0), "stroke-dasharray": st.dash || null,
            "marker-end": "url(#sm-arrow-" + uid + "-" + (e.kind || "information") + ")", class: state.selected && !on ? "is-dim" : null });
          layer.appendChild(p);
          if (on || (!state.selected && e.polarity)) {
            var mx = (x1 + x2) / 2, my = (y1 + y2) / 2;
            labels.push({ x: mx, y: my, t: (e.polarity ? "(" + e.polarity + ") " : "") + (on ? (e.label || "") : "") });
          }
        });
        labels.forEach(function (l) {
          if (!l.t.trim()) return;
          var w = l.t.length * 6.6 + 10;
          layer.appendChild(svg("rect", { class: "lbl-bg", x: l.x - w / 2, y: l.y - 10, width: w, height: 18, rx: 3 }));
          var t = svg("text", { x: l.x, y: l.y + 4, "text-anchor": "middle" });
          t.textContent = l.t;
          layer.appendChild(t);
        });
      }
      requestAnimationFrame(draw);
      if (ro) ro.disconnect();
      if (global.ResizeObserver) { ro = new ResizeObserver(function () { requestAnimationFrame(draw); }); ro.observe(canvas); }
      canvas.addEventListener("scroll", function () { requestAnimationFrame(draw); });
    }

    function focusNode(id) {
      var b = root.querySelector('.sm__node[data-id="' + (global.CSS && CSS.escape ? CSS.escape(id) : id) + '"]');
      if (b) b.focus();
    }

    function detail(v) {
      var box = el("aside", { class: "sm__detail", "aria-live": "polite" });
      var n = state.selected && v.byId[state.selected];
      if (!n) {
        box.appendChild(el("div", { class: "sm__kind", text: LEVELS[state.level] }));
        box.appendChild(el("h3", { text: opts.title || "Vue système" }));
        box.appendChild(el("p", { class: "sm__empty", text: "Sélectionnez un élément pour voir son rôle, ce qu'il reçoit, ce qu'il produit, ce dont il dépend, et ce qui se passerait si on le modifiait." }));
        box.appendChild(el("p", { class: "sm__empty", text: v.nodes.length + " éléments · " + v.edges.length + " liens affichés." + (state.level < state.maxLevel ? " Un niveau plus détaillé est disponible." : "") }));
        return box;
      }
      function link(id) {
        var t = v.byId[id];
        if (!t) return el("span", { text: id });
        return el("button", { type: "button", class: "sm__link", onclick: function () { state.selected = id; render(); focusNode(id); } }, [t.label]);
      }
      function list(title, items) {
        if (!items || !items.length) return;
        box.appendChild(el("h4", { text: title }));
        var ul = el("ul");
        items.forEach(function (it) { ul.appendChild(el("li", {}, [typeof it === "string" ? it : it])); });
        box.appendChild(ul);
      }
      box.appendChild(el("div", { class: "sm__kind", text: (KIND_LABEL[n.kind] || n.kind || "") + " · niveau " + (n.level || 0) }));
      box.appendChild(el("h3", { text: n.label }));
      if (n.summary) box.appendChild(el("p", { text: n.summary }));
      list("Entrées", n.inputs);
      list("Sorties", n.outputs);
      list("Dépend de", (n.depends_on || []).map(link));
      var inc = v.edges.filter(function (e) { return e.to === n.id; }), out = v.edges.filter(function (e) { return e.from === n.id; });
      list("Reçoit de", inc.map(function (e) { var li = el("span"); li.appendChild(link(e.from)); li.appendChild(document.createTextNode(" — " + (e.label || "") + " (" + ((EDGE[e.kind] || {}).label || e.kind) + (e.polarity ? ", effet " + e.polarity : "") + ")")); return li; }));
      list("Agit sur", out.map(function (e) { var li = el("span"); li.appendChild(link(e.to)); li.appendChild(document.createTextNode(" — " + (e.label || "") + " (" + ((EDGE[e.kind] || {}).label || e.kind) + (e.polarity ? ", effet " + e.polarity : "") + ")")); return li; }));
      if (n.if_changed) {
        box.appendChild(el("h4", { text: "Si on le modifie" }));
        box.appendChild(el("p", { class: "sm__if", text: n.if_changed }));
      }
      box.appendChild(el("p", {}, [el("button", { type: "button", class: "sm__link", onclick: function () { var id = state.selected; state.selected = null; render(); focusNode(id); } }, ["Désélectionner"])]));
      return box;
    }

    var uid = Math.random().toString(36).slice(2, 8);
    root.addEventListener("keydown", function (e) { if (e.key === "Escape" && state.selected) { var id = state.selected; state.selected = null; render(); focusNode(id); } });
    render();
    return {
      update: function (d, o) { state.data = d || state.data; if (o && o.maxLevel != null) state.maxLevel = o.maxLevel; if (o && o.level != null) state.level = o.level; if (state.level > state.maxLevel) state.level = state.maxLevel; render(); },
      select: function (id) { state.selected = id; render(); },
      destroy: function () { if (ro) ro.disconnect(); container.innerHTML = ""; }
    };
  }

  global.DASystemMap = { mount: mount, EDGE: EDGE, LEVELS: LEVELS };
  // Montage automatique dans le portail : <div data-system-map data-src-var="DA_SYSTEM_MAP" data-level="0" data-max-level="2"></div>
  function auto() {
    var els = document.querySelectorAll("[data-system-map]");
    Array.prototype.forEach.call(els, function (node) {
      var d = global[node.getAttribute("data-src-var") || "DA_SYSTEM_MAP"];
      if (!d) { node.textContent = "Vue système indisponible (données absentes)."; return; }
      mount(node, d, { level: +(node.getAttribute("data-level") || 0), maxLevel: +(node.getAttribute("data-max-level") || 2), title: node.getAttribute("data-title") || "Vue système" });
    });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", auto); else auto();
})(window);
