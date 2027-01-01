"""Non-régression sur le contenu réel (content/ et la grille scellée lue en structure) : gabarits des messages
entièrement remplis, seuils réels de la vue système. Aucun contenu de la grille n'est affiché ni copié ici."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from arena.engine.config import Settings
from arena.engine.content import Content
from arena.engine.evaluation import fill_template, self_assessment_criteria, unfilled
from arena.engine.evaluation_grid import GridEvaluator, MilestoneNotReady
from arena.engine.missions import MissionEngine
from arena.engine.store import Store

ROOT = Path(__file__).resolve().parents[2]
MISSION = "orvane-otd"
AK_PATH = ROOT / "sealed" / "missions" / MISSION / "answer-key.json"
BRACE = re.compile(r"\{[A-Za-z_][A-Za-z0-9_]*\}")

pytestmark = pytest.mark.skipif(not AK_PATH.is_file() or not (ROOT / "content" / "missions" / MISSION).is_dir(),
                                reason="contenu réel absent")


def _truth() -> dict:
    for p in sorted((ROOT / "data").glob("*/truth.json")):
        return json.loads(p.read_text(encoding="utf-8"))
    return {}


def _content() -> Content:
    return Content(ROOT / "content", ROOT / "sealed")


def _full_answer(ak: dict, mission: dict, n_causes: int = 4) -> dict:
    """Livrable construit à partir de la structure de la grille (périmètres des entrées), sans rien en afficher."""
    causes = []
    for e in (ak.get("causes") or {}).get("list", [])[:n_causes]:
        scopes = e.get("scopes") or [{}]
        sc = scopes[0].get("scope", scopes[0]) if isinstance(scopes[0], dict) else {}
        cats = e.get("categories") or [""]
        cat = cats[0].get("id") if isinstance(cats[0], dict) else cats[0]
        causes.append({"category": cat, "scope": {k: v for k, v in sc.items() if k != "credit" and v is not None},
                       "start_month": "2026-02", "impact_pts": 2.0})
    while len(causes) < 3:
        causes.append({"category": "x", "scope": {"warehouse": "W-Z"}, "impact_pts": 1.0})
    opts = [o["id"] for o in mission.get("decision_options", [])][:1]
    return {"kpi": {"official_value_check": 90.0, "corrected_value": 85.0, "definition_md": "date réelle de livraison"},
            "causes": causes,
            "decisions": {"selected": opts, "justification_md": "mot " * 50},
            "memo_md": "Constat chiffré de 3 % parce que la capacité manque ; nous recommandons une décision à 10 000 € ; incertain."}


def _milestone_messages(ak: dict):
    for spec in (ak.get("milestones") or {}).get("list", []):
        for k in ("message_ok_md", "message_ko_md", "message_partial_md"):
            if spec.get(k):
                yield spec, k, spec[k]


def test_tous_les_messages_de_jalon_sont_remplis():
    c = _content()
    ak = c.answer_key(MISSION)
    m = c.mission(MISSION)
    truth = _truth()
    ge = GridEvaluator(m, ak, truth, profile="demo", queries=[])
    answers = [_full_answer(ak, m), _full_answer(ak, m, n_causes=0),
               {"kpi": {}, "causes": [{"scope": {}}] * 5, "decisions": {"selected": []}, "memo_md": ""}]
    checked = 0
    for spec, key, msg in _milestone_messages(ak):
        for ans in answers:
            try:
                _, _, values = ge.check_milestone(spec, ans)
            except MilestoneNotReady:
                continue
            missing = unfilled(msg, values)
            assert not missing, f"jalon {spec['id']} / {key} : clés non fournies {missing}"
            out = fill_template(msg, values)
            assert not BRACE.search(out), f"jalon {spec['id']} / {key} : accolade restante"
            checked += 1
    assert checked >= 10


def test_messages_d_evaluation_remplis():
    c = _content()
    ak = c.answer_key(MISSION)
    m = c.mission(MISSION)
    truth = _truth()
    if not truth:
        pytest.skip("vérité réelle absente (bin/arena generate)")
    ge = GridEvaluator(m, ak, truth, profile="demo", queries=[])
    res = ge.evaluate(_full_answer(ak, m))
    text = json.dumps(res, ensure_ascii=False)
    assert not BRACE.search(text.replace("{}", "")), "accolade non substituée dans l'évaluation"


def test_gabarits_de_feedback_kpi_connus():
    """Les retours KPI de la grille n'utilisent que des clés que l'évaluateur fournit."""
    ak = _content().answer_key(MISSION)
    for it in (ak.get("kpi") or {}).get("items", []):
        for k in ("feedback_ok", "feedback_ko"):
            keys = set(BRACE.findall(it.get(k) or ""))
            assert keys <= {"{matched_definition}", "{credit}"}, f"{it.get('id')} / {k}"


def test_criteres_d_auto_evaluation_exposes():
    crit = self_assessment_criteria(_content().answer_key(MISSION))
    memo = [x for x in crit if x["section"] == "memo"]
    assert len(memo) >= 3 and all(x["id"] and x["label"] and x["max"] for x in memo)


def test_vue_systeme_niveau_1_avec_les_seuils_reels(tmp_path):
    c = _content()
    rule = (c.mission(MISSION).get("unlock") or {}).get("system_view_level_1")
    settings = Settings(root=tmp_path, profile="demo", data_dir=tmp_path / "data", var_dir=tmp_path / "var",
                        content_dir=ROOT / "content", sealed_dir=ROOT / "sealed", web_dir=tmp_path, docs_site_dir=tmp_path)
    store = Store(tmp_path / "s.sqlite")
    eng = MissionEngine(settings, c, store)
    run = eng.start_run(MISSION)
    need = int(rule.get("after_queries", rule.get("queries", 0))) if isinstance(rule, dict) else 0
    world = run["world_id"]
    for i in range(max(need - 1, 0)):
        store.log_query(run["id"], f"SELECT {i}", elapsed_ms=1, row_count=1)
    store.log_query(run["id"], "SELECT faux", elapsed_ms=None, error_kind="syntaxe")  # une erreur ne compte pas
    if need:
        assert eng.system_view_level(run["id"]) == 0
        sv = eng.system_view(world, None, None)
        assert sv["level"] == 0 and sv["unlock"]["rule"]["queries"] == need and sv["unlock"]["progress"]["queries"] == need - 1
    store.log_query(run["id"], "SELECT fin", elapsed_ms=1, row_count=1)
    assert eng.system_view_level(run["id"]) == 1
    sv = eng.system_view(world, None, None)
    assert sv["level"] == 1 and any(int(n.get("level", 0)) == 1 for n in sv["nodes"]) and sv["unlock"] is None
    store.close()


def test_corrige_reel_sans_valeur_indisponible():
    """Le corrigé réel (data/demo) se rend entièrement : marqueurs des décisions résolus par le moteur (cache disque).
    Les assertions ne portent que sur des booléens : rien du corrigé n'apparaît dans les journaux de test."""
    from arena.engine import simbridge
    from arena.engine.truth import complete_decision_truth, load_truth, render
    tp = ROOT / "data" / "demo" / "truth.json"
    if not tp.is_file():
        pytest.skip("données réelles absentes (bin/arena generate --profile demo)")
    if not simbridge.available():
        pytest.skip("moteur de simulation absent")
    c = _content()
    ak = c.answer_key(MISSION)
    debrief = c.debrief(MISSION)
    truth = load_truth(tp)
    period = (truth.get("decisions") or {}).get("period") or {"start": "2026-06-01", "end": "2026-08-31"}
    seeds = (ak.get("decisions") or {}).get("seeds")
    full = complete_decision_truth(truth, debrief, lambda sel: simbridge.evaluate_decisions(
        "demo", ak.get("scenario") or MISSION, sel, period["start"], period["end"], seeds=seeds))
    out = render(debrief, full)
    unresolved = "valeur indisponible" in out
    braces = bool(BRACE.search(out)) or "{{" in out
    assert not unresolved, "marqueur du corrigé non résolu"
    assert not braces, "accolade restante dans le corrigé"
