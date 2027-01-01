"""Moteur de mission : état d'une tentative, déverrouillages, questions, indices, jalons, vue système.

Règles de déverrouillage (``trigger`` des messages et questions de ``inbox.json``) :

- ``{"at": "start"}``            : dès le début ;
- ``{"after_queries": N}``       : après N requêtes SQL **réussies** de la tentative ;
- ``{"after_hypotheses": N}``    : après N hypothèses créées (une suppression ne re-verrouille pas) ;
- ``{"after_message": "id"}``    : quand le message ``id`` a été lu (``POST …/messages/{id}/read``), ou
                                   dès qu'une action du joueur (requête, hypothèse, question) a suivi son arrivée ;
- ``{"after_question": "qid"}``  : après que la question ``qid`` a été posée ;
- ``{"after_document": "doc"}``  : après lecture du document ``doc`` (consulté avec ``?run_id=``) ;
- ``{"day": N}``                 : N jours calendaires après le début de la tentative (jour 0 = jour du début).

Un élément déverrouillé le reste (horodatage persistant), même si l'activité qui l'a déclenché disparaît.

Niveaux de la vue système : 0 dès le départ ; 1 après le seuil ``mission.unlock.system_view_level_1``
(``{"queries": N, "hypotheses": M}``, défaut 10 requêtes réussies et 2 hypothèses) ; 2 après soumission.
"""
from __future__ import annotations

import datetime as _dt
import re
from dataclasses import dataclass
from typing import Any

from .config import Settings
from . import simbridge
from .content import Content, ContentError, milestone_kind, mission_public
from .store import Store
from .truth import get_path, load_truth

DEFAULT_LEVEL1 = {"queries": 10, "hypotheses": 2}
DEFAULT_MILESTONE_ATTEMPTS = 3
DEFAULT_GRID_MILESTONE_ATTEMPTS = 5  # par mission et par jalon, toutes tentatives confondues (quota anti-oracle)
SECTION_KEYS = {"kpi": "kpi", "causes": "causes", "rejected": "rejected", "decisions": "decisions", "memo": "memo_md",
                "memo_md": "memo_md", "transfer": "transfer_md", "transfer_md": "transfer_md"}


def milestone_section_key(ms: dict, spec: dict | None = None) -> str | None:
    """Clé du livrable concernée par un jalon (``deliverable_section`` du contenu, sinon déduite de ``uses``)."""
    sec = ms.get("deliverable_section") or ms.get("section")
    if not sec and spec:
        sec = str(spec.get("uses", "")).split(".")[0].split(" ")[0].split("[")[0]
    return SECTION_KEYS.get(str(sec)) if sec else None


def _canon(v: Any) -> Any:
    """Forme canonique : valeurs vides retirées, nombres en flottants, textes sans espaces de bord (un onglet qui
    réécrit le même contenu avec une ligne vide en plus ne « modifie » rien)."""
    if isinstance(v, dict):
        out = {str(k): _canon(x) for k, x in v.items()}
        return {k: x for k, x in sorted(out.items()) if x not in (None, "", [], {})}
    if isinstance(v, list):
        return [x for x in (_canon(i) for i in v) if x not in (None, "", [], {})]
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        t = v.strip()
        try:
            return float(t.replace(",", ".")) if re.fullmatch(r"-?\d+(?:[.,]\d+)?", t) else t
        except ValueError:
            return t
    return v


def milestone_projection(ms: dict, spec: dict | None, answer: Any, ak: dict | None = None) -> Any:
    """Ce que le jalon regarde réellement dans le livrable (pas toute la section) : périmètres pour la localisation,
    causes pour l'appariement, champ du KPI, décisions et justification, texte du mémo."""
    key = milestone_section_key(ms, spec)
    sec = section_of(answer, key)
    uses = str((spec or {}).get("uses", ""))
    if key == "causes" and isinstance(sec, list):
        if uses.startswith("causes.list[*].scopes"):
            return _canon([c.get("scope") for c in sec if isinstance(c, dict)])
        return _canon([{k: c.get(k) for k in ("category", "scope", "start_month", "impact_pts")} for c in sec if isinstance(c, dict)])
    if key == "kpi" and isinstance(sec, dict):
        m = re.match(r"kpi\.items\[id=([^\]]+)\]", uses)
        item = next((i for i in ((ak or {}).get("kpi") or {}).get("items", []) if m and i.get("id") == m.group(1)), {})
        field = (spec or {}).get("player_field") or item.get("player_field")
        if field:
            return _canon(sec.get(field.split(".")[-1]))
    if key == "decisions" and isinstance(sec, dict):
        return _canon({k: sec.get(k) for k in ("selected", "justification_md")})
    return _canon(sec)


