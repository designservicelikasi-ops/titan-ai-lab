"""Daily, weekly, monthly, yearly, per-agent, per-mission and per-project reports, from stored data only."""

from __future__ import annotations

import html
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

from ..agents import AgentManager
from ..database import Database
from ..openrouter import OpenRouter
from ..utils import dumps, loads, new_id, now, slugify

PERIODS = {"daily": ("Rapport quotidien", 1), "weekly": ("Rapport hebdomadaire", 7), "monthly": ("Rapport mensuel", 30), "yearly": ("Rapport annuel", 365)}


class ReportEngine:
    def __init__(self, db: Database, agents: AgentManager, api: OpenRouter, folder: Path) -> None:
        self.db, self.agents, self.api, self.folder = db, agents, api, folder

    def _save(self, kind: str, title: str, lines: list[str], data: dict, start: str | None = None, end: str | None = None) -> str:
        rid = new_id("rep")
        self.db.insert("report", {"id": rid, "kind": kind, "title": title, "period_start": start, "period_end": end, "markdown": "\n".join([f"# {title}", "", f"_Généré le {now()}_", "", *lines]), "data": dumps(data), "created_at": now()})
        return rid

    def period(self, kind: str, end: datetime | None = None) -> str:
        if kind not in PERIODS:
            raise ValueError("période inconnue")
        title, days = PERIODS[kind]
        e = (end or datetime.now(UTC)).isoformat(timespec="milliseconds")
        s = ((end or datetime.now(UTC)) - timedelta(days=days)).isoformat(timespec="milliseconds")
        missions = self.db.query("SELECT * FROM mission WHERE created_at BETWEEN :s AND :e ORDER BY created_at", s=s, e=e)
        api = self.db.one("SELECT COUNT(*) AS n, COALESCE(SUM(status='OK'),0) AS ok, COALESCE(SUM(status='ERROR'),0) AS err, COALESCE(SUM(cached),0) AS cached, COALESCE(SUM(cost),0) AS cost, COALESCE(SUM(prompt_tokens+completion_tokens),0) AS tokens FROM api_call WHERE ts BETWEEN :s AND :e", s=s, e=e) or {}
        lines = ["## Missions", ""] + ([f"- **{m['status']}** — {m['objective'][:140]} ({m['calls_used']} appels)" for m in missions] or ["- Aucune mission sur la période."])
        errors = [m for m in missions if m["status"] == "FAILED"]
        lines += ["", "## Erreurs", ""] + ([f"- {m['objective'][:100]} → {m['error']}" for m in errors] or ["- Aucune."])
        lines += ["", "## Agents", "", "| Agent | Tâches | Réussites | Sans API | Compétences validées | Connaissances vérifiées |", "|---|---|---|---|---|---|"]
        learned, agents, recs = [], {}, []
        for a in self.agents.list():
            b = self.agents.brain(a["id"])
            r = b.db.one("SELECT COUNT(*) AS n, COALESCE(SUM(outcome='SUCCESS'),0) AS ok, COALESCE(SUM(api_calls_avoided),0) AS av FROM experience WHERE created_at BETWEEN :s AND :e", s=s, e=e) or {}
            st = b.stats()
            agents[a["id"]] = r
            lines.append(f"| {a['name']} | {r['n']} | {r['ok']} | {r['av']} | {st['skills_validated']} | {st['knowledge_verified']} |")
            learned += [f"- {a['name']} : compétence « {x['name']} » ({x['status']})" for x in b.db.query("SELECT name,status FROM skill WHERE created_at BETWEEN :s AND :e AND origin_agent<>'titan-seed'", s=s, e=e)]
            learned += [f"- {a['name']} : {x['n']} connaissance(s) {x['status']}" for x in b.db.query("SELECT status, COUNT(*) AS n FROM knowledge WHERE created_at BETWEEN :s AND :e GROUP BY status", s=s, e=e)]
            if st["skills_disabled"]:
                recs.append(f"- Revoir {st['skills_disabled']} compétence(s) désactivée(s) de {a['name']}.")
            if st["knowledge"] - st["knowledge_verified"] >= 10:
                recs.append(f"- Vérifier les connaissances de {a['name']} ({st['knowledge'] - st['knowledge_verified']} non vérifiées).")
        lines += ["", "## Apprentissages", ""] + (learned or ["- Aucun sur la période."])
        lines += ["", "## Consommation API", "", f"- Appels : {api['n'] - api['cached']} ({api['ok']} réussis, {api['err']} en erreur), cache : {api['cached']}", f"- Jetons : {api['tokens']} — coût : {api['cost']:.4f} $"]
        if errors:
            recs.append(f"- Analyser {len(errors)} mission(s) en échec.")
        lines += ["", "## Recommandations", ""] + (recs or ["- Aucune."])
        return self._save(kind, f"{title} — {e[:10]}", lines, {"missions": len(missions), "failed": len(errors), "api": api, "agents": agents}, s, e)

    def agent(self, agent_id: str) -> str:
        a, b = self.agents.get(agent_id), self.agents.brain(agent_id)
        st = b.stats()
        lines = ["## État du cerveau", ""] + [f"- {k} : {v if v is not None else 'non mesuré'}" for k, v in st.items() if k != "agent_id"]
        lines += ["", "## Compétences", ""] + ([f"- {s['name']} v{s['version']} — {s['status']} ({s['tests_passed']}/{s['tests_total']} tests, {s['uses']} utilisations)" for s in b.skills()] or ["- Aucune."])
        lines += ["", "## Dernières expériences", ""] + ([f"- {x['outcome']} ({x['mode']}) {x['task'][:120]}" for x in b.db.query("SELECT * FROM experience ORDER BY created_at DESC, rowid DESC LIMIT 15")] or ["- Aucune."])
        return self._save("agent", f"Rapport agent — {a['name']}", lines, st)

    def mission(self, mission_id: str) -> str:
        m = self.db.one("SELECT * FROM mission WHERE id=:i", i=mission_id)
        if not m:
            raise KeyError(mission_id)
        body = (loads(m["result"], {}) or {}).get("report") or f"Mission {m['status']} — aucun résultat final. {m['error'] or ''}"
        logs = self.db.query("SELECT * FROM mission_log WHERE mission_id=:i ORDER BY id", i=mission_id)
        return self._save("mission", f"Rapport mission — {m['objective'][:80]}", [body, "", "## Journal", ""] + [f"- {x['ts'][11:19]} **{x['phase']}** {x['message']}" for x in logs], {"status": m["status"]})

    def project(self, project_id: str) -> str:
        p = self.db.one("SELECT * FROM dev_project WHERE id=:i", i=project_id)
        if not p:
            raise KeyError(project_id)
        hist = loads(p["history"], [])
        return self._save("project", f"Rapport projet — {p['name']}", [f"- Objectif : {p['goal']}", f"- Statut : {p['status']}", f"- Emplacement : `{p['path']}`", "", "## Cycle", ""] + [f"- {h['phase']} {dumps({k: v for k, v in h.items() if k not in ('phase', 'ts')})[:400]}" for h in hist], {"status": p["status"]})

    def list(self, limit: int = 100) -> list[dict]:
        return self.db.query("SELECT id,kind,title,created_at FROM report ORDER BY created_at DESC LIMIT :n", n=limit)

    def get(self, rid: str) -> dict:
        r = self.db.one("SELECT * FROM report WHERE id=:i", i=rid)
        if not r:
            raise KeyError(rid)
        return r

    def export(self, rid: str, fmt: str = "md", dest: Path | None = None) -> Path:
        r = self.get(rid)
        if fmt not in ("md", "html", "json"):
            raise ValueError("format : md, html ou json")
        path = dest or self.folder / f"{slugify(r['title'])}-{rid[-6:]}.{fmt}"
        text: str = {"md": lambda: r["markdown"], "html": lambda: to_html(r["title"], r["markdown"]), "json": lambda: dumps(r | {"data": loads(r["data"])})}[fmt]()
        path.write_text(text, encoding="utf-8")
        return path

    def delete(self, rid: str) -> None:
        self.db.execute("DELETE FROM report WHERE id=:i", i=rid)


