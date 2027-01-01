"""API HTTP de Data Arena (FastAPI) — CONTRACTS §8.

Lancement : ``uv run python -m arena.api --port 8790`` (écoute 127.0.0.1 uniquement).
Toutes les réponses d'erreur « métier » sont en français : ``{"detail": "…"}`` ; les erreurs SQL du joueur
ont leur propre format (voir ``sql_query``).
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import re

from fastapi import Body, FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from arena.engine import simbridge
from arena.engine.config import Settings
from arena.engine.content import HYPOTHESIS_STATUSES, Content, ContentError, mission_summary
from arena.engine.evaluation import Evaluator
from arena.engine.evaluation_grid import GridEvaluator, is_structured
from arena.engine.lab import Lab, LabError
from arena.engine.missions import Conflict, MissionEngine, NotFound, public_mission
from arena.engine.progress import compute_progress
from arena.engine.report import render_report
from arena.engine.sqlbox import DataNotReady, SqlBox, SqlUserError
from arena.engine.store import Store, backup_database
from arena.engine.truth import load_truth, render

log = logging.getLogger("arena.api")

MAX_TEXT = 50_000
ALLOWED_HOSTS = ["127.0.0.1", "localhost", "testserver"]


# -- corps de requêtes ---------------------------------------------------------------

class SqlQueryIn(BaseModel):
    sql: str = Field(..., max_length=100_000)
    run_id: str | None = None
    save_as: str | None = Field(None, max_length=200)


class SelfAssessmentIn(BaseModel):
    self_assessment: dict[str, float | int | None] = Field(default_factory=dict)


class QueryPatchIn(BaseModel):
    saved: bool | None = None
    name: str | None = Field(None, max_length=200)


class HypothesisIn(BaseModel):
    text_md: str = Field(..., min_length=1, max_length=MAX_TEXT)
    status: str = "ouverte"
    evidence_md: str = Field("", max_length=MAX_TEXT)


class HypothesisPatch(BaseModel):
    text_md: str | None = Field(None, max_length=MAX_TEXT)
    status: str | None = None
    evidence_md: str | None = Field(None, max_length=MAX_TEXT)


class NotesIn(BaseModel):
    text_md: str = Field("", max_length=200_000)


class MilestoneIn(BaseModel):
    answer: Any = None  # absent : le brouillon serveur est vérifié


class RunIn(BaseModel):
    new: bool = False


class DraftIn(BaseModel):
    deliverable: dict[str, Any] = Field(default_factory=dict)
    self_assessment: Any = None
    base_version: int | None = None  # version lue par le client (ou en-tête If-Match) : 409 si le brouillon a changé


class LabRunIn(BaseModel):
    model: str
    overrides: dict[str, Any] | None = None
    seed: int | None = None
    start: str | None = None
    end: str | None = None


class LabCompareIn(BaseModel):
    model: str
    scenarios: list[dict[str, Any]]
    seed: int | None = None
    start: str | None = None
    end: str | None = None
    include_baseline: bool = True


def _norm_status(s: str) -> str:
    table = {"ouverte": "ouverte", "confirmee": "confirmée", "confirmée": "confirmée", "ecartee": "écartée", "écartée": "écartée"}
    v = table.get((s or "").strip().lower())
    if v is None:
        raise HTTPException(422, f"Statut d'hypothèse invalide « {s} » : attendu {', '.join(HYPOTHESIS_STATUSES)}.")
    return v


def normalize_self_assessment(sa: Any) -> dict:
    """Accepte ``{critère: note}``, ``{section: {critère: note}}`` ou ``[{id, value}]`` ; renvoie ``{critère: note}``."""
    if sa is None:
        return {}
    if isinstance(sa, list):
        sa = {x.get("id"): x.get("value", x.get("score")) for x in sa if isinstance(x, dict) and x.get("id")}
    if not isinstance(sa, dict):
        raise HTTPException(422, "« self_assessment » doit être un objet {critère: note}.")
    out: dict = {}
    for k, v in sa.items():
        if isinstance(v, dict):
            out.update({kk: vv for kk, vv in v.items() if not isinstance(vv, (dict, list))})
        elif not isinstance(v, list):
            out[str(k)] = v
    for k, v in out.items():
        if v is not None and not isinstance(v, (int, float)):
            try:
                out[k] = float(str(v).replace(",", "."))
            except ValueError:
                raise HTTPException(422, f"Auto-évaluation : note non numérique pour « {k} ».") from None
    return out


DELIVERABLE_KEYS = {"kpi", "causes", "rejected", "decisions", "memo_md", "transfer_md", "self_assessment"}
DEFAULT_REQUIREMENTS = {"min_causes": 2, "min_decisions": 1, "justification_min_words": 40, "memo_min_words": 80}


def _words(t: Any) -> int:
    return len(re.findall(r"\w+", t)) if isinstance(t, str) else 0


def _num(v: Any) -> float | None:
    if isinstance(v, bool) or v is None:
        return None
    try:
        return float(str(v).replace(",", ".").replace("%", "").strip())
    except ValueError:
        return None


def missing_items(d: dict, mission: dict) -> list[dict]:
    """Ce qui manque pour qu'un livrable soit soumissible (règles publiques, ``mission.submission_requirements``)."""
    req = {**DEFAULT_REQUIREMENTS, **(mission.get("submission_requirements") or {})}
    miss: list[dict] = []
    kpi = d.get("kpi") or {}
    if _num(kpi.get("official_value_check")) is None:
        miss.append({"field": "kpi.official_value_check", "message": "Valeur officielle recalculée du KPI (nombre)."})
    if _num(kpi.get("corrected_value")) is None:
        miss.append({"field": "kpi.corrected_value", "message": "Valeur corrigée du KPI (nombre)."})
    if not (str(kpi.get("definition_md") or "").strip() or str(kpi.get("definition_id") or "").strip()):
        miss.append({"field": "kpi.definition_md", "message": "Définition du KPI corrigé."})
    causes = [c for c in d.get("causes") or [] if isinstance(c, dict)]
    complete = [c for c in causes if isinstance(c.get("scope"), dict) and any(str(v).strip() for v in c["scope"].values() if v is not None)
                and _num(c.get("impact_pts")) is not None and str(c.get("category") or "").strip()]
    if len(complete) < int(req["min_causes"]):
        miss.append({"field": "causes", "message": f"Au moins {req['min_causes']} causes complètes (catégorie, périmètre et impact chiffré) : "
                                                   f"{len(complete)} actuellement."})
    dec = d.get("decisions") or {}
    sel = [x for x in dec.get("selected") or [] if isinstance(x, str)]
    if len(sel) < int(req["min_decisions"]):
        miss.append({"field": "decisions.selected", "message": f"Au moins {req['min_decisions']} décision retenue."})
    nj = _words(dec.get("justification_md"))
    if nj < int(req["justification_min_words"]):
        miss.append({"field": "decisions.justification_md", "message": f"Justification des décisions d'au moins {req['justification_min_words']} mots : {nj} actuellement."})
    nm = _words(d.get("memo_md"))
    if nm < int(req["memo_min_words"]):
        miss.append({"field": "memo_md", "message": f"Mémo d'au moins {req['memo_min_words']} mots : {nm} actuellement."})
    return miss