def fingerprint(v: Any) -> str:
    import hashlib
    import json as _json
    return hashlib.sha256(_json.dumps(v, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()[:16]


def section_of(answer: Any, key: str | None) -> Any:
    if not key:
        return answer
    if isinstance(answer, dict) and key in answer:
        return answer[key]
    if key == "kpi" and isinstance(answer, dict) and not any(k in answer for k in SECTION_KEYS.values()):
        return answer  # le jalon KPI accepte aussi le bloc KPI seul
    return None


class NotFound(KeyError):
    pass


class Conflict(Exception):
    pass


def _parse_ts(s: str) -> _dt.datetime:
    dt = _dt.datetime.fromisoformat(s)
    return dt if dt.tzinfo else dt.replace(tzinfo=_dt.timezone.utc)


@dataclass
class MissionEngine:
    settings: Settings
    content: Content
    store: Store

    # -- accès -----------------------------------------------------------------
    def run(self, run_id: str) -> dict:
        r = self.store.get_run(run_id)
        if not r:
            raise NotFound(f"Tentative inconnue : {run_id}")
        return r

    def mission_of(self, run: dict) -> dict:
        return self.content.mission(run["mission_id"])

    def start_run(self, mission_id: str) -> dict:
        m = self.content.mission(mission_id)
        run = self.store.create_run(mission_id, m.get("world"), self.settings.profile,
                                    simbridge.engine_version(self.settings.data_dir / self.settings.profile))
        self.refresh_unlocks(run["id"])
        return run

    # -- activité --------------------------------------------------------------
    def activity(self, run_id: str) -> dict:
        qc = self.store.query_counts(run_id)
        return {
            "queries": qc["ok"],
            "queries_total": qc["total"],
            "hypotheses": self.store.count_hypotheses_created(run_id),
            "questions": len(self.store.questions_asked(run_id)),
            "documents_read": len(self.store.documents_read(run_id)),
            "hints": len(self.store.hints_used(run_id)),
        }

    def _last_action_at(self, run_id: str) -> str | None:
        stamps: list[str] = []
        q = self.store.list_queries(run_id, limit=1)
        if q:
            stamps.append(q[0]["created_at"])
        stamps += [h["created_at"] for h in self.store.list_hypotheses(run_id)[-1:]]
        stamps += list(self.store.questions_asked(run_id).values())[-1:]
        return max(stamps) if stamps else None

    def _trigger_ok(self, trig: dict, run: dict, act: dict, unlocked: dict, asked: dict, docs: dict,
                    last_action: str | None) -> bool:
        (k, v), = trig.items()
        if k == "at":
            return True
        if k == "after_queries":
            return act["queries"] >= v
        if k == "after_hypotheses":
            return act["hypotheses"] >= v
        if k == "after_question":
            return v in asked
        if k == "after_document":
            return v in docs
        if k == "after_message":
            u = unlocked.get(v)
            if not u:
                return False
            return bool(u.get("read_at")) or (last_action is not None and last_action > u["unlocked_at"])
        if k == "day":
            start = _parse_ts(run["created_at"]).astimezone().date()
            today = _parse_ts(self.store.clock()).astimezone().date()
            return (today - start).days >= v
        return False

    def refresh_unlocks(self, run_id: str) -> list[str]:
        """Évalue les déclencheurs jusqu'à stabilité (les chaînes de messages se propagent)."""
        run = self.run(run_id)
        inbox = self.content.inbox(run["mission_id"])
        act = self.activity(run_id)
        asked = self.store.questions_asked(run_id)
        docs = self.store.documents_read(run_id)
        last_action = self._last_action_at(run_id)
        new: list[str] = []
        for _ in range(len(inbox["messages"]) + 1):
            unlocked = self.store.unlocked_messages(run_id)
            changed = False
            for msg in inbox["messages"]:
                if msg["id"] in unlocked:
                    continue
                if self._trigger_ok(msg["trigger"], run, act, unlocked, asked, docs, last_action):
                    self.store.unlock_message(run_id, msg["id"])
                    new.append(msg["id"])
                    changed = True
            if not changed:
                break
        return new

    def available_questions(self, run_id: str) -> list[dict]:
        run = self.run(run_id)
        inbox = self.content.inbox(run["mission_id"])
        act = self.activity(run_id)
        asked = self.store.questions_asked(run_id)
        docs = self.store.documents_read(run_id)
        unlocked = self.store.unlocked_messages(run_id)
        last_action = self._last_action_at(run_id)
        return [q for q in inbox["questions"]
                if q["id"] not in asked and self._trigger_ok(q["trigger"], run, act, unlocked, asked, docs, last_action)]

    # -- actions ---------------------------------------------------------------
    def ask(self, run_id: str, qid: str) -> dict:
        run = self.run(run_id)
        inbox = self.content.inbox(run["mission_id"])
        q = next((x for x in inbox["questions"] if x["id"] == qid), None)
        if q is None:
            raise NotFound(f"Question inconnue : {qid}")
        asked = self.store.questions_asked(run_id)
        if qid not in asked and qid not in {x["id"] for x in self.available_questions(run_id)}:
            raise Conflict("Cette question n'est pas encore disponible.")
        self.store.ask_question(run_id, qid)
        self.refresh_unlocks(run_id)
        return {"id": q["id"], "to": q["to"], "text": q["text"], "answer_md": q["answer_md"], "precision": q.get("precision"),
                "asked_at": self.store.questions_asked(run_id)[qid]}

    def read_message(self, run_id: str, mid: str) -> dict:
        self.run(run_id)
        if not self.store.mark_message_read(run_id, mid):
            raise NotFound(f"Message inconnu ou non encore reçu : {mid}")
        new = self.refresh_unlocks(run_id)
        return {"id": mid, "read": True, "newly_unlocked": new}

    def read_document(self, run_id: str, world_id: str, doc_id: str) -> None:
        run = self.run(run_id)
        if run.get("world_id") and run["world_id"] != world_id:
            return
        self.store.mark_document_read(run_id, doc_id)
        self.refresh_unlocks(run_id)

    def next_hint(self, run_id: str) -> dict:
        run = self.run(run_id)
        hints = self.content.hints(run["mission_id"])
        used = {h["hint_id"] for h in self.store.hints_used(run_id)}
        pending = [h for h in hints if h["id"] not in used]
        # un indice dont les prérequis (« requires ») ne sont pas encore révélés passe après les autres
        nxt = next((h for h in pending if set(_ids(h.get("requires"))) <= used), pending[0] if pending else None)
        if nxt is None:
            raise Conflict("Tous les indices ont déjà été révélés.")
        self.store.use_hint(run_id, nxt["id"], nxt.get("tier"))
        return {"id": nxt["id"], "tier": nxt.get("tier", 1), "text_md": nxt["text_md"],
                "remaining": len(hints) - len(used) - 1}

    def hints_revealed(self, run_id: str) -> list[dict]:
        run = self.run(run_id)
        by_id = {h["id"]: h for h in self.content.hints(run["mission_id"])}
        out = []
        for u in self.store.hints_used(run_id):
            h = by_id.get(u["hint_id"], {})
            out.append({"id": u["hint_id"], "tier": u["tier"], "text_md": h.get("text_md", ""), "used_at": u["used_at"]})
        return out

    # -- jalons ------------------------------------------------------------------
    def _grid_milestone(self, run: dict, ms_id: str) -> dict | None:
        lst = (self.content.answer_key(run["mission_id"]).get("milestones") or {})
        lst = lst.get("list") if isinstance(lst, dict) else None
        return next((x for x in (lst or []) if isinstance(x, dict) and x.get("id") == ms_id), None)

    def _attempts_used(self, run: dict, ms: dict) -> int:
        """Quota par mission pour les jalons de grille (toutes tentatives) ; par tentative pour les autres."""
        if milestone_kind(ms) == "grid":
            return self.store.milestone_checks_count(run["mission_id"], ms["id"])
        return len([c for c in self.store.milestone_checks(run["id"]) if c["milestone_id"] == ms["id"]])

    def _max_attempts(self, run: dict, ms: dict) -> int | None:
        kind = milestone_kind(ms)
        if kind in {"value", "choice"}:
            return int((ms.get("check") or {}).get("max_attempts", DEFAULT_MILESTONE_ATTEMPTS))
        if kind == "grid":
            spec = self._grid_milestone(run, ms["id"]) or {}
            return int(spec.get("max_attempts", DEFAULT_GRID_MILESTONE_ATTEMPTS))
        return None

    def milestones(self, run_id: str) -> list[dict]:
        run = self.run(run_id)
        m = self.mission_of(run)
        checks = self.store.milestone_checks(run_id)
        out = []
        for ms in m.get("milestones", []) or []:
            mine = [c for c in checks if c["milestone_id"] == ms["id"]]
            kind = milestone_kind(ms)
            last = None
            if mine:
                last = {k: mine[-1].get(k) for k in ("ok", "checked_at")}
            if mine:
                last["draft_version"] = mine[-1].get("draft_version")
            out.append({"id": ms["id"], "label": ms.get("label") or ms.get("title"), "section": ms.get("section", ms.get("deliverable_section")),
                        "check_kind": kind, "done": any(c["ok"] for c in mine) or (kind == "self" and bool(mine)),
                        "attempts": self._attempts_used(run, ms), "attempts_this_run": len(mine),
                        "max_attempts": self._max_attempts(run, ms),
                        "quota_scope": "mission" if kind == "grid" else "run", "last": last})
        return out

    def check_milestone(self, run_id: str, milestone_id: str, answer: Any) -> dict:
        """Auto-vérification d'un jalon : juste / partiel / pas encore, sans jamais dire pourquoi ni quelle cause."""
        run = self.run(run_id)
        m = self.mission_of(run)
        ms = next((x for x in m.get("milestones", []) or [] if x["id"] == milestone_id), None)
        if ms is None:
            raise NotFound(f"Jalon inconnu : {milestone_id}")
        kind = milestone_kind(ms)
        check = ms.get("check") if isinstance(ms.get("check"), dict) else {}
        prior = [c for c in self.store.milestone_checks(run_id) if c["milestone_id"] == milestone_id]
        used = self._attempts_used(run, ms)
        max_att = self._max_attempts(run, ms)
        draft = self.store.get_draft(run_id)
        if answer is None:  # sans réponse explicite : on vérifie le brouillon enregistré
            answer = draft["deliverable"]
        partial = False
        values: dict = {}
        spec: dict = {}
        if kind in {"value", "choice"} and any(c["ok"] for c in prior):
            return {"milestone_id": milestone_id, "ok": True, "partial": False,
                    "message_md": ms.get("feedback_ok_md", "Jalon déjà validé."), "attempts": len(prior), "max_attempts": max_att}
        if max_att is not None and used >= max_att:
            scope = "pour cette mission (toutes tentatives confondues)" if kind == "grid" else "pour ce jalon"
            raise Conflict(f"Nombre maximal de vérifications atteint ({max_att}) {scope}.")
        if kind in {"value", "choice"}:
            expected = self._milestone_expected(run, ms)
            if expected is None:
                raise Conflict("Vérification indisponible : la vérité de simulation n'est pas générée pour ce profil.")
            ok: bool | None = _milestone_compare(kind, answer, expected, check)
        elif kind == "activity":
            act = self.activity(run_id)
            ok = act["queries"] >= int(check.get("after_queries", 0)) and act["hypotheses"] >= int(check.get("after_hypotheses", 0))
        elif kind == "grid":
            spec = self._grid_milestone(run, milestone_id) or {}
            if not spec:
                raise Conflict("Vérification indisponible : la grille ne décrit pas ce jalon.")
            truth = load_truth(self.settings.truth_path(run["profile"]))
            if not truth:
                raise Conflict("Vérification indisponible : la vérité de simulation n'est pas générée pour ce profil.")
            from .evaluation_grid import GridEvaluator, MilestoneNotReady
            ge = GridEvaluator(m, self.content.answer_key(run["mission_id"]), truth, profile=run["profile"],
                               queries=self.store.list_queries(run_id))
            try:
                ok, partial, values = ge.check_milestone(spec, answer)
            except MilestoneNotReady as e:
                raise Conflict(str(e)) from None
        else:
            ok = None
        ak = self.content.answer_key(run["mission_id"]) if kind == "grid" else None
        h = fingerprint(milestone_projection(ms, spec, answer, ak))
        dv = draft["version"] if draft["version"] and fingerprint(milestone_projection(ms, spec, draft["deliverable"], ak)) == h else None
        rec = self.store.add_milestone_check(run_id, milestone_id, answer, ok, draft_version=dv, answer_hash=h)
        if ok:
            msg = spec.get("message_ok_md") or ms.get("feedback_ok_md")
        elif ok is False and partial:
            msg = spec.get("message_partial_md") or spec.get("message_ko_md") or ms.get("feedback_ko_md")
        elif ok is False:
            msg = spec.get("message_ko_md") or ms.get("feedback_ko_md")
        else:
            msg = ms.get("feedback_self_md")
        default = {True: "Juste.", False: "Pas encore : reprenez votre travail.", None: "Auto-évaluation enregistrée."}[ok]
        msg = _fill(msg or default, values)
        return {"milestone_id": milestone_id, "ok": ok, "partial": bool(partial and not ok), "message_md": msg,
                "checked_at": rec["checked_at"], "attempts": used + 1, "max_attempts": max_att,
                "quota_scope": "mission" if kind == "grid" else "run", "draft_version": dv}

    def checked_state(self, run_id: str, deliverable: dict) -> dict:
        """Par jalon vérifié : ce qu'il regardait (``milestone_projection``) a-t-il changé dans ``deliverable`` ?
        Regroupé par section ; une section jamais vérifiée n'apparaît pas."""
        run = self.run(run_id)
        m = self.mission_of(run)
        checks = self.store.milestone_checks(run_id)
        out, sections = [], {}
        for ms in m.get("milestones", []) or []:
            mine = [c for c in checks if c["milestone_id"] == ms["id"] and c.get("ok") is not None]
            if not mine:
                continue
            last = mine[-1]
            spec = self._grid_milestone(run, ms["id"]) if milestone_kind(ms) == "grid" else None
            ak = self.content.answer_key(run["mission_id"]) if spec else None
            changed = (fingerprint(milestone_projection(ms, spec, deliverable, ak))
                       != fingerprint(milestone_projection(ms, spec, last["answer"], ak)))
            key = ms.get("deliverable_section") or ms.get("section") or milestone_section_key(ms, spec)
            out.append({"milestone_id": ms["id"], "section": key, "checked_at": last["checked_at"], "ok": last["ok"],
                        "draft_version": last.get("draft_version"), "changed_since_check": changed})
            s = sections.setdefault(key, {"changed_since_check": False, "last_checked_at": None, "milestones": {}})
            s["milestones"][ms["id"]] = changed
            s["changed_since_check"] = s["changed_since_check"] or changed
            s["last_checked_at"] = max(filter(None, [s["last_checked_at"], last["checked_at"]]))
        versions = [c.get("draft_version") for c in checks if c.get("draft_version")]
        return {"milestones": out, "sections": sections, "last_checked_draft_version": max(versions) if versions else None,
                "differs_from_last_checked": any(x["changed_since_check"] for x in out) if out else None}

    # -- options de décision --------------------------------------------------------
    def decision_options_unlocked(self, run_id: str | None) -> bool:
        """``mission.unlock.decision_options`` : {after_hypotheses: N, or_after_milestone: "M2"} ; sans règle : visibles."""
        if run_id is None:
            return False
        run = self.run(run_id)
        rule = (self.mission_of(run).get("unlock") or {}).get("decision_options")
        if not isinstance(rule, dict) or run["status"] == "soumise":
            return True
        act = self.activity(run_id)
        if "after_hypotheses" in rule and act["hypotheses"] >= int(rule["after_hypotheses"]):
            return True
        if "after_queries" in rule and act["queries"] >= int(rule["after_queries"]):
            return True
        ms = rule.get("or_after_milestone") or rule.get("after_milestone")
        if ms and any(c["ok"] for c in self.store.milestone_checks(run_id) if c["milestone_id"] == ms):
            return True
        return not any(k in rule for k in ("after_hypotheses", "after_queries", "or_after_milestone", "after_milestone"))

    def mission_has_decision_lock(self, mission_id: str) -> bool:
        return isinstance((self.content.mission(mission_id).get("unlock") or {}).get("decision_options"), dict)

    def _milestone_expected(self, run: dict, ms: dict) -> Any:
        check = ms.get("check") or {}
        ak_ms = (self.content.answer_key(run["mission_id"]).get("milestones") or {}).get(ms["id"], {})
        if "expected" in ak_ms:
            return ak_ms["expected"]
        path = ak_ms.get("truth_path") or check.get("truth_path")
        if not path:
            return None
        truth = load_truth(self.settings.truth_path(run["profile"]))
        return get_path(truth, path) if truth else None

    # -- vue système -------------------------------------------------------------
    def system_view_level(self, run_id: str) -> int:
        run = self.run(run_id)
        if run["status"] == "soumise":
            return 2
        rule = self.level1_rule(run)
        act = self.activity(run_id)
        return 1 if act["queries"] >= rule["queries"] and act["hypotheses"] >= rule["hypotheses"] else 0

    def level1_rule(self, run: dict) -> dict:
        """Seuils du niveau 1 de la vue système (``mission.unlock.system_view_level_1``) ; requêtes réussies."""
        m = self.mission_of(run)
        rule = dict(DEFAULT_LEVEL1)
        u = (m.get("unlock") or {}).get("system_view_level_1")
        if isinstance(u, dict):  # règle explicite : une clé absente vaut 0
            rule = {"queries": int(u.get("queries", u.get("after_queries", 0))),
                    "hypotheses": int(u.get("hypotheses", u.get("after_hypotheses", 0)))}
        elif u in ("start", "after_start", "on_start"):
            rule = {"queries": 0, "hypotheses": 0}
        return rule

    def world_level(self, world_id: str, run_id: str | None) -> tuple[int, str | None]:
        """Niveau débloqué pour un univers : celui de la tentative donnée, sinon le meilleur de ses tentatives."""
        if run_id:
            run = self.run(run_id)
            if run.get("world_id") != world_id:
                return 0, None
            return self.system_view_level(run_id), run["mission_id"]
        best, mission = 0, None
        for r in self.store.list_runs():
            if r.get("world_id") == world_id:
                lvl = self.system_view_level(r["id"])
                if lvl > best:
                    best, mission = lvl, r["mission_id"]
        return best, mission

    def system_view(self, world_id: str, requested: int | None, run_id: str | None) -> dict:
        base = self.content.system_view(world_id)
        unlocked, mission_id = self.world_level(world_id, run_id)
        level = unlocked if requested is None else max(0, min(int(requested), unlocked))
        nodes = [n for n in base.get("nodes", []) if int(n.get("level", n.get("reveal", 0)) or 0) <= level]
        edges = [e for e in base.get("edges", []) if int(e.get("level", e.get("reveal", 0)) or 0) <= level]
        if level >= 2 and mission_id:
            sealed = self.content.sealed_system_view(mission_id) or {}
            ids = {n.get("id") for n in nodes}
            nodes += [n for n in sealed.get("nodes", []) if n.get("id") not in ids]
            edges += sealed.get("edges", [])
        unlock = None
        runs = [self.run(run_id)] if run_id else [r for r in self.store.list_runs() if r.get("world_id") == world_id and r["status"] != "soumise"]
        if runs and runs[0].get("world_id") == world_id and unlocked < 1:
            r0 = runs[0]
            act = self.activity(r0["id"])
            unlock = {"next_level": 1, "run_id": r0["id"], "rule": self.level1_rule(r0),
                      "progress": {"queries": act["queries"], "hypotheses": act["hypotheses"]}}
        return {"world": world_id, "level": level, "unlocked_level": unlocked, "max_level": 2,
                "nodes": nodes, "edges": edges, "unlock": unlock}

    # -- état complet --------------------------------------------------------------
    def state(self, run_id: str) -> dict:
        self.refresh_unlocks(run_id)
        run = self.run(run_id)
        m = self.mission_of(run)
        inbox = self.content.inbox(run["mission_id"])
        unlocked = self.store.unlocked_messages(run_id)
        msgs = []
        for msg in inbox["messages"]:
            u = unlocked.get(msg["id"])
            if u:
                msgs.append({"id": msg["id"], "from": msg["from"], "role": msg.get("role"), "subject": msg["subject"],
                             "body_md": msg["body_md"], "unlocked_at": u["unlocked_at"], "read": bool(u.get("read_at"))})
        msgs.sort(key=lambda x: x["unlocked_at"])
        asked = self.store.questions_asked(run_id)
        qmap = {q["id"]: q for q in inbox["questions"]}
        asked_list = [{"id": qid, "to": qmap[qid]["to"], "text": qmap[qid]["text"], "answer_md": qmap[qid]["answer_md"],
                       "precision": qmap[qid].get("precision"), "asked_at": ts}
                      for qid, ts in asked.items() if qid in qmap]
        try:
            n_hints = len(self.content.hints(run["mission_id"]))
        except ContentError:
            n_hints = 0
        used = self.hints_revealed(run_id)
        queries = self.store.list_queries(run_id, limit=200)
        hyps = self.store.list_hypotheses(run_id)
        milestones = self.milestones(run_id)
        dec_unlocked = self.decision_options_unlocked(run_id)
        checked = [x for x in self.store.milestone_checks(run_id)]
        last_ms = checked[-1] if checked else None
        stamps = [run["updated_at"]] + [q["created_at"] for q in queries[:1]] + [h["updated_at"] for h in hyps]
        resume = {
            "last_activity_at": max(stamps),
            "saved_queries": [_query_public(q) for q in queries if q["saved"]][:5],
            "open_hypotheses": [h for h in hyps if h["status"] == "ouverte"],
            "last_milestone": ({"id": last_ms["milestone_id"], "ok": last_ms["ok"], "checked_at": last_ms["checked_at"]}
                               if last_ms else None),
            "next_milestone": next((x["id"] for x in milestones if not x["done"]), None),
        }
        resume["next_action"] = next_action(run, msgs, self.activity(run_id), milestones)
        return {
            "run_id": run["id"],
            "mission_id": run["mission_id"],
            "world_id": run.get("world_id"),
            "mission_title": m.get("title"),
            "profile": run["profile"],
            "engine_version": run.get("engine_version"),
            "status": run["status"],
            "created_at": run["created_at"],
            "updated_at": run["updated_at"],
            "submitted_at": run["submitted_at"],
            "attempts": len(self.store.submissions(run_id)),
            "activity": self.activity(run_id),
            "system_view_level": self.system_view_level(run_id),
            "inbox": msgs,
            "questions": {"available": [{"id": q["id"], "to": q["to"], "text": q["text"]} for q in self.available_questions(run_id)],
                          "asked": asked_list},
            "hypotheses": hyps,
            "notes": {"text_md": run["notes_md"], "updated_at": run["notes_updated_at"]},
            "hints_used": used,
            "hints_remaining": max(0, n_hints - len(used)),
            "milestones": milestones,
            "decision_options": m.get("decision_options", []) if dec_unlocked else [],
            "decision_options_locked": not dec_unlocked,
            "resume": resume,
            "next_action": resume["next_action"],
            "documents_read": sorted(self.store.documents_read(run_id)),
            "queries": [_query_public(q) for q in queries],
        }


def next_action(run: dict, inbox: list[dict], activity: dict, milestones: list[dict]) -> dict:
    """Prochaine action calculée sur l'état réel de la tentative (jamais figée côté client) :
    ``{code, text, tab?, href?, milestone_id?}``. Onglets : messages, donnees, hypotheses, sql, livrable."""
    if run["status"] == "soumise":
        return {"code": "lire_evaluation", "text": "Lire l'évaluation et le corrigé.", "href": f"#/evaluation/{run['id']}"}
    unread = [m for m in inbox if not m.get("read")]
    if unread:
        n = len(unread)
        return {"code": "lire_messages", "tab": "messages",
                "text": f"Lire {'le message non lu' if n == 1 else f'les {n} messages non lus'} de vos interlocuteurs."}
    if activity.get("queries", 0) == 0:
        return {"code": "explorer", "tab": "donnees", "text": "Parcourir le dictionnaire, puis lancer une première requête."}
    if activity.get("hypotheses", 0) == 0:
        return {"code": "formuler", "tab": "hypotheses", "text": "Écrire une première hypothèse testable."}
    todo = [x for x in milestones if not x.get("done")]
    if not milestones or not todo:
        return {"code": "soumettre", "tab": "livrable",
                "text": "Tous les jalons sont validés : relisez le livrable, puis soumettez-le." if milestones
                else "Relisez le livrable, puis soumettez-le."}
    nxt = todo[0]
    done = len(milestones) - len(todo)
    label = nxt.get("label") or nxt["id"]
    return {"code": "jalon", "tab": "livrable", "milestone_id": nxt["id"],
            "text": f"Prochain jalon : {label} ({done} sur {len(milestones)} validé{'s' if done > 1 else ''})."}


def _query_public(q: dict) -> dict:
    """``evidence`` : la requête peut-elle appuyer une affirmation du livrable (règle publique de ``is_evidence``) ?"""
    from .sqlbox import is_evidence
    out = {k: q.get(k) for k in ("id", "sql", "created_at", "elapsed_ms", "row_count", "truncated", "columns",
                                 "error_kind", "error_message", "saved", "name", "ok", "tables")}
    out["evidence"] = is_evidence(q) if q.get("tables") is not None else None
    return out


def _norm_pct(v: float) -> float:
    return v * 100.0 if abs(v) <= 1.0 else v


def _milestone_compare(kind: str, answer: Any, expected: Any, check: dict) -> bool:
    if kind == "value":
        try:
            a = float(answer if not isinstance(answer, dict) else answer.get("value"))
        except (TypeError, ValueError):
            return False
        tol = float(check.get("tolerance", 0.5))
        if isinstance(expected, (int, float)):
            exp = [float(expected)]
        else:
            exp = [float(x) for x in expected]
        if check.get("unit") == "pct":
            return any(abs(_norm_pct(a) - _norm_pct(e)) <= tol for e in exp)
        return any(abs(a - e) <= tol for e in exp)
    # choice
    ans = answer.get("value") if isinstance(answer, dict) else answer
    exp = expected if isinstance(expected, list) else [expected]
    norm = lambda x: str(x).strip().lower()  # noqa: E731
    if isinstance(ans, list):
        return {norm(x) for x in ans} == {norm(x) for x in exp}
    return norm(ans) in {norm(x) for x in exp}


def _ids(v: Any) -> list[str]:
    if v is None:
        return []
    return [str(x) for x in (v if isinstance(v, list) else [v])]


def _fill(msg: str, values: dict) -> str:
    """Remplit un message de jalon ; une clé non fournie s'affiche « — » (jamais d'accolade brute)."""
    from .evaluation import fill_template
    return fill_template(msg, values or {})


def public_mission(content: Content, mission_id: str, decision_options_unlocked: bool = True) -> dict:
    m = mission_public(content.mission(mission_id), decision_options_unlocked)
    from .evaluation import self_assessment_criteria
    try:
        m["self_assessment_criteria"] = self_assessment_criteria(content.answer_key(mission_id))
    except ContentError:
        m["self_assessment_criteria"] = self_assessment_criteria({})
    tq = content.transfer_question(mission_id)
    if tq:
        m["transfer_question"] = tq
    return m
