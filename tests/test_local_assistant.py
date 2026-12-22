from jarvis.coding_intelligence import CodingIntelligence
from jarvis.memory_engine import JarvisChatHistory, JarvisMemory
from jarvis.orchestrator import JarvisOrchestrator
from jarvis.server import app
from jarvis.tool_router import JarvisToolRouter


KNOWLEDGE = {
    "business": {
        "name": "SimplyVora",
        "description": "A practical digital lifestyle resource for planning routines.",
    },
    "current_goals": ["Grow organic traffic."],
}


def build_orchestrator(tmp_path):
    return JarvisOrchestrator(
        tool_router=JarvisToolRouter(),
        memory=JarvisMemory(str(tmp_path / "memories.json")),
        knowledge=KNOWLEDGE,
        project_root=tmp_path,
    )


def test_local_mode_greeting_status_memory_and_knowledge(tmp_path):
    assistant = build_orchestrator(tmp_path)
    assistant.memory.remember("owner", "I prefer concise answers.")

    greeting = assistant.execute("Hello")
    assert greeting["route"] == "greeting"
    assert "ready to help" in greeting["local_response"]

    status = assistant.execute("Are you online?")
    assert status["route"] == "system_status"
    assert "active mode: Local Autonomous" in status["local_response"]
    assert "Memory Engine: 1 saved entries" in status["local_response"]
    for module in (
        "Memory Engine", "Knowledge Base", "Web Intelligence",
        "Coding Intelligence", "File Intelligence", "Try:",
        "GROQ_API_KEY not configured", "OPENROUTER_API_KEY not configured",
    ):
        assert module in status["local_response"]
    hybrid_status = assistant.execute(
        "status", hybrid=True, groq_configured=True, openrouter_configured=False
    )["local_response"]
    assert "active mode: Hybrid LLM" in hybrid_status
    assert "GROQ_API_KEY configured" in hybrid_status
    assert "OPENROUTER_API_KEY not configured" in hybrid_status

    recall = assistant.execute("What do you remember?")
    assert recall["route"] == "memory_recall"
    assert "I prefer concise answers." in recall["local_response"]

    knowledge = assistant.execute("What is SimplyVora?")
    assert knowledge["route"] == "knowledge_query"
    assert "practical digital lifestyle resource" in knowledge["local_response"]


def test_local_mode_persists_requested_fact_and_code_check(tmp_path):
    assistant = build_orchestrator(tmp_path)
    saved = assistant.execute("Remember that I prefer weekly planning.")
    assert "saved this to persistent memory" in saved["local_response"]
    assert assistant.memory.get_all()[0]["information"] == "I prefer weekly planning"

    preference = assistant.execute("I prefer short checklists.")
    assert preference["route"] == "memory_save"
    assert "saved this to persistent memory" in preference["local_response"]

    check = assistant.execute("Check this code:\n```python\ndef run(\n    return 3\n```")
    assert check["route"] == "code_analysis"
    assert "Syntax check: failed" in check["local_response"]
    assert "line 1" in check["local_response"]
    assert "Inspect the indicated line" in check["local_response"]

    general = assistant.execute("Can you help me think through an unfamiliar task?")
    assert "Running in Local Autonomous Mode" in general["local_response"]


def test_tool_routing_intents():
    router = JarvisToolRouter()
    cases = {
        "Hi there": "greeting",
        "what can you do?": "system_status",
        "remember this: I like tea": "memory_save",
        "What do you remember about me?": "memory_recall",
        "What is SimplyVora?": "knowledge_query",
        "Research lightweight Python web frameworks": "web_research",
        "Diagnose https://example.com": "url_diagnosis",
        "Check this code: ```json {bad} ```": "code_analysis",
        "read the file README.md": "file_analysis",
        "help me with a task": "general_help",
    }
    for message, expected in cases.items():
        assert router.route(message) == expected


def test_server_local_chat_without_keys(monkeypatch, tmp_path):
    import jarvis.server as server

    monkeypatch.setattr(server, "GROQ_API_KEY", "")
    monkeypatch.setattr(server, "OPENROUTER_API_KEY", "")
    monkeypatch.setattr(server, "memory", JarvisMemory(str(tmp_path / "server-memory.json")))
    monkeypatch.setattr(server.orchestrator, "memory", server.memory)
    monkeypatch.setattr(server, "chat_history", JarvisChatHistory(str(tmp_path / "chat-history.json")))

    client = app.test_client()
    response = client.post("/chat", json={"message": "Hello"})
    assert response.status_code == 200
    assert "ready to help" in response.json["response"]
    assert response.json["mode"] == "Local Autonomous"

    response = client.post("/chat", json={"message": "Check this code: ```json {bad} ```"})
    assert "Syntax check: failed" in response.json["response"]
    assert response.json["provider"] == "Local"

    status = client.get("/status").json
    assert status["mode"] == "Local Autonomous"
    assert status["knowledge_base_loaded"] is True


def test_provider_routing_escalates_complex_tasks(monkeypatch):
    import jarvis.server as server

    monkeypatch.setattr(server, "GROQ_API_KEY", "configured-test-key")
    monkeypatch.setattr(server, "OPENROUTER_API_KEY", "")
    assert server.select_provider_chain("Hi", route="general_help", mode="auto")[0][3] == server.GROQ_FAST_MODEL
    assert server.select_provider_chain("Debug this code", route="code_analysis", mode="auto")[0][3] == server.GROQ_DEEP_MODEL


