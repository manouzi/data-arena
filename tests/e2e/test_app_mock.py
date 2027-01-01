"""Tests de bout en bout de l'interface en mode maquette (?mock=1) — Agent 4.

Serveur local 127.0.0.1 sur un port libre, démarré et arrêté par le test (aucun backend requis).
    uv run pytest tests/e2e/test_app_mock.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import devserver  # noqa: E402

pw = pytest.importorskip("playwright.sync_api")
def _free_port() -> int:
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


PORT = _free_port()
BASE = f"http://127.0.0.1:{PORT}/?mock=1"


@pytest.fixture(scope="module")
def server():
    srv, _thread = devserver.start(PORT)
    yield
    srv.shutdown()
    srv.server_close()


@pytest.fixture()
def page(server):
    with pw.sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1440, "height": 900})
        pg = ctx.new_page()
        errors: list[str] = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.errors = errors
        yield pg
        ctx.close()
        browser.close()
        assert not errors, f"erreurs JavaScript : {errors}"


def start_mission(page):
    page.goto(BASE + "#/missions/demo-retours")
    page.wait_for_selector(".briefing")
    page.get_by_role("button", name="Commencer la mission").first.click()
    page.wait_for_selector(".workspace__nav")


def test_navigation_principale(page):
    page.goto(BASE + "#/")
    page.wait_for_selector("h1")
    assert "Où en êtes-vous" in page.locator("h1").inner_text()
    for label, route, title in [
        ("Missions", "#/missions", "Missions"),
        ("Progression", "#/progression", None),
        ("Laboratoire", "#/labo", None),
        ("Portfolio", "#/portfolio", None),
        ("Entreprise", "#/entreprise", None),
    ]:
        before = page.locator("h1").first.inner_text()
        page.locator("nav a", has_text=label).first.click()
        page.wait_for_function("r => location.hash.startsWith(r)", arg=route)
        page.wait_for_function("t => { const h = document.querySelector('h1'); return h && h.textContent !== t; }", arg=before)
        # chaque écran dit où l'on est (fil d'Ariane) et ce que l'on regarde (titre)
        assert page.locator(".crumbs, nav[aria-label*='Ariane']").count() >= 1
        if title:
            assert title in page.locator("h1").first.inner_text()
    # indicateur de mode maquette visible
    assert page.get_by_text("maquette").first.is_visible()


def test_execution_requete_sql(page):
    start_mission(page)
    page.locator(".workspace__nav a", has_text="Explorateur SQL").click()
    ed = page.locator(".sql-editor__input")
    ed.fill("SELECT date_trunc('month', declared_at) AS mois, count(*) AS retours FROM erp.returns GROUP BY 1 ORDER BY 1;")
    ed.press("Control+Enter")
    page.wait_for_selector(".results .data-table")
    assert page.locator(".results .data-table tbody tr").count() > 1
    # table inconnue : erreur lisible, pas de plantage
    ed.fill("SELECT * FROM erp.inexistante")
    ed.press("Control+Enter")
    page.wait_for_selector(".sql-error")
    # la requête réussie est au journal
    page.locator(".workspace__nav a", has_text="Journal").click()
    page.wait_for_selector(".journal__list li")
    assert "erp.returns" in page.locator(".journal__list").inner_text()


def test_brouillon_livrable_sauvegarde(page):
    start_mission(page)
    page.locator(".workspace__nav a", has_text="Livrable").click()
    page.wait_for_selector(".stepper")
    status = page.get_by_test_id("draft-status")
    assert "non modifié" in status.inner_text()
    page.get_by_label("Recalcul de la valeur publiée").fill("8,4")
    page.wait_for_function("() => document.querySelector('[data-testid=draft-status]').textContent.includes('enregistré')", timeout=5000)
    page.reload()
    page.wait_for_selector(".stepper")
    assert page.get_by_label("Recalcul de la valeur publiée").input_value() == "8,4"


def test_brouillon_serveur_prioritaire_et_soumission(page):
    """Contrat de la livraison 2 (simulé par la maquette) : brouillon stocké côté serveur, prioritaire sur la copie
    locale ; soumission du brouillon stocké avec confirmation explicite ; 422 {missing} affiché en clair."""
    start_mission(page)
    page.locator(".workspace__nav a", has_text="Livrable").click(); page.wait_for_selector(".stepper")
    page.get_by_label("Valeur selon votre définition").fill("50")
    page.wait_for_function("() => document.querySelector('[data-testid=draft-status]').textContent.includes('sur le serveur')", timeout=6000)
    # copie locale effacée : le brouillon revient du serveur
    page.evaluate("Object.keys(localStorage).filter((k) => k.startsWith('da.draft.')).forEach((k) => localStorage.removeItem(k))")
    page.reload(); page.wait_for_selector(".stepper"); page.wait_for_timeout(800)
    assert page.get_by_label("Valeur selon votre définition").input_value() == "50"
    page.goto(BASE + "#/missions/demo-retours/livrable"); page.wait_for_selector(".stepper")
    page.locator(".stepper button", has_text="Mémo").click()
    page.get_by_role("button", name="Soumettre le livrable…").click(); page.wait_for_selector("dialog[open]")
    submit = page.locator("dialog").get_by_role("button", name="Soumettre")
    assert submit.is_disabled()
    page.get_by_test_id("confirm-reveal").check()
    submit.click()
    page.wait_for_selector("[data-testid=submit-missing]", timeout=6000)
    assert "le mémo" in page.get_by_test_id("submit-missing").inner_text()
    page.locator("dialog").get_by_role("button", name="Continuer à travailler").click()
    page.locator("textarea.memo").fill("Mémo de test A (texte neutre).")
    page.wait_for_timeout(1600)
    page.get_by_role("button", name="Soumettre le livrable…").click(); page.wait_for_selector("dialog[open]")
    page.get_by_test_id("confirm-reveal").check()
    page.locator("dialog").get_by_role("button", name="Soumettre").click()
    page.wait_for_selector(".eval-sec", timeout=10000)


def test_reprise_sans_doublon(page):
    start_mission(page)
    first = page.evaluate("localStorage.getItem(Object.keys(localStorage).find((k) => k.startsWith('da.run.mock.')))")
    # mémoire locale de la tentative perdue (autre navigateur) : « Commencer » rouvre la tentative ouverte
    page.evaluate("Object.keys(localStorage).filter((k) => k.startsWith('da.run.mock.')).forEach((k) => localStorage.removeItem(k))")
    page.goto(BASE + "#/missions/demo-retours"); page.reload(); page.wait_for_selector(".briefing")
    page.get_by_role("button", name="Commencer la mission").first.click(); page.wait_for_selector(".workspace__nav")
    again = page.evaluate("localStorage.getItem(Object.keys(localStorage).find((k) => k.startsWith('da.run.mock.')))")
    assert again == first


# ---------------------------------------------------------------- Livraison 2, cycle 2 (second test indépendant)
def _to_deliverable(page, step=None):
    page.locator(".workspace__nav a", has_text="Livrable").click()
    page.wait_for_selector(".stepper")
    if step:
        page.locator(".stepper button", has_text=step).click()


def _wait_server_saved(page):
    page.wait_for_function("() => document.querySelector('[data-testid=draft-status]').textContent.includes('sur le serveur')", timeout=6000)


def _run_query(page, sql="SELECT declared_at, count(*) AS n FROM erp.returns GROUP BY 1 ORDER BY 1;"):
    page.locator(".workspace__nav a", has_text="Explorateur SQL").click()
    ed = page.locator(".sql-editor__input")
    ed.fill(sql)
    ed.press("Control+Enter")
    page.wait_for_selector(".results .data-table")


def test_conflit_de_brouillon_deux_onglets(page):
    """Deux onglets sur la même tentative : la page restée ouverte n'écrase plus en silence (PUT base_version → 409)."""
    start_mission(page)
    _to_deliverable(page)
    page.get_by_label("Valeur selon votre définition").fill("50")
    _wait_server_saved(page)
    other = page.context.new_page()
    other.goto(page.url); other.wait_for_selector(".stepper"); other.wait_for_timeout(600)
    other.locator(".stepper button", has_text="Mémo").click()
    other.locator("textarea.memo").fill("Mémo de test B (texte neutre).")
    _wait_server_saved(other)
    other.wait_for_timeout(300)
    # la première page, restée sur l'ancienne version, modifie à son tour : conflit affiché, rien d'écrasé
    page.get_by_label("Valeur selon votre définition").fill("51")
    page.wait_for_selector("[data-testid=draft-conflict]", timeout=6000)
    stored = page.evaluate("JSON.parse(localStorage.getItem('da.mock.state'))")
    run = next(r for r in stored["runs"].values() if r.get("draft"))
    assert run["draft"]["deliverable"]["memo_md"] == "Mémo de test B (texte neutre)."
    page.get_by_test_id("conflict-diff").click()
    table = page.get_by_test_id("conflict-table").inner_text()
    assert "Mémo de test B" in table and "différente" in table
    page.get_by_test_id("conflict-take").click()
    page.wait_for_selector("[data-testid=draft-conflict]", state="detached")
    assert page.get_by_label("Valeur selon votre définition").input_value() == "50"
    page.locator(".stepper button", has_text="Mémo").click()
    assert page.locator("textarea.memo").input_value() == "Mémo de test B (texte neutre)."
    # nouvelle modification après le choix : enregistrée normalement (version à jour)
    page.locator("textarea.memo").fill("Mémo de test C (texte neutre).")
    _wait_server_saved(page); page.wait_for_timeout(1500)
    assert page.locator("[data-testid=draft-conflict]").count() == 0
    # l'autre onglet, à son tour en retard, choisit de garder sa version
    other.locator("textarea.memo").fill("Mémo de test D (texte neutre).")
    other.wait_for_selector("[data-testid=draft-conflict]", timeout=6000)
    other.get_by_test_id("conflict-keep").click()
    other.wait_for_selector("[data-testid=draft-conflict]", state="detached")
    other.wait_for_timeout(500)
    stored = page.evaluate("JSON.parse(localStorage.getItem('da.mock.state'))")
    run = next(r for r in stored["runs"].values() if r.get("draft"))
    assert run["draft"]["deliverable"]["memo_md"] == "Mémo de test D (texte neutre)."
    other.close()


