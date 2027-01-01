"""Fixtures partagées : une simulation de démonstration complète par session (≈ 1,5 s)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from arena.sim import logistics  # noqa: E402

SEED = logistics.DEFAULT_SEED


@pytest.fixture(scope="session")
def cfg_demo():
    return logistics.load_config("demo", "orvane-otd")


@pytest.fixture(scope="session")
def cfg_ecole():
    return logistics.load_config("demo", "ecole")


@pytest.fixture(scope="session")
def res_demo(cfg_demo):
    return logistics.simulate(cfg_demo, seed=SEED, outputs="tables")


@pytest.fixture(scope="session")
def db_short(cfg_demo, tmp_path_factory):
    """Base DuckDB sur une période courte (mars–mai 2026) et le résultat numpy correspondant."""
    res = logistics.simulate(cfg_demo, seed=SEED, start="2026-03-01", end="2026-05-31", outputs="tables")
    path = tmp_path_factory.mktemp("db") / "arena.duckdb"
    logistics.write_duckdb(res, path)
    return res, path
