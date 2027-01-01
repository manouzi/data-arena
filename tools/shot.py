"""Capture d'écran d'une page : uv run python tools/shot.py URL SORTIE.png [largeur] [light|dark] [pleine_page 0|1]."""
import sys
from playwright.sync_api import sync_playwright
url, out = sys.argv[1], sys.argv[2]
width = int(sys.argv[3]) if len(sys.argv) > 3 else 1440
scheme = sys.argv[4] if len(sys.argv) > 4 else "light"
full = (sys.argv[5] == "1") if len(sys.argv) > 5 else False
with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_page(viewport={"width": width, "height": 900}, color_scheme=scheme)
    errors = []
    pg.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.goto(url, wait_until="networkidle")
    pg.wait_for_timeout(600)
    pg.screenshot(path=out, full_page=full)
    b.close()
for e in errors:
    print("ERREUR console :", e)
