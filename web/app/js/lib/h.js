// Point d'entrée unique de Preact + htm : html`<div>…</div>` remplace JSX, sans étape de construction.
import { h, render, Fragment } from "preact";
import htm from "htm";
export const html = htm.bind(h);
export { h, render, Fragment };
