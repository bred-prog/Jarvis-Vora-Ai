from jarvis.tool_router import JarvisToolRouter
from jarvis.coding_intelligence import CodingIntelligence
from jarvis.memory_engine import JarvisMemory
from jarvis.server import app


def test_tool_router():
    router = JarvisToolRouter()
    assert router.route("debug this Python code") == "coding"
    assert router.route("remember this is my preference") == "memory"
    assert router.route("what is a simple morning routine") == "general"


def test_coding_analysis():
    coding = CodingIntelligence()
    result = coding.analyze_code("def hello():\n    return 'hello'\n", "example.py")
    assert result["success"] is True
    assert result["language"] == "Python"
    assert result["line_count"] == 2


def test_memory(tmp_path):
    memory = JarvisMemory(str(tmp_path / "memories.json"))
    assert memory.remember("owner", "Prefer concise answers") is True
    assert memory.remember("owner", "Prefer concise answers") is False
    assert memory.get_relevant("concise")[0]["information"] == "Prefer concise answers"


def test_render_routes():
    client = app.test_client()
    assert client.get("/").status_code == 200
    status = client.get("/status")
    assert status.status_code == 200
    assert status.json["assistant"] == "SimplyVora Jarvis"
