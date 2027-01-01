"""Expériences du laboratoire : format, leviers et indicateurs réels du moteur, effets annoncés obtenus.

Chaque expérience est rejouée sur un sous-ensemble de graines (les six premières) pour rester rapide ; le
précalcul complet (toutes les graines) est vérifié par `uv run python tools/lab_precompute.py --check`.
Le test de cohérence des fichiers précalculés vérifie en plus que docs/portal/assets/lab-data/<id>.js existe,
correspond au JSON (mêmes variantes, mêmes graines) et que tous ses effets annoncés sont « ok ».
"""
import json
import re
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import lab_precompute as L  # noqa: E402
from arena.sim import logistics  # noqa: E402

EXPS = L.load_experiments()
IDS = [e["id"] for e in EXPS]
REQUIRED = {"id": str, "title": str, "question": str, "concepts": list, "duration_min": int, "model": str,
            "setup_md": str, "baseline_overrides": dict, "variants": list, "prediction": dict, "observe_md": str,
            "explanation_md": str, "model_limits_md": str, "transfer_question_md": str, "seeds": list, "expected": list}


@pytest.fixture(scope="module")
def cfg():
    return logistics.load_config(profile="demo", scenario="ecole")


@pytest.fixture(scope="module")
def engine_keys(cfg):
    res = logistics.simulate(cfg, seed=1, start="2026-01-01", end="2026-01-31", outputs="series")
    return set(res.series["values"]) & set(res.series["monthly"])


def test_au_moins_cinq_experiences():
    assert 5 <= len(EXPS) <= 8
    assert len(set(IDS)) == len(IDS)


@pytest.mark.parametrize("exp", EXPS, ids=IDS)
def test_format(exp):
    for k, t in REQUIRED.items():
        assert isinstance(exp.get(k), t), f"{exp['id']} : champ {k} absent ou mal typé"
    assert exp["model"] == "ecole", "le laboratoire n'utilise que le scénario neutre"
    assert (L.EXP_DIR / f"{exp['id']}.json").exists()
    assert len(exp["seeds"]) >= 10 and len(set(exp["seeds"])) == len(exp["seeds"])
    vids = [v["id"] for v in exp["variants"]]
    assert vids and len(set(vids)) == len(vids) and "baseline" not in vids
    for v in exp["variants"]:
        assert {"id", "label", "overrides", "description_md"} <= set(v)
    p = exp["prediction"]
    assert p["prompt_md"] and p["indicators"]
    for i in p["indicators"]:
        assert {"key", "label", "unit"} <= set(i)
    typ = p.get("type", "choice")
    assert typ in ("choice", "number", "pick_variant")
    if typ == "choice":
        assert len(p["choices"]) >= 2
        for c in p["choices"]:
            assert c["when"]["variant"] in vids
    if typ == "number":
        assert p["number"]["variant"] in vids
    assert exp["expected"], "chaque expérience annonce au moins un effet vérifiable"
    for c in exp["expected"]:
        assert c["variant"] in vids and c["direction"] in ("up", "down", "flat")
        assert ("min_abs" in c) if c["direction"] != "flat" else ("max_abs" in c)


@pytest.mark.parametrize("exp", EXPS, ids=IDS)
def test_leviers_et_indicateurs_existent(exp, cfg, engine_keys):
    levers = {lv["id"]: lv for lv in logistics.levers(cfg)}
    for ov in [exp["baseline_overrides"], *(v["overrides"] for v in exp["variants"])]:
        for lid, val in ov.items():
            assert lid in levers, f"{exp['id']} : levier inconnu {lid}"
            lv = levers[lid]
            if "min" in lv:
                assert lv["min"] <= val <= lv["max"], f"{lid}={val} hors bornes"
            if "options" in lv:
                assert val in lv["options"], f"{lid}={val} hors options"
    keys = {i["key"] for i in exp["prediction"]["indicators"]}
    keys |= {c["indicator"] for c in exp["expected"]}
    keys |= set(exp.get("sweep", {}).get("indicators", []))
    for k in keys:
        assert k in engine_keys, f"{exp['id']} : indicateur inconnu du moteur {k}"
    if exp.get("sweep"):
        assert exp["sweep"]["lever"] in levers


@pytest.mark.parametrize("exp", EXPS, ids=IDS)
def test_marqueurs_resolubles(exp):
    vids = {"baseline", *(v["id"] for v in exp["variants"])}
    keys = {i["key"] for i in exp["prediction"]["indicators"]}
    for txt in L._texts(exp):
        for m in L.MARK_RE.finditer(txt):
            assert m.group(2) in vids, f"{exp['id']} : variante inconnue dans {m.group(0)}"
            assert m.group(3) in keys, f"{exp['id']} : indicateur non déclaré dans {m.group(0)}"
            L.window_slice(m.group(4), 6)
        assert "{{" not in L.MARK_RE.sub("", txt), f"{exp['id']} : marqueur mal formé"


def test_aucun_scenario_de_mission():
    src = (ROOT / "tools" / "lab_precompute.py").read_text(encoding="utf-8")
    assert re.search(r'MODEL = "ecole"', src)
    for e in EXPS:
        assert "orvane" not in json.dumps(e, ensure_ascii=False).lower()


@pytest.fixture(scope="module")
def pool():
    with ProcessPoolExecutor(max_workers=3) as p:
        yield p


@pytest.mark.parametrize("exp", EXPS, ids=IDS)
def test_effets_annonces_obtenus(exp, pool):
    """Rejoue l'expérience sur toutes ses graines et vérifie chaque effet annoncé (le moteur fait foi)."""
    data = L.run_experiment(exp, pool)
    bad = [c for c in data["checks"] if not c["ok"]]
    assert not bad, f"effets non obtenus : {bad}"
    choices = data["prediction"].get("choices") or []
    if data["prediction"].get("type", "choice") == "choice":
        assert sum(c["true"] for c in choices) == 1, "exactement un choix doit être vrai selon le moteur"


@pytest.mark.parametrize("exp", EXPS, ids=IDS)
def test_donnees_precalculees_a_jour(exp):
    p = L.OUT_DIR / f"{exp['id']}.js"
    assert p.exists(), f"précalcul absent : uv run python tools/lab_precompute.py {exp['id']}"
    line = p.read_text(encoding="utf-8").split("\n")[1]
    data = json.loads(line.split("] = ", 1)[1].rstrip(";"))
    assert data["seeds"] == exp["seeds"]
    assert [v["id"] for v in data["variants"]] == ["baseline", *(v["id"] for v in exp["variants"])]
    assert all(c["ok"] for c in data["checks"])
    assert len(data["checks"]) == len(exp["expected"])
    assert "{{" not in json.dumps(data, ensure_ascii=False)
