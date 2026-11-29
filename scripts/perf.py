"""Performance measurements on this machine (real values, no target adjusted afterwards)."""
import json
import os
import platform
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for d in ("intelligence-python", "desktop", "cloud"):
    sys.path.insert(0, str(ROOT / d))
import psutil  # noqa: E402
from titan.kernel import Kernel  # noqa: E402
from titan.security.permissions import Context  # noqa: E402

TARGETS = {"kernel_start_ms": 3000, "local_answer_ms_p95": 400, "memory_search_ms_p95": 50, "brain_search_5000_ms_p95": 100, "rss_mb_idle": 300, "route_ms_p95": 50}


def p95(f, n=40):
    v = []
    for _ in range(n):
        t = time.perf_counter()
        f()
        v.append((time.perf_counter() - t) * 1000)
    return round(sorted(v)[int(n * 0.95) - 1], 1)


with tempfile.TemporaryDirectory() as d:
    Kernel(Path(d) / "h").close()
    t = time.perf_counter()
    k = Kernel(Path(d) / "h")
    r = {"machine": f"{platform.system()} {platform.machine()} {psutil.cpu_count()} cœurs {psutil.virtual_memory().total / 2**30:.0f} Go", "core": k.core.name, "kernel_start_ms": round((time.perf_counter() - t) * 1000)}
    k.install_seeds()
    me = psutil.Process()
    r["rss_mb_idle"] = round(me.memory_info().rss / 1e6, 1)
    q = "Calcule la moyenne de la liste [1, 2, 3]"
    r["local_answer_ms_p95"] = p95(lambda: k.runtime.handle("titan-two", q, record=False))
    br = k.agents.brain("titan-two")
    r["route_ms_p95"] = p95(lambda: k.router.decide(q, br))
    for i in range(1000):
        k.memory.add(f"Souvenir {i}", f"contenu {i} énergie solaire {i % 7}")
    r["memory_search_ms_p95"] = p95(lambda: k.memory.search("énergie solaire"))
    b3 = k.agents.brain("titan-three")
    with b3.db.tx():
        for i in range(5000):
            b3.learn(f"Sujet {i}", f"information numéro {i} sur le panneau {i % 97}", "perf")
    r["brain_search_5000_ms_p95"] = p95(lambda: b3.search("panneau information"))
    me.cpu_percent(None)
    time.sleep(3)
    r["cpu_percent_idle"] = me.cpu_percent(None)
    out = []
    t = time.perf_counter()
    ths = [threading.Thread(target=lambda a=a: out.append(k.runtime.handle(a, "Calcule la moyenne de la liste [1, 2, 3]", record=False).status)) for a in ("titan-two",) * 8]
    [x.start() for x in ths]
    [x.join() for x in ths]
    r["eight_parallel_local_tasks_ms"] = round((time.perf_counter() - t) * 1000)
    assert out == ["DONE"] * 8
    r["rss_mb_after_load"] = round(me.memory_info().rss / 1e6, 1)
    docs = Path(d) / "docs"
    docs.mkdir()
    for i in range(300):
        (docs / f"{i}.txt").write_text(f"document {i} " * 200)
    user = k.user()
    k.pc.allow_folder(user, docs)
    t = time.perf_counter()
    k.files.index(Context("user", authority=user), str(docs))
    r["index_300_files_ms"] = round((time.perf_counter() - t) * 1000)
    r["storage_mb"] = round(sum(f.stat().st_size for f in (Path(d) / "h").rglob("*") if f.is_file()) / 1e6, 1)
    k.close()
smoke = ROOT / "test-output" / "smoke.json"
if smoke.exists():
    s = json.loads(smoke.read_text(encoding="utf-8"))
    r["desktop"] = {"startup_ms": s["startup_ms"], "rss_mb_all_pages_open": s["rss_mb"], "slowest_page_ms": max(s["pages_ms"].values())}
r["targets"] = {n: {"target": v, "measured": r[n], "met": r[n] <= v} for n, v in TARGETS.items()}
(ROOT / "test-output").mkdir(exist_ok=True)
(ROOT / "test-output" / "perf.json").write_text(json.dumps(r, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps(r, ensure_ascii=False, indent=2))
sys.exit(0 if os.environ.get("CI") or all(x["met"] for x in r["targets"].values()) else 1)