def test_pistes_ecartees_perimetre_et_preuves(page):
    """Une piste écartée porte un périmètre et des requêtes citées (query_ids), comme une cause."""
    start_mission(page)
    _to_deliverable(page, "Causes")
    # sélecteur vide : il dit quoi faire
    assert "explorateur SQL" in page.get_by_test_id("qpick-cause-0-empty").inner_text()
    _run_query(page)
    _to_deliverable(page, "Causes")
    assert "vaut moins" in page.get_by_test_id("evidence-rule").first.inner_text()
    page.get_by_role("button", name="Ajouter une piste écartée").click()
    rj = page.get_by_test_id("rejected-0")
    rj.get_by_label("Catégorie").select_option(index=1)
    scope = rj.locator("[data-scope='r0.warehouse']")
    if scope.evaluate("(e) => e.tagName") == "SELECT":
        scope.select_option(index=1)
    else:
        scope.fill("WH-A")
    rj.get_by_label("Pourquoi l'écarter").fill("Hypothèse de test A : texte neutre de quinze mots au moins pour vérifier le compteur affiché sous le champ.")
    rj.get_by_test_id("qpick-rejected-0").locator("input[type=checkbox]").first.check()
    assert "au moins 15 mots" in page.get_by_test_id("rejected-rule").inner_text()
    _wait_server_saved(page); page.wait_for_timeout(1500)
    stored = page.evaluate("JSON.parse(localStorage.getItem('da.mock.state'))")
    run = next(r for r in stored["runs"].values() if r.get("draft"))
    rej = run["draft"]["deliverable"]["rejected"][0]
    assert rej["category"] and rej["scope"]["warehouse"] and len(rej["query_ids"]) == 1


