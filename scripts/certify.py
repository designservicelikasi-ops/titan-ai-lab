"""Release Certification Engine: reads real logs, computes statuses, writes docs/reports. Never edits a result.

Inputs: test-output/junit.xml (pytest), test-output/rust.log (cargo test), test-output/evidence/<key>.json
"""
import json
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(ROOT / "intelligence-python"))
from features import F  # noqa: E402
from titan import __version__  # noqa: E402

OUT, REP = ROOT / "test-output", ROOT / "docs" / "reports"


def pytest_results() -> tuple[dict[str, tuple[str, str]], str]:
    res, stamp = {}, ""
    tree = ET.parse(OUT / "junit.xml").getroot()
    for suite in tree.iter("testsuite"):
        stamp = suite.get("timestamp", stamp)
        for c in suite.iter("testcase"):
            name = f"{c.get('classname', '').split('.')[-1]}::{c.get('name')}"
            if c.find("failure") is not None or c.find("error") is not None:
                el = c.find("failure") if c.find("failure") is not None else c.find("error")
                res[name] = ("FAIL", (el.get("message") or "")[:200])
            elif c.find("skipped") is not None:
                res[name] = ("SKIPPED", c.find("skipped").get("message", ""))
            else:
                res[name] = ("PASS", "")
    return res, stamp


def rust_results() -> dict[str, tuple[str, str]]:
    log = (OUT / "rust.log").read_text(encoding="utf-8", errors="replace") if (OUT / "rust.log").exists() else ""
    return {f"rust:{m[1]}": ("PASS" if m[2] == "ok" else "FAIL" if m[2] == "FAILED" else "SKIPPED", "") for m in re.finditer(r"^test (\S+) \.\.\. (ok|FAILED|ignored)", log, re.M)}


def evidence(key: str) -> tuple[str, str]:
    p = OUT / "evidence" / f"{key}.json"
    if not p.exists():
        return "BLOCKED", "aucune preuve : environnement ou service non disponible"
    d = json.loads(p.read_text(encoding="utf-8-sig"))
    return d["status"], d.get("detail", "")


def main() -> int:
    py, stamp = pytest_results()
    rust = rust_results()
    tests = py | rust
    rows, used = [], set()
    for fid, name, critical, impl, selectors, limits in F:
        found: list[tuple[str, str, str]] = []
        for s in selectors:
            if s.startswith("ext:"):
                found.append((s, *evidence(s[4:])))
            else:
                hits = [t for t in tests if (t.startswith("rust:") if s == "rust:" else s in t)]
                used |= set(hits)
                found += [(t, *tests[t]) for t in hits] or [(s, "NOT RUN", "aucun test trouvé")]
        c = Counter(x[1] for x in found)
        if c["FAIL"]:
            status = "FAIL"
        elif c["NOT RUN"] and not c["PASS"]:
            status = "IMPLEMENTED"
        elif c["BLOCKED"] or (c["SKIPPED"] and not c["PASS"]):
            status = "BLOCKED"
        elif c["PASS"] and not c["NOT RUN"]:
            status = "EXPERIMENTAL" if impl == "EXPERIMENTAL" else "PASS"
        else:
            status = "TESTED"
        problem = "; ".join(dict.fromkeys(f"{x[0]} {x[2]}".strip() for x in found if x[1] != "PASS"))[:300]
        rows.append({"id": fid, "name": name, "critical": critical, "implementation": impl, "status": status, "passed": c["PASS"], "failed": c["FAIL"], "skipped": c["SKIPPED"], "blocked": c["BLOCKED"], "limits": limits, "problem": problem, "date": stamp, "proof": "test-output (junit.xml, rust.log, evidence)"})
    crit = [r for r in rows if r["critical"]]
    total = Counter(v[0] for v in tests.values())
    executed = total["PASS"] + total["FAIL"]
    if any(r["status"] == "FAIL" for r in crit) or total["FAIL"]:
        verdict = "FAIL"
    elif all(r["status"] == "PASS" for r in crit):
        verdict = "PASS" if all(r["status"] in ("PASS", "EXPERIMENTAL") for r in rows) else "CONDITIONAL PASS"
    else:
        verdict = "NON CERTIFIÉE — tests critiques bloqués : " + ", ".join(r["id"] for r in crit if r["status"] != "PASS")
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    doc = {"version": __version__, "generated": datetime.now(UTC).isoformat(timespec="seconds"), "commit": commit, "verdict": verdict, "stable_1_0_allowed": verdict in ("PASS",),
           "tests": {"total": len(tests), "executed": executed, "passed": total["PASS"], "failed": total["FAIL"], "skipped": total["SKIPPED"], "pass_rate_of_executed": round(total["PASS"] / executed, 4) if executed else None, "pytest": len(py), "rust": len(rust)}, "features": rows}
    REP.mkdir(parents=True, exist_ok=True)
    (REP / "certification.json").write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    t = doc["tests"]
    md = [f"# Certification — TITAN AI LAB {__version__}", "", f"- Généré : {doc['generated']} — commit `{commit}`", f"- **Verdict : {verdict}**", f"- Version stable 1.0 autorisée : {'oui' if doc['stable_1_0_allowed'] else 'non'}", "",
          "## Tests", "", f"| Total | Exécutés | Réussis | Échoués | Ignorés | Taux (exécutés) |\n|---|---|---|---|---|---|\n| {t['total']} | {t['executed']} | {t['passed']} | {t['failed']} | {t['skipped']} | {t['pass_rate_of_executed']:.2%} |", "",
          f"Pytest : {t['pytest']} — Rust : {t['rust']}. Les tests ignorés ne comptent pas comme réussis.", "", "## Fonctionnalités", "", "| ID | Fonctionnalité | Critique | Statut | Réussis | Échoués | Ignorés | Bloqués | Limites |", "|---|---|---|---|---|---|---|---|---|"]
    md += [f"| {r['id']} | {r['name']} | {'oui' if r['critical'] else ''} | **{r['status']}** | {r['passed']} | {r['failed']} | {r['skipped']} | {r['blocked']} | {r['limits']} |" for r in rows]
    skipped = [f"- `{n}` — {v[1]}" for n, v in tests.items() if v[0] == "SKIPPED"]
    failed = [f"- `{n}` — {v[1]}" for n, v in tests.items() if v[0] == "FAIL"]
    md += ["", "## Échecs", "", *(failed or ["Aucun."]), "", "## Tests ignorés", "", *(skipped or ["Aucun."]), "", "## Statuts", "", "PASS : tous les tests associés exécutés et réussis. BLOCKED : environnement ou service absent. EXPERIMENTAL : testé partiellement. IMPLEMENTED : écrit, non testé."]
    (REP / "CERTIFICATION.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print(verdict, json.dumps(t))
    for r in rows:
        if r["status"] != "PASS":
            print(r["status"], r["id"], r["problem"])
    unused = [x for x in tests if x not in used]
    print(f"{len(unused)} tests hors registre")
    return 0 if not verdict.startswith("FAIL") else 1


if __name__ == "__main__":
    sys.exit(main())
