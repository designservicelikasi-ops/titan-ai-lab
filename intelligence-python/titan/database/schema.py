"""Versioned schemas. Never edit a released migration: append a new one."""

from __future__ import annotations


def _fts(table: str, columns: str) -> list[str]:
    """External-content FTS5 index kept in sync by triggers."""
    cols = [c.strip() for c in columns.split(",")]
    new = ",".join(f"new.{c}" for c in cols)
    old = ",".join(f"old.{c}" for c in cols)
    return [
        f"CREATE VIRTUAL TABLE {table}_fts USING fts5({columns}, content='{table}', content_rowid='rowid', tokenize='unicode61 remove_diacritics 2')",
        f"CREATE TRIGGER {table}_ai AFTER INSERT ON {table} BEGIN INSERT INTO {table}_fts(rowid,{columns}) VALUES(new.rowid,{new}); END",
        f"CREATE TRIGGER {table}_ad AFTER DELETE ON {table} BEGIN INSERT INTO {table}_fts({table}_fts,rowid,{columns}) VALUES('delete',old.rowid,{old}); END",
        f"CREATE TRIGGER {table}_au AFTER UPDATE ON {table} BEGIN INSERT INTO {table}_fts({table}_fts,rowid,{columns}) VALUES('delete',old.rowid,{old}); INSERT INTO {table}_fts(rowid,{columns}) VALUES(new.rowid,{new}); END",
    ]


BRAIN_MIGRATIONS = [
    (1, "four compartments", [
        """CREATE TABLE knowledge(id TEXT PRIMARY KEY, title TEXT NOT NULL, content TEXT NOT NULL, domain TEXT NOT NULL DEFAULT 'general',
           status TEXT NOT NULL DEFAULT 'UNVERIFIED' CHECK(status IN ('UNVERIFIED','VERIFIED','DISPUTED','OBSOLETE')),
           confidence REAL NOT NULL DEFAULT 0.3, source TEXT NOT NULL, origin_agent TEXT NOT NULL, content_hash TEXT NOT NULL UNIQUE,
           verified_by TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, expires_at TEXT)""",
        "CREATE INDEX knowledge_domain ON knowledge(domain,status)",
        """CREATE TABLE knowledge_links(src TEXT NOT NULL REFERENCES knowledge(id) ON DELETE CASCADE,
           dst TEXT NOT NULL REFERENCES knowledge(id) ON DELETE CASCADE, relation TEXT NOT NULL, PRIMARY KEY(src,dst,relation))""",
        *_fts("knowledge", "title,content"),
        """CREATE TABLE experience(id TEXT PRIMARY KEY, task TEXT NOT NULL, domain TEXT NOT NULL, mode TEXT NOT NULL,
           outcome TEXT NOT NULL CHECK(outcome IN ('SUCCESS','FAILURE','CANCELLED')), error TEXT, solution TEXT, decision TEXT,
           duration_ms INTEGER NOT NULL DEFAULT 0, api_calls INTEGER NOT NULL DEFAULT 0, api_calls_avoided INTEGER NOT NULL DEFAULT 0,
           quality REAL, skill_id TEXT, mission_id TEXT, created_at TEXT NOT NULL)""",
        "CREATE INDEX experience_time ON experience(created_at)",
        *_fts("experience", "task,solution"),
        """CREATE TABLE skill(id TEXT PRIMARY KEY, name TEXT NOT NULL, category TEXT NOT NULL, description TEXT NOT NULL, triggers TEXT NOT NULL,
           version TEXT NOT NULL, path TEXT NOT NULL, checksum TEXT NOT NULL,
           status TEXT NOT NULL DEFAULT 'DISCOVERED' CHECK(status IN ('DISCOVERED','CREATED','TESTED','VALIDATED','DISABLED')),
           origin_agent TEXT NOT NULL, origin_skill TEXT, shared_by TEXT, uses INTEGER NOT NULL DEFAULT 0, successes INTEGER NOT NULL DEFAULT 0,
           failures INTEGER NOT NULL DEFAULT 0, tests_total INTEGER NOT NULL DEFAULT 0, tests_passed INTEGER NOT NULL DEFAULT 0,
           last_tested_at TEXT, disabled_reason TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)""",
        *_fts("skill", "name,description,triggers"),
        """CREATE TABLE strategy(id TEXT PRIMARY KEY, name TEXT NOT NULL, situation TEXT NOT NULL, method TEXT NOT NULL, domain TEXT NOT NULL,
           uses INTEGER NOT NULL DEFAULT 0, wins INTEGER NOT NULL DEFAULT 0, origin_agent TEXT NOT NULL, source TEXT NOT NULL,
           created_at TEXT NOT NULL, updated_at TEXT NOT NULL)""",
        *_fts("strategy", "name,situation,method"),
    ]),
]

