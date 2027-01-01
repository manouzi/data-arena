"""Construit le portail documentaire de Data Arena (Agent 4). Python standard uniquement.

    uv run python docs/portal/build.py [--src docs/portal/src] [--out docs/portal/site]

Entrées (CONTRACTS §10) :
  docs/portal/src/<espace>/<page>.html   fragments commençant par <!--meta {...} -->, sections data-level facultatives
  docs/portal/glossary.json              [{term, aliases[], definition, space?, page?}]
  docs/portal/changelog.json             [{date, title, summary_md?, items[]?, pages[]?}]   (facultatif)
  docs/portal/data/system-map.json       vue système du produit (format system-view.json)
  docs/portal/theme/                     gabarit (page.html, portal.css, portal.js, spaces.json)
  docs/portal/assets/                    widgets et ressources (copiés tels quels)
  web/shared/                            design system (jetons, polices, composants), copié dans site/assets/shared

Sortie : docs/portal/site/ — s'ouvre aussi en file:// (scripts classiques, données en .js, liens relatifs, aucun fetch).
"""
from __future__ import annotations

import argparse
import html
import json
import re
import shutil
import sys
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
WPM = 220  # mots par minute, lecture attentive d'un texte technique en français
LEVELS = [("directeur", "Directeur", "2 minutes : utilité, valeur, conséquences"),
          ("apprenant", "Apprenant", "exemples, analogies, schémas, exercices"),
          ("architecte", "Architecte", "mécanismes, décisions, limites, alternatives")]
META_RE = re.compile(r"^\s*<!--\s*meta\s*(\{.*?\})\s*-->", re.S)


