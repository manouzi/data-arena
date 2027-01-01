"""Précalcule les expériences du laboratoire (Agent 6).

    uv run python tools/lab_precompute.py [ID ...] [--workers 3] [--check]

Pour chaque fichier content/lab/experiences/<id>.json : exécute la référence et chaque variante sur toutes
les graines du scénario neutre « ecole » (jamais un scénario de mission), calcule la médiane et l'intervalle
p10–p90 de chaque indicateur (par semaine, par mois, sur la fenêtre de synthèse), l'écart apparié à la
référence (mêmes graines), vérifie les effets annoncés (`expected`), remplace dans les textes les
marqueurs {{v:variante:clé[:fenêtre]}} (médiane), {{p10:…}} / {{p90:…}} (quantiles), {{a:…}} (écart apparié sans signe) et
{{d:variante:clé[:fenêtre]}} (écart apparié médian) par les valeurs mesurées, et écrit docs/portal/assets/lab-data/<id>.js (une variable globale, pour file://).

Fenêtres : « all » (défaut, six mois), « m1 » (premier mois), « m4-6 » (mois 4 à 6), etc.
Sous Python 3.14 (forkserver), le code multi-processus est protégé par `if __name__ == "__main__":`.
"""
from __future__ import annotations

import argparse
import html
import json
import re
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from arena.sim import logistics  # noqa: E402

EXP_DIR = ROOT / "content" / "lab" / "experiences"
OUT_DIR = ROOT / "docs" / "portal" / "assets" / "lab-data"
MODEL = "ecole"           # seul scénario autorisé dans le laboratoire
PROFILE = "demo"
MARK_RE = re.compile(r"\{\{(v|d|a|p10|p90):([A-Za-z0-9_\-]+):([A-Za-z0-9_.\-]+)(?::([a-z0-9\-]+))?\}\}")

_CFG = None


def _cfg():
    global _CFG
    if _CFG is None:
        _CFG = logistics.load_config(profile=PROFILE, scenario=MODEL)
    return _CFG


# ----------------------------------------------------------------------------- chargement
def load_experiments(ids=None) -> list[dict]:
    exps = []
    for f in sorted(EXP_DIR.glob("*.json")):
        e = json.loads(f.read_text(encoding="utf-8"))
        if ids and e["id"] not in ids:
            continue
        exps.append(e)
    return exps


def lever_ids() -> set[str]:
    return {lv["id"] for lv in logistics.levers(_cfg())}


def window_slice(win: str | None, n_months: int) -> slice:
    if not win or win == "all":
        return slice(0, n_months)
    m = re.fullmatch(r"m(\d+)(?:-(\d+))?", win)
    if not m:
        raise ValueError(f"fenêtre inconnue : {win}")
    a = int(m.group(1))
    b = int(m.group(2) or a)
    return slice(a - 1, b)


# ----------------------------------------------------------------------------- simulation
def _run(job):
    """Une simulation : renvoie les séries journalières et mensuelles des indicateurs demandés."""
    overrides, seed, keys = job
    res = logistics.simulate(_cfg(), seed=seed, outputs="series", overrides=dict(overrides) if overrides else None)
    s = res.series
    f = lambda v: np.array([np.nan if x is None else x for x in v], dtype=float)  # noqa: E731
    return {
        "dates": s["dates"], "months": s["months"],
        "daily": {k: f(s["values"][k]) for k in keys},
        "monthly": {k: f(s["monthly"][k]) for k in keys},
    }


def _q(a, axis=0):
    a = np.asarray(a, dtype=float)
    with np.errstate(all="ignore"):
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            return (np.nanpercentile(a, 50, axis=axis), np.nanpercentile(a, 10, axis=axis), np.nanpercentile(a, 90, axis=axis))


def _r(x, nd=3):
    if isinstance(x, np.ndarray):
        return [None if not np.isfinite(v) else round(float(v), nd) for v in x]
    return None if x is None or not np.isfinite(x) else round(float(x), nd)


