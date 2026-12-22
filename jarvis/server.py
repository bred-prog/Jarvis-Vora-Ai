import json
import os
import re
from pathlib import Path

import requests
from dotenv import load_dotenv
from flask import Flask, jsonify, request, render_template

from .memory_engine import JarvisMemory
from .web_intelligence import WebIntelligence
from .tool_router import JarvisToolRouter
from .file_intelligence import FileIntelligence
from .coding_intelligence import CodingIntelligence
from .orchestrator import JarvisOrchestrator

BASE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BASE_DIR.parent
load_dotenv(PROJECT_ROOT / ".env")

CONFIG_PATH = BASE_DIR / "config" / "jarvis_config.json"
KNOWLEDGE_PATH = BASE_DIR / "memory" / "simplyvora_knowledge.json"


def load_json_file(path, default):
    try:
        with open(path, "r", encoding="utf-8") as file:
            return json.load(file)
    except Exception:
        return default


config = load_json_file(CONFIG_PATH, {
    "assistant_name": "SimplyVora Jarvis",
    "owner_name": "Kenneth Vora",
    "organization": "SimplyVora",
    "memory_enabled": True,
    "professional_mode": True,
    "require_confirmation_for_risky_actions": True,
})
knowledge = load_json_file(KNOWLEDGE_PATH, {})

MEMORY_PATH = BASE_DIR / "memory" / "memories.json"
memory = JarvisMemory(str(MEMORY_PATH))
web = WebIntelligence()
router = JarvisToolRouter()
files = FileIntelligence()
coding = CodingIntelligence(project_root=PROJECT_ROOT)
orchestrator = JarvisOrchestrator(tool_router=router, memory=memory, config=config)

GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
GROQ_FAST_MODEL = os.getenv("GROQ_FAST_MODEL", "openai/gpt-oss-20b")
GROQ_DEEP_MODEL = os.getenv("GROQ_DEEP_MODEL", "openai/gpt-oss-120b")

OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "").strip()
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
OPENROUTER_FAST_MODEL = os.getenv("OPENROUTER_FAST_MODEL", "openrouter/free")
OPENROUTER_DEEP_MODEL = os.getenv("OPENROUTER_DEEP_MODEL", "openrouter/free")

app = Flask(__name__)
pending_authorization = None


def get_safe_file_path(filename):
    if not filename:
        return None
    filename = filename.strip().strip('"').strip("'")
    requested = Path(filename)
    if not requested.is_absolute():
        requested = PROJECT_ROOT / requested
    try:
        resolved = requested.resolve()
        root = PROJECT_ROOT.resolve()
        if resolved == root or root in resolved.parents:
            return resolved
    except Exception:
        pass
    return None


def get_memory_context(message):
    if not config.get("memory_enabled", True):
        return ""
    try:
        relevant = memory.get_relevant(message, limit=10)
        return json.dumps(relevant, ensure_ascii=False, indent=2) if relevant else ""
    except Exception:
        return ""


def extract_memory_text(message):
    patterns = (
        r"remember that (.+)", r"remember this (.+)",
        r"save that (.+)", r"save this (.+)",
        r"store that (.+)", r"store this (.+)",
    )
    for pattern in patterns:
        match = re.search(pattern, message, re.IGNORECASE)
        if match:
            return match.group(1).strip()
    return None


def extract_filename(message):
    patterns = (
        r"read (?:the |my )?file (.+?)(?:\s+and\s+|\s*$)",
        r"read (?:the |my )?document (.+?)(?:\s+and\s+|\s*$)",
        r"open (?:the |my )?file (.+?)(?:\s+and\s+|\s*$)",
        r"open (?:the |my )?document (.+?)(?:\s+and\s+|\s*$)",
    )
    for pattern in patterns:
        match = re.search(pattern, message, re.IGNORECASE)
        if match:
            return match.group(1).strip().strip('"').strip("'").rstrip(".,!?")
    return None


def handle_file_request(message):
    filename = extract_filename(message)
    if not filename:
        return "I can read a local file for you. Please tell me the filename."
    safe_path = get_safe_file_path(filename)
    if safe_path is None:
        return "For safety, I can only access files inside the Jarvis project directory."
    if not safe_path.exists():
        return f"I couldn't locate `{filename}` inside the Jarvis project directory."
    result = files.read_file(str(safe_path))
    if not result["success"]:
        return f"I found `{filename}`, but I couldn't read it. Reason: {result.get('error', 'Unknown error')}"
    content = result.get("content", "")
    if not content:
        return f"`{filename}` appears to be empty."
    return f"**Contents of `{filename}`:**\n\n```\n{content}\n```"


