"""Serveur statique de développement (Agent 4), même disposition d'URL qu'en production (CONTRACTS §8) :

    /          -> web/app/        (SPA)
    /shared/   -> web/shared/     (design system : jetons, polices, composants)
    /docs/     -> docs/portal/site/ (portail construit)
    /api/...   -> 404             (l'application bascule alors sur la maquette)

Usage : uv run python tests/e2e/devserver.py [--port 8792]   (écoute sur 127.0.0.1 uniquement, Ctrl+C pour arrêter)
Utilisable aussi comme module : start(port) -> (serveur, thread).
"""
from __future__ import annotations

import argparse
import functools
import http.server
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MOUNTS = [
    ("/shared/", ROOT / "web" / "shared"),
    ("/docs/", ROOT / "docs" / "portal" / "site"),
    ("/", ROOT / "web" / "app"),
]


class Handler(http.server.SimpleHTTPRequestHandler):
    extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map, ".mjs": "text/javascript", ".js": "text/javascript", ".woff2": "font/woff2"}

    def translate_path(self, path: str) -> str:
        path = path.split("?", 1)[0].split("#", 1)[0]
        for prefix, base in MOUNTS:
            if path.startswith(prefix) or path + "/" == prefix:
                rel = path[len(prefix):] if path.startswith(prefix) else ""
                target = (base / rel).resolve()
                if base.resolve() not in target.parents and target != base.resolve():
                    return str(base / "__interdit__")
                return str(target)
        return str(ROOT / "web" / "app" / "__absent__")

    def do_GET(self):  # noqa: N802
        if self.path.startswith("/api/"):
            self.send_error(404, "API absente (serveur de design)")
            return
        super().do_GET()

    def log_message(self, fmt, *args):  # silencieux
        pass


def start(port: int = 8792):
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, t


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8792)
    a = ap.parse_args()
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", a.port), Handler)
    print(f"http://127.0.0.1:{a.port}/  (Ctrl+C pour arrêter)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
