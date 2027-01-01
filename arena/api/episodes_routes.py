"""Routes HTTP des enquêtes éclair (``/api/episodes…``), incluses dans l'application par ``app.include_router``.

| Route | Réponse |
|---|---|
| ``GET /api/episodes`` | ``{types: [{id, label, summary, duration_min, needs, skills, concept}], confidence_levels: [50, 70, 90]}`` |
| ``POST /api/episodes/{type}/new`` | corps facultatif ``{seed}`` ; ``type`` = un identifiant ou ``surprise`` → instance publique (sans réponse), 201 |
| ``GET /api/episodes/instances/{id}`` | instance publique ; ``result`` seulement si l'instance a reçu une réponse |
| ``POST /api/episodes/instances/{id}/sql`` | ``{sql}`` → ``{columns, types, rows, row_count, truncated, elapsed_ms, query_id}`` ; erreur du joueur : 400 ``{error}`` |
| ``POST /api/episodes/instances/{id}/answer`` | ``{value, confidence: 50\\|70\\|90}`` → ``{correct, expected, explanation_md, transfer_question_md, …}`` ; 409 si déjà répondu |
| ``GET /api/episodes/history`` | ``{items: [...], answered, open}`` |
| ``GET /api/episodes/calibration`` | ``{levels: [{confidence, n, correct, rate, gap}], n, rate, mean_confidence, brier, by_type, reading_md}`` |
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from arena.engine import simbridge
from arena.engine.sqlbox import DataNotReady, SqlUserError
from arena.episodes import EpisodeError
from arena.episodes.service import EpisodeConflict, EpisodeNotFound, EpisodeService


class NewIn(BaseModel):
    seed: int | None = Field(None, ge=0, le=2**31 - 1)


class SqlIn(BaseModel):
    sql: str = Field(..., max_length=100_000)


class AnswerIn(BaseModel):
    value: Any = None
    confidence: int


def build_router(service: EpisodeService) -> APIRouter:
    r = APIRouter(prefix="/api/episodes", tags=["enquêtes éclair"])

    def nf(eid: str):
        return HTTPException(404, f"Épisode inconnu : {eid}")

    @r.get("")
    def types():
        return service.types()

    @r.get("/history")
    def history():
        return service.history()

    @r.get("/calibration")
    def calibration():
        return service.calibration()

    @r.get("/instances/{eid}")
    def get_instance(eid: str):
        try:
            return service.get(eid)
        except EpisodeNotFound:
            raise nf(eid) from None

    @r.post("/instances/{eid}/sql")
    def sql(eid: str, body: SqlIn):
        try:
            return service.sql(eid, body.sql)
        except EpisodeNotFound:
            raise nf(eid) from None
        except EpisodeConflict as e:
            raise HTTPException(409, str(e)) from None
        except DataNotReady:
            raise HTTPException(409, "La base de cet épisode est introuvable : lancez une nouvelle enquête.") from None
        except SqlUserError as e:
            return JSONResponse({"error": e.to_dict(), "query_id": None, "elapsed_ms": None}, status_code=400)

    @r.post("/instances/{eid}/answer")
    def answer(eid: str, body: AnswerIn):
        try:
            return service.answer(eid, body.value, body.confidence)
        except EpisodeNotFound:
            raise nf(eid) from None
        except EpisodeConflict as e:
            raise HTTPException(409, str(e)) from None
        except EpisodeError as e:
            raise HTTPException(422, str(e)) from None

    @r.post("/{type_id}/new", status_code=201)
    def new(type_id: str, body: NewIn | None = Body(None)):
        try:
            return service.create(type_id, body.seed if body else None)
        except EpisodeNotFound:
            raise HTTPException(404, f"Type d'épisode inconnu : {type_id}") from None
        except simbridge.SimUnavailable as e:
            raise HTTPException(503, f"Cet épisode a besoin du moteur de simulation : {e}") from None

    return r