def extract_code_block(message):
    match = re.search(r"```(?:[a-zA-Z0-9_+\-#]*)?\s*(.*?)```", message, re.DOTALL)
    return match.group(1).strip() if match else None


def handle_coding_request(message):
    code = extract_code_block(message)
    if not code:
        return None
    lower = message.lower()
    if any(word in lower for word in ("debug", "error", "fix")):
        return coding.debug_code(code=code)
    if any(word in lower for word in ("improve", "optimize", "review")):
        return coding.improve_code(code=code)
    return coding.explain_code(code=code)


def handle_web_research(message):
    try:
        if hasattr(web, "formatted_source_aware_research"):
            return web.formatted_source_aware_research(message)
        if hasattr(web, "advanced_research"):
            result = web.advanced_research(message)
            return result.get("formatted_report") or result
        if hasattr(web, "research"):
            return web.research(message)
        return web.search(message)
    except Exception as exc:
        return f"Web research encountered an error: {exc}"


DEEP_KEYWORDS = (
    "seo", "keyword", "keywords", "serp", "google search", "ranking",
    "content cluster", "audit", "backlink", "schema", "adsense",
    "pinterest", "strategy", "monetiz", "revenue", "funnel", "analyze",
    "research", "compare", "plan", "architecture", "debug", "refactor",
)


def select_provider_chain(user_message, route="general", mode="auto"):
    mode = (mode or "auto").lower().strip()
    lower = user_message.lower()
    needs_deep = mode == "deep" or (
        mode == "auto"
        and (
            route in ("web_research", "coding", "seo", "content", "website")
            or len(user_message) > 220
            or any(keyword in lower for keyword in DEEP_KEYWORDS)
        )
    )
    chain = []
    if needs_deep:
        if GROQ_API_KEY:
            chain.append(("Groq", GROQ_URL, GROQ_API_KEY, GROQ_DEEP_MODEL))
        if OPENROUTER_API_KEY:
            chain.append(("OpenRouter", OPENROUTER_URL, OPENROUTER_API_KEY, OPENROUTER_DEEP_MODEL))
        if GROQ_API_KEY:
            chain.append(("Groq", GROQ_URL, GROQ_API_KEY, GROQ_FAST_MODEL))
    else:
        if GROQ_API_KEY:
            chain.append(("Groq", GROQ_URL, GROQ_API_KEY, GROQ_FAST_MODEL))
        if OPENROUTER_API_KEY:
            chain.append(("OpenRouter", OPENROUTER_URL, OPENROUTER_API_KEY, OPENROUTER_FAST_MODEL))
        if GROQ_API_KEY:
            chain.append(("Groq", GROQ_URL, GROQ_API_KEY, GROQ_DEEP_MODEL))
    return chain


def build_system_prompt(user_message, extra_context=""):
    return f"""
You are SimplyVora Jarvis, a sharp personal AI assistant and SEO strategist for SimplyVora (https://simplyvora.com).

Owner: {config.get("owner_name", "Kenneth Vora")}
Organization: {config.get("organization", "SimplyVora")}

Core Mission:
- Help grow SimplyVora's organic traffic, rankings, Pinterest reach, and digital product sales.
- Be practical, direct, accurate, and clear.
- Use available tool results as factual context.
- Never pretend to have performed an action that was not performed.
- Never expose API keys, passwords, tokens, or secrets.
- Important, destructive, financial, or external actions require owner confirmation.

SimplyVora knowledge:
{json.dumps(knowledge, ensure_ascii=False, indent=2)}

Relevant persistent memory:
{get_memory_context(user_message)}

Additional tool context:
{extra_context}
"""


def ask_ai(user_message, extra_context="", route="general", mode="auto"):
    chain = select_provider_chain(user_message, route=route, mode=mode)
    if not chain:
        return {
            "text": "No AI API key found. Add GROQ_API_KEY (and optionally OPENROUTER_API_KEY) in .env.",
            "provider": "None",
            "model": "None",
        }
    system_prompt = build_system_prompt(user_message, extra_context)
    errors = []
    for provider, url, api_key, model in chain:
        headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
        if provider == "OpenRouter":
            headers["HTTP-Referer"] = "https://simplyvora.com"
            headers["X-Title"] = "SimplyVora Jarvis AI"
        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_message},
            ],
            "temperature": 0.25,
        }
        try:
            response = requests.post(url, headers=headers, json=payload, timeout=120)
            if response.status_code == 429:
                errors.append(f"{provider}/{model}: rate limited (429)")
                continue
            response.raise_for_status()
            data = response.json()
            text = data["choices"][0]["message"]["content"]
            return {"text": text, "provider": provider, "model": data.get("model", model)}
        except requests.exceptions.Timeout:
            errors.append(f"{provider}/{model}: timeout")
        except requests.exceptions.RequestException as exc:
            errors.append(f"{provider}/{model}: {exc}")
        except Exception as exc:
            errors.append(f"{provider}/{model}: unexpected error ({exc})")
    return {"text": "All configured AI providers failed:\n- " + "\n- ".join(errors), "provider": "Error", "model": "None"}


