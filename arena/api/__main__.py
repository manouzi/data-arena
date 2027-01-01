"""Lance l'API et l'application : ``uv run python -m arena.api [--port 8790] [--profile demo]``.

L'hôte est imposé : 127.0.0.1 (jamais exposé au réseau).
"""
from __future__ import annotations

import argparse
import os


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="python -m arena.api", description="Serveur local Data Arena (127.0.0.1).")
    p.add_argument("--port", type=int, default=int(os.environ.get("ARENA_PORT", "8790")))
    p.add_argument("--profile", default=None, help="profil de données (défaut : ARENA_PROFILE ou demo)")
    p.add_argument("--log-level", default="info")
    a = p.parse_args(argv)
    if a.profile:
        os.environ["ARENA_PROFILE"] = a.profile
    os.environ["ARENA_PORT"] = str(a.port)

    import uvicorn

    from arena.api.app import create_app
    from arena.engine.config import HOST

    uvicorn.run(create_app(), host=HOST, port=a.port, log_level=a.log_level)


if __name__ == "__main__":
    main()