def test_signal_modifie_par_etape(page):
    """« modifié » par étape, lu dans GET draft : rien pour une étape jamais vérifiée."""
    start_mission(page)
    _to_deliverable(page)
    page.get_by_label("Recalcul de la valeur publiée").fill("8,4")
    page.get_by_label("Valeur selon votre définition").fill("8,1")
    page.get_by_role("textbox", name="Définition (numérateur").fill("definition_test_a")
    _wait_server_saved(page)
    page.get_by_role("button", name="Vérifier ce jalon").click()
    page.wait_for_selector(".milestone__results")
    page.wait_for_timeout(800)
    assert page.locator("[data-testid^=changed-]").count() == 0
    page.get_by_label("Recalcul de la valeur publiée").fill("8,6")
    page.wait_for_selector("[data-testid=changed-kpi]", timeout=6000)
    for k in ("localisation", "causes", "decisions", "memo"):
        assert page.get_by_test_id("changed-" + k).count() == 0
    page.locator(".stepper button", has_text="Mémo").click()
    page.get_by_role("button", name="Soumettre le livrable…").click(); page.wait_for_selector("dialog[open]")
    box = page.get_by_test_id("changed-since-check").inner_text()
    assert "Indicateur" in box and "Localisation" not in box and "Mémo" not in box


def test_entrainement_refuse_avant_soumission_evaluee(page):
    """Le 409 du serveur (tentative évaluée non soumise) renvoie un message lisible."""
    start_mission(page)
    msg = page.evaluate("""async () => {
      const { api } = await import('./js/api.js');
      try { await api.startRun('demo-retours', { new: true }); return 'accepté'; } catch (e) { return e.status + ' ' + e.message; }
    }""")
    assert msg.startswith("409") and "évaluée" in msg


