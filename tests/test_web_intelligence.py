from urllib.parse import urlparse

from jarvis.web_intelligence import WebIntelligence


class FakeResponse:
    def __init__(self, body, status=200, headers=None, url="https://example.com/"):
        self._body = body.encode() if isinstance(body, str) else body
        self.status_code = status
        self.headers = headers or {"Content-Type": "text/html; charset=utf-8"}
        self.url = url
        self.encoding = "utf-8"
        self.closed = False

    @property
    def text(self):
        return self._body.decode()

    def iter_content(self, chunk_size=16384):
        yield self._body

    def close(self):
        self.closed = True

    def raise_for_status(self):
        return None


def test_diagnose_url_reports_seo_evidence_and_fixes(monkeypatch):
    web = WebIntelligence()
    monkeypatch.setattr(web, "_resolve_host", lambda hostname: {"93.184.216.34"})
    html = "<html><head></head><body><h1>Welcome</h1><p>Useful page content.</p></body></html>"
    web.session.get = lambda *args, **kwargs: FakeResponse(html)

    result = web.diagnose_url("https://example.com/")
    assert result["success"] is True
    assert result["evidence_found"]["status_code"] == 200
    assert "The document has no non-empty <title>." in result["root_cause_diagnosis"]
    assert "meta description" in result["root_cause_diagnosis"][1].lower()
    assert any(item.get("patch", "").startswith("<title>") for item in result["concrete_fixes"])


def test_research_handles_mocked_search_and_page_fetch(monkeypatch):
    web = WebIntelligence()
    monkeypatch.setattr(web, "_resolve_host", lambda hostname: {"93.184.216.34"})
    search_html = """
      <div class="result">
        <a class="result__a" href="https://example.com/article">Example article</a>
        <a class="result__snippet">A useful summary.</a>
      </div>
    """
    page_html = (
        "<html><head><title>Research Page</title>"
        '<meta name="description" content="A research page"></head>'
        "<body><h1>Research</h1><p>This is verified page content with relevant evidence.</p></body></html>"
    )

    def mock_get(url, **kwargs):
        if urlparse(url).hostname == "html.duckduckgo.com":
            return FakeResponse(search_html, url=url)
        return FakeResponse(page_html, url=url)

    web.session.get = mock_get
    result = web.advanced_research("local test query", max_results=1)
    assert result["status"] == "success"
    assert len(result["evidence_found"]) == 1
    assert "verified page content" in result["evidence_found"][0]["content"]
    assert "example.com/article" in result["formatted_report"]


def test_bad_urls_return_structured_diagnosis(monkeypatch):
    web = WebIntelligence()
    result = web.diagnose_url("file:///etc/passwd")
    assert result["success"] is False
    assert result["root_cause_diagnosis"]
    assert result["concrete_fixes"]

    monkeypatch.setattr(web, "_resolve_host", lambda hostname: {"127.0.0.1"})
    private = web.fetch_page("http://127.0.0.1/")
    assert private["success"] is False
    assert "Private" in private["error"]


def test_diagnose_url_reports_broken_external_link(monkeypatch):
    web = WebIntelligence()
    monkeypatch.setattr(web, "_resolve_host", lambda hostname: {"93.184.216.34"})
    html = (
        '<html lang="en"><head><meta charset="utf-8"><title>Okay</title>'
        '<meta name="description" content="Description"></head><body>'
        "<h1>Page</h1><a href='https://outside.example/missing'>Reference</a>"
        "</body></html>"
    )

    def mock_get(url, **kwargs):
        if url.endswith("/missing"):
            return FakeResponse("<html></html>", status=404, url=url)
        return FakeResponse(html, url=url)

    web.session.get = mock_get
    result = web.diagnose_url("https://example.com/")
    broken = result["evidence_found"]["broken_links"]
    assert len(broken) == 1
    assert broken[0]["scope"] == "external"
    assert broken[0]["status_code"] == 404
    assert any(item["issue"] == "Broken links" for item in result["concrete_fixes"])


def test_response_size_is_bounded(monkeypatch):
    web = WebIntelligence()
    web.MAX_RESPONSE_BYTES = 16
    monkeypatch.setattr(web, "_resolve_host", lambda hostname: {"93.184.216.34"})
    web.session.get = lambda *args, **kwargs: FakeResponse(b"x" * 17)
    result = web.fetch_page("https://example.com/")
    assert result["success"] is False
    assert "size limit" in result["error"]