def to_html(title: str, md: str) -> str:
    """Minimal, escaping Markdown renderer for exported reports."""
    out: list[str] = []
    state = ""

    def close() -> None:
        nonlocal state
        if state:
            out.append({"ul": "</ul>", "table": "</table>"}[state])
            state = ""

    def inline(s: str) -> str:
        s = html.escape(s)
        s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
        s = re.sub(r"`(.+?)`", r"<code>\1</code>", s)
        return re.sub(r"(?<!\w)_(.+?)_(?!\w)", r"<em>\1</em>", s)

    for line in md.splitlines():
        if line.startswith("- "):
            if state != "ul":
                close()
                out.append("<ul>")
                state = "ul"
            out.append(f"<li>{inline(line[2:])}</li>")
        elif line.startswith("|"):
            cells = [c.strip() for c in line.strip("|").split("|")]
            if all(re.fullmatch(r":?-+:?", c) for c in cells):
                continue
            tag = "td" if state == "table" else "th"
            if state != "table":
                close()
                out.append("<table>")
                state = "table"
            out.append("<tr>" + "".join(f"<{tag}>{inline(c)}</{tag}>" for c in cells) + "</tr>")
        else:
            close()
            h = re.match(r"(#{1,4}) (.*)", line)
            if h:
                out.append(f"<h{len(h[1])}>{inline(h[2])}</h{len(h[1])}>")
            elif line.startswith("> "):
                out.append(f"<blockquote>{inline(line[2:])}</blockquote>")
            elif line.strip():
                out.append(f"<p>{inline(line)}</p>")
    close()
    css = "body{font:16px/1.55 system-ui,sans-serif;max-width:860px;margin:40px auto;padding:0 20px;color:#171D26}table{border-collapse:collapse;width:100%}td,th{border:1px solid #ccd3da;padding:6px 10px;text-align:left}h1{color:#163A5F}"
    return f"<!doctype html><html lang='fr'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width'><title>{html.escape(title)}</title><style>{css}</style></head><body>{''.join(out)}</body></html>"
