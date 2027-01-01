"""Parcours de l'interface contre l'API RÉELLE, avec captures (Agent 4).

    uv run python tests/e2e/capture_real.py --base http://127.0.0.1:8792 --tag apres [--dir L2]

Le serveur (python -m arena.api) doit tourner sur une base de progression neuve (ARENA_VAR_DIR vide) : le parcours
démarre la mission, l'explore, vérifie des jalons, utilise le labo, soumet un livrable quelconque et lit l'évaluation.
Chaque étape est tolérante : un échec est noté (et capturé) puis le parcours continue, pour documenter l'état « avant ».
Les erreurs JavaScript et les étapes en échec sont listées à la fin ; code de sortie 1 s'il y en a.

RÈGLE : tout texte saisi dans la mission réelle est neutre (« Hypothèse de test A »…) et les valeurs numériques sont
arbitraires. Rien ici ne doit ressembler à une hypothèse sur les causes de la mission ni à une réponse attendue : ces
captures sont publiques et orienteraient l'enquête.

Captures : reviews/captures/agent4/<dir>/<tag>/<écran>.png (1440 px, thème clair ; suffixe -390 pour le mobile).
La page d'évaluation (grille, corrigé) n'est capturée que dans --private, un dossier hors du dépôt.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
MISSION = "orvane-otd"
NEUTRAL_HYPOTHESES = ("Hypothèse de test A (texte neutre)", "Hypothèse de test B (texte neutre)", "Hypothèse de test C (texte neutre)")
LONG_SQL = ("SELECT month, orders_delivered, orders_on_time, otd_pct, orders_delivered - orders_on_time AS ecart_test_sans_signification_particuliere "
            "FROM bi.kpi_otd_monthly ORDER BY month;")


def set_month(page, label, value):
    """Champ mois : liste déroulante (après) ou champ natif (avant)."""
    el = page.get_by_label(label).first
    if el.evaluate("e => e.tagName") == "SELECT":
        el.select_option(value)
    else:
        el.fill(value)


def journey(page, shot, base, step, browser):
    B = base + "/"
    page.goto(B + "#/"); page.wait_for_selector("h1"); page.wait_for_timeout(800)
    shot("01-accueil-vide")
    with step("briefing"):
        page.goto(B + f"#/missions/{MISSION}"); page.wait_for_selector(".briefing", timeout=8000); shot("02-briefing")
    with step("démarrer"):
        page.get_by_role("button", name="Commencer la mission").first.click()
        page.wait_for_selector(".inbox", timeout=8000); page.wait_for_timeout(500)
    with step("messagerie-badge"):
        # tous les messages ouverts : le badge doit compter les non-lus (0), pas le total
        items = page.locator(".inbox__list li[role=option]")
        for i in range(items.count()):
            items.nth(i).click(); page.wait_for_timeout(250)
        page.wait_for_timeout(800); shot("03-messagerie-tout-lu")
    with step("question"):
        page.get_by_role("button", name="Demander").first.click(); page.wait_for_timeout(1200)
    with step("sql-tableau"):
        page.locator(".workspace__nav a", has_text="Explorateur SQL").click(); page.wait_for_selector(".sql-editor__input", timeout=8000)
        ed = page.locator(".sql-editor__input")
        ed.fill("SELECT *\nFROM bi.kpi_otd_monthly\nORDER BY month;")
        ed.press("Control+Enter"); page.wait_for_selector(".results .data-table", timeout=15000); page.wait_for_timeout(300); shot("04-sql-tableau")
    with step("sql-graphique"):
        page.get_by_role("tab", name="Graphique").click(); page.wait_for_selector(".results__chart svg", timeout=5000); shot("05-sql-graphique")
    with step("sql-ligne-longue"):
        ed = page.locator(".sql-editor__input"); ed.fill(LONG_SQL); ed.press("Control+Enter")
        page.wait_for_selector(".results .data-table", timeout=15000); page.wait_for_timeout(300); shot("06-sql-ligne-longue")
    with step("sql-sauvegarde"):
        ed = page.locator(".sql-editor__input"); ed.fill("SELECT count(*) AS n\nFROM erp.orders;")
        page.get_by_role("button", name="Sauvegarder…").click()
        page.fill("#save-name", "requête de test A"); page.get_by_role("button", name="Exécuter et sauvegarder").click()
        page.wait_for_timeout(1200)
    with step("hypotheses"):
        page.locator(".workspace__nav a", has_text="Hypothèses").click(); page.wait_for_selector(".hyp-add", timeout=8000)
        for t in NEUTRAL_HYPOTHESES:
            page.fill(".hyp-add input", t); page.get_by_role("button", name="Ajouter").click(); page.wait_for_timeout(500)
        page.fill(".notes__area", "Note de test (texte neutre)."); page.wait_for_timeout(1200); shot("07-hypotheses")
    with step("livrable-kpi"):
        page.locator(".workspace__nav a", has_text="Livrable").click(); page.wait_for_selector(".stepper", timeout=8000)
        page.get_by_label("Nom court de votre définition").fill("definition_test_a")
        page.get_by_label("Recalcul de la valeur publiée").fill("50")
        page.get_by_label("Valeur selon votre définition").fill("50")
        set_month(page, "Mois de référence", "2026-05")
        page.locator(".dsec textarea").first.fill("Définition de test A (texte neutre).")
        page.get_by_role("button", name="Vérifier ce jalon").click(); page.wait_for_selector(".milestone__results", timeout=15000)
        page.wait_for_timeout(1500); shot("08-livrable-kpi")
    with step("livrable-localisation"):
        page.locator(".stepper button", has_text="Localisation").click(); page.wait_for_selector(".scope", timeout=8000)
        page.wait_for_timeout(2500); shot("09-livrable-localisation")
    with step("livrable-memo"):
        page.locator(".stepper button", has_text="Mémo").click(); page.wait_for_selector("textarea.memo", timeout=8000)
        page.locator("textarea.memo").fill("Mémo de test A (texte neutre).")
        rows = page.locator(".selfassess__row")
        for i in range(rows.count()):
            rows.nth(i).locator("label.chip").nth(1).click()
        page.wait_for_timeout(1800); shot("10-livrable-memo")
    with step("lien-profond"):
        # autre navigateur (mémoire locale vide) ouvrant directement une sous-page de la mission
        c2 = browser.new_context(viewport={"width": 1440, "height": 900}); p2 = c2.new_page()
        p2.goto(B + f"#/missions/{MISSION}/livrable"); p2.wait_for_timeout(3000)
        p2.screenshot(path=str(shot.out / "11-lien-profond-autre-navigateur.png"), full_page=True); c2.close()
        p2 = None
    with step("entreprise"):
        page.goto(B + "#/entreprise"); page.wait_for_selector(".company-intro", timeout=8000); page.wait_for_timeout(500); shot("12-entreprise")
        page.get_by_role("tab", name="Organisation").click(); page.wait_for_selector(".org", timeout=8000); page.wait_for_timeout(300); shot("13-organigramme")
        page.get_by_role("tab", name="Vue système").click(); page.wait_for_timeout(2000); shot("14-vue-systeme")
    with step("labo"):
        page.goto(B + "#/labo"); page.wait_for_selector(".lab", timeout=10000); page.wait_for_timeout(500)
        page.locator(".lab__scen").nth(1).click()
        page.locator(".lever input[type=range]").first.fill("18")
        page.locator(".prediction select").nth(1).select_option(index=1)
        page.locator(".prediction .segmented").nth(0).get_by_text("Hausse").click()
        page.locator(".prediction .segmented").nth(1).get_by_text("< 5 %").click()
        page.get_by_role("button", name="Lancer la comparaison").click()
        page.wait_for_selector(".confront", timeout=120000); page.wait_for_timeout(500); shot("15-labo-resultat")
    with step("soumission-dialogue"):
        page.goto(B + f"#/missions/{MISSION}/livrable"); page.wait_for_selector(".stepper", timeout=8000)
        page.locator(".stepper button", has_text="Mémo").click(); page.wait_for_timeout(400)
        page.get_by_role("button", name="Soumettre le livrable…").click(); page.wait_for_selector("dialog[open]"); page.wait_for_timeout(300)
        page.screenshot(path=str(shot.out / "16-soumission-dialogue.png"))
    with step("soumission"):
        box = page.locator("[data-testid=confirm-reveal]")
        if box.count():
            box.check()
        page.locator("dialog").get_by_role("button", name="Soumettre").click()
        page.wait_for_selector(".eval-sec", timeout=180000); page.wait_for_timeout(800)
        # la page d'évaluation montre la grille et le corrigé : capture hors du dépôt (jamais dans reviews/)
        if shot.private:
            page.screenshot(path=str(shot.private / "17-evaluation.png"), full_page=True)
    with step("progression"):
        page.goto(B + "#/progression"); page.wait_for_selector(".skillmap", timeout=8000); page.wait_for_timeout(1500); shot("18-progression")
    with step("portfolio"):
        page.goto(B + "#/portfolio"); page.wait_for_selector(".portfolio, .state", timeout=8000); page.wait_for_timeout(1500); shot("19-portfolio")
    with step("nouvelle-tentative"):
        page.goto(B + f"#/missions/{MISSION}"); page.wait_for_selector(".briefing", timeout=8000); page.wait_for_timeout(800); shot("20-mission-apres-soumission")


def mobile(browser, out, base, step, errors):
    B = base + "/"
    ctx = browser.new_context(viewport={"width": 390, "height": 844})
    page = ctx.new_page()
    page.on("pageerror", lambda e: errors.append(f"[390] {e}"))
    page.goto(B + "#/"); page.wait_for_selector("h1")
    page.evaluate("""async (m) => { const runs = await (await fetch('/api/runs')).json();
        const r = runs.find((x) => x.mission_id === m); if (r) localStorage.setItem('da.run.api.' + m, r.id); }""", MISSION)
    for name, route, sel in [("21-entreprise-390", "#/entreprise", ".company-intro"), ("22-hypotheses-390", f"#/missions/{MISSION}/hypotheses", ".hyp-layout"),
                             ("23-sql-390", f"#/missions/{MISSION}/sql", ".sql-editor__input"), ("24-progression-390", "#/progression", ".skillmap")]:
        with step(name):
            page.goto(B + route); page.wait_for_selector(sel, timeout=10000); page.wait_for_timeout(800)
            over = page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
            page.screenshot(path=str(out / f"{name}.png"), full_page=True)
            if over > 1:
                raise AssertionError(f"débordement horizontal de {over} px")
    ctx.close()


class Steps:
    def __init__(self, shot):
        self.shot, self.failed = shot, []

    def __call__(self, name):
        steps = self

        class Ctx:
            def __enter__(self):
                return self

            def __exit__(self, et, ev, tb):
                if et is None:
                    return False
                steps.failed.append(f"{name} : {str(ev).splitlines()[0][:160]}")
                try:
                    steps.shot(f"echec-{name}")
                except Exception:
                    pass
                return True
        return Ctx()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8792")
    ap.add_argument("--tag", default="apres")
    ap.add_argument("--dir", default="L2")
    ap.add_argument("--private", default="", help="dossier HORS dépôt pour les captures qui montrent le corrigé (évaluation)")
    a = ap.parse_args()
    out = ROOT / "reviews" / "captures" / "agent4" / a.dir / a.tag
    out.mkdir(parents=True, exist_ok=True)
    errors = []
    with sync_playwright() as p:
        b = p.chromium.launch()
        ctx = b.new_context(viewport={"width": 1440, "height": 900})
        ctx.add_init_script("localStorage.setItem('da.theme', 'light')")
        page = ctx.new_page()
        page.on("pageerror", lambda e: errors.append(f"[1440] {e}"))
        page.on("dialog", lambda d: d.accept())

        def shot(name):
            page.evaluate("window.scrollTo(0, 0)")
            page.wait_for_timeout(60)
            page.screenshot(path=str(out / f"{name}.png"), full_page=True)
        shot.out = out
        shot.private = Path(a.private) if a.private else None
        if shot.private:
            shot.private.mkdir(parents=True, exist_ok=True)
        st = Steps(shot)
        journey(page, shot, a.base, st, b)
        mobile(b, out, a.base, st, errors)
        ctx.close()
        b.close()
    print(f"Captures : {out}")
    for e in errors:
        print("  erreur JS :", e)
    for f in st.failed:
        print("  étape en échec :", f)
    sys.exit(1 if errors or st.failed else 0)


if __name__ == "__main__":
    main()
