"""Captures ciblées du cycle 2 de la livraison 2 (Agent 4) : avant / après.

    uv run python tests/e2e/capture_l2c.py --base http://127.0.0.1:8792 --tag apres

Le serveur (python -m arena.api) doit tourner sur une base de progression neuve. Écrans : briefing (prérequis),
pistes écartées (périmètre, preuves), boîte de soumission (signal « modifié »), laboratoire avant et après le lancement,
et, en mode maquette (?mock=1, même serveur), le conflit entre deux onglets.

RÈGLE : textes saisis neutres (« Hypothèse de test A »), valeurs arbitraires ; aucune évaluation ni corrigé capturé.
Captures : reviews/captures/agent4/L2c/<tag>/<écran>.png (1440 px, thème clair).
"""
from __future__ import annotations

import argparse
import contextlib
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
MISSION = "orvane-otd"
NEUTRAL = "Hypothèse de test A : texte neutre saisi pour la capture, sans lien avec une cause de la mission, quinze mots au moins."


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True)
    ap.add_argument("--tag", required=True)
    a = ap.parse_args()
    out = ROOT / "reviews/captures/agent4/L2c" / a.tag
    out.mkdir(parents=True, exist_ok=True)
    B = a.base.rstrip("/") + "/"
    failed: list[str] = []
    errors: list[str] = []

    @contextlib.contextmanager
    def step(name):
        try:
            yield
        except Exception as e:  # parcours tolérant : l'état « avant » peut ne pas offrir l'écran
            failed.append(f"{name} : {str(e).splitlines()[0][:160]}")

    with sync_playwright() as p:
        b = p.chromium.launch()
        ctx = b.new_context(viewport={"width": 1440, "height": 900}, color_scheme="light")
        page = ctx.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))

        def shot(name, full=False, el=None):
            path = out / f"{name}.png"
            (el.screenshot(path=str(path)) if el is not None else page.screenshot(path=str(path), full_page=full))

        with step("briefing"):
            page.goto(B + f"#/missions/{MISSION}"); page.wait_for_selector(".briefing"); page.wait_for_timeout(1200)
            shot("01-briefing-prerequis", el=page.locator(".briefing__facts"))
        with step("démarrer et requête"):
            page.get_by_role("button", name="Commencer la mission").first.click(); page.wait_for_selector(".inbox")
            page.locator(".workspace__nav a", has_text="Explorateur SQL").click()
            ed = page.locator(".sql-editor__input")
            ed.fill("SELECT month, otd_pct FROM bi.kpi_otd_monthly ORDER BY month"); ed.press("Control+Enter")
            page.wait_for_selector(".results .data-table")
        with step("indicateur vérifié"):
            page.locator(".workspace__nav a", has_text="Livrable").click(); page.wait_for_selector(".stepper")
            page.get_by_label("Recalcul de la valeur publiée").fill("50")
            page.get_by_role("button", name="Vérifier ce jalon").click(); page.wait_for_selector(".milestone__results")
            page.wait_for_timeout(800)
            page.get_by_label("Recalcul de la valeur publiée").fill("51"); page.wait_for_timeout(2500)
        with step("pistes écartées"):
            page.locator(".stepper button", has_text="Causes").click(); page.wait_for_timeout(300)
            page.get_by_role("button", name="Ajouter une piste écartée").click(); page.wait_for_timeout(1500)
            rj = page.locator(".cause").last
            # ni catégorie ni périmètre choisis : une combinaison réelle ressemblerait à une hypothèse sur la mission
            with step("périmètre"):
                rj.locator(".scope select").first.wait_for(timeout=15000)
            rj.locator("textarea").fill(NEUTRAL)
            with step("preuve cochée"):
                rj.locator(".qpick input[type=checkbox]").first.check()
            page.wait_for_timeout(1800)
            rj.scroll_into_view_if_needed()
            shot("02-piste-ecartee", el=rj)
            shot("03-cause-preuves", el=page.locator(".cause").first)
        with step("soumission"):
            page.locator(".stepper").scroll_into_view_if_needed()
            shot("04-etapes", el=page.locator(".stepper"))
            page.locator(".stepper button", has_text="Mémo").click()
            page.get_by_role("button", name="Soumettre le livrable…").click(); page.wait_for_selector("dialog[open]")
            page.wait_for_timeout(500)
            shot("05-dialogue-soumission", el=page.locator("dialog[open]"))
            page.locator("dialog").get_by_role("button", name="Continuer à travailler").click()
        with step("laboratoire"):
            page.goto(B + "#/labo"); page.wait_for_selector(".lab"); page.wait_for_timeout(800)
            shot("06-labo")
            pred = page.locator(".prediction")
            pred.locator(".prediction__row select").first.select_option(index=1)
            pred.locator(".segmented label", has_text="Baisse").first.click()
            pred.locator(".segmented label", has_text="5 à 20").first.click()
            page.get_by_role("button", name="Lancer la comparaison").scroll_into_view_if_needed()
            shot("07-labo-avant-lancement")
            page.get_by_role("button", name="Lancer la comparaison").click()
            page.wait_for_selector(".confront", timeout=30000); page.wait_for_timeout(1200)
            shot("08-labo-resultat-champ-de-vision")
        with step("conflit (maquette)"):
            m = B + "?mock=1#/missions/demo-retours"
            page.goto(m); page.wait_for_selector(".briefing")
            page.get_by_role("button", name="Commencer la mission").first.click(); page.wait_for_selector(".workspace__nav")
            page.goto(B + "?mock=1#/missions/demo-retours/livrable"); page.wait_for_selector(".stepper")
            page.get_by_label("Valeur selon votre définition").fill("50"); page.wait_for_timeout(2000)
            other = ctx.new_page()
            other.goto(page.url); other.wait_for_selector(".stepper"); other.wait_for_timeout(600)
            other.locator(".stepper button", has_text="Mémo").click()
            other.locator("textarea.memo").fill("Mémo de test B (texte neutre)."); other.wait_for_timeout(2000)
            page.get_by_label("Valeur selon votre définition").fill("51")
            page.wait_for_selector("[data-testid=draft-conflict]", timeout=6000)
            page.get_by_test_id("conflict-diff").click(); page.wait_for_timeout(300)
            shot("09-conflit-brouillon", el=page.locator("[data-testid=draft-conflict]"))
            other.close()
        ctx.close(); b.close()

    for f in failed:
        print("ÉTAPE EN ÉCHEC :", f)
    for e in errors:
        print("ERREUR JS :", e)
    print("captures :", out)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
