import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FIX = ROOT / "tests" / "fixtures"
for p in (str(ROOT), str(FIX)):
    if p not in sys.path:
        sys.path.insert(0, p)

from env import make_settings  # noqa: E402
from fake_sim import FakeSim  # noqa: E402

from arena.engine import simbridge  # noqa: E402


@pytest.fixture(scope="session")
def db_cache(tmp_path_factory):
    return tmp_path_factory.mktemp("duckdb-cache")


@pytest.fixture
def settings(tmp_path, db_cache):
    return make_settings(tmp_path / "root", db_cache)


@pytest.fixture
def fake_sim():
    sim = FakeSim()
    simbridge.set_backend(sim)
    yield sim
    simbridge.set_backend(None)


class _NoSim:
    def _fail(self, *a, **k):
        raise simbridge.SimUnavailable("moteur de test absent")
    lab_models = levers = simulate = evaluate_decisions = _fail

    def available(self):
        return False


@pytest.fixture
def no_sim():
    simbridge.set_backend(_NoSim())
    yield
    simbridge.set_backend(None)
