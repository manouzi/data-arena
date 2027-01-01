"""Vérifie par calcul les contrastes WCAG des couleurs sémantiques de web/shared/tokens.css.

Usage : uv run python web/design/check_contrast.py   (code de sortie 0 = tout passe)

- Texte courant : ratio >= 4,5 (AA) contre chaque surface où il apparaît.
- Éléments d'interface et marques de graphique : ratio >= 3 (AA 1.4.11).
- Séries de graphiques : écart perceptuel (OKLab x100) entre paires adjacentes, en vision normale
  et sous simulation deutéranopie/protanopie (matrices de Machado 2009, sévérité 1). Cible >= 8 ; les séries
  portent en plus un codage secondaire (tirets, libellé direct), donc 6 est toléré.
Les valeurs sont lues dans tokens.css (blocs :root et [data-theme="dark"]), pas recopiées ici.
"""
from __future__ import annotations
import math
import re
import sys
from pathlib import Path

TOKENS = Path(__file__).resolve().parents[1] / "shared" / "tokens.css"


def parse(css: str) -> dict[str, dict[str, str]]:
    themes: dict[str, dict[str, str]] = {}
    for name, sel in (("light", r":root\s*\{"), ("dark", r'\[data-theme="dark"\]\s*\{')):
        m = re.search(sel + r"(.*?)\n\}", css, re.S)
        if not m:
            raise SystemExit(f"bloc {name} introuvable")
        themes[name] = dict(re.findall(r"--([a-z0-9-]+)\s*:\s*(#[0-9a-fA-F]{6})", m.group(1)))
    # le thème sombre hérite des valeurs claires non redéfinies
    themes["dark"] = {**themes["light"], **themes["dark"]}
    return themes


def rgb(h: str) -> tuple[float, float, float]:
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))  # type: ignore[return-value]


def lin(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def lum(h: str) -> float:
    r, g, b = (lin(c) for c in rgb(h))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def ratio(a: str, b: str) -> float:
    la, lb = sorted((lum(a), lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def oklab(lrgb: tuple[float, float, float]) -> tuple[float, float, float]:
    r, g, b = lrgb
    l = 0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b
    m = 0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b
    s = 0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b
    l, m, s = (math.copysign(abs(x) ** (1 / 3), x) for x in (l, m, s))
    return (0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s,
            1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s,
            0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s)


CVD = {
    "normal": ((1, 0, 0), (0, 1, 0), (0, 0, 1)),
    "deutéranopie": ((0.367322, 0.860646, -0.227968), (0.280085, 0.672501, 0.047413), (-0.011820, 0.042940, 0.968881)),
    "protanopie": ((0.152286, 1.052583, -0.204868), (0.114503, 0.786281, 0.099216), (-0.003882, -0.048116, 1.051998)),
}


def de(a: str, b: str, kind: str) -> float:
    M = CVD[kind]

    def sim(h: str):
        c = [lin(x) for x in rgb(h)]
        return tuple(min(1, max(0, sum(M[i][j] * c[j] for j in range(3)))) for i in range(3))
    la, lb = oklab(sim(a)), oklab(sim(b))
    return 100 * math.dist(la, lb)


TEXT = ["fg", "fg-2", "fg-3", "accent", "accent-strong", "good", "warn", "bad", "info", "auto", "self"]
SURF = ["bg", "surface", "surface-2"]
UI = ["border-strong", "focus", "series-1", "series-2", "series-3", "series-4"]
SERIES = ["series-1", "series-2", "series-3", "series-4"]


def main() -> int:
    themes = parse(TOKENS.read_text(encoding="utf-8"))
    fails = 0
    for name, t in themes.items():
        print(f"\n== Thème {name} ==")
        for fg in TEXT:
            for bg in SURF:
                r = ratio(t[fg], t[bg])
                ok = r >= 4.5
                fails += not ok
                if not ok or bg == "bg":
                    print(f"  texte {fg:14s} sur {bg:10s} {r:5.2f} {'OK' if ok else 'ÉCHEC (< 4,5)'}")
        r = ratio(t["on-accent"], t["accent"])
        fails += r < 4.5
        print(f"  texte on-accent sur accent     {r:5.2f} {'OK' if r >= 4.5 else 'ÉCHEC'}")
        for ui in UI:
            for bg in ("bg", "surface"):
                r = ratio(t[ui], t[bg])
                ok = r >= 3
                fails += not ok
                if not ok:
                    print(f"  interface {ui} sur {bg} {r:4.2f} ÉCHEC (< 3)")
        print("  séries (écart OKLab x100 entre toutes les paires) :")
        for kind in CVD:
            worst = min((de(t[a], t[b], kind), a, b) for i, a in enumerate(SERIES) for b in SERIES[i + 1:])
            floor = 15 if kind == "normal" else 6
            ok = worst[0] >= floor
            fails += not ok
            print(f"    {kind:13s} minimum {worst[0]:5.1f} ({worst[1]} / {worst[2]}) {'OK' if ok else 'ÉCHEC'}")
    print("\nRésultat :", "tout passe" if not fails else f"{fails} échec(s)")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
