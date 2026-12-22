from io import BytesIO
import json
import struct
import zlib

from jarvis.coding_intelligence import CodingIntelligence
from jarvis.auth import JarvisAuth
from jarvis.memory_engine import JarvisChatHistory, JarvisConversations, JarvisMemory
from jarvis.orchestrator import JarvisOrchestrator
from jarvis.self_upgrade import SelfUpgradeProposals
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
    assert "I’m Jarvis-Vora" in status["local_response"]
    assert "online in Local Autonomous mode" in status["local_response"]
    assert "1 saved memory entry" in status["local_response"]
    for module in (
        "Memory Engine", "Knowledge Base", "Web Intelligence",
        "Coding Intelligence", "File Intelligence", "Groq: off", "OpenRouter: off",
        "diagnose https://simplyvora.com",
    ):
        assert module in status["local_response"]
    hybrid_status = assistant.execute(
        "status", hybrid=True, groq_configured=True, openrouter_configured=False
    )["local_response"]
    assert "online in Hybrid LLM mode" in hybrid_status
    assert "Groq: ready" in hybrid_status
    assert "OpenRouter: off" in hybrid_status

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

    server, _store = isolate_conversations(monkeypatch, tmp_path)
    captured = []
    monkeypatch.setattr(server, "GROQ_API_KEY", "test-key")
    monkeypatch.setattr(server, "OPENROUTER_API_KEY", "")
    conversation_id = server.conversations.create_conversation()["id"]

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
        captured.append(json)
        return Response()

    monkeypatch.setattr(server.requests, "post", fake_post)
    client = app.test_client()
    response = client.post(
        "/chat",
        json={"message": "What is SimplyVora?", "mode": "auto", "conversation_id": conversation_id},
    )
    follow_up = client.post(
        "/chat",
        json={"message": "Tell me more about it.", "mode": "auto", "conversation_id": conversation_id},
    )
    assert response.status_code == 200
    assert follow_up.status_code == 200
    assert response.json["mode"] == "Hybrid LLM"
    assert captured[0]["model"] == server.GROQ_FAST_MODEL
    context = captured[0]["messages"][0]["content"]
    assert "local_result" in context
    assert "SimplyVora is" in context
    assert {"role": "user", "content": "What is SimplyVora?"} in captured[1]["messages"]
    assert {"role": "assistant", "content": "SimplyVora is a practical lifestyle resource."} in captured[1]["messages"]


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


def test_secret_redaction_preserves_prose_and_removes_credentials():
    prose = "Full visual analysis is ready when a vision-capable API key is configured."
    assert JarvisChatHistory.redact_secrets(prose) == prose
    content = (
        "GROQ_API_KEY=history-sentinel "
        "OPENROUTER_API_KEY: sk-or-1234567890abcdefghijkl "
        "Bearer demo-secret-value"
    )
    redacted = JarvisChatHistory.redact_secrets(content)
    assert "history-sentinel" not in redacted
    assert "sk-or-1234567890abcdefghijkl" not in redacted
    assert "demo-secret-value" not in redacted


def test_conversation_storage_redacts_secrets(tmp_path):
    store = JarvisConversations(str(tmp_path / "conversations.json"))
    conversation = store.create_conversation()
    store.save_turn(
        conversation["id"],
        "GROQ_API_KEY=thread-sentinel",
        "Authorization: Bearer test-secret-token",
        attachments=[{
            "id": "a" * 32,
            "name": "OPENROUTER_API_KEY=filename-secret.txt",
            "kind": "file",
            "size_bytes": 4,
        }],
    )
    saved_file = (tmp_path / "conversations.json").read_text(encoding="utf-8")
    assert "thread-sentinel" not in saved_file
    assert "test-secret-token" not in saved_file
    assert "filename-secret" not in saved_file
    assert "[REDACTED]" in store.get_conversation(conversation["id"])["messages"][0]["attachments"][0]["name"]


def test_conversation_store_migrates_legacy_history_once(tmp_path):
    store = JarvisConversations(str(tmp_path / "conversations.json"))
    conversation = store.create_conversation()
    legacy = [
        {"role": "user", "content": "Please review my site", "created_at": "2026-01-01T00:00:00Z"},
        {"role": "assistant", "content": "I can help with that.", "created_at": "2026-01-01T00:00:01Z"},
    ]
    assert store.import_legacy_history(conversation["id"], legacy) is True
    assert store.import_legacy_history(conversation["id"], []) is False
    migrated = store.get_conversation(conversation["id"])
    assert migrated["title"] == "Please review my site"
    assert len(migrated["messages"]) == 2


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


