"""Vérifie que tous les liens internes relatifs du portail construit pointent vers un fichier existant. Code 1 sinon."""
import pathlib, re, sys
site = pathlib.Path(__file__).resolve().parent.parent / "docs/portal/site"
bad = []
for f in site.rglob("*.html"):
    for href in re.findall(r'(?:href|src)="([^"#?]+)', f.read_text(encoding="utf-8")):
        if href.startswith(("http:", "https:", "mailto:", "data:", "/", "javascript:")) or not href:
            continue
        if not (f.parent / href).resolve().exists():
            bad.append(f"{f.relative_to(site)} → {href}")
print("\n".join(bad) if bad else "Tous les liens internes du portail sont valides.")
sys.exit(1 if bad else 0)
