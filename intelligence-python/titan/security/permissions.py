"""Permission engine: seven levels, per-agent grants, single-use user approvals.

Only code holding the `UserAuthority` object (the interface, never an agent or a document)
can grant permissions or decide approvals.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from ..database import Database
from ..events import EventBus
from ..utils import dumps, loads, new_id, now, sha256_text


class Permission(StrEnum):
    READ = "READ"
    ANALYZE = "ANALYZE"
    CREATE = "CREATE"
    EXECUTE = "EXECUTE"
    MODIFY = "MODIFY"
    EXTERNAL_ACTION = "EXTERNAL_ACTION"
    FINANCIAL_ACTION = "FINANCIAL_ACTION"


#: Never automatic, whatever an agent has been granted.
ALWAYS_CONFIRM = {"payment", "purchase", "publish", "send_message", "delete_permanent", "install_package", "upload"}
TAINT_CONFIRM = {Permission.EXECUTE, Permission.MODIFY, Permission.EXTERNAL_ACTION}


class PermissionDenied(PermissionError):
    pass


class ApprovalRequired(PermissionError):
    def __init__(self, approval_id: str, message: str) -> None:
        super().__init__(message)
        self.approval_id = approval_id


class UserAuthority:
    """Capability token. Created once by the kernel and handed to the interface only."""


@dataclass
class Context:
    agent_id: str
    mission_id: str | None = None
    tainted: bool = False  # True once untrusted content (web, document) entered the conversation
    allowed: frozenset[Permission] | None = None  # mission-level restriction
    authority: UserAuthority | None = None  # set only by the interface, for an action the user performs themselves


class PermissionEngine:
    def __init__(self, db: Database, bus: EventBus) -> None:
        self.db, self.bus = db, bus
        self._authority: UserAuthority | None = None

    def issue_authority(self) -> UserAuthority:
        if self._authority is not None:
            raise PermissionDenied("user authority was already issued")
        self._authority = UserAuthority()
        return self._authority

    def _require_user(self, authority: object) -> None:
        if self._authority is None or authority is not self._authority:
            raise PermissionDenied("only the user can change permissions or decide approvals")

    # -- grants -----------------------------------------------------------------------------
    def granted(self, agent_id: str) -> set[Permission]:
        row = self.db.one("SELECT permissions,enabled FROM agent WHERE id=:i", i=agent_id)
        if not row or not row["enabled"]:
            return set()
        return {Permission(p) for p in loads(row["permissions"], [])}

    def set_grants(self, authority: object, agent_id: str, permissions: set[Permission]) -> None:
        self._require_user(authority)
        self.db.update("agent", "id", agent_id, {"permissions": dumps(sorted(permissions))})
        self.bus.publish("security.grants", agent_id=agent_id, permissions=sorted(permissions))

    # -- checks -----------------------------------------------------------------------------
    @staticmethod
    def fingerprint(agent_id: str, permission: Permission, action: str, detail: str, mission_id: str | None) -> str:
        return sha256_text(dumps([agent_id, permission, action, detail, mission_id]))

    def check(self, ctx: Context, permission: Permission, action: str, detail: str = "") -> None:
        """Return silently when allowed, otherwise raise PermissionDenied or ApprovalRequired."""
        if ctx.authority is not None:
            self._require_user(ctx.authority)
            return
        if permission not in self.granted(ctx.agent_id):
            self.bus.publish("security.denied", agent_id=ctx.agent_id, permission=permission, action=action, detail=detail)
            raise PermissionDenied(f"{ctx.agent_id} n'a pas la permission {permission} ({action})")
        if ctx.allowed is not None and permission not in ctx.allowed:
            self.bus.publish("security.denied", agent_id=ctx.agent_id, permission=permission, action=action, detail=detail)
            raise PermissionDenied(f"cette mission n'autorise pas {permission} ({action})")
        needs_user = permission is Permission.FINANCIAL_ACTION or action in ALWAYS_CONFIRM or (ctx.tainted and permission in TAINT_CONFIRM)
        if not needs_user:
            return
        fp = self.fingerprint(ctx.agent_id, permission, action, detail, ctx.mission_id)
        with self.db.tx():
            if self.db.execute("UPDATE approval SET status='CONSUMED' WHERE id=(SELECT id FROM approval WHERE fingerprint=:f AND status='APPROVED' LIMIT 1)", f=fp):
                return
            pending = self.db.one("SELECT id,status FROM approval WHERE fingerprint=:f AND status IN ('PENDING','REJECTED') ORDER BY created_at DESC", f=fp)
            if pending and pending["status"] == "REJECTED":
                raise PermissionDenied(f"action refusée par l'utilisateur : {action}")
            approval_id = pending["id"] if pending else new_id("apr")
            if not pending:
                self.db.insert("approval", {"id": approval_id, "agent_id": ctx.agent_id, "permission": permission, "action": action, "detail": detail,
                                            "fingerprint": fp, "mission_id": ctx.mission_id, "created_at": now()})
        self.bus.publish("security.approval_required", approval_id=approval_id, agent_id=ctx.agent_id, action=action, detail=detail)
        raise ApprovalRequired(approval_id, f"confirmation requise : {action} {detail}".strip())

    # -- approvals ----------------------------------------------------------------------------
    def pending(self) -> list[dict]:
        return self.db.query("SELECT * FROM approval WHERE status='PENDING' ORDER BY created_at")

    def decide(self, authority: object, approval_id: str, approve: bool) -> None:
        self._require_user(authority)
        n = self.db.execute("UPDATE approval SET status=:s, decided_at=:t WHERE id=:i AND status='PENDING'",
                            s="APPROVED" if approve else "REJECTED", t=now(), i=approval_id)
        if not n:
            raise KeyError(f"approval {approval_id} is not pending")
        self.bus.publish("security.approval_decided", approval_id=approval_id, approved=approve)

    def cancel_for_mission(self, mission_id: str) -> None:
        self.db.execute("UPDATE approval SET status='EXPIRED' WHERE mission_id=:m AND status IN ('PENDING','APPROVED')", m=mission_id)