def isolate_conversations(monkeypatch, tmp_path):
    import jarvis.server as server

    store = JarvisConversations(str(tmp_path / "conversations.json"))
    monkeypatch.setattr(server, "conversations", store)
    monkeypatch.setattr(server, "DEFAULT_CONVERSATION_ID", store.ensure_default())
    monkeypatch.setattr(server, "chat_history", JarvisChatHistory(str(tmp_path / "chat-history.json")))
    monkeypatch.setattr(server, "memory", JarvisMemory(str(tmp_path / "memories.json")))
    monkeypatch.setattr(server.orchestrator, "memory", server.memory)
    monkeypatch.setattr(server, "GROQ_API_KEY", "")
    monkeypatch.setattr(server, "OPENROUTER_API_KEY", "")
    return server, store


def test_conversation_threads_create_title_load_and_delete(monkeypatch, tmp_path):
    server, _store = isolate_conversations(monkeypatch, tmp_path)
    client = app.test_client()

    created = client.post("/api/conversations")
    assert created.status_code == 201
    conversation_id = created.json["id"]
    response = client.post(
        "/chat",
        json={"message": "Help me plan my week", "conversation_id": conversation_id},
    )
    assert response.status_code == 200
    loaded = client.get(f"/api/conversations/{conversation_id}")
    assert loaded.status_code == 200
    assert loaded.json["title"] == "Help me plan my week"
    assert [item["role"] for item in loaded.json["messages"]] == ["user", "assistant"]
    listed = client.get("/api/conversations")
    assert listed.json["conversations"][0]["id"] == conversation_id
    assistant_id = loaded.json["messages"][1]["id"]
    feedback = client.patch(
        f"/api/conversations/{conversation_id}/messages/{assistant_id}",
        json={"feedback": "up"},
    )
    assert feedback.json["success"] is True
    assert client.get(f"/api/conversations/{conversation_id}").json["messages"][1]["feedback"] == "up"
    assert client.delete(
        f"/api/conversations/{conversation_id}/messages/{assistant_id}"
    ).json["success"] is True
    assert len(client.get(f"/api/conversations/{conversation_id}").json["messages"]) == 1
    assert client.delete(f"/api/conversations/{conversation_id}").json["success"] is True
    assert client.get(f"/api/conversations/{conversation_id}").status_code == 404