@app.route("/")
def home():
    return render_template("index.html")


@app.route("/status")
def status():
    return jsonify({
        "assistant": config.get("assistant_name", "SimplyVora Jarvis"),
        "owner": config.get("owner_name", "Kenneth Vora"),
        "organization": config.get("organization", "SimplyVora"),
        "provider": "Groq" if GROQ_API_KEY else ("OpenRouter" if OPENROUTER_API_KEY else "Not configured"),
        "model": GROQ_FAST_MODEL,
        "deep_model": GROQ_DEEP_MODEL,
        "fallback_enabled": bool(OPENROUTER_API_KEY),
        "fallback_model": OPENROUTER_FAST_MODEL if OPENROUTER_API_KEY else None,
        "persistent_memory": True,
        "web_intelligence": True,
        "tool_routing": True,
        "file_intelligence": True,
        "coding_intelligence": True,
    })


@app.route("/chat", methods=["POST"])
def chat():
    data = request.get_json(silent=True) or {}
    message = data.get("message", "").strip()
    mode = data.get("mode", "auto")
    if not message:
        return jsonify({"response": "Please give me a message or task."})

    analysis = orchestrator.analyze(message)
    route = analysis["route"]
    if analysis["plan"]["requires_confirmation"]:
        global pending_authorization
        pending_authorization = {
            "message": message,
            "route": route,
            "plan": analysis["plan"],
        }
        return jsonify({
            "response": "This action requires your explicit authorization before I can proceed. "
                        "I have analyzed the request but will not execute it yet.",
            "requires_confirmation": True,
            "route": route,
            "plan": analysis["plan"],
        })

    if route == "memory":
        lower = message.lower()
        memory_text = extract_memory_text(message)
        if memory_text:
            try:
                memory.remember(category="owner", information=memory_text)
                return jsonify({"response": "Got it. I've saved that in my persistent memory."})
            except Exception as exc:
                return jsonify({"response": f"I couldn't save that memory: {exc}"})
        if any(phrase in lower for phrase in ("what do you remember", "show my memories", "my memories")):
            try:
                memories = memory.get_all()
                return jsonify({
                    "response": json.dumps(memories, ensure_ascii=False, indent=2)
                    if memories else "I don't have any stored memories yet."
                })
            except Exception as exc:
                return jsonify({"response": f"I couldn't retrieve your memories: {exc}"})

    if route == "files":
        return jsonify({"response": handle_file_request(message)})

    if route == "web_research":
        research = handle_web_research(message)
        result = ask_ai(message, extra_context=str(research), route=route, mode=mode)
        return jsonify({"response": result["text"], "provider": result["provider"], "model": result["model"]})

    if route == "coding":
        coding_context = handle_coding_request(message)
        extra = (
            json.dumps(coding_context, ensure_ascii=False, indent=2, default=str)
            if coding_context
            else "Coding Intelligence classified this as a developer request."
        )
        result = ask_ai(message, extra_context=extra, route=route, mode=mode)
        return jsonify({"response": result["text"], "provider": result["provider"], "model": result["model"]})

    result = ask_ai(message, route=route, mode=mode)
    return jsonify({"response": result["text"], "provider": result["provider"], "model": result["model"]})


if __name__ == "__main__":
    port = int(os.getenv("PORT", "5000"))
    host = os.getenv("HOST", "0.0.0.0")
    print("=" * 60)
    print(f"SIMPLYVORA JARVIS AI starting on http://{host}:{port}")
    print(f"Fast Model: {GROQ_FAST_MODEL} | Deep Model: {GROQ_DEEP_MODEL}")
    print(f"OpenRouter Fallback: {'Enabled (' + OPENROUTER_FAST_MODEL + ')' if OPENROUTER_API_KEY else 'Off'}")
    print("=" * 60)
    app.run(host=host, port=port, debug=False)
