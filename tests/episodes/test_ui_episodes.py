"""Interface des enquêtes éclair dans Chromium, contre l'API réelle (serveur lancé sur un port libre, état temporaire).

- l'éditeur SQL repart de la requête de départ de chaque nouvelle instance après une navigation interne (sans rechargement) ;
- une valeur hors de la plage plausible est signalée avant l'envoi, et le bouton de réponse reste inactif ;
- la calibration signale « trop peu de réponses pour conclure » sous 5 réponses par niveau.

Ignoré si Playwright ou les données demo manquent.
    uv run pytest tests/episodes/test_ui_episodes.py
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

pw = pytest.importorskip("playwright.sync_api")
ROOT = Path(__file__).resolve().parents[2]


def _data_dir() -> Path | None:
    cands = [os.environ.get("ARENA_DATA_DIR"), ROOT / "data"]
    if ROOT.parent.name == "worktrees" and ROOT.parent.parent.name == ".claude":
        cands.append(ROOT.parents[2] / "data")
    for c in cands:
        if c and (Path(c) / "demo").is_dir():
            return Path(c)
    return None


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def base(tmp_path_factory):
    data = _data_dir()
    if data is None:
        pytest.skip("données demo non générées (ARENA_DATA_DIR)")
    port = _free_port()
    env = {**os.environ, "ARENA_PROFILE": "demo", "ARENA_DATA_DIR": str(data), "ARENA_VAR_DIR": str(tmp_path_factory.mktemp("var"))}
    proc = subprocess.Popen([sys.executable, "-m", "arena.api", "--port", str(port)], cwd=ROOT, env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    url = f"http://127.0.0.1:{port}"
    try:
        for _ in range(60):
            try:
                urllib.request.urlopen(url + "/api/health", timeout=1)
                break
            except Exception:
                time.sleep(0.5)
        else:
            pytest.fail("l'API n'a pas démarré")
        yield url
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


def _api(base: str, method: str, path: str, body: dict | None = None) -> dict:
    req = urllib.request.Request(base + "/api" + path, method=method, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())


@pytest.fixture()
def page(base):
    with pw.sync_playwright() as p:
        b = p.chromium.launch()
        ctx = b.new_context(viewport={"width": 1440, "height": 900})
        pg = ctx.new_page()
        errors: list[str] = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        yield pg
        ctx.close()
        b.close()
        assert not errors, f"erreurs JavaScript : {errors}"


def test_editeur_sql_reinitialise_et_plage_controlee(base, page):
    a = _api(base, "POST", "/episodes/kpi-douteux/new", {"seed": 31})
    b = _api(base, "POST", "/episodes/composition/new", {"seed": 32})
    page.goto(base + f"/#/eclair/{a['id']}")
    ed = page.locator("textarea.sql-editor__input")
    ed.wait_for()
    ed.fill("SELECT 'marqueur-episode-precedent' AS x")
    # navigation interne, sans rechargement (comme les boutons « Une autre enquête » et « Enquête surprise »)
    page.evaluate(f"location.hash = '#/eclair/{b['id']}'")
    page.wait_for_selector("text=candidats")
    page.wait_for_function("(s) => document.querySelector('textarea.sql-editor__input')?.value === s", arg=b["data"]["starter_sql"])
    assert "marqueur" not in page.locator("textarea.sql-editor__input").input_value()
    # plage : 150 est hors de toute plage de cette question (pourcentage ou points entre -100 et 100)
    page.locator(".ep-conf label").first.click()
    num = page.locator(".ep-num input")
    num.fill("150")
    err = page.locator(".ep-range-err")
    err.wait_for()
    assert "plage plausible" in err.inner_text()
    assert page.get_by_role("button", name="Répondre et voir la correction").is_disabled()
    num.fill("12")
    assert page.locator(".ep-range-err").count() == 0
    assert page.get_by_role("button", name="Répondre et voir la correction").is_enabled()
    # rien n'a été consommé côté serveur
    assert _api(base, "GET", f"/episodes/instances/{b['id']}")["answered"] is False


def test_calibration_signale_le_manque_de_reponses(base, page):
    for seed in (41, 42):
        ep = _api(base, "POST", "/episodes/goulot/new", {"seed": seed})
        _api(base, "POST", f"/episodes/instances/{ep['id']}/answer", {"value": ep["question"]["options"][0]["id"], "confidence": 70})
    page.goto(base + "/#/eclair")
    page.wait_for_selector(".ep-calib")
    body = page.locator("#cal-h").locator("xpath=ancestor::section[1]").inner_text()
    assert "Trop peu de réponses pour conclure" in body
    assert "vous êtes en moyenne" not in body          # aucun verdict tant que les niveaux sont trop peu fournis
    assert "(peu)" in page.locator(".ep-calib svg").text_content()
