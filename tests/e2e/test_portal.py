"""Portail documentaire : construction (stdlib) et comportements en file:// — Agent 4.
    uv run pytest tests/e2e/test_portal.py
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
pw = pytest.importorskip("playwright.sync_api")


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    out = tmp_path_factory.mktemp("site")
    r = subprocess.run([sys.executable, str(ROOT / "docs/portal/build.py"), "--out", str(out)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    for f in ("index.html", "glossaire.html", "tags.html", "evolutions.html", "assets/search-index.js", "assets/glossary-data.js", "assets/shared/tokens.css"):
        assert (out / f).exists(), f
    return out


def test_aucune_ressource_reseau(site):
    for f in site.rglob("*.html"):
        s = f.read_text(encoding="utf-8")
        assert not re.search(r'<(script|img|link)[^>]+(src|href)="https?:', s), f


def test_portail_en_file(site):
    page_path = site / "01-commencer" / "bienvenue.html"
    if not page_path.exists():
        pytest.skip("page bienvenue absente")
    with pw.sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page()
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(page_path.as_uri())
        # niveau de lecture mémorisé
        pg.locator(".level-switch label", has_text="Directeur").click()
        assert pg.evaluate("document.documentElement.dataset.level") == "directeur"
        pg.reload()
        assert pg.evaluate("document.documentElement.dataset.level") == "directeur"
        # recherche locale (index .js, sans fetch)
        pg.fill("#q", "niveau")
        assert pg.locator(".search-hit").count() >= 1
        # bascule de thème
        before = pg.evaluate("document.documentElement.dataset.theme")
        pg.keyboard.press("Escape")
        pg.locator(".theme-toggle").click()
        assert pg.evaluate("document.documentElement.dataset.theme") != before
        b.close()
        assert not errors, errors