def validate_deliverable(d: Any) -> dict:
    if not isinstance(d, dict):
        raise HTTPException(422, "Le livrable doit être un objet JSON (voir CONTRACTS §7).")
    for key, typ in (("kpi", dict), ("decisions", dict), ("self_assessment", dict)):
        if key in d and d[key] is not None and not isinstance(d[key], typ):
            raise HTTPException(422, f"Livrable : « {key} » doit être un objet.")
    for key in ("causes", "rejected"):
        if key in d and d[key] is not None:
            if not isinstance(d[key], list) or not all(isinstance(x, dict) for x in d[key]):
                raise HTTPException(422, f"Livrable : « {key} » doit être une liste d'objets.")
            if len(d[key]) > 30:
                raise HTTPException(422, f"Livrable : au plus 30 éléments dans « {key} ».")
    if d.get("decisions") and d["decisions"].get("free_text_md") is not None and (
            not isinstance(d["decisions"]["free_text_md"], str) or len(d["decisions"]["free_text_md"]) > MAX_TEXT):
        raise HTTPException(422, "Livrable : « decisions.free_text_md » doit être un texte.")
    for key in ("memo_md", "transfer_md"):
        if key in d and d[key] is not None and (not isinstance(d[key], str) or len(d[key]) > MAX_TEXT):
            raise HTTPException(422, f"Livrable : « {key} » doit être un texte de moins de {MAX_TEXT} caractères.")
    if d.get("decisions") and not isinstance(d["decisions"].get("selected", []), list):
        raise HTTPException(422, "Livrable : « decisions.selected » doit être une liste d'identifiants.")
    return d


# -- application -------------------------------------------------------------------------