# ----------------------------------------------------------------------------- outils
def slugify(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-") or "section"


def strip_tags(s: str) -> str:
    s = re.sub(r"<(script|style)\b.*?</\1>", " ", s, flags=re.S | re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


def words(s: str) -> int:
    return len(strip_tags(s).split())


def minutes(n_words: int) -> int:
    return max(1, round(n_words / WPM))


def esc(s) -> str:
    return html.escape(str(s), quote=True)


def fr_date(iso: str) -> str:
    mois = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"]
    try:
        y, m, d = (int(x) for x in iso[:10].split("-"))
        return f"{d}{'er' if d == 1 else ''} {mois[m - 1]} {y}"
    except Exception:
        return iso


def level_attr(t: dict) -> str:
    return f' data-level="{t["data_level"]}"' if t.get("data_level") else ""


def js_data(var: str, obj) -> str:
    return f"window.{var} = {json.dumps(obj, ensure_ascii=False, separators=(',', ':'))};\n"


# ----------------------------------------------------------------------------- modèle
@dataclass
class Page:
    src: Path
    space: str
    slug: str
    meta: dict
    body: str
    toc: list = field(default_factory=list)
    levels_present: list = field(default_factory=list)
    minutes_by_level: dict = field(default_factory=dict)
    text: str = ""

    @property
    def title(self) -> str:
        return self.meta.get("title", self.slug)

    @property
    def url(self) -> str:  # relatif à la racine du site
        return f"{self.space}/{self.slug}.html"

    @property
    def order(self):
        return (self.meta.get("order", 999), self.title)


def load_pages(src: Path, warn) -> list[Page]:
    pages = []
    for f in sorted(src.glob("*/*.html")):
        raw = f.read_text(encoding="utf-8")
        m = META_RE.match(raw)
        if not m:
            warn(f"{f.relative_to(src)} : méta absente, page ignorée")
            continue
        try:
            meta = json.loads(m.group(1))
        except json.JSONDecodeError as e:
            warn(f"{f.relative_to(src)} : méta JSON invalide ({e}), page ignorée")
            continue
        space = meta.get("space") or f.parent.name
        if space != f.parent.name:
            warn(f"{f.relative_to(src)} : espace de la méta ({space}) ≠ dossier ({f.parent.name}) ; le dossier fait foi")
            space = f.parent.name
        pages.append(Page(src=f, space=space, slug=f.stem, meta=meta, body=raw[m.end():].strip()))
    return pages


def process(p: Page) -> None:
    """Ancre les titres, construit la table des matières, calcule les temps de lecture par niveau."""
    used = set()

    def anchor(m):
        tag, attrs, inner = m.group(1), m.group(2) or "", m.group(3)
        idm = re.search(r'\bid="([^"]+)"', attrs)
        if idm:
            hid = idm.group(1)
        else:
            base = slugify(strip_tags(inner))
            hid, k = base, 2
            while hid in used:
                hid, k = f"{base}-{k}", k + 1
            attrs += f' id="{hid}"'
        used.add(hid)
        # niveau de la section englobante (déterminé ensuite par position)
        p.toc.append({"level": int(tag[1]), "id": hid, "text": strip_tags(inner), "pos": m.start()})
        return f"<{tag}{attrs}>{inner}</{tag}>"

    p.body = re.sub(r"<(h[23])(\s[^>]*)?>(.*?)</\1>", anchor, p.body, flags=re.S)
    sections = [(m.start(), m.end(), m.group(1)) for m in re.finditer(r'<section[^>]*\bdata-level="([a-z]+)"[^>]*>', p.body)]
    # fin approximative de chaque section : début de la suivante (les sections de niveau ne s'imbriquent pas)
    spans = []
    for i, (s, _e, lvl) in enumerate(sections):
        end = sections[i + 1][0] if i + 1 < len(sections) else len(p.body)
        spans.append((s, end, lvl))
    for t in p.toc:
        t["data_level"] = next((lvl for s, e, lvl in spans if s <= t["pos"] < e), "")
        del t["pos"]
    p.levels_present = [lvl for lvl, _, _ in LEVELS if any(l2 == lvl for _, _, l2 in spans)]
    common = p.body
    for s, e, _ in reversed(spans):
        common = common[:s] + common[e:]
    common_words = words(common)
    if p.levels_present:
        for lvl in p.levels_present:
            p.minutes_by_level[lvl] = minutes(common_words + sum(words(p.body[s:e]) for s, e, l2 in spans if l2 == lvl))
    p.minutes_by_level["tout"] = minutes(words(p.body))
    p.text = strip_tags(p.body)


# ----------------------------------------------------------------------------- rendu
class Site:
    def __init__(self, src: Path, out: Path):
        self.src, self.out = src, out
        self.warnings: list[str] = []
        theme = HERE / "theme"
        self.template = (theme / "page.html").read_text(encoding="utf-8")
        self.spaces = json.loads((theme / "spaces.json").read_text(encoding="utf-8"))
        self.paths = json.loads((theme / "paths.json").read_text(encoding="utf-8")) if (theme / "paths.json").exists() else []
        self.glossary = self._json(HERE / "glossary.json", [])
        self.changelog = self._json(HERE / "changelog.json", [])
        self.system_map = self._json(HERE / "data" / "system-map.json", None)
        self.pages = load_pages(src, self.warn) if src.exists() else []
        for p in self.pages:
            process(p)
        self.by_space: dict[str, list[Page]] = {}
        for p in sorted(self.pages, key=lambda x: x.order):
            self.by_space.setdefault(p.space, []).append(p)

    def warn(self, msg):
        self.warnings.append(msg)

    def _json(self, path: Path, default):
        if not path.exists():
            return default
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            self.warn(f"{path.name} invalide : {e}")
            return default

    def space_meta(self, sid):
        return next((s for s in self.spaces if s["id"] == sid), {"id": sid, "number": sid[:2], "title": sid, "intro": ""})

    # -- gabarit commun
    def render(self, *, depth: int, title: str, main: str, description: str = "", body_attrs: str = "", current_space: str = "", aside: str = "", scripts: str = "") -> str:
        pre = "../" * depth
        nav = []
        for s in self.spaces:
            ps = self.by_space.get(s["id"], [])
            if not ps:
                continue
            cur = ' aria-current="true"' if s["id"] == current_space else ""
            nav.append(f'<li><a href="{pre}{s["id"]}/index.html"{cur}><span class="num">{esc(s["number"])}</span> {esc(s["title"])}</a></li>')
        out = self.template
        repl = {
            "{{title}}": esc(title), "{{description}}": esc(description), "{{pre}}": pre,
            "{{nav}}": "\n".join(nav), "{{main}}": main, "{{aside}}": aside, "{{body_attrs}}": body_attrs,
            "{{scripts}}": scripts, "{{build_date}}": fr_date(date.today().isoformat()),
        }
        for k, v in repl.items():
            out = out.replace(k, v)
        return out

    def write(self, rel: str, content: str):
        f = self.out / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(content, encoding="utf-8")

    # -- pages de contenu
    def related(self, p: Page, n=4) -> list[Page]:
        tags = set(p.meta.get("tags", []))
        explicit = [q for ref in p.meta.get("related", []) for q in self.pages if ref in (q.url, f"{q.space}/{q.slug}", q.slug)]
        scored = sorted((q for q in self.pages if q is not p and q not in explicit), key=lambda q: (-len(tags & set(q.meta.get("tags", []))), q.order))
        scored = [q for q in scored if tags & set(q.meta.get("tags", []))]
        return (explicit + scored)[:n]

    def page_html(self, p: Page) -> str:
        sm = self.space_meta(p.space)
        m = p.meta
        levels_on = m.get("levels", True) and len(p.levels_present) > 0
        toc = "".join(
            f'<li class="toc-h{t["level"]}"{level_attr(t)}><a href="#{esc(t["id"])}">{esc(t["text"])}</a></li>'
            for t in p.toc)
        mins = json.dumps(p.minutes_by_level)
        two_min = ""
        if "directeur" not in p.levels_present and (m.get("two_minutes") or m.get("summary")):
            two_min = f'<aside class="two-minutes" aria-label="En deux minutes"><div class="two-minutes__label">En deux minutes</div><p>{esc(m.get("two_minutes") or m.get("summary"))}</p></aside>'
        level_switch = ""
        if levels_on:
            opts = "".join(
                f'<label title="{esc(desc)}"{"" if lvl in p.levels_present else " class=is-absent"}><input type="radio" name="level" value="{lvl}"> {esc(lab)}</label>'
                for lvl, lab, desc in LEVELS)
            level_switch = f'<fieldset class="level-switch" data-levels="{" ".join(p.levels_present)}"><legend>Niveau de lecture</legend>{opts}<label><input type="radio" name="level" value="tout"> Tout</label></fieldset>'
        tags = "".join(f'<a class="tag" href="../tags.html#{slugify(t)}">{esc(t)}</a> ' for t in m.get("tags", []))
        rel = self.related(p)
        rel_html = ""
        if rel:
            rel_html = '<section class="related"><h2 class="related__title">Pages liées</h2><ul>' + "".join(
                f'<li><a href="../{q.url}"><span class="related__space">{esc(self.space_meta(q.space)["number"])} · {esc(self.space_meta(q.space)["title"])}</span><span class="related__name">{esc(q.title)}</span><span class="related__sum">{esc(q.meta.get("summary", ""))}</span></a></li>'
                for q in rel) + "</ul></section>"
        siblings = self.by_space.get(p.space, [])
        i = siblings.index(p)
        prevnext = '<nav class="prevnext" aria-label="Pages voisines">'
        if i > 0:
            prevnext += f'<a class="prev" href="{siblings[i-1].slug}.html"><span>Précédent</span>{esc(siblings[i-1].title)}</a>'
        if i + 1 < len(siblings):
            prevnext += f'<a class="next" href="{siblings[i+1].slug}.html"><span>Suivant</span>{esc(siblings[i+1].title)}</a>'
        prevnext += "</nav>"
        main = f"""
<article class="doc" data-minutes='{mins}' data-levels-on="{str(levels_on).lower()}">
  <header class="doc__head">
    <nav class="crumbs" aria-label="Fil d'Ariane"><a href="../index.html">Accueil</a> › <a href="index.html">{esc(sm["number"])} · {esc(sm["title"])}</a></nav>
    <h1>{esc(p.title)}</h1>
    {f'<p class="doc__summary">{esc(m["summary"])}</p>' if m.get("summary") else ""}
    <div class="doc__meta"><span class="reading-time" aria-live="polite">Lecture : {p.minutes_by_level.get("apprenant", p.minutes_by_level["tout"])} min</span><span>Mis à jour le {esc(fr_date(m.get("updated", "")))}</span>{tags}</div>
    {level_switch}
  </header>
  {two_min}
  <div class="doc__body prose-doc">
{p.body}
  </div>
  <p class="level-missing" hidden></p>
  {rel_html}
  {prevnext}
</article>"""
        aside = f'<nav class="toc" aria-label="Sur cette page"><div class="toc__title">Sur cette page</div><ol>{toc}</ol></nav>' if p.toc else ""
        return self.render(depth=1, title=f"{p.title} · Data Arena", description=m.get("summary", ""), main=main, aside=aside, current_space=p.space, body_attrs='class="page-doc"')

    def space_html(self, sid: str) -> str:
        sm = self.space_meta(sid)
        items = "".join(
            f'<li><a href="{p.slug}.html"><span class="space-list__n">{k:02d}</span><span class="space-list__t">{esc(p.title)}</span><span class="space-list__s">{esc(p.meta.get("summary", ""))}</span><span class="space-list__m">{p.minutes_by_level.get("apprenant", p.minutes_by_level["tout"])} min</span></a></li>'
            for k, p in enumerate(self.by_space[sid], 1))
        main = f"""<div class="space">
  <nav class="crumbs" aria-label="Fil d'Ariane"><a href="../index.html">Accueil</a> › {esc(sm["number"])} · {esc(sm["title"])}</nav>
  <div class="space__num">{esc(sm["number"])}</div><h1>{esc(sm["title"])}</h1><p class="space__intro">{esc(sm.get("intro", ""))}</p>
  <ol class="space-list">{items}</ol></div>"""
        return self.render(depth=1, title=f"{sm['number']} {sm['title']} · Data Arena", main=main, current_space=sid, body_attrs='class="page-space"')

    def home_html(self) -> str:
        spaces = []
        for s in self.spaces:
            ps = self.by_space.get(s["id"], [])
            if ps:
                spaces.append(f'<li class="space-card"><a href="{s["id"]}/index.html"><span class="space-card__n">{esc(s["number"])}</span><span class="space-card__t">{esc(s["title"])}</span><span class="space-card__i">{esc(s.get("intro", ""))}</span><span class="space-card__c">{len(ps)} page{"s" if len(ps) > 1 else ""}</span></a></li>')
            else:
                spaces.append(f'<li class="space-card is-empty"><span class="space-card__n">{esc(s["number"])}</span><span class="space-card__t">{esc(s["title"])}</span><span class="space-card__c">à venir</span></li>')
        paths = []
        for path in self.paths:
            steps = [q for ref in path["pages"] for q in self.pages if ref in (q.url, f"{q.space}/{q.slug}")]
            if not steps:
                continue
            total = sum(q.minutes_by_level.get(path.get("level", "apprenant"), q.minutes_by_level["tout"]) for q in steps)
            lis = "".join(f'<li><a href="{q.url}">{esc(q.title)}</a></li>' for q in steps)
            paths.append(f'<section class="path"><div class="path__meta">{esc(path.get("audience", ""))} · {total} min</div><h3 class="path__t">{esc(path["title"])}</h3><p>{esc(path.get("intro", ""))}</p><ol>{lis}</ol></section>')
        recent = sorted(self.pages, key=lambda q: q.meta.get("updated", ""), reverse=True)[:5]
        rec = "".join(f'<li><span class="mono">{esc(q.meta.get("updated", ""))}</span> <a href="{q.url}">{esc(q.title)}</a> <span class="faint">{esc(self.space_meta(q.space)["number"])}</span></li>' for q in recent)
        smap = ""
        scripts = ""
        if self.system_map:
            smap = '<section class="home-map"><div class="section-rule"><h2>La grande carte du produit</h2></div><p class="muted">Chaque composant de Data Arena, ce qu\'il reçoit, ce qu\'il produit, et ce qui se passerait si on le modifiait. Cliquez un élément.</p><div data-system-map data-src-var="DA_SYSTEM_MAP" data-level="0" data-max-level="2" data-title="Data Arena"></div></section>'
            scripts = '<script src="assets/system-map-data.js"></script><script src="assets/widgets/system-map.js"></script>'
        n_words = sum(words(p.body) for p in self.pages)
        main = f"""<div class="home">
  <section class="hero">
    <div class="hero__kicker">Data Arena · portail documentaire</div>
    <h1 class="hero__title">Comprendre ce qui est construit, <em>et pourquoi.</em></h1>
    <p class="hero__lede">Un simulateur d'entreprises dont on connaît la vérité, expliqué à trois profondeurs : <b>Directeur</b> pour l'essentiel en deux minutes, <b>Apprenant</b> pour les exemples et les exercices, <b>Architecte</b> pour les mécanismes et les compromis.</p>
    <dl class="hero__facts"><div><dt>Pages</dt><dd>{len(self.pages)}</dd></div><div><dt>Espaces ouverts</dt><dd>{sum(1 for s in self.spaces if self.by_space.get(s["id"]))} / {len(self.spaces)}</dd></div><div><dt>Lecture totale</dt><dd>{minutes(n_words)} min</dd></div><div><dt>Termes au glossaire</dt><dd>{len(self.glossary)}</dd></div></dl>
  </section>
  {('<section class="paths"><div class="section-rule"><h2>Parcours de lecture</h2></div><div class="paths__grid">' + "".join(paths) + '</div></section>') if paths else ""}
  <section><div class="section-rule"><h2>Les espaces</h2></div><ol class="space-grid">{"".join(spaces)}</ol></section>
  {smap}
  <section class="home-bottom"><div><div class="section-rule"><h2>Dernières mises à jour</h2></div><ul class="recent">{rec or '<li class="faint">Aucune page pour l’instant.</li>'}</ul><p><a href="evolutions.html">Historique complet des évolutions</a></p></div>
  <div><div class="section-rule"><h2>Outils</h2></div><ul class="recent"><li><a href="glossaire.html">Glossaire</a> — chaque terme technique, expliqué</li><li><a href="tags.html">Index des notions</a> — les pages par thème</li><li><kbd>/</kbd> ouvre la recherche depuis n'importe quelle page</li></ul></div></section>
</div>"""
        return self.render(depth=0, title="Data Arena · Portail", main=main, body_attrs='class="page-home"', scripts=scripts)

    def glossary_html(self) -> str:
        terms = sorted(self.glossary, key=lambda g: slugify(g["term"]))
        letters = {}
        for g in terms:
            letters.setdefault(slugify(g["term"])[0].upper(), []).append(g)
        body = ""
        for L, gs in letters.items():
            body += f'<section class="gloss-letter"><h2 id="lettre-{L.lower()}">{L}</h2><dl>'
            for g in gs:
                link = ""
                if g.get("page"):
                    q = next((q for q in self.pages if g["page"] in (q.url, f"{q.space}/{q.slug}", q.slug)), None)
                    if q:
                        link = f' <a href="{q.url}">Voir : {esc(q.title)}</a>'
                al = f'<span class="gloss-alias">aussi : {esc(", ".join(g.get("aliases", [])))}</span>' if g.get("aliases") else ""
                body += f'<div class="gloss-entry" id="{slugify(g["term"])}"><dt>{esc(g["term"])} {al}</dt><dd>{esc(g["definition"])}{link}</dd></div>'
            body += "</dl></section>"
        nav = " ".join(f'<a href="#lettre-{L.lower()}">{L}</a>' for L in letters)
        main = f"""<div class="space"><nav class="crumbs"><a href="index.html">Accueil</a> › Glossaire</nav><h1>Glossaire</h1>
<p class="space__intro">Les termes techniques du portail et de l'application, définis simplement. Dans les pages, un terme souligné en pointillés affiche sa définition au survol ou au focus.</p>
<nav class="gloss-nav" aria-label="Lettres">{nav}</nav>{body or '<p class="faint">Le glossaire est vide pour l’instant.</p>'}</div>"""
        return self.render(depth=0, title="Glossaire · Data Arena", main=main, body_attrs='class="page-space"')

    def changelog_html(self) -> str:
        entries = sorted(self.changelog, key=lambda e: e.get("date", ""), reverse=True)
        body = ""
        for e in entries:
            items = "".join(f"<li>{esc(i)}</li>" for i in e.get("items", []))
            pages = "".join(f'<a class="tag" href="{esc(r if r.endswith(".html") else r + ".html")}">{esc(r)}</a> ' for r in e.get("pages", []))
            body += f'<li class="cl-entry"><div class="cl-date mono">{esc(e.get("date", ""))}</div><div><h2 class="cl-title">{esc(e.get("title", ""))}</h2>{f"<p>{esc(e['summary'])}</p>" if e.get("summary") else ""}{f"<ul>{items}</ul>" if items else ""}{pages}</div></li>'
        main = f"""<div class="space"><nav class="crumbs"><a href="index.html">Accueil</a> › Évolutions</nav><h1>Historique des évolutions</h1>
<p class="space__intro">Ce qui a changé dans Data Arena, regroupé par intention, du plus récent au plus ancien.</p>
<ol class="changelog">{body or '<li class="faint">Aucune évolution enregistrée pour l’instant (docs/portal/changelog.json).</li>'}</ol></div>"""
        return self.render(depth=0, title="Évolutions · Data Arena", main=main, body_attrs='class="page-space"')

    def tags_html(self) -> str:
        tags: dict[str, list[Page]] = {}
        for p in self.pages:
            for t in p.meta.get("tags", []):
                tags.setdefault(t, []).append(p)
        body = "".join(
            f'<section class="tag-group" id="{slugify(t)}"><h2>{esc(t)} <span class="faint">({len(ps)})</span></h2><ul>' + "".join(f'<li><a href="{q.url}">{esc(q.title)}</a> <span class="faint">{esc(self.space_meta(q.space)["number"])} · {esc(q.meta.get("summary", ""))}</span></li>' for q in sorted(ps, key=lambda x: x.order)) + "</ul></section>"
            for t, ps in sorted(tags.items(), key=lambda kv: slugify(kv[0])))
        main = f"""<div class="space"><nav class="crumbs"><a href="index.html">Accueil</a> › Notions</nav><h1>Index des notions</h1>
<p class="space__intro">Les pages regroupées par notion : un bon point d'entrée pour relier les idées entre les espaces.</p>{body or '<p class="faint">Aucune notion pour l’instant.</p>'}</div>"""
        return self.render(depth=0, title="Notions · Data Arena", main=main, body_attrs='class="page-space"')

    # -- assemblage
    def build(self):
        if self.out.exists():
            shutil.rmtree(self.out)
        (self.out / "assets").mkdir(parents=True)
        shutil.copytree(ROOT / "web" / "shared", self.out / "assets" / "shared")
        if (HERE / "assets").exists():
            shutil.copytree(HERE / "assets", self.out / "assets", dirs_exist_ok=True)
        for f in ("portal.css", "portal.js"):
            shutil.copy2(HERE / "theme" / f, self.out / "assets" / f)
        # images et ressources placées à côté des sources (ex. captures) : copiées à l'identique
        for f in self.src.glob("*/**/*") if self.src.exists() else []:
            if f.is_file() and f.suffix.lower() != ".html":
                dest = self.out / f.relative_to(self.src)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, dest)
        gl = [{"term": g["term"], "aliases": g.get("aliases", []), "definition": g["definition"], "id": slugify(g["term"])} for g in self.glossary]
        (self.out / "assets" / "glossary-data.js").write_text(js_data("DA_GLOSSARY", gl), encoding="utf-8")
        index = [{"t": p.title, "u": p.url, "s": p.meta.get("summary", ""), "sp": self.space_meta(p.space)["number"] + " · " + self.space_meta(p.space)["title"],
                  "g": p.meta.get("tags", []), "x": p.text[:6000], "h": [t["text"] for t in p.toc]} for p in self.pages]
        index += [{"t": g["term"], "u": f"glossaire.html#{slugify(g['term'])}", "s": g["definition"], "sp": "Glossaire", "g": [], "x": " ".join(g.get("aliases", [])), "h": []} for g in self.glossary]
        (self.out / "assets" / "search-index.js").write_text(js_data("DA_SEARCH", index), encoding="utf-8")
        if self.system_map:
            (self.out / "assets" / "system-map-data.js").write_text(js_data("DA_SYSTEM_MAP", self.system_map), encoding="utf-8")
        for p in self.pages:
            self.write(p.url, self.page_html(p))
        for sid in self.by_space:
            self.write(f"{sid}/index.html", self.space_html(sid))
        self.write("index.html", self.home_html())
        self.write("glossaire.html", self.glossary_html())
        self.write("evolutions.html", self.changelog_html())
        self.write("tags.html", self.tags_html())
        # contrôle : termes balisés absents du glossaire
        known = {slugify(a) for g in self.glossary for a in [g["term"], *g.get("aliases", [])]}
        for p in self.pages:
            for t in re.findall(r'data-term="([^"]+)"', p.body):
                if slugify(t) not in known:
                    self.warn(f"{p.url} : terme « {t} » absent du glossaire")
            if re.search(r'<script[^>]+src="https?:', p.body) or re.search(r'<link[^>]+href="https?:', p.body):
                self.warn(f"{p.url} : ressource réseau interdite (le portail doit fonctionner hors ligne)")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--src", type=Path, default=HERE / "src")
    ap.add_argument("--out", type=Path, default=HERE / "site")
    a = ap.parse_args()
    site = Site(a.src, a.out)
    site.build()
    print(f"Portail construit : {a.out} ({len(site.pages)} pages, {len(site.by_space)} espaces, {len(site.glossary)} termes)")
    for w in site.warnings:
        print("  avertissement :", w)
    return 0


if __name__ == "__main__":
    sys.exit(main())
