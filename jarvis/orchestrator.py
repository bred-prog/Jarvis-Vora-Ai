import json
import re
from datetime import datetime
from pathlib import Path

from .coding_intelligence import CodingIntelligence
from .file_intelligence import FileIntelligence
from .tool_router import JarvisToolRouter
from .web_intelligence import WebIntelligence


LOCAL_MODE_NOTE = (
    "Running in Local Autonomous Mode. Add `GROQ_API_KEY` or "
    "`OPENROUTER_API_KEY` in Railway/cloud Environment Variables "
    "to unlock deep LLM reasoning."
)


class JarvisOrchestrator:
    """Local-first task planner and tool executor, with optional model context."""

    def __init__(
        self, tool_router, memory, config=None, knowledge=None, web=None,
        coding=None, files=None, project_root=None,
    ):
        self.tool_router = tool_router
        self.memory = memory
        self.config = config or {}
        self.knowledge = knowledge or {}
        self.web = web or WebIntelligence()
        self.coding = coding or CodingIntelligence(project_root=project_root)
        self.files = files or FileIntelligence()
        self.project_root = Path(project_root or Path(__file__).resolve().parent.parent)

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

    def execute(
        self, message, hybrid=False, groq_configured=False,
        openrouter_configured=False,
    ):
        analysis = self.analyze(message)
        if not analysis.get("success"):
            return analysis
        route = analysis["route"]
        if analysis["plan"]["requires_confirmation"]:
            return {
                **analysis,
                "local_response": (
                    "This action requires your explicit authorization before I can proceed. "
                    "I have analyzed the request but will not execute it yet."
                ),
                "tool_context": {},
                "requires_confirmation": True,
            }

        tool_context = {
            "route": route,
            "memory": analysis["memory_context"],
            "knowledge": self.knowledge if route == "knowledge_query" else {},
        }
        if route == "greeting":
            response = (
                "Hi, I’m Jarvis-Vora, SimplyVora’s personal assistant. I’m here and ready to help "
                "with your ideas, research, files, or code—what would you like to work on?"
            )
        elif route == "memory_save":
            response = self._save_memory(message)
        elif route == "memory_recall":
            response, tool_context["memories"] = self._recall_memories()
        elif route == "system_status":
            status = self.get_status(
                hybrid=hybrid,
                groq_configured=groq_configured,
                openrouter_configured=openrouter_configured,
            )
            tool_context["system_status"] = status
            response = self._format_status(status)
        elif route == "knowledge_query":
            response, tool_context["knowledge_matches"] = self._answer_knowledge(message)
        elif route == "code_analysis":
            result = self._analyze_code(message)
            tool_context["coding_analysis"] = result
            response = self._format_code_analysis(result)
        elif route == "file_analysis":
            result = self._analyze_file(message)
            tool_context["file_analysis"] = result
            response = self._format_file_result(result)
        elif route == "url_diagnosis":
            url = self.tool_router.extract_url(message)
            result = self.web.diagnose_url(url) if url else {
                "success": False,
                "root_cause_diagnosis": ["I couldn't find an HTTP(S) URL in your message."],
                "concrete_fixes": [],
            }
            tool_context["url_diagnosis"] = result
            response = self._format_url_diagnosis(result)
        elif route == "web_research":
            result = self.web.advanced_research(message)
            tool_context["web_research"] = result
            response = result.get("formatted_report") or self._format_web_research(result)
        else:
            response = self._general_response(message)
            memory_error = self._remember_clear_fact(message)
            if memory_error:
                response += f"\n\nI couldn't save that preference: {memory_error}"

        needs_generation = route == "general_help"
        if not hybrid and needs_generation:
            response = f"{response}\n\n{LOCAL_MODE_NOTE}"
        return {
            **analysis,
            "local_response": response,
            "tool_context": tool_context,
            "needs_generation": needs_generation,
            "requires_confirmation": False,
        }

    def get_status(self, hybrid=False, groq_configured=False, openrouter_configured=False):
        try:
            memories = self.memory.get_all()
            memory_count = len(memories)
        except Exception:
            memory_count = 0
        return {
            "mode": "Hybrid LLM" if hybrid else "Local Autonomous",
            "groq_api_key_configured": bool(groq_configured),
            "openrouter_api_key_configured": bool(openrouter_configured),
            "memory_count": memory_count,
            "knowledge_base_loaded": bool(self.knowledge),
            "knowledge_base_sections": len(self.knowledge),
            "tools": {
                "web_intelligence": self.web is not None,
                "coding_intelligence": self.coding is not None,
                "file_intelligence": self.files is not None,
            },
        }

    def _safe_route(self, message):
        try:
            return self.tool_router.route(message)
        except Exception:
            return "general_help"

    def _get_memory_context(self, message):
        try:
            return self.memory.get_relevant(message, limit=5)
        except Exception:
            return []

    def _build_plan(self, message, route, memory_context):
        step = {
            "memory_save": "Persist the requested memory.",
            "memory_recall": "Retrieve relevant saved memories.",
            "knowledge_query": "Answer from the local SimplyVora knowledge base.",
            "web_research": "Search and inspect live web sources.",
            "url_diagnosis": "Fetch and diagnose the requested public URL.",
            "code_analysis": "Run local syntax and common-error checks.",
            "file_analysis": "Inspect the requested local project file.",
            "system_status": "Report active capabilities and state.",
        }.get(route, "Use local reasoning and available capabilities.")
        return {
            "primary_route": route,
            "requires_memory": bool(memory_context) or route in ("memory_save", "memory_recall"),
            "requires_external_research": route in ("web_research", "url_diagnosis"),
            "requires_file_access": route == "file_analysis",
            "requires_coding_intelligence": route == "code_analysis",
            "requires_confirmation": self._requires_confirmation(message),
            "steps": [step, "Generate a response from available evidence."],
        }

    def _requires_confirmation(self, message):
        phrases = (
            "delete", "remove permanently", "destroy", "wipe", "erase",
            "send money", "transfer money", "make payment", "purchase",
            "buy", "publish", "send email", "send message", "change password",
            "reset password", "disable security", "grant access", "revoke access",
            "deploy", "production deploy",
        )
        text = message.lower()
        return bool(self.config.get("require_confirmation_for_risky_actions", True)) and any(
            phrase in text for phrase in phrases
        )

    def _save_memory(self, message):
        information = self._extract_memory(message)
        if not information and re.match(
            r"^(?:I prefer|I like|I love|I always|I usually|my preference is|please always|"
            r"my name is|I work at|I live in|my timezone is|I am based in)\s+",
            message.strip(), re.IGNORECASE,
        ):
            information = message.strip().rstrip(" .!?")
        if not information:
            return "Tell me what you'd like me to remember, for example: “Remember that I prefer concise answers.”"
        try:
            saved = self.memory.remember(category="owner", information=information)
            return (
                f"I've saved this to persistent memory: “{information}”."
                if saved else "I already have that in persistent memory."
            )
        except Exception as exc:
            return f"I couldn't save that memory: {exc}"

    @staticmethod
    def _extract_memory(message):
        patterns = (
            r"(?:remember|save|store) (?:that|this)\s+(.+)",
            r"don't forget\s+(.+)",
        )
        for pattern in patterns:
            match = re.search(pattern, message, re.IGNORECASE)
            if match:
                return match.group(1).strip().strip('"“”').rstrip(" .!?")
        return None

    def _remember_clear_fact(self, message):
        text = message.strip()
        match = re.match(
            r"^(?:I prefer|I like|I love|I always|I usually|my preference is|please always|"
            r"my name is|I work at|I live in|my timezone is|I am based in)\s+(.+)$",
            text,
            re.IGNORECASE,
        )
        if match:
            try:
                self.memory.remember(category="owner", information=text)
            except Exception as exc:
                return str(exc)
        return None

    def _recall_memories(self):
        try:
            memories = self.memory.get_all()
        except Exception as exc:
            return f"I couldn't retrieve persistent memory: {exc}", []
        if not memories:
            return "I don't have any saved memories yet. You can ask me to remember a preference or fact.", []
        lines = ["Here’s what I currently remember:"]
        for memory in memories[:20]:
            lines.append(f"- {memory.get('information', '')}")
        return "\n".join(lines), memories

    def _answer_knowledge(self, message):
        query_words = {
            word.lower() for word in re.findall(r"[a-z0-9]+", message.lower())
            if len(word) > 2 and word not in {"what", "who", "does", "about", "tell", "your", "the", "and"}
        }
        matches = []
        for path, value in self._flatten(self.knowledge):
            text = self._display_value(value)
            searchable = (path.replace(".", " ") + " " + text).lower()
            score = sum(1 for word in query_words if word in searchable)
            if score:
                matches.append((score, path, text))
        matches.sort(key=lambda item: item[0], reverse=True)
        matches = matches[:4]
        if not matches:
            return (
                "I don't have a specific answer to that in my local knowledge base. "
                "I can look it up on the web if you'd like.",
                [],
            )
        # A question about the brand gets a concise description first.
        business = self.knowledge.get("business", {})
        description = business.get("description")
        if "simplyvora" in message.lower() and description:
            answer = f"SimplyVora is {description}"
        else:
            answer = "From my local knowledge base:\n" + "\n".join(
                f"- {path.replace('.', ' ').replace('_', ' ').capitalize()}: {text}"
                for _, path, text in matches
            )
        return answer, [{"path": path, "value": text} for _, path, text in matches]

    @classmethod
    def _flatten(cls, value, prefix=""):
        if isinstance(value, dict):
            for key, child in value.items():
                yield from cls._flatten(child, f"{prefix}.{key}" if prefix else key)
        elif isinstance(value, list):
            for child in value:
                yield from cls._flatten(child, prefix)
        else:
            yield prefix, value

    @staticmethod
    def _display_value(value):
        if value is None:
            return ""
        if isinstance(value, (dict, list)):
            return json.dumps(value, ensure_ascii=False)
        return str(value)

    def _analyze_code(self, message):
        code = self._extract_code(message)
        if not code:
            return {
                "success": False,
                "error": "Paste the code in a fenced code block so I can check its syntax and likely issues.",
            }
        match = re.search(r"```([a-zA-Z0-9_+#.-]*)", message)
        extension = match.group(1) if match else None
        if any(word in message.lower() for word in ("debug", "error", "fix")):
            error_match = re.search(
                r"(?:error|traceback)\s*:\s*([^\n]+)",
                message,
                re.IGNORECASE,
            )
            return self.coding.debug_code(
                code,
                error_message=error_match.group(1) if error_match else None,
                filename=extension,
            )
        return self.coding.analyze_code(code, filename=extension)

    @staticmethod
    def _extract_code(message):
        match = re.search(r"```(?:[a-zA-Z0-9_+#.-]+)?\s*(.*?)```", message, re.DOTALL)
        if match:
            return match.group(1).strip()
        marker = re.search(r"(?:code|snippet)\s*:\s*(.+)", message, re.IGNORECASE | re.DOTALL)
        return marker.group(1).strip() if marker else None

    @staticmethod
    def _format_code_analysis(result):
        if not result.get("success"):
            return result.get("error", "I couldn't analyze that code.")
        analysis = result.get("analysis", result)
        lines = [f"Local code check ({analysis.get('language', 'Unknown')}):"]
        if analysis.get("syntax_valid") is True:
            lines.append("Syntax check: passed.")
        elif analysis.get("syntax_valid") is False:
            lines.append(f"Syntax check: failed — {analysis.get('syntax_error')}")
        else:
            lines.append("Syntax check: no validator is available for this language.")
        issues = analysis.get("possible_issues", [])
        lines.extend(f"- {issue}" for issue in issues)
        suggestions = result.get("suggested_fixes") or analysis.get("suggestions", [])
        if suggestions:
            lines.append("Suggested next steps:")
            lines.extend(f"- {suggestion}" for suggestion in suggestions)
        if not issues:
            lines.append("No common static issues were detected.")
        return "\n".join(lines)

    def _analyze_file(self, message):
        if any(phrase in message.lower() for phrase in (
            "list my files", "show my files", "scan my files", "scan this folder",
        )):
            result = self.files.scan_directory(str(self.project_root), recursive=True)
            if result.get("success"):
                result["files"] = result["files"][:100]
            return result
        search_match = re.search(
            r"(?:search|find)\s+(?:in\s+)?(?:my\s+)?files?\s+(?:for|containing)\s+(.+)$",
            message, re.IGNORECASE,
        )
        if search_match:
            keyword = search_match.group(1).strip().strip('"\'').rstrip(" .!?")
            return self.files.search_files(str(self.project_root), keyword, recursive=True)
        match = re.search(
            r"(?:read|open)\s+(?:the\s+|my\s+)?(?:file|document)\s+(.+?)(?:\s+and\s+|$)",
            message, re.IGNORECASE,
        )
        if not match:
            return {"success": False, "error": "Tell me the project-relative filename to read."}
        filename = match.group(1).strip().strip('"\'').rstrip(".,!?")
        path = Path(filename)
        if not path.is_absolute():
            path = self.project_root / path
        try:
            resolved = path.resolve()
            root = self.project_root.resolve()
            if resolved != root and root not in resolved.parents:
                return {"success": False, "error": "For safety, I can only read files inside the project directory."}
            return self.files.read_file(str(resolved))
        except (OSError, ValueError) as exc:
            return {"success": False, "error": str(exc)}

    @staticmethod
    def _format_file_result(result):
        if not result.get("success"):
            return f"I couldn't read that file: {result.get('error', 'unknown error')}"
        if "files" in result:
            lines = [f"Found {result['count']} supported file(s):"]
            lines.extend(f"- {item['path']}" for item in result["files"])
            if result["count"] > len(result["files"]):
                lines.append("Showing the first 100 results.")
            return "\n".join(lines)
        if "matches" in result:
            lines = [f"Found {result['count']} file(s) containing “{result['keyword']}”:"]
            lines.extend(f"- {item['path']}" for item in result["matches"])
            return "\n".join(lines)
        return f"Contents of {result['file']['name']}:\n\n{result.get('content', '')}"

    @staticmethod
    def _format_url_diagnosis(result):
        lines = ["Website diagnosis"]
        evidence = result.get("evidence_found", {})
        if evidence:
            lines.append("Evidence found:")
            for key in ("status_code", "response_time_ms", "title", "meta_description", "redirect_count", "links_checked"):
                if evidence.get(key) is not None:
                    lines.append(f"- {key.replace('_', ' ').capitalize()}: {evidence[key]}")
            for issue in evidence.get("common_html_problems", []):
                lines.append(f"- HTML issue: {issue}")
            for link in evidence.get("broken_links", []):
                lines.append(f"- Broken {link.get('scope')} link ({link.get('status_code') or link.get('error')}): {link['url']}")
        lines.append("Root cause diagnosis:")
        lines.extend(f"- {issue}" for issue in result.get("root_cause_diagnosis", []))
        fixes = result.get("concrete_fixes", [])
        if fixes:
            lines.append("Concrete fixes:")
            for fix in fixes:
                lines.append(f"- {fix.get('issue')}: {fix.get('fix')}")
                if fix.get("patch"):
                    lines.append(f"  Patch: {fix['patch']}")
        return "\n".join(lines)

    @staticmethod
    def _format_web_research(result):
        lines = [f"Web research: {result.get('query', '')}"]
        for item in result.get("evidence_found", []):
            lines.append(f"- {item.get('title')}: {item.get('url')}")
            if item.get("content"):
                lines.append(f"  {item['content'][:1000]}")
        if not result.get("evidence_found"):
            lines.append("No usable live evidence was retrieved. Check network access and try again.")
        return "\n".join(lines)

    @staticmethod
    def _format_status(status):
        tools = status["tools"]
        memory_count = status["memory_count"]
        memory_label = "entry" if memory_count == 1 else "entries"
        return (
            f"I’m Jarvis-Vora, SimplyVora’s assistant, and I’m online in {status['mode']} mode. "
            f"My reasoning keys are { 'ready' if status['groq_api_key_configured'] or status['openrouter_api_key_configured'] else 'not configured' } "
            f"(Groq: {'ready' if status['groq_api_key_configured'] else 'off'}; "
            f"OpenRouter: {'ready' if status['openrouter_api_key_configured'] else 'off'}). "
            f"I have {memory_count} saved memory {memory_label}"
            + (
                f" and my SimplyVora knowledge base is loaded with {status['knowledge_base_sections']} sections. "
                if status["knowledge_base_loaded"]
                else ", and my local knowledge base is not loaded. "
            )
            + f"My Memory Engine recalls and saves your preferences; my Knowledge Base grounds answers in SimplyVora’s reference material. "
            + f"Web Intelligence {'can research public sources and diagnose sites with practical fixes' if tools['web_intelligence'] else 'is currently unavailable'}; "
            + f"Coding Intelligence {'checks code and explains likely issues' if tools['coding_intelligence'] else 'is currently unavailable'}; "
            + f"File Intelligence {'reads and inspects supported uploads' if tools['file_intelligence'] else 'is currently unavailable'}. "
            + "You can ask me to remember a preference, diagnose https://simplyvora.com, check a code snippet, "
            + "or attach a document or image for a closer look. What shall we tackle?"
        )

    @staticmethod
    def _general_response(message):
        return (
            "I’m Jarvis-Vora, SimplyVora’s personal assistant. I can draw on my local "
            "knowledge and memory, research or diagnose public websites, inspect supported "
            "files, and check code for syntax issues. Tell me what you’re trying to do, "
            "or attach a file or include a URL or code snippet, and I’ll help you work through it."
        )

    def explain_plan(self, message):
        result = self.analyze(message)
        return result if not result.get("success") else json.dumps(result, indent=2, ensure_ascii=False)
