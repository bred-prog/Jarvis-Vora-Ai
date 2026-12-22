import xml.etree.ElementTree as ET
import ipaddress
import re
import socket
import time
from datetime import datetime, timezone
from urllib.parse import parse_qs, unquote, urlencode, urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from .tool_router import normalize_url


class WebIntelligence:
    """Bounded HTTP research and website diagnostics without a browser runtime."""

    MAX_RESPONSE_BYTES = 1_000_000
    MAX_VISIBLE_TEXT = 20_000
    MAX_LINK_CHECKS = 15
    MAX_REDIRECTS = 5
    TIMEOUT = (5, 15)
    MAX_SITEMAP_PAGES = 20
    MAX_CHILD_SITEMAPS = 3

    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "Mozilla/5.0 (compatible; SimplyVora-Jarvis/1.0)"
        })

    @staticmethod
    def clean_text(text):
        if not text:
            return ""
        replacements = {
            "â€™": "’", "â€˜": "‘", "â€œ": "“", "â€": "”",
            "â€“": "–", "â€”": "—", "â€¦": "…", "Â": "",
        }
        for broken, correct in replacements.items():
            text = text.replace(broken, correct)
        return re.sub(r"\s+", " ", text).strip()

    @staticmethod
    def _resolve_host(hostname):
        return {item[4][0] for item in socket.getaddrinfo(hostname, None, type=socket.SOCK_STREAM)}

    def _validate_url(self, url):
        cleaned_url = normalize_url(url)
        if not cleaned_url:
            return None, "Only absolute HTTP and HTTPS URLs are supported."
        try:
            parsed = urlparse(cleaned_url)
            hostname = parsed.hostname
            port = parsed.port
        except ValueError as exc:
            return None, f"Invalid URL: {exc}"
        if parsed.scheme not in {"http", "https"} or not hostname:
            return None, "Only absolute HTTP and HTTPS URLs are supported."
        if parsed.username or parsed.password:
            return None, "URLs containing embedded credentials are not allowed."
        if port is not None and not 1 <= port <= 65535:
            return None, "The URL contains an invalid port."
        hostname = hostname.rstrip(".").lower()
        if hostname in {"localhost", "localhost.localdomain"} or hostname.endswith((".localhost", ".local", ".internal")):
            return None, "Local and internal network hosts are not allowed."
        try:
            addresses = self._resolve_host(hostname)
            if not addresses:
                return None, "The hostname did not resolve to an address."
            for address in addresses:
                ip = ipaddress.ip_address(address.split("%", 1)[0])
                if not ip.is_global:
                    return None, "Private, reserved, and local network addresses are not allowed."
        except (OSError, ValueError):
            return None, "The hostname could not be resolved safely."
        return cleaned_url, None

    @staticmethod
    def clean_result_url(url):
        if not url:
            return ""
        try:
            if "uddg=" in url:
                target = parse_qs(urlparse(url).query).get("uddg", [])
                if target:
                    url = unquote(target[0])
        except ValueError:
            return ""
        normalized = normalize_url(url)
        try:
            parsed = urlparse(normalized)
            return normalized if parsed.scheme in {"http", "https"} and parsed.hostname else ""
        except ValueError:
            return ""

    def _get_limited(self, url, max_bytes=None):
        """Fetch one public URL, manually validating redirects and bounding bytes."""
        limit = max_bytes or self.MAX_RESPONSE_BYTES
        current_url = url
        started = time.monotonic()
        response = None
        try:
            for redirect_count in range(self.MAX_REDIRECTS + 1):
                safe_url, error = self._validate_url(current_url)
                if error:
                    return {"success": False, "url": current_url, "error": error}
                response = self.session.get(
                    safe_url,
                    timeout=self.TIMEOUT,
                    allow_redirects=False,
                    stream=True,
                )
                status = response.status_code
                headers = response.headers
                if status in {301, 302, 303, 307, 308}:
                    location = headers.get("Location")
                    response.close()
                    if not location:
                        return {
                            "success": False, "url": current_url,
                            "status_code": status, "error": "Redirect response has no Location header.",
                        }
                    if redirect_count >= self.MAX_REDIRECTS:
                        return {
                            "success": False, "url": current_url,
                            "status_code": status, "error": "Redirect limit exceeded.",
                        }
                    current_url = urljoin(safe_url, location)
                    continue
                content_length = headers.get("Content-Length")
                if content_length:
                    try:
                        if int(content_length) > limit:
                            response.close()
                            return {
                                "success": False, "url": safe_url,
                                "status_code": status,
                                "error": f"Response exceeds the {limit}-byte size limit.",
                            }
                    except ValueError:
                        pass
                chunks = []
                total = 0
                for chunk in response.iter_content(chunk_size=16_384):
                    if not chunk:
                        continue
                    total += len(chunk)
                    if total > limit:
                        response.close()
                        return {
                            "success": False, "url": safe_url,
                            "status_code": status,
                            "error": f"Response exceeds the {limit}-byte size limit.",
                        }
                    chunks.append(chunk)
                body = b"".join(chunks)
                encoding = response.encoding or "utf-8"
                try:
                    text = body.decode(encoding, errors="replace")
                except LookupError:
                    text = body.decode("utf-8", errors="replace")
                elapsed = time.monotonic() - started
                response.close()
                return {
                    "success": True,
                    "url": safe_url,
                    "status_code": status,
                    "headers": headers,
                    "text": text,
                    "response_time_ms": round(elapsed * 1000, 2),
                    "redirect_count": redirect_count,
                }
        except requests.RequestException as exc:
            if response is not None:
                response.close()
            return {
                "success": False,
                "url": current_url,
                "error": f"HTTP request failed: {exc}",
                "response_time_ms": round((time.monotonic() - started) * 1000, 2),
            }
        except (OSError, ValueError, TypeError) as exc:
            if response is not None:
                response.close()
            return {
                "success": False,
                "url": current_url,
                "error": f"Could not inspect URL: {exc}",
                "response_time_ms": round((time.monotonic() - started) * 1000, 2),
            }
        return {"success": False, "url": current_url, "error": "Redirect limit exceeded."}

    def search(self, query, max_results=5):
        try:
            search_url = "https://html.duckduckgo.com/html/?" + urlencode({"q": query})
            fetched = self._get_limited(search_url)
            if not fetched.get("success"):
                return [{"title": "Search error", "url": "", "snippet": "", "error": fetched.get("error", "Search failed.")}]
            if fetched.get("status_code", 500) >= 400:
                return [{
                    "title": "Search error", "url": "", "snippet": "",
                    "error": f"Search service returned HTTP {fetched['status_code']}.",
                }]
            soup = BeautifulSoup(fetched["text"], "html.parser")
            results = []
            for item in soup.select(".result"):
                link = item.select_one(".result__a")
                if not link:
                    continue
                url = self.clean_result_url(link.get("href", ""))
                if not url:
                    continue
                snippet_tag = item.select_one(".result__snippet")
                results.append({
                    "title": self.clean_text(link.get_text(" ", strip=True)),
                    "url": url,
                    "snippet": self.clean_text(snippet_tag.get_text(" ", strip=True)) if snippet_tag else "",
                })
                if len(results) >= max(1, min(int(max_results), 10)):
                    break
            return results
        except (requests.RequestException, ValueError, TypeError) as exc:
            return [{"title": "Search error", "url": "", "snippet": "", "error": str(exc)}]

    def _extract_page(self, fetch_result):
        if not fetch_result.get("success"):
            return dict(fetch_result)
        content_type = fetch_result["headers"].get("Content-Type", "").lower()
        if "text/html" not in content_type and "application/xhtml+xml" not in content_type:
            return {
                "success": False,
                "url": fetch_result["url"],
                "status_code": fetch_result["status_code"],
                "response_time_ms": fetch_result["response_time_ms"],
                "error": f"Response is not HTML (Content-Type: {content_type or 'unknown'}).",
            }
        soup = BeautifulSoup(fetch_result["text"], "html.parser")
        for tag in soup(["script", "style", "noscript", "svg", "nav", "footer", "header", "form", "iframe"]):
            tag.decompose()
        title = self.clean_text(soup.title.get_text(" ", strip=True)) if soup.title else ""
        description_tag = soup.find("meta", attrs={"name": re.compile(r"^description$", re.I)})
        canonical_tag = soup.find("link", attrs={"rel": re.compile(r"\bcanonical\b", re.I)})
        headings = [
            {"level": int(tag.name[1]), "text": self.clean_text(tag.get_text(" ", strip=True))}
            for tag in soup.find_all(re.compile(r"^h[1-6]$"))
            if self.clean_text(tag.get_text(" ", strip=True))
        ][:50]
        links = []
        for tag in soup.find_all("a", href=True):
            href = tag["href"].strip()
            if href and not href.startswith(("#", "mailto:", "tel:", "javascript:")):
                links.append({
                    "text": self.clean_text(tag.get_text(" ", strip=True))[:200],
                    "url": urljoin(fetch_result["url"], href),
                })
        body = soup.body or soup
        visible_text = self.clean_text(body.get_text(" ", strip=True))[:self.MAX_VISIBLE_TEXT]
        return {
            "success": True,
            "url": fetch_result["url"],
            "status_code": fetch_result["status_code"],
            "response_time_ms": fetch_result["response_time_ms"],
            "redirect_count": fetch_result["redirect_count"],
            "title": title,
            "meta_description": self.clean_text(description_tag.get("content", "")) if description_tag else "",
            "canonical": canonical_tag.get("href", "") if canonical_tag else "",
            "meta_tags": {
                tag.get("name", tag.get("property", "")).lower(): tag.get("content", "")
                for tag in soup.find_all("meta")
                if tag.get("name") or tag.get("property")
            },
            "headings": headings,
            "links": links[:100],
            "visible_text": visible_text,
            "content": visible_text,
            "domain": urlparse(fetch_result["url"]).netloc,
            "source_type": self.classify_source(fetch_result["url"]),
            "retrieved_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        }

    def fetch_page(self, url, max_chars=12000):
        result = self._extract_page(self._get_limited(url))
        if result.get("success"):
            result["content"] = result["content"][:max_chars]
            result["visible_text"] = result["visible_text"][:max_chars]
        return result

    @staticmethod
    def _strip_ns(tag):
        return tag.split("}", 1)[-1].lower() if isinstance(tag, str) else ""

    def _parse_sitemap_xml(self, xml_text):
        """Return (child_sitemaps, page_urls) from a sitemap or sitemap index."""
        child_sitemaps = []
        page_urls = []
        try:
            root = ET.fromstring((xml_text or "").strip())
        except ET.ParseError:
            return child_sitemaps, page_urls
        root_name = self._strip_ns(root.tag)
        if root_name == "sitemapindex":
            for node in root.iter():
                if self._strip_ns(node.tag) == "loc" and node.text:
                    loc = node.text.strip()
                    if loc:
                        child_sitemaps.append(loc)
        elif root_name == "urlset":
            for node in root.iter():
                if self._strip_ns(node.tag) == "loc" and node.text:
                    loc = node.text.strip()
                    if loc:
                        page_urls.append(loc)
        return child_sitemaps, page_urls

    def audit_sitemap(self, site_url, max_pages=None):
        """Read-only discovery and bounded audit of same-origin sitemap URLs."""
        limit = max_pages or self.MAX_SITEMAP_PAGES
        parsed = urlparse(site_url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            return {"found": False, "sitemap_url": None, "urls_discovered": 0, "urls_audited": 0, "broken": [], "seo_issues": [], "pages": []}
        base = f"{parsed.scheme}://{parsed.netloc}"
        origin_host = parsed.netloc.lower()

        candidates = []
        try:
            robots = self._get_limited(f"{base}/robots.txt", max_bytes=65536)
            if robots.get("success") and robots.get("status_code", 0) < 400:
                for line in (robots.get("text") or "").splitlines():
                    if line.lower().startswith("sitemap:"):
                        sm_url = line.split(":", 1)[1].strip()
                        if sm_url and sm_url not in candidates:
                            candidates.append(sm_url)
        except Exception:
            pass
        for fallback in (f"{base}/sitemap_index.xml", f"{base}/sitemap.xml"):
            if fallback not in candidates:
                candidates.append(fallback)

        discovered_sitemap = None
        queue = []
        page_urls = []
        seen_pages = set()
        seen_sitemaps = set()

        for sm_url in candidates:
            if urlparse(sm_url).netloc.lower() != origin_host:
                continue
            seen_sitemaps.add(sm_url)
            res = self._get_limited(sm_url, max_bytes=262144)
            if not res.get("success") or res.get("status_code", 0) >= 400:
                continue
            child_sitemaps, urls = self._parse_sitemap_xml(res.get("text", ""))
            if child_sitemaps or urls:
                discovered_sitemap = sm_url
                queue.extend([u for u in child_sitemaps if u not in seen_sitemaps])
                for u in urls:
                    if urlparse(u).netloc.lower() == origin_host and u not in seen_pages:
                        seen_pages.add(u)
                        page_urls.append(u)
                break

        fetched_children = 0
        for child_url in queue:
            if fetched_children >= self.MAX_CHILD_SITEMAPS or len(page_urls) >= limit:
                break
            if urlparse(child_url).netloc.lower() != origin_host or child_url in seen_sitemaps:
                continue
            seen_sitemaps.add(child_url)
            fetched_children += 1
            res = self._get_limited(child_url, max_bytes=262144)
            if not res.get("success") or res.get("status_code", 0) >= 400:
                continue
            _, urls = self._parse_sitemap_xml(res.get("text", ""))
            for u in urls:
                if urlparse(u).netloc.lower() == origin_host and u not in seen_pages:
                    seen_pages.add(u)
                    page_urls.append(u)

        if not discovered_sitemap:
            return {"found": False, "sitemap_url": None, "urls_discovered": 0, "urls_audited": 0, "broken": [], "seo_issues": [], "pages": []}

        pages = []
        broken = []
        seo_issues = []
        for target in page_urls[:limit]:
            res = self._get_limited(target, max_bytes=131072)
            status_code = res.get("status_code")
            if not res.get("success") or (status_code or 0) >= 400:
                item = {
                    "url": target,
                    "status_code": status_code,
                    "error": res.get("error"),
                }
                broken.append(item)
                pages.append(item)
                continue
            info = self._extract_page(res)
            h1_count = sum(h.get("level") == 1 for h in (info.get("headings") or []))
            issues = []
            if not info.get("title"):
                issues.append("missing_title")
            if not info.get("meta_description"):
                issues.append("missing_meta_description")
            if h1_count != 1:
                issues.append(f"h1_count_{h1_count}")
            if not info.get("canonical"):
                issues.append("missing_canonical")
            entry = {
                "url": target,
                "status_code": status_code,
                "title": info.get("title", ""),
                "h1_count": h1_count,
                "has_meta_description": bool(info.get("meta_description")),
                "canonical": info.get("canonical", ""),
                "issues": issues,
            }
            pages.append(entry)
            if issues:
                seo_issues.append({"url": target, "issues": issues})

        return {
            "found": True,
            "sitemap_url": discovered_sitemap,
            "urls_discovered": len(page_urls),
            "urls_audited": len(pages),
            "broken": broken,
            "seo_issues": seo_issues,
            "pages": pages,
        }

    def diagnose_url(self, url):
        fetch_result = self._get_limited(url)
        page = self._extract_page(fetch_result)
        if page.get("success"):
            page["content"] = page["content"][:self.MAX_VISIBLE_TEXT]
            page["visible_text"] = page["visible_text"][:self.MAX_VISIBLE_TEXT]
        if not page.get("success"):
            error = page.get("error", "URL could not be inspected.")
            return {
                "success": False,
                "url": url,
                "evidence_found": {
                    "status_code": page.get("status_code"),
                    "response_time_ms": page.get("response_time_ms"),
                    "error": error,
                },
                "root_cause_diagnosis": [error],
                "concrete_fixes": [{
                    "issue": "URL could not be fetched",
                    "fix": "Confirm the URL is correct, publicly reachable, and serving HTTP(S) without a TLS or redirect error.",
                }],
            }

        html = fetch_result.get("text", "")
        soup = BeautifulSoup(html, "html.parser")
        diagnosis = []
        fixes = []
        if page["status_code"] >= 400:
            diagnosis.append(f"The page returned HTTP {page['status_code']}.")
            fixes.append({"issue": "HTTP error", "fix": "Restore the requested page or configure the intended redirect at the origin server."})
        if not page.get("title"):
            diagnosis.append("The document has no non-empty <title>.")
            fixes.append({
                "issue": "Missing title",
                "fix": "Add a concise, page-specific title in <head>.",
                "patch": "<title>Descriptive page title</title>",
            })
        if not page.get("meta_description"):
            diagnosis.append("The document has no meta description.")
            fixes.append({
                "issue": "Missing meta description",
                "fix": "Add a unique description that accurately summarizes the page.",
                "patch": '<meta name="description" content="A concise, accurate summary of this page.">',
            })
        if not page.get("headings"):
            diagnosis.append("No heading elements were found.")
            fixes.append({"issue": "Missing headings", "fix": "Add one descriptive <h1> and logically nested section headings."})
        elif sum(item["level"] == 1 for item in page["headings"]) != 1:
            diagnosis.append("The page should have exactly one primary <h1> heading.")
            fixes.append({"issue": "H1 structure", "fix": "Use a single page-topic <h1>, followed by headings in a logical hierarchy."})

        html_problems = self._html_problems(html, soup)
        for problem in html_problems:
            diagnosis.append(problem)
            fixes.append({
                "issue": problem,
                "fix": "Correct the document structure and provide accessible, standards-compliant HTML.",
            })

        broken_links = []
        origin = urlparse(page["url"])
        checked = 0
        for link in page.get("links", []):
            parsed_link = urlparse(link["url"])
            if parsed_link.scheme not in {"http", "https"} or not parsed_link.hostname:
                continue
            if checked >= self.MAX_LINK_CHECKS:
                break
            checked += 1
            link_result = self._get_limited(link["url"], max_bytes=131072)
            if not link_result.get("success") or link_result.get("status_code", 0) >= 400:
                broken_links.append({
                    "url": link["url"],
                    "text": link["text"],
                    "status_code": link_result.get("status_code"),
                    "error": link_result.get("error"),
                    "scope": "internal" if parsed_link.netloc.lower() == origin.netloc.lower() else "external",
                })
        if broken_links:
            diagnosis.append(f"{len(broken_links)} of {checked} checked links failed or returned an HTTP error.")
            fixes.append({
                "issue": "Broken links",
                "fix": "Correct the destination URL or remove the link; prioritize internal links because they are site-controlled.",
                "links": broken_links,
            })
        try:
            sitemap_audit = self.audit_sitemap(page["url"])
        except Exception as exc:
            sitemap_audit = {"found": False, "sitemap_url": None, "error": str(exc), "urls_discovered": 0, "urls_audited": 0, "broken": [], "seo_issues": [], "pages": []}
        if sitemap_audit.get("broken"):
            diagnosis.append(f"Sitemap audit found {len(sitemap_audit['broken'])} broken page(s) out of {sitemap_audit['urls_audited']} audited.")
            fixes.append({
                "issue": "Broken sitemap URLs",
                "fix": "Repair, redirect (301), or remove broken URLs from your sitemap.",
                "links": sitemap_audit["broken"],
            })
        if sitemap_audit.get("seo_issues"):
            diagnosis.append(f"Sitemap audit flagged metadata/H1/canonical issues on {len(sitemap_audit['seo_issues'])} of {sitemap_audit['urls_audited']} audited page(s).")
        if not diagnosis:
            diagnosis.append("No common HTTP, metadata, or heading issues were detected in this bounded inspection.")

        return {
            "success": True,
            "url": page["url"],
            "evidence_found": {
                "status_code": page["status_code"],
                "redirect_count": page.get("redirect_count", 0),
                "response_time_ms": page["response_time_ms"],
                "title": page["title"],
                "meta_description": page["meta_description"],
                "canonical": page["canonical"],
                "headings": page["headings"],
                "links_found": len(page["links"]),
                "links_checked": checked,
                "broken_links": broken_links,
                "sitemap_audit": sitemap_audit,
                "common_html_problems": html_problems,
                "visible_text_sample": page["visible_text"][:3000],
            },
            "root_cause_diagnosis": diagnosis,
            "concrete_fixes": fixes,
        }

    @staticmethod
    def _html_problems(html, soup):
        problems = []
        if not html.strip():
            return ["Response body is empty."]
        html_tag = soup.find("html")
        if html_tag is None:
            problems.append("Missing <html> document element.")
        elif not html_tag.get("lang"):
            problems.append("The <html> element is missing a language attribute.")
        if soup.find("head") is None:
            problems.append("Missing <head> element.")
        if soup.find("body") is None:
            problems.append("Missing <body> element.")
        if soup.find("meta", attrs={"charset": True}) is None and not soup.find(
            "meta", attrs={"http-equiv": re.compile(r"content-type", re.I)}
        ):
            problems.append("Missing character encoding declaration.")
        if any(not image.get("alt", "").strip() for image in soup.find_all("img")):
            problems.append("One or more images are missing alternative text.")
        ids = [tag.get("id") for tag in soup.find_all(attrs={"id": True})]
        if len(ids) != len(set(ids)):
            problems.append("Duplicate id attributes were found.")
        return problems

    def classify_source(self, url):
        domain = urlparse(url).netloc.lower().replace("www.", "")
        if domain.endswith((".gov", ".gov.uk", ".gov.ng", ".gov.au", ".gc.ca")):
            return "government"
        if domain.endswith((".edu", ".ac.uk", ".edu.au", ".ac.nz")):
            return "academic"
        if domain in ("reuters.com", "apnews.com", "bbc.com", "bbc.co.uk", "nytimes.com"):
            return "major_news"
        if domain in (
            "developer.mozilla.org", "docs.python.org", "developer.wordpress.org",
            "developers.google.com", "developers.facebook.com",
        ):
            return "technical_documentation"
        if domain == "simplyvora.com":
            return "official_simplyvora"
        return "general_web"

    def advanced_research(self, query, max_results=3, max_chars_per_page=8000):
        results = []
        sources = self.search(query, max_results=max_results)
        for source in sources:
            if not source.get("url"):
                continue
            page = self.fetch_page(source["url"], max_chars=max_chars_per_page)
            results.append({"search_result": source, "page": page})
        evidence = [
            {
                "title": item["page"].get("title") or item["search_result"].get("title", ""),
                "url": item["page"].get("url") or item["search_result"]["url"],
                "status_code": item["page"].get("status_code"),
                "content": item["page"].get("visible_text", ""),
                "error": item["page"].get("error"),
            }
            for item in results
        ]
        usable = [item for item in evidence if item["content"]]
        return {
            "status": "success" if usable else "insufficient_evidence",
            "query": query,
            "results": results,
            "evidence_found": usable,
            "root_cause_diagnosis": [
                f"Retrieved usable page content from {len(usable)} of {len(sources)} search results."
            ],
            "concrete_fixes": [],
            "formatted_report": self.format_research(query, evidence),
        }

    def format_research(self, query, evidence):
        lines = [f"Research: {query}", "", "Evidence found:"]
        if not evidence:
            lines.append("No usable pages could be retrieved; check network availability or retry later.")
        for item in evidence:
            lines.append(f"- {item['title']} ({item.get('status_code') or item.get('error')})")
            lines.append(f"  {item['url']}")
            if item.get("content"):
                lines.append(f"  {item['content'][:1200]}")
        return "\n".join(lines)

    def formatted_source_aware_research(self, query):
        return self.advanced_research(query).get("formatted_report", "")

    def source_aware_research(self, query):
        return self.advanced_research(query)

    def research(self, query, max_results=3, max_chars_per_page=8000):
        return self.advanced_research(query, max_results, max_chars_per_page)
