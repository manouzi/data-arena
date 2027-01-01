"""Parcours de bout en bout de l'interface contre l'API RÉELLE (Agent 4, intégration et livraison 2).

Textes saisis neutres et valeurs arbitraires : rien ne doit ressembler à une hypothèse sur les causes de la mission.

La fixture lance `python -m arena.api` sur un port libre de 127.0.0.1, profil demo, données générées en lecture seule
(ARENA_DATA_DIR, sinon ./data, sinon la copie principale du dépôt) et un ARENA_VAR_DIR temporaire ; elle l'arrête à la fin.
Le test est ignoré si les données demo ne sont pas générées.
    uv run pytest tests/e2e/test_app_real.py
"""
from __future__ import annotations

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
MISSION = "orvane-otd"


def _data_dir() -> Path | None:
    cands = [os.environ.get("ARENA_DATA_DIR"), ROOT / "data"]
    # worktree d'agent : <dépôt>/.claude/worktrees/<nom> → données de la copie principale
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
def api(tmp_path_factory):
    data = _data_dir()
    if data is None:
        pytest.skip("données demo non générées (ARENA_DATA_DIR)")
    port = _free_port()
    env = {**os.environ, "ARENA_PROFILE": "demo", "ARENA_DATA_DIR": str(data), "ARENA_VAR_DIR": str(tmp_path_factory.mktemp("var"))}
    proc = subprocess.Popen([sys.executable, "-m", "arena.api", "--port", str(port)], cwd=ROOT, env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(60):
            try:
                urllib.request.urlopen(base + "/api/health", timeout=1)
                break
            except Exception:
                time.sleep(0.5)
        else:
            pytest.fail("l'API n'a pas démarré")
        yield base
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


@pytest.fixture()
def page(api):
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


def test_parcours_api_reelle(api, page):
    B = api + "/"
    # mode API (pas de repli sur la maquette)
    page.goto(B + "#/"); page.wait_for_selector("h1")
    assert page.get_by_text("maquette").count() == 0 or not page.get_by_text("données de maquette").first.is_visible()
    # recommandations : aucune ligne vide
    recs = page.locator(".recs li a")
    for i in range(recs.count()):
        assert recs.nth(i).inner_text().strip(), "recommandation sans texte"
    # démarrer la mission
    page.goto(B + f"#/missions/{MISSION}"); page.wait_for_selector(".briefing")
    # prérequis : les pages citées du portail sont des liens qui répondent
    page.wait_for_selector("[data-testid=prerequisites] a", timeout=10000)
    links = page.locator("[data-testid=prerequisites] a")
    assert links.count() >= 2
    for i in range(links.count()):
        href = links.nth(i).evaluate("(a) => a.href")
        assert urllib.request.urlopen(href, timeout=5).status == 200, href
    page.get_by_role("button", name="Commencer la mission").first.click()
    page.wait_for_selector(".inbox")
    assert page.locator(".inbox__list li").count() >= 1
    # prochaine action : celle du serveur (run.next_action), affichée telle quelle
    rid0 = page.evaluate(f"localStorage.getItem(Object.keys(localStorage).find((k) => k.startsWith('da.run.') && k.endsWith('{MISSION}')))")
    na = page.evaluate(f"fetch('/api/runs/{rid0}').then((r) => r.json()).then((r) => r.next_action)")
    assert na and page.get_by_test_id("next-action").inner_text().strip() == na["text"]
    # question à un interlocuteur (nom affiché, pas l'identifiant)
    first_to = page.locator(".questions__q .label").first.inner_text()
    assert "-" not in first_to.replace("À ", "").split(" ")[0] or " " in first_to
    page.get_by_role("button", name="Demander").first.click(); page.wait_for_selector(".questions__a")
    # SQL réel
    page.locator(".workspace__nav a", has_text="Explorateur SQL").click()
    ed = page.locator(".sql-editor__input")
    ed.fill("SELECT * FROM bi.kpi_otd_monthly ORDER BY month")
    ed.press("Control+Enter"); page.wait_for_selector(".results .data-table")
    n = page.locator(".results .data-table tbody tr").count()
    assert n >= 2 and f"{n} lignes" in page.locator(".results__more").inner_text() if n > 15 else n >= 2
    # graphique disponible malgré une colonne d'horodatage identique sur chaque ligne
    assert page.get_by_role("tab", name="Graphique").is_enabled()
    ed.fill("SELECT * FROM erp.inexistante"); ed.press("Control+Enter"); page.wait_for_selector(".sql-error")
    assert "n'existe pas" in page.locator(".sql-error").inner_text()
    # journal : la requête réussie y figure
    page.locator(".workspace__nav a", has_text="Journal").click(); page.wait_for_selector(".journal__list li")
    assert "bi.kpi_otd_monthly" in page.locator(".journal__list").inner_text()
    # l'accueil montre la mission en cours (tentative démarrée côté serveur)
    page.goto(B + "#/"); page.wait_for_selector(".resume")
    # jalon vérifié par le serveur : message sans gabarit non substitué
    page.goto(B + f"#/missions/{MISSION}/livrable"); page.wait_for_selector(".stepper")
    page.get_by_label("Recalcul de la valeur publiée").fill("50")
    page.get_by_role("button", name="Vérifier ce jalon").click(); page.wait_for_selector(".milestone__results")
    msg = page.locator(".milestone__results").inner_text()
    assert "{" not in msg and "essai 1/" in msg
    # périmètres : listes tirées des données (pas de champ libre), mois en français
    page.locator(".stepper button", has_text="Localisation").click(); page.wait_for_selector(".scope")
    page.wait_for_function("document.querySelectorAll('.scope select').length === 5", timeout=15000)
    assert page.locator(".scope select").first.locator("option").count() > 2
    assert "2026" in page.get_by_label("Début (mois)").first.inner_text() and "May" not in page.get_by_label("Début (mois)").first.inner_text()
    # pistes écartées : périmètre (mêmes listes) et requêtes du journal citées comme preuves
    page.locator(".stepper button", has_text="Causes").click()
    assert "vaut moins" in page.get_by_test_id("evidence-rule").first.inner_text()
    assert "bi.kpi_otd_monthly" in page.get_by_test_id("qpick-cause-0").inner_text()
    page.get_by_role("button", name="Ajouter une piste écartée").click()
    rj = page.get_by_test_id("rejected-0")
    page.wait_for_function("document.querySelectorAll('[data-testid=rejected-0] .scope select').length === 5", timeout=15000)
    rj.get_by_label("Catégorie").select_option(index=1)
    rj.locator("[data-scope='r0.warehouse']").select_option(index=1)
    rj.get_by_test_id("qpick-rejected-0").locator("input[type=checkbox]").first.check()
    page.wait_for_timeout(1800)
    draft = page.evaluate(f"fetch('/api/runs/' + localStorage.getItem(Object.keys(localStorage).find((k) => k.startsWith('da.run.') && k.endsWith('{MISSION}'))) + '/draft').then((r) => r.json())")
    rej = draft["deliverable"]["rejected"][0]
    assert rej["scope"]["warehouse"] and len(rej["query_ids"]) == 1
    # signal « modifié » par étape (GET draft → checked) : l'indicateur vérifié puis modifié, rien ailleurs
    page.locator(".stepper button", has_text="Indicateur").click()
    page.get_by_label("Recalcul de la valeur publiée").fill("51")
    page.wait_for_selector("[data-testid=changed-kpi]", timeout=8000)
    assert page.locator("[data-testid=changed-memo], [data-testid=changed-decisions]").count() == 0
    # conflit entre deux navigateurs : 409 → choix explicite, rien d'écrasé
    ctxc = page.context.browser.new_context(viewport={"width": 1440, "height": 900})
    pc = ctxc.new_page()
    pc.goto(B + f"#/missions/{MISSION}/livrable"); pc.wait_for_selector(".stepper"); pc.wait_for_timeout(1000)
    pc.locator(".stepper button", has_text="Mémo").click()
    pc.locator("textarea.memo").fill("Mémo de test B (texte neutre).")
    # attendre que le mémo soit réellement enregistré sur le serveur (l'état affiché l'était déjà au chargement)
    rid = page.evaluate(f"localStorage.getItem(Object.keys(localStorage).find((k) => k.startsWith('da.run.') && k.endsWith('{MISSION}')))")
    for _ in range(40):
        if "test B" in (pc.evaluate(f"fetch('/api/runs/{rid}/draft').then((r) => r.json())")["deliverable"].get("memo_md") or ""):
            break
        pc.wait_for_timeout(300)
    else:
        pytest.fail("le mémo du second navigateur n'a pas été enregistré")
    ctxc.close()
    page.get_by_label("Recalcul de la valeur publiée").fill("52")
    page.wait_for_selector("[data-testid=draft-conflict]", timeout=8000)
    page.get_by_test_id("conflict-diff").click()
    assert "Mémo de test B" in page.get_by_test_id("conflict-table").inner_text()
    page.get_by_test_id("conflict-take").click()
    page.wait_for_selector("[data-testid=draft-conflict]", state="detached")
    assert page.get_by_label("Recalcul de la valeur publiée").input_value() == "51"
    # tentative d'entraînement refusée tant que l'évaluée n'est pas soumise : message du serveur
    st = page.evaluate(f"fetch('/api/missions/{MISSION}/runs', {{method: 'POST', headers: {{'content-type': 'application/json'}}, body: '{{\"new\": true}}'}}).then(async (r) => [r.status, (await r.json()).detail])")
    assert st[0] == 409 and "évaluée" in st[1]
    # mémo : la grille d'auto-évaluation n'apparaît qu'après soumission
    page.locator(".stepper button", has_text="Mémo").click()
    assert page.locator("[data-testid=selfassess-later]").is_visible() and page.locator(".selfassess__row").count() == 0
    # soumission : confirmation explicite obligatoire
    page.get_by_role("button", name="Soumettre le livrable…").click(); page.wait_for_selector("dialog[open]")
    assert "Soumettre révèle le corrigé : votre tentative évaluée est définitive" in page.locator("dialog").inner_text()
    assert page.locator("dialog").get_by_role("button", name="Soumettre").is_disabled()
    page.locator("[data-testid=confirm-reveal]").check()
    assert page.locator("dialog").get_by_role("button", name="Soumettre").is_enabled()
    page.locator("dialog").get_by_role("button", name="Continuer à travailler").click()
    # hypothèses : la carte prend la largeur (pas un mot par ligne) et ne chevauche pas les notes
    page.goto(B + f"#/missions/{MISSION}/hypotheses"); page.wait_for_selector(".hyp-add")
    page.fill(".hyp-add input", "Hypothèse de test A (texte neutre)"); page.get_by_role("button", name="Ajouter").click()
    page.wait_for_selector(".hyp__text")
    card, notes = page.locator(".hyp").first.bounding_box(), page.locator(".notes__area").bounding_box()
    assert page.locator(".hyp__text").first.bounding_box()["width"] > 200
    assert card["x"] + card["width"] <= notes["x"] or card["y"] >= notes["y"] + notes["height"]
    # messagerie : le badge compte les non-lus
    page.locator(".workspace__nav a", has_text="Messagerie").click(); page.wait_for_selector(".inbox__list")
    items = page.locator(".inbox__list li[role=option]")
    for i in range(items.count()):
        items.nth(i).click(); page.wait_for_timeout(200)
    page.wait_for_timeout(800)
    badge = page.locator(".workspace__nav a", has_text="Messagerie").locator(".count")
    assert badge.count() == 0, "badge de messagerie non remis à zéro après lecture"
    # lien direct vers une sous-page depuis un autre navigateur : la tentative ouverte est retrouvée
    ctx2 = page.context.browser.new_context(viewport={"width": 1440, "height": 900})
    p2 = ctx2.new_page()
    p2.goto(B + f"#/missions/{MISSION}/documents"); p2.wait_for_selector(".docs__item", timeout=10000)
    assert p2.locator(".briefing").count() == 0
    # mobile : la page entreprise ne déborde pas
    p2.set_viewport_size({"width": 390, "height": 844})
    p2.goto(B + "#/entreprise"); p2.wait_for_selector(".company-intro"); p2.wait_for_timeout(500)
    assert p2.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth") <= 1
    ctx2.close()
    # entreprise : organigramme sans défilement horizontal à 1440 px, chiffres clés traduits
    page.goto(B + "#/entreprise"); page.wait_for_selector(".company-intro")
    assert "_" not in page.locator(".figures").inner_text()
    page.get_by_role("tab", name="Organisation").click(); page.wait_for_selector(".org__child")
    assert page.evaluate("(() => { const o = document.querySelector('.org'); return o.scrollWidth - o.clientWidth; })()") <= 1
    # laboratoire : modèle école, leviers réels, entrepôts nommés (pas de confusion avec les scénarios)
    page.goto(B + "#/labo"); page.wait_for_selector(".lab")
    assert page.locator(".lever").count() >= 5
    assert "entrepôt WH-" in page.locator(".lab__controls").inner_text()
    # unités explicites (points / % relatif) et lancement à côté des résultats
    assert "relatif" in page.get_by_test_id("lab-units").inner_text()
    assert page.get_by_test_id("lab-launch").evaluate("(e) => !!e.closest('.lab__results')")
    # requêtes d'une autre tentative : signalées dans le livrable avec le message du serveur
    page.evaluate(f"""async () => {{ const d = await fetch('/api/runs/{rid0}/draft').then((r) => r.json());
      const dv = d.deliverable; dv.causes = [...(dv.causes || []), {{ category: '', scope: {{}}, query_ids: ['q-autre-tentative'] }}];
      await fetch('/api/runs/{rid0}/draft', {{ method: 'PUT', headers: {{ 'content-type': 'application/json' }}, body: JSON.stringify({{ deliverable: dv, base_version: d.version }}) }}); }}""")
    page.goto(B + f"#/missions/{MISSION}/livrable"); page.wait_for_selector(".stepper")
    page.locator(".stepper button", has_text="Causes").click()
    page.wait_for_selector(".dsec [data-testid=foreign-queries]", timeout=8000)
    assert "q-autre-tentative" in page.locator(".dsec [data-testid=foreign-queries]").inner_text()
