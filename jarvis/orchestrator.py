import json
from datetime import datetime


class JarvisOrchestrator:
    def __init__(self, tool_router, memory, config=None):
        self.tool_router = tool_router
        self.memory = memory
        self.config = config or {}

    def analyze(self, message):
        text = str(message).strip()
        if not text:
            return {"success": False, "error": "Empty message."}
        route = self._safe_route(text)
        memory_context = self._get_memory_context(text)
        plan = self._build_plan(text, route, memory_context)
        return {
            "success": True,
            "timestamp": datetime.now().isoformat(),
            "message": text,
            "route": route,
            "memory_context": memory_context,
            "plan": plan,
        }

    def _safe_route(self, message):
        try:
            return self.tool_router.route(message)
        except Exception:
            return "general"

    def _get_memory_context(self, message):
        try:
            return self.memory.get_relevant(message, limit=5)
        except Exception:
            return []

    def _build_plan(self, message, route, memory_context):
        plan = {
            "primary_route": route,
            "requires_memory": bool(memory_context),
            "requires_external_research": route == "web_research",
            "requires_file_access": route == "files",
            "requires_coding_intelligence": route == "coding",
            "requires_confirmation": self._requires_confirmation(message),
            "steps": [],
        }
        step = {
            "memory": "Use persistent memory.",
            "web_research": "Perform web research.",
            "files": "Inspect the requested file or files.",
            "coding": "Analyze the coding request and use coding intelligence.",
            "seo": "Analyze the SEO request.",
            "content": "Understand the requested content.",
            "website": "Analyze the website-related request.",
            "automation": "Analyze the requested automation.",
        }.get(route, "Use general reasoning.")
        plan["steps"].append(step)
        if memory_context:
            plan["steps"].append("Use relevant persistent memory.")
        if plan["requires_confirmation"]:
            plan["steps"].append("Ask for confirmation before executing the risky action.")
        plan["steps"].append("Generate the final response.")
        return plan

    def _requires_confirmation(self, message):
        phrases = (
            "delete", "remove permanently", "destroy", "wipe", "erase",
            "send money", "transfer money", "make payment", "purchase",
            "buy", "publish", "send email", "send message", "change password",
            "reset password", "disable security", "grant access",
            "revoke access", "deploy", "production deploy",
        )
        text = message.lower()
        return any(phrase in text for phrase in phrases)

    def explain_plan(self, message):
        result = self.analyze(message)
        return result if not result.get("success") else json.dumps(result, indent=2, ensure_ascii=False)
