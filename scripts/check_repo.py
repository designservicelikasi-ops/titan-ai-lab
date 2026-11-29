"""Repository checks: expected structure, no secret and no private file in the tree or (with --history) in any commit."""
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "intelligence-python"))
from titan.security.scan import find_secrets  # noqa: E402

REQUIRED = ["README.md", "LICENSE", ".gitignore", ".env.example", "pyproject.toml", "CHANGELOG.md", "core-rust/Cargo.toml", "core-rust/Cargo.lock", "docs/SECURITY.md", "docs/ISSUES.md", "docs/INSTALL.md", "docs/USER_GUIDE.md",
            "docs/ARCHITECTURE.md", ".github/workflows/ci.yml", "installer/titan.spec", "installer/titan.iss"]
FORBIDDEN = re.compile(r"(?:^|/)(?:\.env|secret\.key|secrets\.enc|id_rsa|cookies[^/]*\.json)$|\.(?:pem|p12|pfx|db|sqlite|dump)$")
# Deliberately fake values used by the scanner's own tests.
TEST_FILES = {"tests/test_foundation.py", "tests/test_intelligence.py", "tests/test_engines.py"}


def git(*a: str) -> str:
    return subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", check=True).stdout


def main() -> int:
    problems = [f"fichier attendu absent : {f}" for f in REQUIRED if not (ROOT / f).is_file()]
    for f in git("ls-files").splitlines():
        if FORBIDDEN.search(f):
            problems.append(f"fichier interdit suivi par Git : {f}")
        p = ROOT / f
        if f in TEST_FILES or not p.is_file() or p.suffix in {".png", ".ico", ".lock"}:
            continue
        problems += [f"secret possible ({s['type']}) : {f}:{s['line']}" for s in find_secrets(p.read_text(encoding="utf-8", errors="ignore"))]
    if "--history" in sys.argv:
        for line in git("log", "--all", "--name-only", "--format=").splitlines():
            if line and FORBIDDEN.search(line):
                problems.append(f"fichier interdit dans l'historique : {line}")
        current = ""
        for line in git("log", "--all", "-p", "--format=commit %H", "--", ".", *[f":!{t}" for t in TEST_FILES]).splitlines():
            if line.startswith("commit "):
                current = line[7:17]
            elif line.startswith("+") and len(line) < 5000:
                problems += [f"secret possible dans l'historique ({s['type']}) : {current}" for s in find_secrets(line[1:])]
    for p in dict.fromkeys(problems):
        print("ERREUR", p)
    print("OK" if not problems else f"{len(problems)} problème(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
