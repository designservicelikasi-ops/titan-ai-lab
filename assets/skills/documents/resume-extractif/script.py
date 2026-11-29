import re
from collections import Counter

STOP = set("le la les un une des de du et en à au aux ce cette ces que qui dans par pour sur avec est sont plus pas ne se sa son ses il elle on nous vous je the of and to in is are for on with as by at it this that from".split())


def run(p):
    text = re.sub(r"\s+", " ", p["text"]).strip()
    sents = [s for s in re.split(r"(?<=[.!?])\s+", text) if s]
    words = lambda s: [w for w in re.findall(r"[^\W\d_]{3,}", s.lower()) if w not in STOP]
    freq = Counter(w for s in sents for w in words(s))
    n = max(1, int(p.get("sentences", 3)))
    scored = []
    for i, s in enumerate(sents):
        ws = words(s)
        scored.append((sum(freq[w] for w in ws) / (len(ws) ** 0.6) if ws else 0, i))
    keep = sorted(i for _, i in sorted(scored, key=lambda x: (-x[0], x[1]))[:n])
    return {"summary": " ".join(sents[i] for i in keep), "kept": len(keep), "original_sentences": len(sents)}
