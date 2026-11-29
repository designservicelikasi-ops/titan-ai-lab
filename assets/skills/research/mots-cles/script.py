import re
from collections import Counter

STOP = set("le la les un une des de du et en à a au aux ce cette ces que qui quoi dans par pour sur avec sans est sont été être plus pas ne se sa son ses leur leurs il elle ils elles on nous vous je tu mais ou où donc car si comme the of and to in is are was were be for on with as by at an it its this that from or not have has had their they we you i".split())


def run(p):
    words = [w for w in re.findall(r"[^\W\d_]{3,}", p["text"].lower()) if w not in STOP]
    return {"total_words": len(words), "keywords": [{"word": w, "count": c} for w, c in sorted(Counter(words).items(), key=lambda x: (-x[1], x[0]))[: p.get("limit", 10)]]}
