# PyInstaller specification (Windows, Linux, macOS). Build: pyinstaller installer/titan.spec --noconfirm
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_submodules

root = Path(SPECPATH).parent
core = root / "core-rust" / "target" / "release" / ("titan-core.exe" if sys.platform == "win32" else "titan-core")
if not core.exists():
    raise SystemExit(f"Build the Rust core first: {core}")
datas = [(str(root / "assets" / "skills"), "assets/skills"), (str(root / "assets" / "icon.png"), "assets"), (str(root / "LICENSE"), ".")]
binaries = [(str(core), ".")]
# The sandbox runs skills inside this very executable: keep the standard modules skills may import.
hidden = ["unittest", "csv", "statistics", "decimal", "fractions", "html.parser", "tomllib", "xml.etree.ElementTree", "sqlite3", "difflib", "textwrap", "calendar", "heapq", "bisect", "itertools", "functools", "string", "colorsys", "zoneinfo", "uuid", "hashlib", "base64", "secrets"]
hidden += collect_submodules("titan") + collect_submodules("titan_desktop") + ["uvicorn.lifespan.on", "uvicorn.loops.asyncio", "uvicorn.protocols.http.h11_impl", "uvicorn.protocols.websockets.websockets_impl"]
for pkg in ("docx", "pptx", "playwright", "vosk"):
    try:
        d, b, h = collect_all(pkg)
    except Exception:
        continue
    datas += d
    binaries += b
    hidden += h
a = Analysis([str(root / "installer" / "entry.py")], pathex=[str(root / "intelligence-python"), str(root / "desktop")], binaries=binaries, datas=datas, hiddenimports=hidden,
             excludes=["tkinter", "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.Qt3DCore", "PySide6.QtQuick3D", "PySide6.QtPdf", "pytest", "numpy", "matplotlib", "IPython", "pgserver"], noarchive=False)
# Qt QML and WebEngine payloads are not used by this application.
drop = ("Qt6WebEngine", "QtWebEngine", "Qt6Quick3D", "QtQuick3D", "Qt6Designer", "QtDesigner", "Qt63D", "Qt3D")
a.binaries = [x for x in a.binaries if not any(d in x[0] for d in drop)]
a.datas = [x for x in a.datas if not any(d in x[0] for d in drop)]
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="TITAN-AI-LAB", console=False, icon=str(root / "assets" / "icon.ico") if sys.platform == "win32" else None, upx=False)
# A console twin for the sandbox: reliable standard streams on Windows, where a windowed program may have none.
b = Analysis([str(root / "installer" / "sandbox_entry.py")], pathex=[str(root / "intelligence-python")], hiddenimports=[h for h in hidden if not h.startswith(("titan", "uvicorn", "docx", "pptx", "playwright", "vosk"))], noarchive=False)
sandbox = EXE(PYZ(b.pure), b.scripts, [], exclude_binaries=True, name="titan-sandbox", console=True, upx=False)
coll = COLLECT(exe, sandbox, a.binaries, a.datas, b.binaries, b.datas, strip=False, upx=False, name="TITAN-AI-LAB")
