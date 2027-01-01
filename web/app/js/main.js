// Coquille de l'application : routage par hash, navigation, thème, bandeau de mode (API / maquette).
import { html, render } from "./lib/h.js";
import { useState, useEffect } from "preact/hooks";
import { init, isMock, isFallback, health } from "./api.js";
import { Home } from "./screens/home.js";
import { Catalog } from "./screens/catalog.js";
import { Mission } from "./screens/mission.js";
import { Company } from "./screens/company.js";
import { Evaluation } from "./screens/evaluation.js";
import { Progress } from "./screens/progress.js";
import { Lab } from "./screens/lab.js";
import { Portfolio } from "./screens/portfolio.js";
import { EpisodesHome, EpisodePlay } from "./screens/episodes.js";

const ROUTES = [
  [/^\/?$/, () => html`<${Home} />`, "home"],
  [/^\/missions\/?$/, () => html`<${Catalog} />`, "missions"],
  [/^\/missions\/([\w-]+)(?:\/([\w-]+))?\/?$/, (m) => html`<${Mission} id=${m[1]} tab=${m[2] || null} />`, "missions"],
  [/^\/entreprise(?:\/([\w-]+))?\/?$/, (m) => html`<${Company} id=${m[1] || null} />`, "company"],
  [/^\/evaluation\/([\w-]+)\/?$/, (m) => html`<${Evaluation} runId=${m[1]} />`, "progress"],
  [/^\/progression\/?$/, () => html`<${Progress} />`, "progress"],
  [/^\/labo\/?$/, () => html`<${Lab} />`, "lab"],
  [/^\/portfolio\/?$/, () => html`<${Portfolio} />`, "portfolio"],
  [/^\/eclair\/?$/, () => html`<${EpisodesHome} />`, "eclair"],
  [/^\/eclair\/(ep-[0-9a-f]+)\/?$/, (m) => html`<${EpisodePlay} id=${m[1]} />`, "eclair"],
];

const NAV = [
  ["home", "#/", "Accueil"],
  ["missions", "#/missions", "Missions"],
  ["eclair", "#/eclair", "Enquêtes éclair"],
  ["company", "#/entreprise", "Entreprise"],
  ["progress", "#/progression", "Progression"],
  ["lab", "#/labo", "Laboratoire"],
  ["portfolio", "#/portfolio", "Portfolio"],
];

const path = () => decodeURIComponent(location.hash.replace(/^#/, "")) || "/";

function resolve(p) {
  for (const [re, view, section] of ROUTES) {
    const m = p.match(re);
    if (m) return { view: view(m), section };
  }
  return { view: html`<div class="page"><div class="state"><div class="state__title">Cette page n'existe pas</div><p class="state__body">L'adresse « ${p} » ne correspond à aucun écran.</p><a class="btn" href="#/">Revenir à l'accueil</a></div></div>`, section: null };
}

function applyTheme(t) {
  const dark = t === "dark" || (t === "auto" && matchMedia("(prefers-color-scheme: dark)").matches);
  document.documentElement.setAttribute("data-theme", dark ? "dark" : "light");
}

function ThemeSwitch() {
  const [t, setT] = useState(localStorage.getItem("da.theme") || "auto");
  useEffect(() => { localStorage.setItem("da.theme", t); applyTheme(t); }, [t]);
  return html`<fieldset class="theme-switch">
    <legend class="visually-hidden">Thème</legend>
    ${[["light", "Clair"], ["dark", "Sombre"], ["auto", "Auto"]].map(([v, l]) => html`
      <label class=${t === v ? "on" : ""}><input type="radio" name="theme" value=${v} checked=${t === v} onChange=${() => setT(v)} />${l}</label>`)}
  </fieldset>`;
}

function Shell() {
  const [p, setP] = useState(path());
  const [menu, setMenu] = useState(false);
  useEffect(() => {
    const on = () => { setP(path()); setMenu(false); window.scrollTo(0, 0); };
    addEventListener("hashchange", on);
    return () => removeEventListener("hashchange", on);
  }, []);
  const { view, section } = resolve(p);
  useEffect(() => {
    const h1 = document.querySelector("#main h1");
    document.title = (h1 ? h1.textContent + " · " : "") + "Data Arena";
  });
  const h = health();
  return html`
    <div class="shell">
      <header class="topbar">
        <a class="brand" href="#/"><span class="brand__mark" aria-hidden="true"></span>Data Arena</a>
        <button class="btn btn--ghost topbar__menu" aria-expanded=${menu} aria-controls="nav" onClick=${() => setMenu(!menu)}>${menu ? "Fermer" : "Menu"}</button>
      </header>
      <aside class=${"sidebar" + (menu ? " open" : "")} id="nav">
        <a class="brand" href="#/"><span class="brand__mark" aria-hidden="true"></span>Data Arena</a>
        <nav aria-label="Navigation principale">
          <ul>${NAV.map(([id, href, label]) => html`<li><a href=${href} aria-current=${section === id ? "page" : undefined}>${label}</a></li>`)}</ul>
          <ul class="sidebar__secondary"><li><a href="../docs/index.html">Documentation <span aria-hidden="true">↗</span></a></li></ul>
        </nav>
        <div class="sidebar__foot">
          <${ThemeSwitch} />
          <div class="env" title="Source des données de l'interface">
            ${isMock() ? html`<span class="tag tag--warn">maquette</span> <span>${isFallback() ? "API injoignable : données de maquette" : "données de maquette (?mock=1)"}</span>`
              : html`<span class="tag tag--good">API</span> <span>profil ${h?.profile ?? "?"}${h?.engine_version ? " · moteur " + h.engine_version : ""}</span>`}
          </div>
        </div>
      </aside>
      <main id="main" tabindex="-1">${view}</main>
    </div>`;
}

init().then(() => render(html`<${Shell} />`, document.getElementById("app")));