MAIN_MIGRATIONS = [
    (1, "foundation", [
        "CREATE TABLE setting(key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TEXT NOT NULL)",
        """CREATE TABLE agent(id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE, role TEXT NOT NULL, personality TEXT NOT NULL, objectives TEXT NOT NULL,
           instructions TEXT NOT NULL, domains TEXT NOT NULL, tools TEXT NOT NULL, permissions TEXT NOT NULL, model TEXT NOT NULL DEFAULT '',
           enabled INTEGER NOT NULL DEFAULT 1, builtin INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL)""",
        "CREATE TABLE agent_message(id INTEGER PRIMARY KEY, agent_id TEXT NOT NULL REFERENCES agent(id) ON DELETE CASCADE, role TEXT NOT NULL, content TEXT NOT NULL, meta TEXT, created_at TEXT NOT NULL)",
        "CREATE TABLE activity(id INTEGER PRIMARY KEY, ts TEXT NOT NULL, level TEXT NOT NULL, source TEXT NOT NULL, message TEXT NOT NULL, data TEXT)",
        "CREATE INDEX activity_ts ON activity(ts)",
        """CREATE TABLE approval(id TEXT PRIMARY KEY, agent_id TEXT NOT NULL, permission TEXT NOT NULL, action TEXT NOT NULL, detail TEXT NOT NULL,
           fingerprint TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'PENDING', mission_id TEXT, created_at TEXT NOT NULL, decided_at TEXT)""",
        "CREATE INDEX approval_status ON approval(status,fingerprint)",
        """CREATE TABLE api_call(id INTEGER PRIMARY KEY, ts TEXT NOT NULL, agent_id TEXT NOT NULL, mission_id TEXT, model TEXT NOT NULL, reason TEXT NOT NULL,
           status TEXT NOT NULL, prompt_tokens INTEGER NOT NULL DEFAULT 0, completion_tokens INTEGER NOT NULL DEFAULT 0, cost REAL NOT NULL DEFAULT 0,
           latency_ms INTEGER NOT NULL DEFAULT 0, cached INTEGER NOT NULL DEFAULT 0, error TEXT)""",
        "CREATE INDEX api_call_ts ON api_call(ts)",
        "CREATE TABLE api_cache(key TEXT PRIMARY KEY, model TEXT NOT NULL, response TEXT NOT NULL, created_at TEXT NOT NULL)",
        "CREATE TABLE route_log(id INTEGER PRIMARY KEY, ts TEXT NOT NULL, agent_id TEXT NOT NULL, request TEXT NOT NULL, mode TEXT NOT NULL, trace TEXT NOT NULL)",
    ]),
    (2, "missions and arena", [
        """CREATE TABLE mission(id TEXT PRIMARY KEY, objective TEXT NOT NULL, status TEXT NOT NULL, phase TEXT NOT NULL, agent_id TEXT, priority INTEGER NOT NULL DEFAULT 3,
           permissions TEXT NOT NULL, budget_calls INTEGER NOT NULL DEFAULT 20, calls_used INTEGER NOT NULL DEFAULT 0, deadline TEXT, params TEXT NOT NULL DEFAULT '{}',
           result TEXT, error TEXT, location TEXT NOT NULL DEFAULT 'local', created_at TEXT NOT NULL, updated_at TEXT NOT NULL, finished_at TEXT)""",
        "CREATE INDEX mission_status ON mission(status,priority)",
        """CREATE TABLE subtask(id TEXT PRIMARY KEY, mission_id TEXT NOT NULL REFERENCES mission(id) ON DELETE CASCADE, position INTEGER NOT NULL, title TEXT NOT NULL,
           agent_id TEXT, status TEXT NOT NULL, mode TEXT, attempts INTEGER NOT NULL DEFAULT 0, result TEXT, evidence TEXT, error TEXT, updated_at TEXT NOT NULL)""",
        "CREATE TABLE mission_log(id INTEGER PRIMARY KEY, mission_id TEXT NOT NULL REFERENCES mission(id) ON DELETE CASCADE, ts TEXT NOT NULL, phase TEXT NOT NULL, message TEXT NOT NULL, data TEXT)",
        "CREATE TABLE arena(id TEXT PRIMARY KEY, objective TEXT NOT NULL, status TEXT NOT NULL, agents TEXT NOT NULL, winner TEXT, result TEXT, created_at TEXT NOT NULL)",
        "CREATE TABLE dev_project(id TEXT PRIMARY KEY, name TEXT NOT NULL, goal TEXT NOT NULL, path TEXT NOT NULL, status TEXT NOT NULL, history TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)",
    ]),
    (3, "memory, files, automation, finance, sync", [
        "CREATE TABLE memory(id TEXT PRIMARY KEY, kind TEXT NOT NULL, title TEXT NOT NULL, content TEXT NOT NULL, project TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL)",
        *_fts("memory", "title,content"),
        """CREATE TABLE file_index(path TEXT PRIMARY KEY, root TEXT NOT NULL, kind TEXT NOT NULL, size INTEGER NOT NULL, mtime INTEGER NOT NULL, sha256 TEXT NOT NULL,
           title TEXT NOT NULL, content TEXT NOT NULL, status TEXT NOT NULL, indexed_at TEXT NOT NULL)""",
        "CREATE INDEX file_hash ON file_index(sha256)",
        *_fts("file_index", "title,content"),
        """CREATE TABLE automation(id TEXT PRIMARY KEY, name TEXT NOT NULL, trigger_type TEXT NOT NULL, trigger_config TEXT NOT NULL, action_type TEXT NOT NULL,
           action_config TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1, last_run TEXT, next_run TEXT, created_at TEXT NOT NULL)""",
        "CREATE TABLE automation_log(id INTEGER PRIMARY KEY, automation_id TEXT NOT NULL, ts TEXT NOT NULL, status TEXT NOT NULL, detail TEXT)",
        "CREATE TABLE finance(id TEXT PRIMARY KEY, day TEXT NOT NULL, kind TEXT NOT NULL, category TEXT NOT NULL, amount REAL NOT NULL, currency TEXT NOT NULL, note TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL)",
        "CREATE TABLE report(id TEXT PRIMARY KEY, kind TEXT NOT NULL, title TEXT NOT NULL, period_start TEXT, period_end TEXT, markdown TEXT NOT NULL, data TEXT NOT NULL, created_at TEXT NOT NULL)",
        "CREATE TABLE sync_state(collection TEXT NOT NULL, item_id TEXT NOT NULL, local_hash TEXT NOT NULL, base_version INTEGER NOT NULL, PRIMARY KEY(collection,item_id))",
        "CREATE TABLE sync_conflict(id INTEGER PRIMARY KEY, collection TEXT NOT NULL, item_id TEXT NOT NULL, local TEXT NOT NULL, remote TEXT NOT NULL, remote_version INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'OPEN', created_at TEXT NOT NULL)",
        "CREATE TABLE diagnostic(id INTEGER PRIMARY KEY, ts TEXT NOT NULL, name TEXT NOT NULL, status TEXT NOT NULL, detail TEXT NOT NULL)",
        "CREATE TABLE metric(ts TEXT NOT NULL, name TEXT NOT NULL, value REAL NOT NULL)",
        "CREATE INDEX metric_name ON metric(name,ts)",
    ]),
]
