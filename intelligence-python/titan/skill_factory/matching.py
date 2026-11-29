"""Match a request to a skill and read its parameters, without any model call."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from ..utils import fold, tokens

_NUM = re.compile(r"(?<![\w.,])[-+]?\d{1,3}(?:[   ]\d{3})+(?:[.,]\d+)?(?![\w])|(?<![\w.,])[-+]?\d+(?:[.,]\d+)?(?![\d])")
_QUOTED = re.compile(r'"([^"]+)"|«\s*([^»]+?)\s*»|“([^”]+)”|`([^`]+)`|(?<!\w)\'([^\']+)\'(?!\w)')
_LIST = re.compile(r"\[([^\]]*)\]")
_PATH = re.compile(r"(?:[A-Za-z]:\\[^\s\"']+|~?/[^\s\"']+)")


@dataclass
class Match:
    skill: dict[str, Any]
    manifest: dict[str, Any]
    score: float
    params: dict[str, Any]
    missing: list[str] = field(default_factory=list)
    how: str = ""


def to_number(s: str) -> float | int:
    s = re.sub(r"[   ]", "", s).replace(",", ".")
    f = float(s)
    return int(f) if f.is_integer() and "." not in s else f


def quoted(text: str) -> list[str]:
    return [next(g for g in m.groups() if g) for m in _QUOTED.finditer(text)]


def _strip_values(text: str) -> str:
    return _NUM.sub(" ", _PATH.sub(" ", _LIST.sub(" ", _QUOTED.sub(" ", text.split(":\n", 1)[0]))))


def _coerce(value: str, kind: str) -> Any:
    if kind in ("number", "integer"):
        n = to_number(value)
        if kind == "integer":
            if int(n) != n:
                raise ValueError("not an integer")
            n = int(n)
        return n
    if kind == "list_number":
        # Inside an explicit list the comma separates values; decimals then use a dot.
        parts = re.split(r"\s*;\s*|\s*,\s+|\s+et\s+|\s+and\s+|,(?=\S)|\s+", value.strip())
        return [to_number(p) for p in parts if p]
    if kind == "list_string":
        return [p.strip().strip("\"'") for p in re.split(r"[;,\n]", value) if p.strip()]
    return value.strip()


def _by_pattern(request: str, spec: dict) -> Any:
    for pat in spec.get("patterns", []):
        try:
            m = re.search(pat, request, re.IGNORECASE | re.DOTALL)
        except re.error:
            continue
        if m:
            return _coerce(m.group(1) if m.groups() else m.group(0), spec.get("type", "string"))
    return None


def _template(example: dict, params_spec: dict) -> re.Pattern | None:
    """Learn a template from an example request by replacing its parameter values with captures."""
    req = fold(example.get("request", ""))
    spans = []
    for name, value in example.get("params", {}).items():
        if isinstance(value, (list, dict)) or name not in params_spec:
            return None
        v = fold(str(value))
        pos = req.find(v)
        if not v or pos < 0:
            return None
        spans.append((pos, pos + len(v), name))
    spans.sort()
    if any(a[1] > b[0] for a, b in zip(spans, spans[1:], strict=False)):
        return None
    out, last = "", 0
    for start, end, name in spans:
        group = r"[-+]?\d+(?:[.,]\d+)?" if params_spec[name].get("type") in ("number", "integer") else r".+?"
        out += re.sub(r"(?:\\ |\s)+", r"\\s+", re.escape(req[last:start])) + f"(?P<{name}>{group})"
        last = end
    out += re.sub(r"(?:\\ |\s)+", r"\\s+", re.escape(req[last:].rstrip(" .?!")))
    try:
        return re.compile(rf"^\s*{out}\s*[.?!]*\s*$")
    except re.error:
        return None


def extract_params(request: str, manifest: dict) -> tuple[dict[str, Any], list[str], bool]:
    """Returns (params, missing required names, exact template match)."""
    spec = manifest.get("params", {})
    for ex in manifest.get("examples", []):
        tpl = _template(ex, spec)
        m = tpl.match(fold(request)) if tpl else None
        if m:
            raw = {}
            try:
                for n, v in m.groupdict().items():
                    raw[n] = _coerce(v, spec[n].get("type", "string"))
                    if isinstance(raw[n], str):  # keep the original casing
                        i = fold(request).find(v)
                        if len(fold(request)) == len(request) and i >= 0:
                            raw[n] = request[i:i + len(v)]
            except ValueError:
                continue
            for n, s in spec.items():
                if n not in raw and "default" in s:
                    raw[n] = s["default"]
            if all(n in raw for n, s in spec.items() if s.get("required", True)):
                return raw, [], True
    params: dict[str, Any] = {}
    for name, s in spec.items():
        try:
            v = _by_pattern(request, s)
        except ValueError:
            v = None
        if v is not None:
            params[name] = v
    stripped = _QUOTED.sub(" ", request)
    lists = _LIST.findall(stripped)
    numbers = [to_number(x) for x in _NUM.findall(_LIST.sub(" ", _PATH.sub(" ", stripped)))]
    strings = quoted(request)
    paths = _PATH.findall(stripped)
    block = request.split(":\n", 1)[1].strip() if ":\n" in request else (request.split(" : ", 1)[1].strip() if " : " in request else "")
    used = [v for n, v in params.items() if spec[n].get("type") in ("number", "integer")]
    for v in used:
        if v in numbers:
            numbers.remove(v)
    wanting_numbers = [n for n, s in spec.items() if n not in params and s.get("type") in ("number", "integer") and s.get("required", True)]
    # Several unlabelled numbers for several parameters would be a guess: refuse it.
    positional = len(wanting_numbers) == 1 and len(numbers) == 1 or manifest.get("positional_numbers") and len(numbers) == len(wanting_numbers)
    for name, s in spec.items():
        if name in params:
            continue
        kind = s.get("type", "string")
        try:
            if kind in ("number", "integer") and positional and numbers and name in wanting_numbers:
                params[name] = _coerce(str(numbers.pop(0)), kind)
            elif kind == "list_number":
                if lists:
                    params[name] = _coerce(lists.pop(0), kind)
                elif block and _NUM.search(block):
                    params[name] = [to_number(x) for x in _NUM.findall(block)]
                elif not wanting_numbers and len(numbers) > 1:
                    params[name], numbers = numbers, []
            elif kind == "list_string" and (lists or block):
                params[name] = _coerce(lists.pop(0) if lists else block, kind)
            elif kind == "path" and (paths or strings):
                params[name] = paths.pop(0) if paths else strings.pop(0)
            elif kind in ("string", "text"):
                if kind == "text" and block:
                    params[name], block = block, ""
                elif strings:
                    params[name] = strings.pop(0)
        except ValueError:
            pass
        if name not in params and "default" in s:
            params[name] = s["default"]
    missing = [n for n, s in spec.items() if n not in params and s.get("required", True)]
    return params, missing, False


def score(request: str, skill: dict, manifest: dict) -> float:
    req = set(tokens(_strip_values(request)))
    if not req:
        return 0.0
    triggers = [set(tokens(t)) for t in manifest.get("triggers", [])]
    trig = max((len(t & req) / len(t) for t in triggers if t), default=0.0)
    vocab = set().union(*triggers, set(tokens(manifest.get("name", ""))), set(tokens(manifest.get("description", ""))),
                        *(set(tokens(e.get("request", ""))) for e in manifest.get("examples", [])))
    cover = len(req & vocab) / len(req)
    return round(0.6 * trig + 0.4 * cover, 4)


def best_match(request: str, candidates: list[tuple[dict, dict]]) -> Match | None:
    best: Match | None = None
    for skill, manifest in candidates:
        params, missing, exact = extract_params(request, manifest)
        s = 1.0 if exact else score(request, skill, manifest)
        m = Match(skill, manifest, s, params, missing, "modèle appris" if exact else "déclencheurs")
        if best is None or (m.score, -len(m.missing)) > (best.score, -len(best.missing)):
            best = m
    return best