class Arena:
    """Assemble les composants (un seul par processus)."""

    def __init__(self, settings: Settings):
        self.settings = settings
        settings.var_dir.mkdir(parents=True, exist_ok=True)
        self.backup = backup_database(settings.sqlite_path, settings.var_dir / "backups", keep=settings.backups_kept)
        self.store = Store(settings.sqlite_path)
        self.content = Content(settings.content_dir, settings.sealed_dir)
        self.sqlbox = SqlBox(settings.duckdb_path(), timeout_s=settings.sql_timeout_s, max_rows=settings.sql_max_rows,
                             memory_limit=settings.sql_memory, threads=settings.sql_threads)
        self.engine = MissionEngine(settings, self.content, self.store)
        self.lab = Lab(settings.profile, self.store.submitted_missions)
        from arena.episodes.service import EpisodeService  # enquêtes éclair (Agent 9)
        self.episodes = EpisodeService(self.store, settings.var_dir)

    def close(self) -> None:
        self.episodes.close()
        self.sqlbox.close()
        self.store.close()


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    arena = Arena(settings)

    @asynccontextmanager
    async def lifespan(_app):
        yield
        arena.close()

    app = FastAPI(title="Data Arena", version="0.1.0", docs_url="/api/_docs", redoc_url=None,
                  openapi_url="/api/_openapi.json", lifespan=lifespan)
    app.state.arena = arena
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=ALLOWED_HOSTS)

    @app.middleware("http")
    async def _headers(request: Request, call_next):
        resp = await call_next(request)
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("Referrer-Policy", "no-referrer")
        if request.url.path.startswith("/api/"):
            resp.headers.setdefault("Cache-Control", "no-store")
        return resp

    @app.exception_handler(NotFound)
    async def _nf(_, exc: NotFound):
        return JSONResponse({"detail": str(exc.args[0] if exc.args else "Introuvable.")}, status_code=404)

    @app.exception_handler(Conflict)
    async def _cf(_, exc: Conflict):
        return JSONResponse({"detail": str(exc)}, status_code=409)

    @app.exception_handler(ContentError)
    async def _ce(_, exc: ContentError):
        log.error("Contenu invalide : %s", exc)
        return JSONResponse({"detail": f"Contenu de mission invalide : {exc}"}, status_code=500)

    @app.exception_handler(simbridge.SimUnavailable)
    async def _su(_, exc: simbridge.SimUnavailable):
        return JSONResponse({"detail": str(exc)}, status_code=503)

    E, C, S = arena.engine, arena.content, arena.store

    def run_or_404(run_id: str) -> dict:
        return E.run(run_id)

    def mission_or_404(mission_id: str) -> dict:
        try:
            return C.mission(mission_id)
        except KeyError:
            raise HTTPException(404, f"Mission inconnue : {mission_id}") from None

    def world_or_404(world_id: str) -> dict:
        try:
            return C.world(world_id)
        except KeyError:
            raise HTTPException(404, f"Univers inconnu : {world_id}") from None

    # ---- santé et univers
    @app.get("/api/health")
    def health():
        errors = C.validate_all()
        return {"status": "ok" if not errors else "degrade", "profile": settings.profile, "data_ready": arena.sqlbox.ready,
                "simulation_available": simbridge.available(), "schema_version": S.version,
                "content_errors": errors, "missions": C.mission_ids()}

    @app.get("/api/worlds")
    def worlds():
        out = []
        for wid in C.world_ids():
            w = C.world(wid)
            out.append({k: w.get(k) for k in ("id", "name", "tagline", "sector", "summary") if k in w} | {"id": wid})
        return out

    @app.get("/api/worlds/{world_id}")
    def world(world_id: str):
        return world_or_404(world_id)

    @app.get("/api/worlds/{world_id}/documents")
    def documents(world_id: str):
        world_or_404(world_id)
        return C.documents(world_id)

    @app.get("/api/worlds/{world_id}/documents/{doc_id}")
    def document(world_id: str, doc_id: str, run_id: str | None = None):
        world_or_404(world_id)
        try:
            doc = C.document(world_id, doc_id)
        except KeyError:
            raise HTTPException(404, f"Document inconnu : {doc_id}") from None
        if run_id:
            E.read_document(run_id, world_id, doc_id)
        return doc

    @app.get("/api/worlds/{world_id}/system-view")
    def system_view(world_id: str, level: int | None = Query(None, ge=0, le=2), run_id: str | None = None):
        world_or_404(world_id)
        return E.system_view(world_id, level, run_id)

    # ---- missions et tentatives
    @app.get("/api/missions")
    def missions():
        out = []
        for mid in C.mission_ids():
            m = C.mission(mid)
            runs = S.list_runs(mid)
            out.append(mission_summary(m) | {"runs": len(runs), "submitted": any(r["status"] == "soumise" for r in runs),
                                             "current_run_id": runs[0]["id"] if runs else None})
        return out

    @app.get("/api/missions/{mission_id}")
    def mission(mission_id: str, run_id: str | None = None):
        """Sans ``run_id`` (ou tant que ``unlock.decision_options`` n'est pas satisfait), les libellés des décisions sont masqués."""
        mission_or_404(mission_id)
        unlocked = not E.mission_has_decision_lock(mission_id)
        if run_id:
            r = run_or_404(run_id)
            if r["mission_id"] == mission_id:
                unlocked = E.decision_options_unlocked(run_id)
        m = public_mission(C, mission_id, unlocked)
        # grille d'auto-évaluation (Agent 4) : ses libellés viennent du corrigé et peuvent orienter l'enquête (l'un d'eux
        # énonce un constat attendu) ; elle n'est donc exposée qu'avec une tentative soumise, comme le contenu l'annonce
        if not (run_id and (S.get_run(run_id) or {}).get("status") == "soumise"):
            m.pop("self_assessment_criteria", None)
        m["runs"] = [{"id": r["id"], "status": r["status"], "created_at": r["created_at"], "submitted_at": r["submitted_at"]}
                     for r in S.list_runs(mission_id)]
        return m

    def _run_public(r: dict) -> dict:
        evals = S.evaluations(r["id"])
        last = evals[-1] if evals else None
        return {"run_id": r["id"], "id": r["id"], "mission_id": r["mission_id"], "world_id": r.get("world_id"), "profile": r["profile"],
                "status": r["status"], "mode": r.get("mode", "evaluated"), "created_at": r["created_at"], "updated_at": r["updated_at"],
                "submitted_at": r["submitted_at"], "submitted": r["status"] == "soumise",
                "score": (last or {}).get("score"), "score_auto": ((last or {}).get("score") or {}).get("auto"),
                # étiquette stable : une tentative dont une soumission a été évaluée reste « evaluated »
                "evaluation_mode": "evaluated" if any(e.get("mode") == "evaluated" for e in evals) else (last or {}).get("mode"),
                "evaluated_score": next((e.get("score") for e in evals if e.get("mode") == "evaluated"), None)}

    @app.post("/api/missions/{mission_id}/runs", status_code=201)
    def start_run(mission_id: str, response: Response, body: RunIn | None = None):
        """Reprend la tentative ouverte (HTTP 200, ``resumed: true``) ; ``{"new": true}`` en crée une nouvelle (201).
        Le mode (``evaluated`` | ``training``) est décidé par le serveur."""
        mission_or_404(mission_id)
        if body and body.new and S.open_evaluated_run(mission_id):
            raise HTTPException(409, "Terminez d'abord votre tentative évaluée : soumettez-la avant d'ouvrir une tentative "
                                     "d'entraînement (une tentative d'entraînement révélerait le corrigé).")
        if not (body and body.new):
            open_run = S.open_run(mission_id)
            if open_run:
                response.status_code = 200
                return _run_public(open_run) | {"resumed": True}
        run = E.start_run(mission_id)
        return _run_public(run) | {"resumed": False}

    @app.get("/api/missions/{mission_id}/runs")
    def mission_runs(mission_id: str):
        mission_or_404(mission_id)
        return [_run_public(r) for r in S.list_runs(mission_id)]

    @app.get("/api/runs")
    def runs():
        return [_run_public(r) for r in S.list_runs()]

    # ---- brouillon du livrable
    def _foreign(run_id: str, d: dict) -> dict:
        """Requêtes citées absentes du journal de cette tentative (copiées d'une autre tentative, ou inventées)."""
        from arena.engine.evaluation import foreign_query_ids
        ids = foreign_query_ids(d or {}, {q["id"]: q for q in S.list_queries(run_id)})
        msg = (f"{len(ids)} requête(s) citée(s) n'appartiennent pas au journal de cette tentative : elles ne comptent pas comme "
               "preuves. Relancez-les dans cette tentative et citez les nouveaux identifiants.") if ids else None
        return {"foreign_query_ids": ids, "foreign_query_message": msg}

    @app.get("/api/runs/{run_id}/draft")
    def get_draft(run_id: str):
        run_or_404(run_id)
        dr = S.get_draft(run_id)
        return dr | {"checked": E.checked_state(run_id, dr["deliverable"])["sections"]} | _foreign(run_id, dr["deliverable"])

    @app.put("/api/runs/{run_id}/draft")
    def put_draft(run_id: str, body: DraftIn, request: Request):
        """Remplace le brouillon : ``{deliverable, self_assessment, base_version?}`` → ``{deliverable, self_assessment, version,
        updated_at, checked}`` ; 409 ``{detail, current_version, current_draft}`` si ``base_version`` (ou If-Match) est dépassée."""
        run_or_404(run_id)
        base = body.base_version
        im = (request.headers.get("if-match") or "").strip().strip('"').removeprefix("W/").strip('"')
        if base is None and im:
            try:
                base = int(im)
            except ValueError:
                raise HTTPException(422, "En-tête If-Match : numéro de version attendu.") from None
        d = validate_deliverable(dict(body.deliverable))
        sa = normalize_self_assessment(body.self_assessment if body.self_assessment is not None else d.pop("self_assessment", None))
        d.pop("self_assessment", None)
        if len(str(d)) > 400_000:
            raise HTTPException(422, "Brouillon trop volumineux.")
        res = S.put_draft(run_id, d, sa, base_version=base)
        if res.get("conflict"):
            cur = res["current"]
            return JSONResponse({"detail": "Le brouillon a été modifié ailleurs (autre onglet ou navigateur) depuis votre dernière "
                                           "lecture : rechargez-le ou fusionnez avant d'enregistrer.",
                                 "current_version": cur["version"], "current_draft": cur}, status_code=409)
        return res | {"checked": E.checked_state(run_id, d)["sections"]}

    @app.get("/api/runs/{run_id}")
    def run_state(run_id: str):
        return E.state(run_id)

    @app.post("/api/runs/{run_id}/questions/{qid}")
    def ask(run_id: str, qid: str):
        return E.ask(run_id, qid)

    @app.post("/api/runs/{run_id}/messages/{mid}/read")
    def read_message(run_id: str, mid: str):
        return E.read_message(run_id, mid)

    @app.post("/api/runs/{run_id}/documents/{doc_id}/read")
    def read_doc(run_id: str, doc_id: str):
        run = run_or_404(run_id)
        try:
            C.document(run["world_id"], doc_id)
        except KeyError:
            raise HTTPException(404, f"Document inconnu : {doc_id}") from None
        E.read_document(run_id, run["world_id"], doc_id)
        return {"doc_id": doc_id, "read": True}

    # ---- hypothèses
    @app.get("/api/runs/{run_id}/hypotheses")
    def list_h(run_id: str):
        run_or_404(run_id)
        return S.list_hypotheses(run_id)

    @app.post("/api/runs/{run_id}/hypotheses", status_code=201)
    def add_h(run_id: str, body: HypothesisIn):
        run_or_404(run_id)
        h = S.add_hypothesis(run_id, body.text_md, _norm_status(body.status), body.evidence_md)
        E.refresh_unlocks(run_id)
        return h

    def _h(run_id: str, hid: str) -> dict:
        run_or_404(run_id)
        h = S.get_hypothesis(hid)
        if not h or h["run_id"] != run_id:
            raise HTTPException(404, f"Hypothèse inconnue : {hid}")
        return h

    @app.get("/api/runs/{run_id}/hypotheses/{hid}")
    def get_h(run_id: str, hid: str):
        return _h(run_id, hid)

    @app.patch("/api/runs/{run_id}/hypotheses/{hid}")
    def patch_h(run_id: str, hid: str, body: HypothesisPatch):
        _h(run_id, hid)
        return S.update_hypothesis(hid, text_md=body.text_md, evidence_md=body.evidence_md,
                                   status=_norm_status(body.status) if body.status is not None else None)

    @app.delete("/api/runs/{run_id}/hypotheses/{hid}")
    def del_h(run_id: str, hid: str):
        _h(run_id, hid)
        S.delete_hypothesis(hid)
        return {"id": hid, "deleted": True}

    # ---- notes
    @app.get("/api/runs/{run_id}/notes")
    def get_notes(run_id: str):
        r = run_or_404(run_id)
        return {"text_md": r["notes_md"], "updated_at": r["notes_updated_at"]}

    @app.put("/api/runs/{run_id}/notes")
    def put_notes(run_id: str, body: NotesIn):
        run_or_404(run_id)
        return S.set_notes(run_id, body.text_md)

    # ---- indices et jalons
    @app.post("/api/runs/{run_id}/hints")
    def hint(run_id: str):
        return E.next_hint(run_id)

    @app.get("/api/runs/{run_id}/milestones")
    def milestones(run_id: str):
        return E.milestones(run_id)

    @app.post("/api/runs/{run_id}/milestones/{milestone_id}/check")
    def check_milestone(run_id: str, milestone_id: str, body: MilestoneIn | None = None):
        return E.check_milestone(run_id, milestone_id, body.answer if body else None)

    # ---- SQL
    @app.get("/api/sql/schema")
    def sql_schema():
        try:
            return arena.sqlbox.schema() | {"profile": settings.profile, "max_rows": settings.sql_max_rows,
                                            "timeout_s": settings.sql_timeout_s}
        except DataNotReady as e:
            raise HTTPException(503, str(e)) from None

    @app.post("/api/sql/query")
    def sql_query(body: SqlQueryIn):
        """Succès : ``{columns, types, rows, row_count, truncated, elapsed_ms, query_id}``.
        Erreur du joueur : HTTP 400 ``{"error": {kind, message, hint, raw}, "query_id", "elapsed_ms"}``."""
        if body.run_id:
            run_or_404(body.run_id)
        try:
            res = arena.sqlbox.execute(body.sql)
        except DataNotReady as e:
            raise HTTPException(503, str(e)) from None
        except SqlUserError as err:
            qid = S.log_query(body.run_id, body.sql, elapsed_ms=None, error_kind=err.kind, error_message=err.message,
                              save_as=body.save_as) if body.run_id else None
            if body.run_id:
                E.refresh_unlocks(body.run_id)
            return JSONResponse({"error": err.to_dict(), "query_id": qid, "elapsed_ms": None}, status_code=400)
        if body.run_id:
            res.query_id = S.log_query(body.run_id, body.sql, elapsed_ms=res.elapsed_ms, row_count=res.row_count,
                                       truncated=res.truncated, columns=res.columns, save_as=body.save_as,
                                       tables=res.tables, aggregates=res.aggregates, metadata=res.metadata)
            E.refresh_unlocks(body.run_id)
        return res.to_dict()

    @app.get("/api/runs/{run_id}/queries")
    def queries(run_id: str, saved_only: bool = False):
        run_or_404(run_id)
        from arena.engine.missions import _query_public
        qs = [_query_public(q) for q in S.list_queries(run_id)]
        return [q for q in qs if q["saved"]] if saved_only else qs

    @app.patch("/api/runs/{run_id}/queries/{qid}")
    def patch_query(run_id: str, qid: str, body: QueryPatchIn):
        run_or_404(run_id)
        q = S.get_query(qid)
        if not q or q["run_id"] != run_id:
            raise HTTPException(404, f"Requête inconnue : {qid}")
        S.update_query(qid, saved=body.saved, name=body.name)
        return {"id": qid, "saved": bool(S.get_query(qid)["saved"]), "name": S.get_query(qid)["name"]}

    # ---- soumission et évaluation
    def _queries_analyzed(run_id: str) -> list[dict]:
        """Journal de la tentative, avec l'analyse des tables lues (complétée pour les requêtes antérieures à la v3)."""
        qs = S.list_queries(run_id)
        for q in qs:
            if q.get("error_kind") is None and q.get("tables") is None:
                try:
                    info = arena.sqlbox.analyze(q["sql"])
                except DataNotReady:
                    break
                S.set_query_analysis(q["id"], info["tables"], info["aggregates"], info["metadata"])
                q.update(tables=info["tables"], aggregates=info["aggregates"], metadata=info["metadata"])
        return qs

    def _evaluator(run: dict) -> Evaluator:
        m = C.mission(run["mission_id"])
        ak = C.answer_key(run["mission_id"])
        truth = load_truth(settings.truth_path(run["profile"]))
        scenario = ak.get("scenario") or m.get("scenario") or run["mission_id"]
        seeds = (ak.get("decisions") or {}).get("seeds") if isinstance(ak.get("decisions"), dict) else None
        decision_fn = None
        if simbridge.available():
            def decision_fn(sel, start, end, _p=run["profile"], _s=scenario):
                return simbridge.evaluate_decisions(_p, _s, sel, start, end, seeds=seeds)
        if is_structured(ak):
            return GridEvaluator(m, ak, truth, profile=run["profile"], queries=_queries_analyzed(run["id"]),
                                 hints_used=S.hints_used(run["id"]), hints=C.hints(run["mission_id"]), decision_fn=decision_fn)
        return Evaluator(m, ak, truth, profile=run["profile"], queries=_queries_analyzed(run["id"]),
                         hints_used=S.hints_used(run["id"]), decision_fn=decision_fn)

    @app.post("/api/runs/{run_id}/submit")
    def submit(run_id: str, body: Any = Body(None)):
        """Corps : ``{"confirm_reveal": true, "deliverable": {…}?, "self_assessment": {…}?}``. Sans ``deliverable``, le
        brouillon serveur est soumis. Livrable incomplet ou révélation non confirmée : HTTP 422 ``{detail, missing}``."""
        run = run_or_404(run_id)
        body = body if body is not None else {}
        if not isinstance(body, dict):
            raise HTTPException(422, "Le corps doit être un objet JSON : {confirm_reveal, deliverable}.")
        draft = S.get_draft(run_id)
        if isinstance(body.get("deliverable"), dict):
            source, raw = "body", dict(body["deliverable"])
        elif DELIVERABLE_KEYS & set(body):  # forme historique : le livrable directement dans le corps
            source, raw = "body", {k: v for k, v in body.items() if k not in {"confirm_reveal", "deliverable"}}
        else:
            source, raw = "draft", dict(draft["deliverable"])
        d = validate_deliverable(raw)
        sa = body.get("self_assessment", d.get("self_assessment"))
        d["self_assessment"] = normalize_self_assessment(sa if sa is not None else draft["self_assessment"])
        missing = missing_items(d, C.mission(run["mission_id"]))
        if body.get("confirm_reveal") is not True:
            missing.append({"field": "confirm_reveal", "message": "Confirmez que la soumission révèle l'évaluation et le corrigé "
                                                                  "(« confirm_reveal »: true)."})
        if missing:
            return JSONResponse({"detail": "Livrable incomplet : rien n'a été soumis ni révélé.", "missing": missing}, status_code=422)
        ev = _evaluator(run)
        checked = E.checked_state(run_id, d)
        foreign = _foreign(run_id, d)

        def build(attempt: int, sid: str, now: str) -> dict:
            r = ev.evaluate(d)
            return {"run_id": run_id, "mission_id": run["mission_id"], "profile": run["profile"],
                    "engine_version": run.get("engine_version"), "attempt": attempt,
                    "submission_id": sid, "submitted_at": now, "milestones": E.milestones(run_id),
                    "deliverable_source": source, "draft_version": draft["version"] if source == "draft" else None,
                    "checked_state": checked, "self_assessment": d["self_assessment"], **foreign, **r}

        def evidence(result: dict) -> list[dict]:
            sec_of = {"kpi": "kpi", "data_quality": "kpi", "root_cause": "causes"}
            return [{"skill": s["skill"], "score": s["score"], "source": s["source"], "section": sec_of.get(s["skill"]),
                     "evidence_md": s["evidence_md"]} for s in result["skills"]]

        result = S.save_submission_and_evaluation(run_id, d, build, evidence)
        return result | {"debrief_available": C.debrief(run["mission_id"]) is not None}

    @app.put("/api/runs/{run_id}/self-assessment")
    def self_assessment(run_id: str, body: SelfAssessmentIn):
        """Auto-évaluation du mémo après soumission (la grille, issue du corrigé, n'est montrée qu'à ce moment) :
        recalcule la seule section « memo » de la dernière évaluation et le score d'auto-évaluation, sans rejouer le reste."""
        run = run_or_404(run_id)
        evals = S.evaluations(run_id)
        if run["status"] != "soumise" or not evals:
            raise HTTPException(409, "L'auto-évaluation du mémo se fait après la soumission.")
        latest = evals[-1]
        sub = S.submission(latest["submission_id"]) or {}
        d = dict(sub.get("deliverable") or {})
        d["self_assessment"] = {**(d.get("self_assessment") or {}), **{k: v for k, v in body.self_assessment.items() if v is not None}}
        sec = _evaluator(run).eval_memo(d)
        old = next((s for s in latest["sections"] if s["id"] == "memo"), None)
        sec["weight"] = old.get("weight", 0.0) if old else 0.0
        items = sec.pop("skill_items", [])
        latest["sections"] = [sec if s["id"] == "memo" else s for s in latest["sections"]] if old else latest["sections"] + [sec]
        ss = [s for s in latest["sections"] if s["nature"] == "self" and s.get("available", True) and s.get("score") is not None and s.get("weight", 0) > 0]
        tw = sum(s["weight"] for s in ss)
        latest["score"] = {**latest.get("score", {}), "self": round(100 * sum(s["score"] * s["weight"] for s in ss) / tw, 1) if tw else None,
                           "self_weight": round(tw, 4)}
        evidence = [{"skill": sk, "score": sc, "evidence_md": f"{lab} : {int(round(sc * 100))} % (auto-évaluation après soumission)"}
                    for sk, sc, lab in items if sc is not None] if latest.get("mode", "evaluated") == "evaluated" else []
        S.update_self_assessment(run_id, latest["evaluation_id"], latest, evidence, "memo")
        return {"run_id": run_id, "section": sec, "score": latest["score"]}

    _singles_cache: dict = {}

    def _debrief_truth(run: dict, debrief: str | None) -> dict:
        """Vérité du corrigé, complétée des décisions calculées à la demande (``truth.decisions.singles``)."""
        from arena.engine.truth import complete_decision_truth
        truth = load_truth(settings.truth_path(run["profile"]))
        if not debrief or not simbridge.available():
            return truth
        ak = C.answer_key(run["mission_id"])
        dcfg = ak.get("decisions") if isinstance(ak.get("decisions"), dict) else {}
        period = (truth.get("decisions") or {}).get("period") or dcfg.get("window") or {"start": "2026-06-01", "end": "2026-08-31"}
        scenario = ak.get("scenario") or C.mission(run["mission_id"]).get("scenario") or run["mission_id"]

        def evaluate(sel, _p=run["profile"]):
            key = (_p, scenario, tuple(sel), period["start"], period["end"])
            if key not in _singles_cache:
                _singles_cache[key] = simbridge.evaluate_decisions(_p, scenario, list(sel), period["start"], period["end"],
                                                                   seeds=dcfg.get("seeds"))
            return _singles_cache[key]
        return complete_decision_truth(truth, debrief, evaluate)

    @app.get("/api/runs/{run_id}/evaluation")
    def evaluation(run_id: str):
        run = run_or_404(run_id)
        evals = S.evaluations(run_id)
        if run["status"] != "soumise" or not evals:
            raise HTTPException(409, "Mission non soumise : l'évaluation et le corrigé sont disponibles après soumission du livrable.")
        debrief = C.debrief(run["mission_id"])
        truth = _debrief_truth(run, debrief)
        return {"latest": evals[-1],
                "mode": evals[-1].get("mode", "evaluated"),
                "history": [{"attempt": e["attempt"], "mode": e.get("mode", "evaluated"), "submitted_at": e["submitted_at"],
                             "score": e["score"], "score_auto": (e.get("score") or {}).get("auto"),
                             "score_self": (e.get("score") or {}).get("self")} for e in evals],
                "debrief_md": render(debrief, truth) if debrief else None,
                "hints_all": C.hints(run["mission_id"]),
                "system_view_level": 2}

    # ---- progression et rapport
    @app.get("/api/progress")
    def progress():
        ms = []
        for mid in C.mission_ids():
            try:
                ms.append(C.mission(mid))
            except ContentError:
                pass
        return compute_progress(S.skill_evidence(), S.list_runs(), ms, doc_exists=_doc_exists)

    def _doc_exists(rel: str) -> bool:
        """La page est-elle servie sous ``/docs`` ? (portail non construit : aucun lien plutôt qu'un lien mort)."""
        site = settings.docs_site_dir
        return site.is_dir() and (site / rel).is_file() and ".." not in rel

    @app.get("/api/runs/{run_id}/report.html", response_class=HTMLResponse)
    def report(run_id: str):
        run = run_or_404(run_id)
        m = C.mission(run["mission_id"])
        html = render_report(run, m, E.state(run_id), S.submissions(run_id), S.evaluations(run_id))
        return HTMLResponse(html, headers={"Content-Disposition": f'inline; filename="rapport-{run_id}.html"'})

    # ---- laboratoire
    @app.get("/api/lab/models")
    def lab_models():
        return arena.lab.models()

    @app.post("/api/lab/run")
    def lab_run(body: LabRunIn):
        try:
            return arena.lab.run(body.model, body.overrides, body.seed, body.start, body.end)
        except LabError as e:
            raise HTTPException(422, str(e)) from None
        except PermissionError as e:
            raise HTTPException(403, str(e)) from None

    @app.post("/api/lab/compare")
    def lab_compare(body: LabCompareIn):
        try:
            return arena.lab.compare(body.model, body.scenarios, body.seed, body.start, body.end, body.include_baseline)
        except LabError as e:
            raise HTTPException(422, str(e)) from None
        except PermissionError as e:
            raise HTTPException(403, str(e)) from None

    # ---- enquêtes éclair (module séparé ; avant la route 404 générique)
    from arena.api.episodes_routes import build_router
    app.include_router(build_router(arena.episodes))

    @app.api_route("/api/{rest:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"], include_in_schema=False)
    def api_404(rest: str):
        raise HTTPException(404, f"Route d'API inconnue : /api/{rest}")

    # ---- statique (monté en dernier ; jamais sealed/, data/ ni var/)
    docs_dir: Path = settings.docs_site_dir
    if docs_dir.is_dir():
        app.mount("/docs", StaticFiles(directory=docs_dir, html=True), name="docs")
    shared = settings.web_dir / "shared"
    if shared.is_dir():
        app.mount("/shared", StaticFiles(directory=shared), name="shared")
    web_app = settings.web_dir / "app"
    if (web_app / "index.html").is_file():
        app.mount("/", StaticFiles(directory=web_app, html=True), name="app")
    else:
        @app.get("/", include_in_schema=False)
        def placeholder():
            return HTMLResponse("<!DOCTYPE html><html lang='fr'><meta charset='utf-8'><title>Data Arena</title>"
                                "<body style='font-family:system-ui;margin:3rem'><h1>Data Arena</h1>"
                                "<p>L'API fonctionne (<a href='/api/health'>/api/health</a>). L'interface web/app n'est pas encore installée.</p></body></html>")
    return app