def test_upload_validates_files_inspects_code_and_serves_image(monkeypatch, tmp_path):
    _server, _store = isolate_conversations(monkeypatch, tmp_path)
    client = app.test_client()

    unsupported = client.post(
        "/api/upload",
        data={"file": (BytesIO(b"no"), "payload.exe")},
        content_type="multipart/form-data",
    )
    assert unsupported.status_code == 415
    invalid_image = client.post(
        "/api/upload",
        data={"file": (BytesIO(b"not an image"), "photo.png")},
        content_type="multipart/form-data",
    )
    assert invalid_image.status_code == 400

    code = client.post(
        "/api/upload",
        data={"file": (BytesIO(b"def greet(:\n    return 'hi'\n"), "sample.py")},
        content_type="multipart/form-data",
    )
    assert code.status_code == 201
    conversation_id = client.post("/api/conversations").json["id"]
    response = client.post("/chat", json={
        "message": "",
        "conversation_id": conversation_id,
        "attachments": [{"id": code.json["id"]}],
    })
    assert response.status_code == 200
    assert "Syntax check failed" in response.json["response"]
    saved = client.get(f"/api/conversations/{conversation_id}").json
    assert saved["messages"][0]["attachments"][0]["name"] == "sample.py"

    def png_chunk(kind, payload):
        crc = zlib.crc32(kind + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", crc)

    header = struct.pack(">IIBBBBB", 8, 6, 8, 6, 0, 0, 0)
    png = (
        b"\x89PNG\r\n\x1a\n"
        + png_chunk(b"IHDR", header)
        + png_chunk(b"IDAT", zlib.compress(b"\x00" + b"\x00" * 32))
        + png_chunk(b"IEND", b"")
    )
    image = client.post(
        "/api/upload",
        data={"file": (BytesIO(png), "photo.png")},
        content_type="multipart/form-data",
    )
    assert image.status_code == 201
    assert (image.json["width"], image.json["height"], image.json["format"]) == (8, 6, "PNG")
    served = client.get(image.json["url"])
    assert served.status_code == 200
    assert served.headers["X-Content-Type-Options"] == "nosniff"
    image_response = client.post("/chat", json={
        "message": "",
        "conversation_id": conversation_id,
        "attachments": [{"id": image.json["id"]}],
    })
    assert "Full visual analysis becomes available" in image_response.json["response"]
    thread = client.get(f"/api/conversations/{conversation_id}").json
    assert thread["messages"][-2]["attachments"][0]["kind"] == "image"


def test_uploaded_file_size_limit(monkeypatch):
    import jarvis.server as server

    client = app.test_client()
    monkeypatch.setattr(server, "UPLOAD_MAX_BYTES", 8)
    response = client.post(
        "/api/upload",
        data={"file": (BytesIO(b"123456789"), "notes.txt")},
        content_type="multipart/form-data",
    )
    assert response.status_code == 413


def build_auth_for_server(monkeypatch, tmp_path, *, inactivity_days=7):
    import jarvis.server as server

    monkeypatch.setenv("JARVIS_OWNER_PASSCODE", "owner-passcode-test")
    monkeypatch.setenv("JARVIS_OWNER_VOICE_PHRASE", "Simply Vora opens the door")
    auth = JarvisAuth(
        str(tmp_path / "users.json"),
        secret="test-session-secret",
        enabled=True,
        inactivity_days=inactivity_days,
    )
    monkeypatch.setattr(server, "auth", auth)
    monkeypatch.setattr(server, "conversations", JarvisConversations(str(tmp_path / "conversations.json")))
    monkeypatch.setattr(server, "upgrade_proposals", SelfUpgradeProposals(str(tmp_path / "upgrades.json")))
    monkeypatch.setattr(server, "chat_history", JarvisChatHistory(str(tmp_path / "legacy-history.json")))
    monkeypatch.setattr(server, "memory", JarvisMemory(str(tmp_path / "owner-memory.json")))
    monkeypatch.setattr(server.orchestrator, "memory", server.memory)
    monkeypatch.setattr(server, "DEFAULT_CONVERSATION_ID", server.conversations.ensure_default("owner"))
    monkeypatch.setattr(server, "GROQ_API_KEY", "")
    monkeypatch.setattr(server, "OPENROUTER_API_KEY", "")
    server.memory.remember("owner", "The owner private project is Blue Heron.")
    return server, auth


def test_auth_roles_isolate_conversations_memories_and_owner_integrations(monkeypatch, tmp_path):
    server, auth = build_auth_for_server(monkeypatch, tmp_path)
    client = app.test_client()
    owner_login = client.post("/api/auth/login", json={
        "username": "owner", "passcode": "owner-passcode-test",
    })
    assert owner_login.status_code == 200
    owner_thread = client.post("/api/conversations")
    assert owner_thread.status_code == 201
    owner_id = owner_thread.json["id"]
    owner_upload = client.post(
        "/api/upload",
        data={"file": (BytesIO(b"owner-only"), "owner.txt")},
        content_type="multipart/form-data",
    )
    assert owner_upload.status_code == 201
    assert client.get("/api/integrations").status_code == 200
    assert client.get("/api/upgrades").status_code == 200

    trusted = auth.create_user("family", "trusted", "trusted-passcode")
    guest = auth.create_user("friend", "guest", "guest-passcode", daily_limit=1)
    assert client.get("/api/auth/users").status_code == 200
    assert client.get("/api/auth/invites").status_code == 405

    family_client = app.test_client()
    assert family_client.post("/api/auth/login", json={
        "username": "family", "passcode": "trusted-passcode",
    }).status_code == 200
    assert family_client.get("/api/integrations").status_code == 403
    assert family_client.get("/api/upgrades").status_code == 403
    assert family_client.get("/api/conversations").json["conversations"] == []
    assert family_client.post("/chat", json={"message": "I prefer mint tea"}).status_code == 200
    recall = family_client.post("/chat", json={"message": "What do you remember?"})
    assert "I prefer mint tea" in recall.json["response"]
    assert "Blue Heron" not in recall.json["response"]
    private_file = family_client.post("/chat", json={"message": "Read the file README.md"})
    assert "project-file browsing is available only to the owner" in private_file.json["response"]
    assert family_client.get(f"/api/conversations/{owner_id}").status_code == 404
    assert family_client.get(owner_upload.json["url"]).status_code == 404

    friend_client = app.test_client()
    assert friend_client.post("/api/auth/login", json={
        "username": "friend", "passcode": "guest-passcode",
    }).status_code == 200
    first = friend_client.post("/chat", json={"message": "Hello", "mode": "deep"})
    assert first.status_code == 200
    assert first.json["mode"] == "Local Autonomous"
    assert friend_client.post("/chat", json={"message": "One more"}).status_code == 429
    assert auth.find_user("family")["role"] == "trusted"
    assert auth.find_user("friend")["role"] == "guest"


def test_auth_voice_phrase_normalization_and_inactivity_reverification(monkeypatch, tmp_path):
    _server, auth = build_auth_for_server(monkeypatch, tmp_path)
    client = app.test_client()
    user = auth.find_user("owner")
    data = json.loads((tmp_path / "users.json").read_text(encoding="utf-8"))
    for saved in data["users"]:
        if saved["id"] == user["id"]:
            saved["last_active_at"] = "2026-01-01T00:00:00Z"
    (tmp_path / "users.json").write_text(json.dumps(data), encoding="utf-8")

    wrong = client.post("/api/auth/login", json={
        "username": "owner", "passcode": "owner-passcode-test",
    })
    assert wrong.status_code == 401
    assert wrong.json["voice_required"] is True
    assert wrong.json["voice_phrase_prompt"] == "Simply Vora opens the door"
    unlocked = client.post("/api/auth/login", json={
        "username": "owner",
        "passcode": "owner-passcode-test",
        "voice_phrase": "SIMPLY, VORA opens the door!",
        "voice_verified": True,
    })
    assert unlocked.status_code == 200
    assert unlocked.json["user"]["role"] == "owner"
    serialized = (tmp_path / "users.json").read_text(encoding="utf-8")
    assert "owner-passcode-test" not in serialized
    assert "Simply Vora opens the door" in serialized


def test_integrations_and_approval_gated_upgrade_proposals(monkeypatch, tmp_path):
    server, _auth = build_auth_for_server(monkeypatch, tmp_path)
    client = app.test_client()
    client.post("/api/auth/login", json={
        "username": "owner", "passcode": "owner-passcode-test",
    })
    assert client.get("/api/integrations").json["integrations"][0]["status"] == "Not Configured"
    gmail = client.get("/api/integrations").json["integrations"][-1]
    assert gmail["status"] == "Planned / Not Connected"

    created = client.post("/api/upgrades/propose", json={
        "goal": "Add a safe greeting",
        "target_files": ["jarvis/orchestrator.py", "../outside.py"],
        "risk_level": "low",
        "plan": "Prepare a diff and run the test suite.",
    })
    assert created.status_code == 201
    proposal = created.json["proposal"]
    assert proposal["target_files"] == ["jarvis/orchestrator.py"]
    assert client.post(
        f"/api/upgrades/{proposal['id']}/decision", json={"decision": "approve"}
    ).json["proposal"]["execution"].startswith("Not executed")

    rejected = client.post("/api/upgrades/propose", json={
        "goal": "Improve accessibility",
        "target_files": ["jarvis/templates/index.html"],
        "risk_level": "medium",
        "plan": "Review keyboard and screen-reader access.",
    })
    rejected_id = rejected.json["proposal"]["id"]
    decision = client.post(
        f"/api/upgrades/{rejected_id}/decision", json={"decision": "reject"}
    )
    assert decision.json["proposal"]["status"] == "rejected"

    family = _auth.create_user("trusted-one", "trusted", "trusted-passcode")
    trusted_client = app.test_client()
    trusted_client.post("/api/auth/login", json={
        "username": "trusted-one", "passcode": "trusted-passcode",
    })
    assert trusted_client.get("/api/integrations").status_code == 403
    assert trusted_client.post("/api/upgrades/propose", json={}).status_code == 403
    assert family["role"] == "trusted"


def test_chat_upgrade_request_creates_proposal_without_modifying_files(monkeypatch, tmp_path):
    server, _auth = build_auth_for_server(monkeypatch, tmp_path)
    client = app.test_client()
    client.post("/api/auth/login", json={
        "username": "owner", "passcode": "owner-passcode-test",
    })
    conversation_id = client.post("/api/conversations").json["id"]
    response = client.post("/chat", json={
        "message": "Please upgrade yourself to improve your abilities",
        "conversation_id": conversation_id,
    })
    assert response.status_code == 200
    assert "will not modify live files" in response.json["response"]
    proposals = client.get("/api/upgrades").json["proposals"]
    assert len(proposals) == 1
    assert proposals[0]["status"] == "pending"


def test_invite_endpoint_returns_one_time_passcode_but_stores_only_hash(monkeypatch, tmp_path):
    server, _auth = build_auth_for_server(monkeypatch, tmp_path)
    client = app.test_client()
    client.post("/api/auth/login", json={
        "username": "owner", "passcode": "owner-passcode-test",
    })
    invited = client.post("/api/auth/invites", json={
        "username": "new-guest",
        "role": "guest",
        "daily_limit": 4,
    })
    assert invited.status_code == 201
    assert len(invited.json["passcode"]) >= 8
    assert invited.json["voice_phrase"]
    saved = (tmp_path / "users.json").read_text(encoding="utf-8")
    assert invited.json["passcode"] not in saved
    assert invited.json["voice_phrase"] in saved