def _weeks(dates: list[str]):
    """Blocs de semaines civiles (lundi) : indices des jours et étiquette du lundi (ou du premier jour)."""
    from datetime import date
    blocks, labels, cur, key = [], [], [], None
    for i, d in enumerate(dates):
        y, m, dd = map(int, d.split("-"))
        iso = date(y, m, dd).isocalendar()
        k = (iso[0], iso[1])
        if k != key:
            if cur:
                blocks.append(cur)
            cur, key = [], k
            labels.append(d)
        cur.append(i)
    if cur:
        blocks.append(cur)
    # semaines incomplètes en bordure de période (jour férié du 1er janvier, censure de fin) : écartées
    keep = [i for i, b in enumerate(blocks) if len(b) >= 5]
    return [blocks[i] for i in keep], [labels[i] for i in keep]


def _nanmean(a, axis=None):
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        return np.nanmean(a, axis=axis)


def aggregate(exp: dict, runs: dict) -> dict:
    """runs[variant_id] = liste (par graine) de résultats de _run."""
    keys = [i["key"] for i in exp["prediction"]["indicators"]]
    summary_win = exp.get("summary_window", "all")
    base_id = "baseline"
    first = runs[base_id][0]
    dates, months = first["dates"], first["months"]
    blocks, wlabels = _weeks(dates)
    out_vars = []
    per_seed = {}
    for vid, rr in runs.items():
        weekly, monthly, summ = {}, {}, {}
        per_seed[vid] = {}
        for k in keys:
            D = np.array([r["daily"][k] for r in rr])                   # graines × jours
            W = np.stack([_nanmean(D[:, b], axis=1) for b in blocks], axis=1)
            M = np.array([r["monthly"][k] for r in rr])                 # graines × mois
            p50, p10, p90 = _q(W)
            weekly[k] = {"p50": _r(p50), "p10": _r(p10), "p90": _r(p90)}
            p50, p10, p90 = _q(M)
            monthly[k] = {"p50": _r(p50), "p10": _r(p10), "p90": _r(p90)}
            per_seed[vid][k] = M
        out_vars.append({"id": vid, "weekly": weekly, "monthly": monthly})
    # synthèses par fenêtre et écarts appariés
    wins = {"all", summary_win}
    for txt in _texts(exp):
        for m in MARK_RE.finditer(txt):
            wins.add(m.group(4) or "all")
    for c in exp.get("expected", []):
        wins.add(c.get("window") or "all")
    for ch in exp["prediction"].get("choices", []) or []:
        if ch.get("when"):
            wins.add(ch["when"].get("window") or "all")
    for v in out_vars:
        v["summary"], v["delta"] = {}, {}
        for win in sorted(wins):
            sl = window_slice(win, len(months))
            v["summary"][win], v["delta"][win] = {}, {}
            for k in keys:
                lv = _nanmean(per_seed[v["id"]][k][:, sl], axis=1)
                bl = _nanmean(per_seed[base_id][k][:, sl], axis=1)
                p50, p10, p90 = _q(lv)
                v["summary"][win][k] = {"p50": _r(p50), "p10": _r(p10), "p90": _r(p90)}
                d50, d10, d90 = _q(lv - bl)
                v["delta"][win][k] = {"p50": _r(d50), "p10": _r(d10), "p90": _r(d90)}
    return {"dates_week": wlabels, "months": months, "variants": out_vars}


def _texts(exp):
    yield exp.get("setup_md", "")
    yield exp.get("observe_md", "")
    yield exp.get("explanation_md", "")
    yield exp.get("model_limits_md", "")
    yield exp.get("transfer_question_md", "")
    yield exp["prediction"].get("prompt_md", "")
    for v in exp["variants"]:
        yield v.get("description_md", "")
    for ch in exp["prediction"].get("choices", []) or []:
        yield ch.get("feedback_md", "")


# ----------------------------------------------------------------------------- vérifications
def get_stat(agg: dict, variant: str, key: str, win: str, what: str, stat: str = "p50"):
    v = next(x for x in agg["variants"] if x["id"] == variant)
    return v["delta" if what == "d" else "summary"][win][key][stat]


def check_expected(exp: dict, agg: dict) -> list[dict]:
    out = []
    for c in exp.get("expected", []):
        win = c.get("window") or "all"
        stat = c.get("stat", "delta")
        if stat == "delta":
            val = get_stat(agg, c["variant"], c["indicator"], win, "d")
        else:  # écart entre quantiles des niveaux (p10 : les mauvaises graines)
            val = get_stat(agg, c["variant"], c["indicator"], win, "v", stat) - get_stat(agg, "baseline", c["indicator"], win, "v", stat)
        d = c["direction"]
        if d == "up":
            ok = val >= c["min_abs"]
        elif d == "down":
            ok = val <= -c["min_abs"]
        elif d == "flat":
            ok = abs(val) <= c["max_abs"]
        else:
            raise ValueError(d)
        out.append({**c, "measured": round(val, 3), "ok": bool(ok)})
    return out


