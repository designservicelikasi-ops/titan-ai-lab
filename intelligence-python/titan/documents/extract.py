"""Text extraction. Files are only read: nothing found inside is ever executed."""

from __future__ import annotations

import zipfile
from pathlib import Path, PurePosixPath

from bs4 import BeautifulSoup

PLAIN = {"txt", "csv", "json", "py", "rs", "css", "js", "md", "toml", "yaml", "yml", "log", "xml", "ts", "sql"}
SUPPORTED = PLAIN | {"pdf", "docx", "xlsx", "pptx", "html", "htm", "zip"}
MAX_FILE = 60_000_000
MAX_TEXT = 400_000
MAX_UNZIPPED = 300_000_000
MAX_RATIO = 200


class ExtractError(ValueError):
    pass


def check_zip(path: Path) -> zipfile.ZipFile:
    """Office files are archives too: bombs are refused before anything is decompressed."""
    try:
        z = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as e:
        raise ExtractError("archive illisible") from e
    total = 0
    for i in z.infolist():
        total += i.file_size
        if total > MAX_UNZIPPED or (i.file_size > 1_000_000 and i.file_size > MAX_RATIO * max(1, i.compress_size)):
            z.close()
            raise ExtractError("archive suspecte : taux de compression anormal (bombe de décompression ?)")
    return z


def _pdf(p: Path) -> str:
    from pypdf import PdfReader
    r = PdfReader(p)
    if r.is_encrypted and not r.decrypt(""):
        raise ExtractError("PDF protégé par mot de passe")
    out, size = [], 0
    for page in r.pages:
        t = page.extract_text() or ""
        out.append(t)
        size += len(t)
        if size > MAX_TEXT:
            break
    return "\n".join(out)


def _docx(p: Path) -> str:
    from docx import Document
    check_zip(p).close()
    d = Document(str(p))
    rows = [" | ".join(c.text for c in r.cells) for t in d.tables for r in t.rows]
    return "\n".join([x.text for x in d.paragraphs] + rows)


def _xlsx(p: Path) -> str:
    from openpyxl import load_workbook
    check_zip(p).close()
    wb = load_workbook(p, read_only=True, data_only=True)
    try:
        out, size = [], 0
        for ws in wb.worksheets:
            out.append(f"# {ws.title}")
            for row in ws.iter_rows(values_only=True):
                if any(v is not None for v in row):
                    line = " | ".join("" if v is None else str(v) for v in row)
                    out.append(line)
                    size += len(line)
                    if size > MAX_TEXT:
                        return "\n".join(out)
        return "\n".join(out)
    finally:
        wb.close()


def _pptx(p: Path) -> str:
    from pptx import Presentation
    check_zip(p).close()
    out = []
    for n, s in enumerate(Presentation(str(p)).slides, 1):
        out.append(f"# Diapositive {n}")
        for sh in s.shapes:
            if sh.has_text_frame:
                out.append(sh.text_frame.text)
            if getattr(sh, "has_table", False) and sh.has_table:
                out += [" | ".join(c.text for c in r.cells) for r in sh.table.rows]
    return "\n".join(out)


def archive_report(p: Path) -> dict:
    """Inventory of an archive, without extracting it."""
    with check_zip(p) as z:
        items = [i for i in z.infolist() if not i.is_dir()]
        risky = [i.filename for i in items if PurePosixPath(i.filename).suffix.lower() in {".exe", ".bat", ".cmd", ".ps1", ".vbs", ".js", ".scr", ".msi", ".dll", ".sh", ".jar", ".lnk"}]
        unsafe = [i.filename for i in items if i.filename.startswith(("/", "\\")) or ".." in PurePosixPath(i.filename.replace("\\", "/")).parts or (len(i.filename) > 1 and i.filename[1] == ":")]
        return {"files": len(items), "size": sum(i.file_size for i in items), "names": [i.filename for i in items[:500]], "executables": risky, "unsafe_paths": unsafe, "encrypted": any(i.flag_bits & 1 for i in items)}


def extract(path: str | Path) -> str:
    p = Path(path)
    kind = p.suffix.lower().lstrip(".")
    if kind not in SUPPORTED:
        raise ExtractError(f"format non pris en charge : .{kind}")
    if p.stat().st_size > MAX_FILE:
        raise ExtractError("fichier trop volumineux")
    try:
        if kind in PLAIN:
            raw = p.read_bytes()[: MAX_TEXT * 2]
            try:
                text = raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                text = raw.decode("utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "cp1252", "replace")
        elif kind in ("html", "htm"):
            soup = BeautifulSoup(p.read_bytes()[: MAX_TEXT * 4], "html.parser")
            for t in soup(["script", "style"]):
                t.decompose()
            text = soup.get_text("\n", strip=True)
        elif kind == "zip":
            r = archive_report(p)
            text = "\n".join([f"Archive : {r['files']} fichiers", *r["names"]])
        else:
            text = {"pdf": _pdf, "docx": _docx, "xlsx": _xlsx, "pptx": _pptx}[kind](p)
    except ExtractError:
        raise
    except Exception as e:  # parsers raise many different types on malformed files
        raise ExtractError(f"fichier illisible ({type(e).__name__})") from e
    return text.replace("\x00", "")[:MAX_TEXT]
