import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FIX = ROOT / "tests" / "fixtures"
for p in (str(ROOT), str(FIX)):
    if p not in sys.path:
        sys.path.insert(0, p)

from env import make_settings  # noqa: E402

from arena.engine import simbridge  # noqa: E402


@pytest.fixture(autouse=True)
def real_sim():
    """Les épisodes à séries utilisent le vrai moteur école (jamais le moteur factice des tests d'API)."""
    simbridge.set_backend(None)
    yield


@pytest.fixture(scope="session")
def db_cache(tmp_path_factory):
    return tmp_path_factory.mktemp("duckdb-cache-episodes")


@pytest.fixture
def settings(tmp_path, db_cache):
    return make_settings(tmp_path / "root", db_cache)


@pytest.fixture
def client(settings):
    from fastapi.testclient import TestClient

    from arena.api.app import create_app
    with TestClient(create_app(settings)) as c:
        yield c
