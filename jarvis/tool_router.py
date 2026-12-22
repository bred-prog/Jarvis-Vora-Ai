import re
from urllib.parse import urlparse


URL_PATTERN = re.compile(r"https?://[^\s<>\"'`]+", re.IGNORECASE)
BARE_DOMAIN_PATTERN = re.compile(
    r"(?<![\w@])(?:[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?\.)+[a-z]{2,}"
    r"(?::\d{1,5})?(?:/[^\s<>\"'`]*)?",
    re.IGNORECASE,
)


def normalize_url(value):
    """Extract and clean a public URL token, adding HTTPS to bare domains."""
    text = str(value or "").strip()
    match = URL_PATTERN.search(text)
    if match:
        candidate = match.group(0)
    else:
        match = BARE_DOMAIN_PATTERN.search(text)
        if not match:
            return ""
        candidate = "https://" + match.group(0)

    candidate = candidate.strip(" \t\r\n\"'`<>")
    while candidate and candidate[-1] in ".,!?;:":
        candidate = candidate[:-1]
    for closing, opening in ((")", "("), ("]", "["), ("}", "{")):
        while candidate.endswith(closing) and candidate.count(closing) > candidate.count(opening):
            candidate = candidate[:-1]
    return candidate


class JarvisToolRouter:
    """Classify a message into a local assistant capability."""

    GREETINGS = {"hi", "hello", "hey", "good morning", "good afternoon", "good evening"}
    STATUS_PHRASES = (
        "status", "system status", "system health",
        "are you online", "are you there",
        "what can you do", "your capabilities",
        "what is your status", "what's your status",
    )
    AUDIT_KEYWORDS = (
        "check", "diagnos", "audit", "inspect", "broken", "seo",
        "robots", "crawl", "index", "speed", "link", "title", "h1",
        "status code",
    )
    SEO_TEXT_FILES = re.compile(
        r"\b(?:robots|ads|app-ads|llms|humans|security)\.txt\b",
        re.IGNORECASE,
    )
    FILE_EXT_URL = re.compile(
        r"^[^/]+\.(?:pdf|docx|doc|csv|txt|json|py|js|md|zip)$",
        re.IGNORECASE,
    )
    MEMORY_RECALL_PHRASES = (
        "what do you remember", "show my memories", "my memories",
        "what have i told you", "remember about me",
    )
    MEMORY_SAVE_PHRASES = (
        "remember that", "remember this", "save that", "save this",
        "store that", "store this", "don't forget",
    )
    PREFERENCE_PATTERNS = (
        r"\bi prefer\b", r"\bi like\b", r"\bi love\b", r"\bi always\b",
        r"\bi usually\b", r"\bmy preference is\b", r"\bplease always\b",
        r"\bmy name is\b", r"\bi work at\b", r"\bi live in\b",
        r"\bmy timezone is\b", r"\bi am based in\b",
    )

    def route(self, message):
        text = str(message).strip().lower()
        if not text:
            return "general_help"
        cleaned = re.sub(r"[?.!,]+$", "", text).strip()
        if cleaned in self.GREETINGS:
            return "greeting"
        if cleaned in self.STATUS_PHRASES:
            return "system_status"

        url = normalize_url(message)
        has_explicit_scheme = "http://" in text or "https://" in text
        bare_target = re.sub(r"^https?://", "", url, flags=re.IGNORECASE) if url else ""
        is_filename_not_url = bool(
            url and not has_explicit_scheme and self.FILE_EXT_URL.match(bare_target)
        )
        effective_url = "" if is_filename_not_url else url

        if effective_url and any(word in text for word in self.AUDIT_KEYWORDS):
            return "url_diagnosis"

        if any(phrase in text for phrase in self.MEMORY_RECALL_PHRASES) and not effective_url:
            return "memory_recall"

        has_question = "?" in text
        is_substantive = len(text) > 120 or "\n" in text
        if not effective_url and not (has_question and is_substantive):
            if any(phrase in text for phrase in self.MEMORY_SAVE_PHRASES):
                return "memory_save"
            if not has_question and len(text) <= 140:
                if any(re.search(pattern, text) for pattern in self.PREFERENCE_PATTERNS):
                    return "memory_save"

        text_without_seo_txt = self.SEO_TEXT_FILES.sub("", text)
        if any(phrase in text for phrase in (
            "read file", "read the file", "open file", "open the file",
            "read document", "my files", "search files", "scan folder",
            "list files", "show files", "scan my files", "search my files",
            "scan this folder",
        )) or any(ext in text_without_seo_txt for ext in (".pdf", ".docx", ".csv", ".txt")):
            return "file_analysis"
        if any(phrase in text for phrase in (
            "research", "search the web", "search online", "look this up",
            "look it up", "find information", "latest information",
            "what is happening",
        )):
            return "web_research"
        if effective_url:
            return "url_diagnosis"
        if any(phrase in text for phrase in (
            "debug", "fix this code", "review this code", "analyze this code",
            "check this code", "explain this code", "coding", "programming",
            "syntax error", "python error", "javascript error",
        )) or "```" in text or re.search(r"\bcode\b", text):
            return "code_analysis"
        if any(word in text for word in (
            "simplyvora", "jarvis", "knowledge base", "your owner", "your goal",
        )):
            return "knowledge_query"
        return "general_help"

    @staticmethod
    def extract_url(message):
        return normalize_url(message) or None

    @staticmethod
    def is_valid_url_shape(url):
        try:
            parsed = urlparse(normalize_url(url))
            return parsed.scheme in {"http", "https"} and bool(parsed.hostname)
        except ValueError:
            return False
