"""Headless entry point: python -m titan [--version|--self-test|--serve PORT]."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["--titan-sandbox"]:
        from .security.sandbox_runner import main as sandbox
        return sandbox(argv[1:])
    p = argparse.ArgumentParser(prog="titan", description="TITAN AI LAB")
    p.add_argument("--version", action="version", version=f"TITAN AI LAB {__version__}")
    p.add_argument("--home", type=Path, help="dossier de données")
    p.add_argument("--self-test", action="store_true", help="autodiagnostic réel ; code 1 si un contrôle échoue")
    p.add_argument("--output", type=Path, help="fichier JSON de résultat de l'autodiagnostic")
    p.add_argument("--serve", type=int, metavar="PORT", help="API locale sur 127.0.0.1")
    a = p.parse_args(argv)
    if a.self_test:
        return self_test(a.home, a.output)
    if a.serve:
        import uvicorn

        from .api import api_token, create_app
        from .kernel import Kernel
        k = Kernel(a.home, background=True)
        try:
            k.first_run()
            print(f"Jeton : {api_token(k)}", flush=True)
            uvicorn.run(create_app(k), host="127.0.0.1", port=a.serve, log_level="warning")
        finally:
            k.close()
        return 0
    p.print_help()
    return 2


def self_test(home: Path | None, output: Path | None) -> int:
    from .kernel import Kernel
    k = Kernel(home)
    try:
        k.first_run()
        res = k.diagnostics.run()
    finally:
        k.close()
    doc = {"version": __version__, "core": k.core.name, "results": res, "failed": sum(r["status"] == "FAIL" for r in res)}
    text = json.dumps(doc, ensure_ascii=False, indent=2)
    if output:
        output.write_text(text, encoding="utf-8")
    if sys.stdout is not None:
        print(json.dumps(doc, ensure_ascii=True, indent=2))
    return 1 if doc["failed"] else 0


if __name__ == "__main__":
    sys.exit(main())
