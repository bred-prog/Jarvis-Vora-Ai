import json
import os
import re
import threading
import uuid
from datetime import datetime, timezone

from .memory_engine import JarvisChatHistory


class SelfUpgradeProposals:
    """Stores proposals and owner decisions; this service never edits application files."""

    MAX_PROPOSALS = 100
    ALLOWED_RISKS = {"low", "medium", "high"}

    def __init__(self, proposals_file):
        self.proposals_file = str(proposals_file)
        self._lock = threading.RLock()
        os.makedirs(os.path.dirname(self.proposals_file) or ".", exist_ok=True)

    @staticmethod
    def _now():
        return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

    def _load(self):
        if not os.path.exists(self.proposals_file):
            return {"proposals": []}
        with open(self.proposals_file, "r", encoding="utf-8") as file:
            data = json.load(file)
        return {
            "proposals": data.get("proposals", [])[-self.MAX_PROPOSALS:]
            if isinstance(data, dict) else []
        }

    def _save(self, data):
        temporary = self.proposals_file + ".tmp"
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as file:
            json.dump(data, file, ensure_ascii=False, indent=2)
        os.replace(temporary, self.proposals_file)

    def list_proposals(self):
        with self._lock:
            return list(reversed(self._load()["proposals"]))

    def propose(self, goal, target_files, risk_level, plan, created_by="owner"):
        goal = JarvisChatHistory.redact_secrets(str(goal or "").strip())[:500]
        plan = JarvisChatHistory.redact_secrets(str(plan or "").strip())[:3000]
        risk = str(risk_level or "medium").lower()
        if not goal or not plan:
            raise ValueError("A proposal needs a goal and an exact implementation plan.")
        if risk not in self.ALLOWED_RISKS:
            raise ValueError("Risk level must be low, medium, or high.")
        targets = []
        for item in target_files if isinstance(target_files, list) else []:
            value = str(item).strip().replace("\\", "/")
            if value and not value.startswith("/") and not re.search(r"(^|/)\.\.(/|$)", value):
                targets.append(JarvisChatHistory.redact_secrets(value)[:200])
        proposal = {
            "id": uuid.uuid4().hex,
            "goal": goal,
            "target_files": targets[:30],
            "risk_level": risk,
            "plan": plan,
            "status": "pending",
            "created_at": self._now(),
            "created_by": str(created_by)[:80],
            "decision_at": None,
        }
        with self._lock:
            data = self._load()
            data["proposals"].append(proposal)
            data["proposals"] = data["proposals"][-self.MAX_PROPOSALS:]
            self._save(data)
        return proposal

    def decide(self, proposal_id, decision, decided_by="owner"):
        if decision not in {"approve", "reject"}:
            raise ValueError("Decision must be approve or reject.")
        with self._lock:
            data = self._load()
            proposal = next((item for item in data["proposals"] if item.get("id") == proposal_id), None)
            if proposal is None:
                return None
            if proposal.get("status") != "pending":
                raise ValueError("This proposal already has a decision.")
            proposal["status"] = "approved" if decision == "approve" else "rejected"
            proposal["decision_at"] = self._now()
            proposal["decided_by"] = str(decided_by)[:80]
            proposal["execution"] = "Not executed; approval records authorization only."
            self._save(data)
            return proposal
