import re

PATTERNS = {"openrouter": r"sk-or-v1-[0-9a-f]{32,}", "github": r"gh[pousr]_[A-Za-z0-9]{36,}", "aws": r"AKIA[0-9A-Z]{16}", "google": r"AIza[0-9A-Za-z_-]{35}", "private_key": r"-----BEGIN [A-Z ]*PRIVATE KEY-----", "password": r"(?i)\b(?:password|passwd|mot de passe)\s*[=:]\s*\S{6,}"}


def run(p):
    found = []
    for n, line in enumerate(p["text"].splitlines(), 1):
        for kind, pat in PATTERNS.items():
            for m in re.finditer(pat, line):
                found.append({"type": kind, "line": n, "masked": m.group(0)[:4] + "..."})
    return {"count": len(found), "secrets": found}
