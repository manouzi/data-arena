"""Chargement et validation du contenu public (``content/``) et scellé (``sealed/``).

Le contenu public peut être servi tel quel (sauf les réponses des questions, révélées quand on les pose).
Le contenu scellé n'est lu que par :
- ``hints()``          → route dédiée, un indice à la fois ;
- ``answer_key()``, ``debrief()``, ``sealed_system_view()``, ``truth()`` → évaluation et corrigé, après soumission.

Toute erreur de structure produit une ``ContentError`` avec le fichier et le chemin JSON fautif.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,80}$")
TRIGGER_KINDS = {"at", "after_queries", "after_hypotheses", "after_message", "day", "after_question", "after_document"}
HYPOTHESIS_STATUSES = ("ouverte", "confirmée", "écartée")
SKILLS = ("business", "sql", "data_quality", "kpi", "investigation", "root_cause", "systems", "decision", "communication", "modeling")


class ContentError(Exception):
    pass


def safe_id(value: str) -> bool:
    return bool(SAFE_ID.match(value or "")) and ".." not in value


def read_json(path: Path) -> Any:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise ContentError(f"Fichier introuvable : {path}") from None
    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        raise ContentError(f"JSON invalide dans {path} (ligne {e.lineno}, colonne {e.colno}) : {e.msg}") from None


def _require(obj: Any, keys: dict[str, type | tuple], where: str) -> None:
    if not isinstance(obj, dict):
        raise ContentError(f"{where} : un objet JSON est attendu.")
    for k, t in keys.items():
        if k not in obj:
            raise ContentError(f"{where} : champ obligatoire « {k} » absent.")
        if not isinstance(obj[k], t):
            tn = t.__name__ if isinstance(t, type) else "/".join(x.__name__ for x in t)
            raise ContentError(f"{where} : « {k} » doit être de type {tn} (reçu {type(obj[k]).__name__}).")


def validate_trigger(trig: Any, where: str) -> dict:
    if trig is None:
        return {"at": "start"}
    if not isinstance(trig, dict) or len(trig) != 1:
        raise ContentError(f"{where} : « trigger » doit être un objet à une seule clé parmi {sorted(TRIGGER_KINDS)}.")
    (k, v), = trig.items()
    if k not in TRIGGER_KINDS:
        raise ContentError(f"{where} : déclencheur inconnu « {k} » (attendu : {sorted(TRIGGER_KINDS)}).")
    if k == "at" and v != "start":
        raise ContentError(f"{where} : seul {{\"at\": \"start\"}} est reconnu.")
    if k in {"after_queries", "after_hypotheses", "day"} and (not isinstance(v, int) or isinstance(v, bool) or v < 0):
        raise ContentError(f"{where} : « {k} » attend un entier positif.")
    if k in {"after_message", "after_question", "after_document"} and not isinstance(v, str):
        raise ContentError(f"{where} : « {k} » attend un identifiant (texte).")
    return trig


def validate_mission(m: Any, where: str) -> dict:
    _require(m, {"id": str, "world": str, "title": str, "briefing_md": str, "objectives": list,
                 "deliverable": dict, "cause_categories": list, "decision_options": list}, where)
    if not safe_id(m["id"]):
        raise ContentError(f"{where} : identifiant de mission invalide « {m['id']} ».")
    d = m.get("difficulty")
    if d is not None and (not isinstance(d, int) or not 1 <= d <= 5):
        raise ContentError(f"{where} : « difficulty » doit être un entier de 1 à 5.")
    for i, s in enumerate(m.get("skills", [])):
        if s not in SKILLS:
            raise ContentError(f"{where} : skills[{i}] = « {s} » n'est pas une compétence connue {SKILLS}.")
    ids = set()
    for i, opt in enumerate(m["decision_options"]):
        _require(opt, {"id": str, "label": str}, f"{where} decision_options[{i}]")
        if opt["id"] in ids:
            raise ContentError(f"{where} : décision en double « {opt['id']} ».")
        ids.add(opt["id"])
    for i, c in enumerate(m["cause_categories"]):
        if not isinstance(c, (str, dict)) or (isinstance(c, dict) and "id" not in c):
            raise ContentError(f"{where} cause_categories[{i}] : texte ou objet {{id, label}} attendu.")
    unlock = m.get("unlock", {}) or {}
    if not isinstance(unlock, dict):
        raise ContentError(f"{where} : « unlock » doit être un objet.")
    for i, ms in enumerate(m.get("milestones", []) or []):
        _require(ms, {"id": str}, f"{where} milestones[{i}]")
        if not isinstance(ms.get("label", ms.get("title")), str):
            raise ContentError(f"{where} milestones[{i}] : « title » (ou « label ») obligatoire.")
        ms.setdefault("label", ms.get("title"))
        check = ms.get("check")
        if check is not None and not isinstance(check, dict):
            check = None  # texte descriptif : la vérification est décrite par la grille
        if check is not None and check.get("kind", "grid") not in {"value", "choice", "activity", "self", "grid"}:
            raise ContentError(f"{where} milestones[{i}].check.kind doit valoir value|choice|activity|self|grid.")
    return m


def validate_inbox(inbox: Any, where: str) -> dict:
    _require(inbox, {"messages": list}, where)
    inbox.setdefault("questions", [])
    seen: set[str] = set()
    for i, msg in enumerate(inbox["messages"]):
        w = f"{where} messages[{i}]"
        _require(msg, {"id": str, "from": str, "subject": str, "body_md": str}, w)
        if msg["id"] in seen:
            raise ContentError(f"{w} : identifiant en double « {msg['id']} ».")
        seen.add(msg["id"])
        msg["trigger"] = validate_trigger(msg.get("trigger"), w)
    for i, q in enumerate(inbox["questions"]):
        w = f"{where} questions[{i}]"
        _require(q, {"id": str, "to": str, "text": str, "answer_md": str}, w)
        if q["id"] in seen:
            raise ContentError(f"{w} : identifiant en double « {q['id']} ».")
        seen.add(q["id"])
        q["trigger"] = validate_trigger(q.get("trigger"), w)
    return inbox


def parse_front_matter(text: str) -> tuple[dict, str]:
    """Front-matter YAML minimal : lignes ``clé: valeur`` entre deux lignes ``---``."""
    meta: dict[str, Any] = {}
    if text.startswith("---"):
        lines = text.splitlines()
        for j in range(1, len(lines)):
            if lines[j].strip() == "---":
                for line in lines[1:j]:
                    if ":" in line and not line.lstrip().startswith("#"):
                        k, v = line.split(":", 1)
                        v = v.strip()
                        if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
                            v = v[1:-1]
                        meta[k.strip()] = v
                return meta, "\n".join(lines[j + 1:]).lstrip("\n")
    return meta, text


@dataclass
class Content:
    content_dir: Path
    sealed_dir: Path
    _missions: dict[str, dict] = field(default_factory=dict, init=False)
    _inboxes: dict[str, dict] = field(default_factory=dict, init=False)
    _worlds: dict[str, dict] = field(default_factory=dict, init=False)

    # -- univers ---------------------------------------------------------------
    def world_ids(self) -> list[str]:
        base = self.content_dir / "worlds"
        if not base.is_dir():
            return []
        return sorted(p.name for p in base.iterdir() if (p / "world.json").is_file() and safe_id(p.name))

    def world(self, world_id: str) -> dict:
        if not safe_id(world_id) or world_id not in self.world_ids():
            raise KeyError(world_id)
        if world_id not in self._worlds:
            w = read_json(self.content_dir / "worlds" / world_id / "world.json")
            if not isinstance(w, dict):
                raise ContentError(f"world.json de {world_id} : objet attendu.")
            w.setdefault("id", world_id)
            self._worlds[world_id] = w
        return self._worlds[world_id]

    def documents(self, world_id: str) -> list[dict]:
        self.world(world_id)
        d = self.content_dir / "worlds" / world_id / "documents"
        out = []
        if d.is_dir():
            for p in sorted(d.glob("*.md")):
                if not safe_id(p.stem):
                    continue
                meta, _ = parse_front_matter(p.read_text(encoding="utf-8"))
                out.append({"id": p.stem, "title": meta.get("title", p.stem), "author": meta.get("author"),
                            "date": meta.get("date"), "kind": meta.get("kind")})
        return out

    def document(self, world_id: str, doc_id: str) -> dict:
        if not safe_id(doc_id) or doc_id not in {d["id"] for d in self.documents(world_id)}:
            raise KeyError(doc_id)
        p = self.content_dir / "worlds" / world_id / "documents" / f"{doc_id}.md"
        meta, body = parse_front_matter(p.read_text(encoding="utf-8"))
        return {"id": doc_id, "title": meta.get("title", doc_id), "author": meta.get("author"),
                "date": meta.get("date"), "kind": meta.get("kind"), "meta": meta, "body_md": body}

    def system_view(self, world_id: str) -> dict:
        self.world(world_id)
        p = self.content_dir / "worlds" / world_id / "system-view.json"
        if not p.is_file():
            return {"nodes": [], "edges": []}
        sv = read_json(p)
        _require(sv, {"nodes": list}, str(p))
        sv.setdefault("edges", [])
        return sv

    # -- missions --------------------------------------------------------------
    def mission_ids(self) -> list[str]:
        base = self.content_dir / "missions"
        if not base.is_dir():
            return []
        return sorted(p.name for p in base.iterdir() if (p / "mission.json").is_file() and safe_id(p.name))

    def mission(self, mission_id: str) -> dict:
        if not safe_id(mission_id) or mission_id not in self.mission_ids():
            raise KeyError(mission_id)
        if mission_id not in self._missions:
            p = self.content_dir / "missions" / mission_id / "mission.json"
            self._missions[mission_id] = validate_mission(read_json(p), str(p))
        return self._missions[mission_id]

    def inbox(self, mission_id: str) -> dict:
        self.mission(mission_id)
        if mission_id not in self._inboxes:
            p = self.content_dir / "missions" / mission_id / "inbox.json"
            self._inboxes[mission_id] = validate_inbox(read_json(p), str(p)) if p.is_file() else {"messages": [], "questions": []}
        return self._inboxes[mission_id]

    def validate_all(self) -> list[str]:
        """Charge tout le contenu public ; renvoie la liste des erreurs (vide si tout va bien)."""
        errors = []
        for wid in self.world_ids():
            try:
                self.world(wid); self.system_view(wid); self.documents(wid)
            except ContentError as e:
                errors.append(str(e))
        for mid in self.mission_ids():
            try:
                m = self.mission(mid); self.inbox(mid)
                if m["world"] not in self.world_ids():
                    errors.append(f"Mission {mid} : univers « {m['world']} » introuvable.")
            except ContentError as e:
                errors.append(str(e))
        return errors

    # -- scellé ----------------------------------------------------------------
    def _sealed(self, mission_id: str, name: str) -> Path:
        self.mission(mission_id)
        return self.sealed_dir / "missions" / mission_id / name

    def hints(self, mission_id: str) -> list[dict]:
        p = self._sealed(mission_id, "hints.json")
        if not p.is_file():
            return []
        raw = read_json(p)
        data = raw.get("hints", []) if isinstance(raw, dict) else raw
        if not isinstance(data, list):
            raise ContentError(f"{p} : liste d'indices attendue.")
        for i, h in enumerate(data):
            _require(h, {"id": str, "text_md": str}, f"{p} [{i}]")
        order = raw.get("recommended_order") if isinstance(raw, dict) else None
        if isinstance(order, list) and order:
            rank = {hid: k for k, hid in enumerate(order)}
            return [h for _, h in sorted(enumerate(data), key=lambda x: (rank.get(x[1]["id"], len(rank)), int(x[1].get("tier", 1)), x[0]))]
        # ordre par défaut : palier croissant, puis ordre du fichier
        return [h for _, h in sorted(enumerate(data), key=lambda x: (int(x[1].get("tier", 1)), x[0]))]

    def answer_key(self, mission_id: str) -> dict:
        p = self._sealed(mission_id, "answer-key.json")
        if not p.is_file():
            return {}
        ak = read_json(p)
        if not isinstance(ak, dict):
            raise ContentError(f"{p} : objet attendu.")
        return ak

    def debrief(self, mission_id: str) -> str | None:
        p = self._sealed(mission_id, "debrief.md")
        return p.read_text(encoding="utf-8") if p.is_file() else None

    def sealed_system_view(self, mission_id: str) -> dict | None:
        p = self._sealed(mission_id, "system-view-sealed.json")
        return read_json(p) if p.is_file() else None

    def transfer_question(self, mission_id: str) -> dict | None:
        """Seule partie de la grille exposée avant soumission : la question de transfert (sans lien avec les causes)."""
        t = self.answer_key(mission_id).get("transfer")
        if not isinstance(t, dict) or not t.get("question_md"):
            return None
        return {"id": t.get("id", "transfert"), "question_md": t["question_md"],
                "criteria": [{"id": c.get("id"), "label": c.get("label"), "max": c.get("max", 3)}
                             for c in t.get("criteria", []) if isinstance(c, dict)]}


def mission_summary(m: dict) -> dict:
    keys = ["id", "world", "title", "sector", "difficulty", "duration_estimate_min", "skills", "technologies",
            "prerequisites", "objectives", "summary"]
    return {k: m.get(k) for k in keys if k in m}


def milestone_kind(ms: dict) -> str:
    check = ms.get("check")
    return check.get("kind", "grid") if isinstance(check, dict) else "grid"


def mission_public(m: dict, decision_options_unlocked: bool = True) -> dict:
    """Mission telle que servie : sans les paramètres de vérification des jalons (ils peuvent référencer la vérité),
    et sans les libellés de décisions tant que ``unlock.decision_options`` n'est pas satisfait."""
    out = dict(m)
    if "milestones" in out:
        pub = []
        for ms in out["milestones"]:
            check = ms.get("check") if isinstance(ms.get("check"), dict) else {}
            item = {k: v for k, v in ms.items() if k != "check" or not isinstance(v, dict)}
            item["check_kind"] = milestone_kind(ms)
            for k in ("input", "options"):
                if check.get(k):
                    item[k] = check[k]
            pub.append(item)
        out["milestones"] = pub
    if not decision_options_unlocked:
        out["decision_options"] = []
        out["decision_options_locked"] = True
        out["decision_options_count"] = len(m.get("decision_options", []))
    return out