def test_labo_unites_et_lancement_pres_des_resultats(page):
    page.goto(BASE + "#/labo")
    page.wait_for_selector(".lab")
    units = page.get_by_test_id("lab-units").inner_text()
    assert "points" in units and "relatif" in units
    launch = page.get_by_test_id("lab-launch")
    assert launch.evaluate("(e) => !!e.closest('.lab__results')")
    assert "relatif" in launch.inner_text()
    launch.locator(".prediction__row select").first.select_option(index=1)
    launch.locator(".segmented label", has_text="Hausse").first.click()
    launch.get_by_role("button", name="Lancer la comparaison").click()
    page.wait_for_selector(".confront", timeout=15000)
    page.wait_for_timeout(900)
    top = page.locator(".confront").evaluate("(e) => e.getBoundingClientRect().top")
    assert 0 <= top < 900, f"résultat hors du champ de vision (top={top})"
    assert "relatif" in page.locator(".confront").inner_text()


# ---------------------------------------------------------------- Livraison 2, cycle 3 (troisième test indépendant)
def _conflict(page):
    start_mission(page)
    _to_deliverable(page)
    page.get_by_label("Valeur selon votre définition").fill("50")
    _wait_server_saved(page)
    other = page.context.new_page()
    other.goto(page.url); other.wait_for_selector(".stepper"); other.wait_for_timeout(600)
    other.locator(".stepper button", has_text="Mémo").click()
    other.locator("textarea.memo").fill("Mémo de test B (texte neutre).")
    other.wait_for_function("() => Object.values(JSON.parse(localStorage.getItem('da.mock.state')).runs).some((r) => (r.draft?.deliverable?.memo_md || '').includes('test B'))", timeout=6000)
    other.close()


def test_conflit_visible_la_ou_l_on_ecrit(page):
    _conflict(page)
    page.locator(".stepper button", has_text="Mémo").click()
    memo = page.locator("textarea.memo")
    memo.fill("Mémo de test C (texte neutre).")
    page.wait_for_selector("[data-testid=draft-conflict]", timeout=6000)
    assert "suspendu" in page.get_by_test_id("draft-status").inner_text()
    # bandeau dans l'étape active, collant : visible quand on écrit plus bas
    assert page.get_by_test_id("draft-conflict").evaluate("(e) => !!e.closest('.deliverable__fields')")
    page.locator(".milestone").scroll_into_view_if_needed()
    box = page.get_by_test_id("draft-conflict").bounding_box()
    assert box and 0 <= box["y"] < 900
    page.set_viewport_size({"width": 390, "height": 844}); page.wait_for_timeout(300)
    page.locator(".milestone").scroll_into_view_if_needed()
    box = page.get_by_test_id("draft-conflict").bounding_box()
    assert box and 0 <= box["y"] < 844 and box["x"] + box["width"] <= 391
    assert page.evaluate("document.documentElement.scrollWidth") <= 391


def test_requetes_d_une_autre_tentative_et_prochaine_action(page):
    start_mission(page)
    # prochaine action calculée par le serveur (maquette)
    assert "première requête" in page.get_by_test_id("next-action").inner_text()
    rid = page.evaluate("localStorage.getItem(Object.keys(localStorage).find((k) => k.startsWith('da.run.mock.')))")
    page.evaluate("""async (rid) => { const { api } = await import('./js/api.js');
      const d = await api.draft(rid);
      await api.saveDraft(rid, { causes: [{ category: 'Transport', scope: {}, query_ids: ['q-autre-tentative'] }] }, {}, d.version); }""", rid)
    _to_deliverable(page, "Causes")
    page.wait_for_selector(".dsec [data-testid=foreign-queries]", timeout=6000)
    assert "q-autre-tentative" in page.locator(".dsec [data-testid=foreign-queries]").inner_text()
    page.locator(".is-foreign input").first.click()
    page.wait_for_selector(".dsec [data-testid=foreign-queries]", state="detached", timeout=4000)


def test_contradiction_affirmee_et_ecartee(page):
    start_mission(page)
    rid = page.evaluate("localStorage.getItem(Object.keys(localStorage).find((k) => k.startsWith('da.run.mock.')))")
    page.evaluate("""async (rid) => { const { api } = await import('./js/api.js');
      await api.submit(rid, { kpi: { corrected_value: 1 }, memo_md: 'Mémo de test A (texte neutre).',
        causes: [{ category: 'Transport', scope: {}, query_ids: [] }], rejected: [{ category: 'Transport', scope: {}, reason_md: 'x', query_ids: [] }] }); }""", rid)
    page.goto(BASE + f"#/evaluation/{rid}")
    page.wait_for_selector("[data-testid=eval-contradiction]", timeout=8000)
    assert "Transport" in page.get_by_test_id("eval-contradiction").inner_text()


def test_decisions_sans_point_orphelin(page):
    start_mission(page)
    _to_deliverable(page, "Décisions")
    titles = page.locator(".decisions__title")
    if titles.count() == 0:
        pytest.skip("options de décision verrouillées dans la maquette")
    for i in range(titles.count()):
        t = titles.nth(i).inner_text().strip()
        assert not t.startswith("·") and " · " not in t, t