def eval_choice(ch: dict, agg: dict) -> bool:
    w = ch.get("when")
    if not w:
        return False
    val = get_stat(agg, w["variant"], w["indicator"], w.get("window") or "all", "d" if w.get("on", "delta") == "delta" else "v")
    return ("min" not in w or val >= w["min"]) and ("max" not in w or val < w["max"])


# ----------------------------------------------------------------------------- textes
def fr_num(x: float, nd: int) -> str:
    s = f"{abs(x):,.{nd}f}".replace(",", "\u202f").replace(".", ",")
    return s


def fmt(val, unit: str, delta: bool) -> str:
    """Nombre à la française ; espaces insécables entre signe, nombre et unité (pas de coupure de ligne)."""
    if val is None:
        return "n.d."
    nb = "\u00a0"
    sign = ""
    if delta:
        sign = ("+" if val > 0 else ("−" if val < 0 else "±")) + "\u202f"
    elif val < 0:
        sign = "−"
    if unit == "%":
        return f"{sign}{fr_num(val, 1)}{nb}" + (("pt" if abs(val) < 2 else "pts") if delta else "%")
    if unit == "ratio":
        return f"{sign}{fr_num(val * 100, 0)}{nb}" + ("pts" if delta else "%")
    if unit in ("lignes", "personnes", "h/mois", "h"):
        return f"{sign}{fr_num(val, 0)}{nb}{unit}"
    if unit.startswith("€"):
        return f"{sign}{fr_num(val, 0)}{nb}{unit}"
    return f"{sign}{fr_num(val, 2)}{nb}{unit}".strip()


def fill_marks(text: str, exp: dict, agg: dict) -> str:
    units = {i["key"]: i["unit"] for i in exp["prediction"]["indicators"]}

    def rep(m):
        what, var, key, win = m.group(1), m.group(2), m.group(3), m.group(4) or "all"
        if what in ("p10", "p90"):
            val = get_stat(agg, var, key, win, "v", what)
        elif what == "a":  # écart apparié en valeur absolue, pour « baisse de … », « gagne … »
            val = get_stat(agg, var, key, win, "d")
            return fmt(abs(val), units[key], True).lstrip("+±\u202f")
        else:
            val = get_stat(agg, var, key, win, what)
        return fmt(val, units[key], what == "d")
    return MARK_RE.sub(rep, text)


def md_to_html(md: str) -> str:
    """Markdown minimal : paragraphes, listes (- ou 1.), **gras**, *italique*, `code`."""
    def inline(s):
        s = html.escape(s, quote=False)
        s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
        s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
        s = re.sub(r"(?<![*\w])\*([^*]+)\*(?![*\w])", r"<em>\1</em>", s)
        return s
    out = []
    for block in re.split(r"\n\s*\n", md.strip()):
        lines = block.strip().split("\n")
        if all(re.match(r"\s*[-•] ", ln) for ln in lines):
            out.append("<ul>" + "".join(f"<li>{inline(re.sub(r'^\s*[-•] ', '', ln))}</li>" for ln in lines) + "</ul>")
        elif all(re.match(r"\s*\d+\. ", ln) for ln in lines):
            out.append("<ol>" + "".join(f"<li>{inline(re.sub(r'^\s*\d+\. ', '', ln))}</li>" for ln in lines) + "</ol>")
        else:
            out.append(f"<p>{inline(' '.join(ln.strip() for ln in lines))}</p>")
    return "".join(out)