def test_hybrid_chat_passes_local_knowledge_to_fast_model(monkeypatch, tmp_path):
    import jarvis.server as server

    captured = {}
    monkeypatch.setattr(server, "GROQ_API_KEY", "test-key")
    monkeypatch.setattr(server, "OPENROUTER_API_KEY", "")
    monkeypatch.setattr(server, "chat_history", JarvisChatHistory(str(tmp_path / "chat-history.json")))

    class Response:
        status_code = 200

        def raise_for_status(self):
            return None

        @staticmethod
        def json():
            return {
                "model": server.GROQ_FAST_MODEL,
                "choices": [{"message": {"content": "SimplyVora is a practical lifestyle resource."}}],
            }

    def fake_post(url, headers, json, timeout):
        captured.update(json)
        return Response()

    monkeypatch.setattr(server.requests, "post", fake_post)
    response = app.test_client().post(
        "/chat",
        json={"message": "What is SimplyVora?", "mode": "auto"},
    )
    assert response.status_code == 200
    assert response.json["mode"] == "Hybrid LLM"
    assert captured["model"] == server.GROQ_FAST_MODEL
    context = captured["messages"][0]["content"]
    assert "local_result" in context
    assert "SimplyVora is" in context


def test_json_and_html_syntax_checks():
    coding = CodingIntelligence()
    invalid_json = coding.analyze_code('{"ok": true,}', "settings.json")
    assert invalid_json["syntax_valid"] is False
    assert any("JSON syntax error" in issue for issue in invalid_json["possible_issues"])

    invalid_html = coding.analyze_code("<html><body><h1>Title</body></html>", "page.html")
    assert invalid_html["syntax_valid"] is False
    assert any("missing a closing tag" in issue for issue in invalid_html["possible_issues"])


def test_local_file_read_search_and_scan(tmp_path):
    assistant = build_orchestrator(tmp_path)
    (tmp_path / "note.txt").write_text("weekly planning note", encoding="utf-8")
    (tmp_path / ".env").write_text("DO_NOT_READ=true", encoding="utf-8")

    read = assistant.execute("read the file note.txt")
    assert "weekly planning note" in read["local_response"]

    searched = assistant.execute("search my files for planning")
    assert "note.txt" in searched["local_response"]
    assert "DO_NOT_READ" not in searched["local_response"]

    listed = assistant.execute("list my files")
    assert "note.txt" in listed["local_response"]
    assert ".env" not in listed["local_response"]


def test_chat_history_redacts_secrets_and_obeys_cap(tmp_path):
    history = JarvisChatHistory(str(tmp_path / "chat-history.json"), max_messages=3)
    history.save_chat_turn(
        "GROQ_API_KEY=history-sentinel\n"
        "-----BEGIN PRIVATE KEY-----\ndemo-private-material\n-----END PRIVATE KEY-----",
        "Authorization: Bearer demo-secret",
    )
    initial_file = (tmp_path / "chat-history.json").read_text(encoding="utf-8")
    assert "history-sentinel" not in initial_file
    assert "demo-private-material" not in initial_file
    assert "demo-secret" not in initial_file
    history.save_chat_turn("Second question", "Second answer")

    messages = history.get_chat_history()
    assert len(messages) == 3
    assert all("history-sentinel" not in item["content"] for item in messages)
    assert all("demo-private-material" not in item["content"] for item in messages)
    assert all("demo-secret" not in item["content"] for item in messages)
    raw_history = (tmp_path / "chat-history.json").read_text(encoding="utf-8")
    assert "history-sentinel" not in raw_history
    assert "demo-private-material" not in raw_history
    assert "demo-secret" not in raw_history


def test_history_api_persists_and_clears_chat(monkeypatch, tmp_path):
    import jarvis.server as server

    monkeypatch.setattr(server, "GROQ_API_KEY", "")
    monkeypatch.setattr(server, "OPENROUTER_API_KEY", "")
    monkeypatch.setattr(server, "memory", JarvisMemory(str(tmp_path / "memories.json")))
    monkeypatch.setattr(server.orchestrator, "memory", server.memory)
    history_path = tmp_path / "history.json"
    monkeypatch.setattr(server, "chat_history", JarvisChatHistory(str(history_path)))
    client = app.test_client()

    result = client.post(
        "/chat",
        json={"message": "Can you explain GROQ_API_KEY=history-sentinel?"},
    )
    assert result.status_code == 200
    monkeypatch.setattr(server, "chat_history", JarvisChatHistory(str(history_path)))
    history = client.get("/api/history")
    assert history.status_code == 200
    assert history.headers["Cache-Control"] == "no-store"
    assert history.json["count"] == 2
    assert "history-sentinel" not in str(history.json)
    assert "[REDACTED]" in str(history.json)

    cleared = client.post("/api/history/clear")
    assert cleared.status_code == 200
    assert cleared.json["success"] is True
    assert client.get("/api/history").json == {"count": 0, "messages": []}
