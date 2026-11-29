import math

COMMON = {"password", "123456", "12345678", "azerty", "qwerty", "motdepasse", "admin", "welcome", "letmein", "iloveyou"}


def run(p):
    s = p["password"]
    if not s:
        raise ValueError("vide")
    pool = 26 * any(c.islower() for c in s) + 26 * any(c.isupper() for c in s) + 10 * any(c.isdigit() for c in s) + 33 * any(not c.isalnum() for c in s)
    bits = 0.0 if s.lower() in COMMON else len(s) * math.log2(max(pool, 2)) * (len(set(s)) / len(s)) ** 0.5
    level = "très faible" if bits < 28 else "faible" if bits < 45 else "moyen" if bits < 65 else "fort"
    return {"bits": round(bits, 1), "level": level, "length": len(s)}
