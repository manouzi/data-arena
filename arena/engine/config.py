"""Configuration de l'application par variables d'environnement.

Variables reconnues (toutes facultatives) :

- ``ARENA_ROOT``       racine du dépôt (défaut : déduite de l'emplacement de ce fichier)
- ``ARENA_PROFILE``    profil de données (défaut ``demo``)
- ``ARENA_DATA_DIR``   dossier des données générées (défaut ``<racine>/data``)
- ``ARENA_VAR_DIR``    état local : SQLite, sauvegardes (défaut ``<racine>/var``)
- ``ARENA_CONTENT_DIR`` contenu public (défaut ``<racine>/content``)
- ``ARENA_SEALED_DIR`` contenu scellé (défaut ``<racine>/sealed``)
- ``ARENA_WEB_DIR``    application web (défaut ``<racine>/web``)
- ``ARENA_DOCS_SITE_DIR`` portail construit (défaut ``<racine>/docs/portal/site``)
- ``ARENA_PORT``       port d'écoute (défaut 8790) ; l'hôte est toujours 127.0.0.1
- ``ARENA_SQL_TIMEOUT_S``, ``ARENA_SQL_MAX_ROWS``, ``ARENA_SQL_MEMORY``, ``ARENA_SQL_THREADS``
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_ROOT = Path(__file__).resolve().parents[2]
HOST = "127.0.0.1"


def _path(env: str, default: Path) -> Path:
    v = os.environ.get(env)
    return Path(v).expanduser().resolve() if v else default


@dataclass
class Settings:
    root: Path = DEFAULT_ROOT
    profile: str = "demo"
    data_dir: Path = field(default_factory=lambda: DEFAULT_ROOT / "data")
    var_dir: Path = field(default_factory=lambda: DEFAULT_ROOT / "var")
    content_dir: Path = field(default_factory=lambda: DEFAULT_ROOT / "content")
    sealed_dir: Path = field(default_factory=lambda: DEFAULT_ROOT / "sealed")
    web_dir: Path = field(default_factory=lambda: DEFAULT_ROOT / "web")
    docs_site_dir: Path = field(default_factory=lambda: DEFAULT_ROOT / "docs" / "portal" / "site")
    port: int = 8790
    sql_timeout_s: float = 20.0
    sql_max_rows: int = 10_000
    sql_memory: str = "2GB"
    sql_threads: int = 4
    backups_kept: int = 10

    @classmethod
    def from_env(cls) -> "Settings":
        root = _path("ARENA_ROOT", DEFAULT_ROOT)
        return cls(
            root=root,
            profile=os.environ.get("ARENA_PROFILE", "demo"),
            data_dir=_path("ARENA_DATA_DIR", root / "data"),
            var_dir=_path("ARENA_VAR_DIR", root / "var"),
            content_dir=_path("ARENA_CONTENT_DIR", root / "content"),
            sealed_dir=_path("ARENA_SEALED_DIR", root / "sealed"),
            web_dir=_path("ARENA_WEB_DIR", root / "web"),
            docs_site_dir=_path("ARENA_DOCS_SITE_DIR", root / "docs" / "portal" / "site"),
            port=int(os.environ.get("ARENA_PORT", "8790")),
            sql_timeout_s=float(os.environ.get("ARENA_SQL_TIMEOUT_S", "20")),
            sql_max_rows=int(os.environ.get("ARENA_SQL_MAX_ROWS", "10000")),
            sql_memory=os.environ.get("ARENA_SQL_MEMORY", "2GB"),
            sql_threads=int(os.environ.get("ARENA_SQL_THREADS", "4")),
        )

    def duckdb_path(self, profile: str | None = None) -> Path:
        return self.data_dir / (profile or self.profile) / "arena.duckdb"

    def truth_path(self, profile: str | None = None) -> Path:
        return self.data_dir / (profile or self.profile) / "truth.json"

    @property
    def sqlite_path(self) -> Path:
        return self.var_dir / "arena.sqlite"
