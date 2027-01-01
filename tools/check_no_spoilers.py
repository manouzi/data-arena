"""Contrôle : aucun terme révélateur (sealed/spoiler-terms.json) dans le portail construit, l'interface ou le contenu public.

Code de sortie 0 si rien n'est trouvé, 1 sinon (avec la liste des fichiers et termes).
Le contrôle est volontairement simple : c'est un filet de sécurité, pas une preuve d'absence de fuite.
"""
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
terms = json.loads((ROOT / "sealed/spoiler-terms.json").read_text(encoding="utf-8"))["portal_and_public"]
targets = [ROOT / "docs/portal/site", ROOT / "docs/portal/src", ROOT / "web", ROOT / "content", ROOT / "reviews", ROOT / "arena/episodes"]
hits = []
for base in targets:
    if not base.exists():
        continue
    for p in base.rglob("*"):
        if p.suffix.lower() not in {".html", ".js", ".json", ".md", ".css", ".txt", ".py"} or not p.is_file():
            continue
        text = p.read_text(encoding="utf-8", errors="ignore").lower()
        for t in terms:
            if t.lower() in text:
                hits.append((p.relative_to(ROOT), t))
if hits:
    print("Termes révélateurs trouvés :")
    for p, t in hits:
        print(f"  {p} : « {t} »")
    sys.exit(1)
print("Aucun terme révélateur trouvé dans le portail, l'interface et le contenu public.")
