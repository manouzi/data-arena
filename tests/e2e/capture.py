"""Parcours complet de l'application en mode maquette, avec captures (Agent 4).

    uv run python tests/e2e/capture.py --tag apres [--widths 1440,390] [--themes light,dark] [--only home,sql]

Rejoue un vrai parcours joueur (démarrer, lire, interroger, formuler, livrer, soumettre, évaluer, laboratoire),
capture chaque écran dans reviews/captures/agent4/<tag>/<écran>-<thème>-<largeur>.png, et échoue si la page émet
une erreur JavaScript. Serveur de design intégré sur 127.0.0.1:8792, arrêté en fin de script.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from devserver import start  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
BASE = "http://127.0.0.1:8792/?mock=1"


def journey(page, shot, portal: bool):
    page.goto(BASE + "#/")
    page.wait_for_selector("h1")
    shot("01-accueil-vide")
    page.goto(BASE + "#/missions"); page.wait_for_selector(".mission-row"); shot("02-catalogue")
    page.goto(BASE + "#/missions/demo-retours"); page.wait_for_selector(".briefing"); shot("03-briefing")
    page.get_by_role("button", name="Commencer la mission").first.click()
    page.wait_for_selector(".inbox"); page.wait_for_timeout(300); shot("04-messagerie")
    page.get_by_role("button", name="Demander").first.click(); page.wait_for_selector(".questions__a"); shot("05-messagerie-reponse")
    page.locator(".workspace__nav a", has_text="Documents").click()
    page.wait_for_selector(".docs__item"); page.locator(".docs__item").nth(3).click(); page.wait_for_selector(".docs__read .prose"); shot("06-documents")
    page.locator(".workspace__nav a", has_text="Sources de données").click(); page.wait_for_selector(".dict__toggle")
    page.locator(".dict__toggle").nth(2).click(); shot("07-dictionnaire")
    page.locator(".workspace__nav a", has_text="Explorateur SQL").click(); page.wait_for_selector(".sql-editor__input")
    ed = page.locator(".sql-editor__input")
    ed.fill("-- Retours par mois\nSELECT date_trunc('month', declared_at) AS mois,\n       count(*) AS retours\nFROM erp.returns\nGROUP BY 1\nORDER BY 1;")
    ed.press("Control+Enter"); page.wait_for_selector(".results .data-table"); shot("08-sql-tableau")
    page.get_by_role("tab", name="Graphique").click(); page.wait_for_selector(".results__chart svg"); shot("09-sql-graphique")
    ed.fill("SELECT *\nFROM erp.orders\nLIMIT 300;"); page.get_by_role("button", name="Sauvegarder…").click()
    page.fill("#save-name", "commandes brutes"); page.get_by_role("button", name="Exécuter et sauvegarder").click()
    page.wait_for_selector(".pager"); shot("10-sql-pagination")
    ed.fill("SELECT * FROM erp.commandes"); ed.press("Control+Enter"); page.wait_for_selector(".sql-error"); shot("11-sql-erreur")
    page.locator(".workspace__nav a", has_text="Journal").click(); page.wait_for_selector(".journal__list"); shot("12-journal")
    page.locator(".workspace__nav a", has_text="Hypothèses").click(); page.wait_for_selector(".hyp-add")
    page.fill(".hyp-add input", "La hausse se concentre sur une gamme depuis février"); page.get_by_role("button", name="Ajouter").click()
    page.wait_for_selector(".hyp"); page.fill(".notes__area", "Le motif client est libre : peu fiable. Comparer avec le motif contrôlé."); page.wait_for_timeout(900); shot("13-hypotheses")
    page.locator(".workspace__nav a", has_text="Livrable").click(); page.wait_for_selector(".stepper")
    page.get_by_label("Recalcul de la valeur publiée").fill("8,4")
    page.get_by_label("Valeur selon votre définition").fill("7,2")
    page.get_by_label("Mois de référence").fill("2026-05")
    page.locator("textarea").first.fill("Retours déclarés dans le mois rapportés aux commandes livrées le même mois, avec alignement sur la commande d'origine.")
    page.get_by_role("button", name="Vérifier ce jalon").click(); page.wait_for_selector(".milestone__results"); shot("14-livrable-kpi")
    page.locator(".stepper button", has_text="Décisions").click(); page.wait_for_selector(".decisions"); shot("15-livrable-decisions")
    page.goto(BASE + "#/"); page.wait_for_selector(".resume"); shot("16-accueil-en-cours")
    page.goto(BASE + "#/missions/demo-retours/sql"); page.wait_for_selector(".resume-banner"); shot("17-bandeau-reprise")
    page.goto(BASE + "#/labo"); page.wait_for_selector(".lab"); shot("18-labo-vide")
    page.get_by_label("Préparateurs par jour").fill("52")
    page.locator(".prediction select").nth(1).select_option("backlog")
    page.locator(".prediction .segmented").first.get_by_text("Baisse").click()
    page.locator(".prediction .segmented").nth(1).get_by_text("> 20 %").click()
    page.get_by_role("button", name="Lancer la comparaison").click(); page.wait_for_selector(".confront"); page.wait_for_timeout(300); shot("19-labo-resultat")
    if portal:
        page.goto(BASE + "#/entreprise"); page.wait_for_selector(".company-intro"); shot("20-entreprise")
        page.get_by_role("tab", name="Organisation").click(); page.wait_for_selector(".org"); shot("21-organigramme")
        page.get_by_role("tab", name="Vue système").click(); page.wait_for_selector(".sm__node"); page.wait_for_timeout(300)
        page.locator(".sm__node", has_text="Tableau de bord").click(); page.wait_for_timeout(200); shot("22-vue-systeme")
    page.goto(BASE + "#/missions/demo-retours/livrable"); page.wait_for_selector(".stepper")
    page.locator(".stepper button", has_text="Mémo").click()
    page.get_by_role("button", name="Soumettre le livrable…").click(); page.wait_for_selector("dialog[open]"); shot("23-soumission")
    page.locator("dialog").get_by_role("button", name="Soumettre").click(); page.wait_for_selector(".eval-sec"); page.wait_for_timeout(300); shot("24-evaluation")
    page.goto(BASE + "#/progression"); page.wait_for_selector(".skillmap"); page.locator(".skill").first.click(); shot("25-progression")
    page.goto(BASE + "#/portfolio"); page.wait_for_selector(".portfolio"); shot("26-portfolio")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="apres")
    ap.add_argument("--widths", default="1440,390")
    ap.add_argument("--themes", default="light,dark")
    ap.add_argument("--no-portal", action="store_true", help="ne pas capturer la vue système (portail non construit)")
    a = ap.parse_args()
    out = ROOT / "reviews" / "captures" / "agent4" / a.tag
    out.mkdir(parents=True, exist_ok=True)
    srv, _ = start(8792)
    errors = []
    try:
        with sync_playwright() as p:
            b = p.chromium.launch()
            for theme in a.themes.split(","):
                for w in [int(x) for x in a.widths.split(",")]:
                    ctx = b.new_context(viewport={"width": w, "height": 900 if w > 800 else 844}, device_scale_factor=1)
                    ctx.add_init_script(f"localStorage.setItem('da.theme', '{theme}');")
                    page = ctx.new_page()
                    page.on("pageerror", lambda e, t=theme, ww=w: errors.append(f"[{t} {ww}] {e}"))
                    page.on("console", lambda m, t=theme, ww=w: m.type == "error" and errors.append(f"[{t} {ww}] console: {m.text}"))

                    def shot(name, page=page, theme=theme, w=w):
                        page.evaluate("window.scrollTo(0, 0)")  # éléments collants à leur place
                        page.wait_for_timeout(60)
                        page.screenshot(path=str(out / f"{name}-{theme}-{w}.png"), full_page=True)
                    journey(page, shot, portal=not a.no_portal)
                    ctx.close()
            b.close()
    finally:
        srv.shutdown()
    # Les 404 de /api/health sont attendues (bascule en maquette) : on les ignore.
    errors = [e for e in errors if "404" not in e]
    if errors:
        print("ERREURS :\n" + "\n".join(errors))
        sys.exit(1)
    print(f"Captures écrites dans {out}")


if __name__ == "__main__":
    main()