# ----------------------------------------------------------------------------- principal
def run_experiment(exp: dict, pool, seeds_override=None) -> dict:
    seeds = seeds_override or exp["seeds"]
    keys = [i["key"] for i in exp["prediction"]["indicators"]]
    base = dict(exp.get("baseline_overrides", {}))
    variants = [{"id": "baseline", "label": exp.get("baseline_label", "Référence"), "overrides": {}, "description_md": exp.get("baseline_description_md", "")}] + exp["variants"]
    jobs, index = [], []
    for v in variants:
        ov = {**base, **v["overrides"]}
        for s in seeds:
            jobs.append((ov, s, keys))
            index.append(v["id"])
    sweep = exp.get("sweep")
    sweep_keys = sweep["indicators"] if sweep else []
    if sweep:
        for x in sweep["values"]:
            for s in seeds:
                jobs.append(({**base, sweep["lever"]: x}, s, sweep_keys))
                index.append(("sweep", x))
    results = list(pool.map(_run, jobs, chunksize=2))
    runs = {}
    sweep_runs = {}
    for ix, r in zip(index, results):
        if isinstance(ix, tuple):
            sweep_runs.setdefault(ix[1], []).append(r)
        else:
            runs.setdefault(ix, []).append(r)
    agg = aggregate(exp, runs)
    for v, meta in zip(agg["variants"], variants):
        v["label"] = meta["label"]
        v["overrides"] = {**base, **meta["overrides"]}
        v["description_html"] = md_to_html(fill_marks(meta.get("description_md", ""), exp, agg)) if meta.get("description_md") else ""
    data = {
        "id": exp["id"], "title": exp["title"], "question": exp["question"], "concepts": exp["concepts"],
        "duration_min": exp["duration_min"], "model": MODEL, "profile": PROFILE, "seeds": seeds,
        "engine_version": logistics.ENGINE_VERSION, "generated": time.strftime("%Y-%m-%d"),
        "indicators": exp["prediction"]["indicators"], "summary_window": exp.get("summary_window", "all"),
        "chart": exp.get("chart", {}), **agg,
    }
    if sweep:
        sw = {"lever": sweep["lever"], "label": sweep["label"], "unit": sweep.get("unit", ""), "x": sweep["values"], "indicators": sweep_keys, "summary": {}}
        for k in sweep_keys:
            lv = np.array([[_nanmean(r["monthly"][k]) for r in sweep_runs[x]] for x in sweep["values"]])  # x × graines
            p50, p10, p90 = _q(lv, axis=1)
            sw["summary"][k] = {"p50": _r(p50), "p10": _r(p10), "p90": _r(p90)}
        data["sweep"] = sw
    pred = dict(exp["prediction"])
    pred["prompt_html"] = md_to_html(fill_marks(pred.pop("prompt_md", ""), exp, agg))
    if pred.get("choices"):
        pred["choices"] = [{**{k: v for k, v in c.items() if k != "feedback_md"}, "true": eval_choice(c, agg),
                            "feedback_html": md_to_html(fill_marks(c.get("feedback_md", ""), exp, agg))} for c in pred["choices"]]
    data["prediction"] = pred
    for f in ("setup_md", "observe_md", "explanation_md", "model_limits_md", "transfer_question_md"):
        data[f.replace("_md", "_html")] = md_to_html(fill_marks(exp.get(f, ""), exp, agg))
    data["checks"] = check_expected(exp, agg)
    return data


def write_js(data: dict) -> Path:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    p = OUT_DIR / f"{data['id']}.js"
    body = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    p.write_text(f"window.DA_LAB = window.DA_LAB || {{}};\nwindow.DA_LAB[{json.dumps(data['id'])}] = {body};\n", encoding="utf-8")
    return p


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("ids", nargs="*")
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--check", action="store_true", help="n'écrit rien ; code de sortie 1 si un effet annoncé n'est pas obtenu")
    a = ap.parse_args()
    exps = load_experiments(a.ids or None)
    failed = 0
    with ProcessPoolExecutor(max_workers=max(1, a.workers)) as pool:
        for exp in exps:
            t = time.time()
            data = run_experiment(exp, pool)
            for c in data["checks"]:
                flag = "ok " if c["ok"] else "ÉCHEC"
                failed += not c["ok"]
                print(f"  [{flag}] {exp['id']} · {c['variant']} · {c['indicator']} ({c.get('window', 'all')}, {c.get('stat', 'delta')}) : {c['measured']:+.3f} attendu {c['direction']} {c.get('min_abs', c.get('max_abs'))}")
            trues = [c["id"] for c in data["prediction"].get("choices", []) or [] if c["true"]]
            if data["prediction"].get("choices"):
                print(f"  choix vérifié(s) par le moteur : {trues}")
            if not a.check:
                p = write_js(data)
                print(f"{exp['id']} : {time.time() - t:.1f} s → {p.relative_to(ROOT)}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
