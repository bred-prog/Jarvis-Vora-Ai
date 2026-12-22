import re
from datetime import datetime
from urllib.parse import unquote, urlparse

import requests
from bs4 import BeautifulSoup


class WebIntelligence:
    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "Mozilla/5.0 (compatible; SimplyVora-Jarvis/1.0)"
        })

    def clean_text(self, text):
        if not text:
            return ""
        replacements = {
            "â€™": "’", "â€˜": "‘", "â€œ": "“", "â€": "”",
            "â€“": "–", "â€”": "—", "â€¦": "…", "Â": "",
        }
        for broken, correct in replacements.items():
            text = text.replace(broken, correct)
        return re.sub(r"\s+", " ", text).strip()

    def clean_result_url(self, url):
        if not url:
            return ""
        decoded = unquote(url)
        if "uddg=" in decoded:
            decoded = decoded.split("uddg=", 1)[1].split("&", 1)[0]
        if decoded.startswith("//"):
            decoded = "https:" + decoded
        parsed = urlparse(decoded)
        return decoded if parsed.scheme in ("http", "https") else ""

    def search(self, query, max_results=5):
        try:
            response = self.session.get(
                "https://html.duckduckgo.com/html/",
                params={"q": query},
                timeout=20,
            )
            response.raise_for_status()
        except requests.RequestException as exc:
            return [{"title": "Search error", "url": "", "snippet": "", "error": str(exc)}]

        soup = BeautifulSoup(response.text, "html.parser")
        results = []
        for result in soup.select(".result"):
            link = result.select_one(".result__a")
            if not link:
                continue
            url = self.clean_result_url(link.get("href", ""))
            if not url:
                continue
            snippet_element = result.select_one(".result__snippet")
            snippet = self.clean_text(snippet_element.get_text(" ", strip=True)) if snippet_element else ""
            results.append({
                "title": self.clean_text(link.get_text(" ", strip=True)),
                "url": url,
                "snippet": snippet,
            })
        return results[:max_results]

    def fetch_page(self, url, max_chars=12000):
        try:
            response = self.session.get(url, timeout=20, allow_redirects=True)
            response.raise_for_status()
        except requests.RequestException as exc:
            return {"success": False, "url": url, "error": str(exc)}
        if "text/html" not in response.headers.get("Content-Type", "").lower():
            return {"success": False, "url": url, "error": "Page is not HTML."}
        soup = BeautifulSoup(response.text, "html.parser")
        for tag in soup(["script", "style", "noscript", "svg", "nav", "footer", "header", "form", "iframe"]):
            tag.decompose()
        title = self.clean_text(soup.title.get_text(" ", strip=True)) if soup.title else ""
        container = soup.find("article") or soup.find("main") or soup.find("body")
        if not container:
            return {"success": False, "url": url, "error": "No readable page content found."}
        pieces = []
        for element in container.find_all(["h1", "h2", "h3", "h4", "p", "li"]):
            text = self.clean_text(element.get_text(" ", strip=True))
            if text and len(text) >= 20:
                pieces.append(text)
        domain = urlparse(response.url).netloc
        return {
            "success": True,
            "url": response.url,
            "title": title,
            "domain": domain,
            "source_type": self.classify_source(response.url),
            "content": "\n".join(pieces)[:max_chars],
            "retrieved_at": datetime.utcnow().isoformat() + "Z",
        }

    def classify_source(self, url):
        domain = urlparse(url).netloc.lower().replace("www.", "")
        if domain.endswith((".gov", ".gov.uk", ".gov.ng", ".gov.au", ".gc.ca")):
            return "government"
        if domain.endswith((".edu", ".ac.uk", ".edu.au", ".ac.nz")):
            return "academic"
        if domain in ("reuters.com", "apnews.com", "bbc.com", "bbc.co.uk", "nytimes.com"):
            return "major_news"
        if domain in ("developer.mozilla.org", "docs.python.org", "developer.wordpress.org",
                      "developers.google.com", "developers.facebook.com"):
            return "technical_documentation"
        if domain == "simplyvora.com":
            return "official_simplyvora"
        return "general_web"

    def advanced_research(self, query, max_results=3, max_chars_per_page=8000):
        search_results = self.search(query, max_results=max_results)
        findings = []
        for result in search_results:
            if not result.get("url"):
                continue
            page = self.fetch_page(result["url"], max_chars=max_chars_per_page)
            findings.append({"search_result": result, "page": page})
        citations = []
        evidence_findings = []
        for index, item in enumerate(findings, start=1):
            page = item["page"]
            search = item["search_result"]
            if not page.get("success"):
                continue
            evidence_id = f"E{index:03d}"
            citations.append({
                "evidence_id": evidence_id,
                "title": search.get("title", ""),
                "url": page.get("url", search.get("url", "")),
                "domain": page.get("domain", ""),
                "source_type": page.get("source_type", ""),
            })
            evidence_findings.append({
                "evidence_id": evidence_id,
                "finding": page.get("content", "")[:1200],
                "confidence": "high" if page.get("source_type") in ("government", "academic", "technical_documentation") else "moderate",
            })
        conclusion = (
            f"Research retrieved {len(evidence_findings)} usable evidence records."
            if evidence_findings
            else "The available research did not provide usable evidence."
        )
        return {
            "status": "success",
            "query": query,
            "findings": evidence_findings,
            "evidence_registry": citations,
            "coverage": {"coverage_score": 100 if evidence_findings else 0},
            "conflicts": [],
            "synthesis": {"finding_count": len(evidence_findings)},
            "conclusion": {"conclusion": conclusion, "confidence": "moderate" if evidence_findings else "low"},
            "citation_report": {
                "query": query,
                "findings": evidence_findings,
                "citations": citations,
                "summary": {
                    "conclusion": conclusion,
                    "confidence": "moderate" if evidence_findings else "low",
                    "coverage_score": 100 if evidence_findings else 0,
                    "finding_count": len(evidence_findings),
                    "citation_count": len(citations),
                    "conflict_count": 0,
                },
                "conflicts": [],
            },
            "formatted_report": self.format_report(query, evidence_findings, citations, conclusion),
        }

    def format_report(self, query, findings, citations, conclusion):
        lines = [f"RESEARCH REPORT: {query}", "", "CONCLUSION", conclusion, "", "EVIDENCE FINDINGS"]
        for finding in findings:
            lines.append(f"[{finding['evidence_id']}] ({finding['confidence']}) {finding['finding']}")
        lines.extend(["", "SOURCES"])
        for citation in citations:
            lines.append(
                f"[{citation['evidence_id']}] {citation['title']} "
                f"({citation['domain']}) — {citation['url']}"
            )
        return "\n".join(lines)

    def formatted_source_aware_research(self, query):
        return self.advanced_research(query).get("formatted_report", "")

    def source_aware_research(self, query):
        return self.advanced_research(query)

    def research(self, query, max_results=3, max_chars_per_page=8000):
        return {
            "query": query,
            "results": [
                item for item in (
                    {"search_result": result, "page": self.fetch_page(result["url"], max_chars=max_chars_per_page)}
                    for result in self.search(query, max_results=max_results)
                    if result.get("url")
                )
            ],
        }
