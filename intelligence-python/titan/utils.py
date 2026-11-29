"""Small shared helpers: time, ids, text."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
import uuid
from datetime import UTC, datetime
from typing import Any

STOPWORDS = set(
    """a an and are as at be by for from has have in is it its of on or that the this to was were will with you your
    au aux avec ce ces cet cette dans de des du elle en et est il ils je la le les leur leurs lui ma mais me mes moi
    mon ne nos notre nous on ou où par pas pour qu que qui sa se ses si son sont sur ta te tes toi ton tu un une vos
    votre vous d l s c j n m t y how what which can do does i me my we please merci svp fais fait faire peux veux
    donne moi quel quelle quels quelles est-ce""".split()
)


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)


def loads(text: str | None, default: Any = None) -> Any:
    if not text:
        return default
    try:
        return json.loads(text)
    except ValueError:
        return default


def fold(text: str) -> str:
    """Lowercase and strip accents."""
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(c for c in nfkd if not unicodedata.combining(c)).lower()


_STOP = {fold(w) for w in STOPWORDS}


def stem(word: str) -> str:
    """Very light French/English stemmer: good enough to match singular/plural and simple verb forms."""
    for suf in ("issements", "issement", "ations", "ation", "ements", "ement", "ments", "ment", "ions", "ion", "eurs",
                "eur", "euses", "euse", "ings", "ing", "ees", "ee", "er", "ez", "es", "ed", "e", "s", "x"):
        if word.endswith(suf) and len(word) - len(suf) >= 4:
            return word[: -len(suf)]
    return word


def tokens(text: str) -> list[str]:
    return [stem(w) for w in re.findall(r"[a-z0-9_+#]+", fold(text)) if w not in _STOP and (len(w) > 1 or w.isdigit())]


def fts_query(text: str, limit: int = 16) -> str:
    """Turn arbitrary user text into a safe FTS5 prefix query."""
    words = []
    for w in re.findall(r"\w+", fold(text)):
        if w in _STOP or len(w) < 2:
            continue
        s = stem(w)
        if s not in words:
            words.append(s)
    return " OR ".join(f'"{w}"*' for w in words[:limit])


def slugify(text: str, default: str = "item") -> str:
    s = re.sub(r"[^a-z0-9]+", "-", fold(text)).strip("-")
    return s[:60].strip("-") or default
