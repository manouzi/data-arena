"""Captures ciblées du cycle 3 de la livraison 2 (Agent 4) : avant / après.

    uv run python tests/e2e/capture_l2d.py --base http://127.0.0.1:8792 --tag apres

Tout se joue en mode maquette (?mock=1, univers fictif « Belvent ») sauf la marge « Prochaine action » de la mission
réelle : aucune option de décision, aucun corrigé ni aucune évaluation de la mission réelle n'apparaît. Textes neutres.
Captures : reviews/captures/agent4/L2d/<tag>/<écran>.png.
"""
from __future__ import annotations

import argparse
import contextlib
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True)
    ap.add_argument("--tag", required=True)
    a = ap.parse_args()
    out = ROOT / "reviews/captures/agent4/L2d" / a.tag
    out.mkdir(parents=True, exist_ok=True)
    B = a.base.rstrip("/") + "/"
    M = B + "?mock=1"
    failed: list[str] = []
    errors: list[str] = []

    @contextlib.contextmanager
    def step(name):
        try:
            yield
        except Exception as e:  # l'état « avant » n'offre pas tous les écrans
            failed.append(f"{name} : {str(e).splitlines()[0][:160]}")

    def start_mock(page):
        page.goto(M + "#/missions/demo-retours"); page.wait_for_selector(".briefing")
        page.get_by_role("button", name="Commencer la mission").first.click(); page.wait_for_selector(".workspace__nav")
        page.locator(".workspace__nav a", has_text="Livrable").click(); page.wait_for_selector(".stepper")

    with sync_playwright() as p:
        b = p.chromium.launch()
        for width, suffix in ((1440, ""), (390, "-390")):
            ctx = b.new_context(viewport={"width": width, "height": 900 if width > 400 else 844}, color_scheme="light")
            page = ctx.new_page()
            page.on("pageerror", lambda e: errors.append(str(e)))
            with step("conflit" + suffix):
                start_mock(page)
                page.get_by_label("Valeur selon votre définition").fill("50"); page.wait_for_timeout(2000)
                other = ctx.new_page()
                other.goto(page.url); other.wait_for_selector(".stepper"); other.wait_for_timeout(600)
                other.locator(".stepper button", has_text="Mémo").click()
                other.locator("textarea.memo").fill("Mémo de test B (texte neutre).")
                other.wait_for_function("() => Object.values(JSON.parse(localStorage.getItem('da.mock.state')).runs).some((r) => (r.draft?.deliverable?.memo_md || '').includes('test B'))", timeout=6000)
                other.close()
                page.locator(".stepper button", has_text="Mémo").click()
                page.locator("textarea.memo").fill("Mémo de test C (texte neutre).")
                page.wait_for_timeout(2500)
                page.locator(".milestone").scroll_into_view_if_needed(); page.wait_for_timeout(300)
                page.screenshot(path=str(out / f"01-conflit-en-ecrivant{suffix}.png"))
            ctx.close()
        ctx = b.new_context(viewport={"width": 1440, "height": 900}, color_scheme="light")
        page = ctx.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        with step("décisions"):
            start_mock(page)
            page.locator(".stepper button", has_text="Décisions").click(); page.wait_for_selector(".decisions")
            page.locator(".decisions").screenshot(path=str(out / "02-decisions-titres.png"))
        with step("requêtes d'une autre tentative"):
            rid = page.evaluate("localStorage.getItem(Object.keys(localStorage).find((k) => k.startsWith('da.run.mock.')))")
            page.evaluate("""async (rid) => { const { api } = await import('./js/api.js'); const d = await api.draft(rid);
              await api.saveDraft(rid, { causes: [{ category: 'Transport', scope: {}, query_ids: ['q-autre-tentative'] }] }, {}, d.version); }""", rid)
            page.reload(); page.wait_for_selector(".stepper")
            page.locator(".stepper button", has_text="Causes").click(); page.wait_for_timeout(1500)
            page.locator(".dsec").screenshot(path=str(out / "03-requetes-autre-tentative.png"))
        with step("contradiction (évaluation de maquette, encart seul)"):
            page.evaluate("""async (rid) => { const { api } = await import('./js/api.js');
              await api.submit(rid, { kpi: { corrected_value: 1 }, memo_md: 'Mémo de test A (texte neutre).',
                causes: [{ category: 'Transport', scope: {}, query_ids: [] }], rejected: [{ category: 'Transport', scope: {}, reason_md: 'Hypothèse de test A', query_ids: [] }] }); }""", rid)
            page.goto(M + f"#/evaluation/{rid}"); page.wait_for_selector("[data-testid=eval-contradiction]", timeout=8000)
            page.get_by_test_id("eval-contradiction").screenshot(path=str(out / "04-contradiction.png"))
        with step("prochaine action (mission réelle, marge seule)"):
            page.goto(B + "#/missions/orvane-otd"); page.wait_for_selector(".briefing")
            page.get_by_role("button", name="Commencer la mission").first.click(); page.wait_for_selector(".inbox")
            page.locator(".workspace__nav a", has_text="Livrable").click(); page.wait_for_selector(".workspace__margin")
            page.wait_for_timeout(800)
            page.locator(".workspace__margin section").first.screenshot(path=str(out / "05-prochaine-action.png"))
        ctx.close(); b.close()
    for f in failed:
        print("ÉTAPE EN ÉCHEC :", f)
    for e in errors:
        print("ERREUR JS :", e)
    print("captures :", out)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
