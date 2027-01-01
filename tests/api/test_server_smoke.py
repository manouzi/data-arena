"""Test de fumée : vrai serveur uvicorn (python -m arena.api) sur le port de test 8791, puis arrêt propre."""
import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

PORT = 8791
ROOT = Path(__file__).resolve().parents[2]


def _get(path, method="GET", body=None):
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return r.status, r.read().decode()


def _port_free() -> bool:
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", PORT)) != 0


@pytest.mark.skipif(not _port_free(), reason=f"port {PORT} déjà occupé")
def test_serveur_reel(settings):
    env = dict(os.environ, ARENA_ROOT=str(settings.root), ARENA_PROFILE=settings.profile, ARENA_DATA_DIR=str(settings.data_dir),
               ARENA_VAR_DIR=str(settings.var_dir), ARENA_CONTENT_DIR=str(settings.content_dir), ARENA_SEALED_DIR=str(settings.sealed_dir),
               ARENA_WEB_DIR=str(settings.web_dir), ARENA_DOCS_SITE_DIR=str(settings.docs_site_dir))
    proc = subprocess.Popen([sys.executable, "-m", "arena.api", "--port", str(PORT), "--log-level", "warning"],
                            cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        deadline = time.time() + 30
        while True:
            try:
                status, body = _get("/api/health")
                break
            except (urllib.error.URLError, ConnectionError):
                if proc.poll() is not None or time.time() > deadline:
                    out = proc.stdout.read().decode() if proc.stdout else ""
                    pytest.fail(f"le serveur n'a pas démarré : {out}")
                time.sleep(0.2)
        h = json.loads(body)
        assert status == 200 and h["profile"] == "test" and h["data_ready"]
        status, body = _get("/")
        assert status == 200 and "app test" in body
        rid = json.loads(_get("/api/missions/mission-test/runs", "POST", {})[1])["run_id"]
        status, body = _get("/api/sql/query", "POST", {"run_id": rid, "sql": "SELECT count(*) AS n FROM erp.orders"})
        assert json.loads(body)["rows"] == [[3000]]
        # l'écoute est limitée à la boucle locale
        out = subprocess.run(["ss", "-ltnH", f"sport = :{PORT}"], capture_output=True, text=True).stdout
        if out.strip():
            assert all("127.0.0.1:" in line for line in out.strip().splitlines()), out
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
    assert proc.returncode is not None
    assert _port_free()
