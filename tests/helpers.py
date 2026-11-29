"""Shared test tools: temporary kernel pieces and a local OpenRouter simulator (clearly labelled as simulated)."""
import json

import httpx
from titan.brains import BrainRegistry
from titan.config import Paths
from titan.core_bridge import open_core
from titan.database import MAIN_MIGRATIONS, Database
from titan.events import EventBus
from titan.intelligence_router import Router
from titan.openrouter import OpenRouter
from titan.sandbox import Sandbox
from titan.security.secrets import SecretStore
from titan.settings import Settings
from titan.skill_factory import SkillFactory

FAKE_KEY = "test-key-not-a-real-secret"


class FakeOpenRouter:
    """Deterministic simulator. `replies` is a list consumed in order, or a function(messages, model)."""

    def __init__(self, replies=None):
        self.replies, self.calls, self.down, self.status_queue = replies if replies is not None else [], [], False, []
        self.models = [
            {"id": "free/alpha:free", "name": "Alpha", "context_length": 32000, "pricing": {"prompt": "0", "completion": "0"}},
            {"id": "free/beta:free", "name": "Beta", "context_length": 16000, "pricing": {"prompt": "0", "completion": "0"}},
            {"id": "paid/gamma", "name": "Gamma", "context_length": 100000, "pricing": {"prompt": "0.000001", "completion": "0.000002"}},
            {"id": "auto/router", "name": "Auto", "context_length": 100000, "pricing": {"prompt": "-1", "completion": "-1"}},
        ]

    def handler(self, req: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("simulated outage")
        if req.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": self.models})
        if req.headers.get("authorization") != f"Bearer {FAKE_KEY}":
            return httpx.Response(401, json={"error": {"code": 401, "message": "no"}})
        if req.url.path.endswith("/key"):
            return httpx.Response(200, json={"data": {"label": "simulated", "usage": 0}})
        body = json.loads(req.content)
        self.calls.append(body)
        if self.status_queue:
            s = self.status_queue.pop(0)
            if s != 200:
                return httpx.Response(s, json={"error": {"code": s, "message": "simulated"}}, headers={"retry-after": "0"})
        reply = self.replies(body["messages"], body["model"]) if callable(self.replies) else self.replies.pop(0)
        if not isinstance(reply, str):
            reply = json.dumps(reply)
        return httpx.Response(200, json={"model": body["model"], "choices": [{"message": {"content": reply}}], "usage": {"prompt_tokens": 10, "completion_tokens": 5, "cost": 0}})

    @property
    def transport(self):
        return httpx.MockTransport(self.handler)


class Bits:
    def __init__(self, home, fake=None):
        self.paths, self.bus, self.fake = Paths(home).ensure(), EventBus(), fake or FakeOpenRouter()
        self.core = open_core(self.bus)
        self.db = Database(self.paths.main_db, MAIN_MIGRATIONS, self.paths.backups)
        self.settings, self.secrets = Settings(self.db), SecretStore(home)
        self.brains = BrainRegistry(self.paths.brains, self.paths.backups, self.bus)
        self.factory = SkillFactory(self.paths, Sandbox(self.core), self.bus)
        self.router = Router(self.db, self.factory)
        self.slept = []
        self.api = OpenRouter(self.db, self.secrets, self.settings, self.bus, transport=self.fake.transport, sleep=self.slept.append)

    def close(self):
        self.api.close()
        self.brains.close()
        self.db.close()
        self.core.close()


def skill_spec(**over):
    base = {"name": "Conversion kilomètres miles", "category": "python", "description": "Convertit une distance de kilomètres en miles.", "triggers": ["convertis kilomètres en miles", "conversion km miles"],
            "params": {"km": {"type": "number", "required": True}}, "script": "def run(p):\n    return {'miles': round(p['km'] * 0.621371, 4)}\n",
            "tests": [{"params": {"km": 10}, "expect": {"miles": 6.2137}}, {"params": {"km": 0}, "expect": {"miles": 0}}],
            "examples": [{"request": "convertis 10 km en miles", "params": {"km": 10}}]}
    return base | over
