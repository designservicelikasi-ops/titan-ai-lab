"""Tests against REAL external services. Skipped (reported BLOCKED by the certification) when the service is not available.

Network tests run only with TITAN_TEST_NETWORK=1; the OpenRouter chat test needs TITAN_TEST_OPENROUTER_KEY.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

import pytest
from helpers import skill_spec
from titan.kernel import Kernel
from titan.research import FetchError, ResearchEngine, WebClient
from titan.voice import SpeechUnavailable, Transcriber
from titan_cloud.store import CloudStore
from titan_cloud.worker import Worker

ROOT = Path(__file__).resolve().parents[1]
network = pytest.mark.skipif(os.environ.get("TITAN_TEST_NETWORK") != "1", reason="set TITAN_TEST_NETWORK=1")


@pytest.fixture(scope="module")
def pg_url():
    url = os.environ.get("TITAN_TEST_DATABASE_URL")
    if url:
        yield url
        return
    try:
        import pgserver
    except ImportError:
        pytest.skip("no PostgreSQL (TITAN_TEST_DATABASE_URL or pgserver)")
    d = tempfile.mkdtemp(prefix="pg")
    srv = pgserver.get_server(d)
    yield srv.get_uri().replace("postgresql://", "postgresql+psycopg://")
    srv.cleanup()
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture
def pg(pg_url):
    s = CloudStore(pg_url)
    yield s
    from titan_cloud.store import meta
    meta.drop_all(s.engine)
    s.close()


@pytest.mark.external
def test_pg_sync_versions_and_conflicts(pg):
    ch = {"collection": "memory", "item_id": "m1", "base_version": 0, "data": {"title": "é"}, "deleted": False}
    assert pg.push("a", [ch])[0]["status"] == "ok" and pg.push("a", [ch])[0]["status"] == "ok"
    assert pg.push("b", [ch | {"data": {"title": "autre"}}])[0]["status"] == "conflict"
    assert pg.pull(0, 10)["items"][0]["data"] == {"title": "é"}


@pytest.mark.external
def test_pg_concurrent_pushes_never_hide_a_version(pg):
    def work(n):
        for i in range(20):
            pg.push(f"d{n}", [{"collection": "memory", "item_id": f"{n}-{i}", "base_version": 0, "data": {}, "deleted": False}])
    ts = [threading.Thread(target=work, args=(n,)) for n in range(5)]
    [t.start() for t in ts]
    seen, cursor = set(), 0
    while any(t.is_alive() for t in ts) or len(seen) < 100:
        p = pg.pull(cursor, 7)
        seen |= {i["item_id"] for i in p["items"]}
        cursor = p["cursor"]
        if not p["items"] and not any(t.is_alive() for t in ts):
            break
    assert len(seen) == 100


@pytest.mark.external
def test_pg_two_workers_never_take_the_same_mission(pg):
    for n in range(20):
        pg.enqueue(f"m{n}", {}, 3)
    got: list = []

    def work(name):
        while m := pg.claim(name):
            got.append(m["id"])
    ts = [threading.Thread(target=work, args=(f"w{n}",)) for n in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(got) == 20 == len(set(got))


@pytest.mark.external
def test_pg_worker_executes_a_mission(pg, tmp_path):
    mid = pg.enqueue("Calcule la moyenne de la liste [10, 20, 60]", {}, 3)
    k = Kernel(tmp_path / "server")
    k.install_seeds()
    Worker(pg, k, "w").step()
    k.close()
    assert pg.get_mission(mid)["status"] == "COMPLETED"


@network
@pytest.mark.external
def test_real_openrouter_catalog(tmp_path):
    k = Kernel(tmp_path / "h")
    try:
        models = k.api.catalog(refresh=True)
        free = [m for m in models if m["free"]]
        assert len(models) > 50 and free and all(c["free"] for c in k.api.candidates())
    finally:
        k.close()


@network
@pytest.mark.external
def test_real_wikipedia_research():
    r = ResearchEngine(WebClient())
    hits = r.search("panneau solaire photovoltaïque", limit=3)
    assert hits and hits[0]["url"].startswith("https://fr.wikipedia.org/")
    page = r.read(hits[0]["url"], "panneau solaire électricité")
    assert len(page["text"]) > 1000


@network
@pytest.mark.external
def test_real_robots_and_unknown_host():
    with pytest.raises(FetchError):
        WebClient().fetch("https://this-host-does-not-exist-titan.example/")


@network
@pytest.mark.external
@pytest.mark.timeout(400)
def test_real_speech_to_text(tmp_path):
    if sys.platform != "darwin" or not Transcriber.installed():
        pytest.skip("needs vosk and the macOS speech synthesiser to produce a reference recording")
    cache = ROOT / "test-output" / "models"
    t = Transcriber(cache)
    if not t.ready("fr"):
        t.download("fr")
    wav = tmp_path / "a.wav"
    subprocess.run(["/usr/bin/say", "-v", "Thomas", "-o", str(wav), "--data-format=LEI16@16000", "calcule la moyenne de la liste"], check=True)
    text = t.transcribe(wav, "fr")
    (ROOT / "test-output" / "stt.txt").write_text(text, encoding="utf-8")
    assert "moyenne" in text and "liste" in text
    with pytest.raises(SpeechUnavailable):
        t.transcribe(wav, "en")
    (tmp_path / "bad.wav").write_bytes(b"x")
    with pytest.raises(ValueError):
        t.transcribe(tmp_path / "bad.wav", "fr")


@pytest.mark.external
@pytest.mark.critical
def test_real_openrouter_chat_and_learning(tmp_path):
    key = os.environ.get("TITAN_TEST_OPENROUTER_KEY")
    if not key:
        pytest.skip("TITAN_TEST_OPENROUTER_KEY not provided")
    k = Kernel(tmp_path / "h")
    try:
        k.api.set_key(key)
        k.api.verify()
        k.install_seeds()
        r = k.runtime.handle("titan-three", "Réponds uniquement par le mot bonjour")
        assert r.status == "DONE" and "bonjour" in r.text.lower() and r.api_calls >= 1
        b = k.runtime.handle("titan-two", "Crée une fonction Python qui convertit des degrés Celsius en Fahrenheit")
        assert b.status == "DONE" and b.verified, b.error
    finally:
        k.close()


def test_skill_spec_helper_is_valid():
    assert skill_spec()["tests"]
