import re
from urllib.parse import urlparse


class JarvisToolRouter:
    """Classify a message into a local assistant capability."""

    GREETINGS = {"hi", "hello", "hey", "good morning", "good afternoon", "good evening"}
    STATUS_PHRASES = (
        "status", "are you online", "are you there", "what can you do",
        "your capabilities", "system health",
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
        if text in self.GREETINGS or re.match(r"^(hi|hello|hey)\b", text):
            return "greeting"
        if any(phrase in text for phrase in self.STATUS_PHRASES):
            return "system_status"
        if any(phrase in text for phrase in self.MEMORY_RECALL_PHRASES):
            return "memory_recall"
        if any(phrase in text for phrase in self.MEMORY_SAVE_PHRASES):
            return "memory_save"
        if any(re.search(pattern, text) for pattern in self.PREFERENCE_PATTERNS):
            return "memory_save"

        urls = re.findall(r"https?://[^\s<>\"']+", str(message), re.IGNORECASE)
        if urls and any(word in text for word in ("check", "diagnos", "audit", "inspect", "broken", "seo")):
            return "url_diagnosis"
        if any(phrase in text for phrase in (
            "read file", "read the file", "open file", "open the file",
            "read document", "my files", "search files", "scan folder",
            "list files", "show files", "scan my files", "search my files",
            "scan this folder",
        )) or any(ext in text for ext in (".pdf", ".docx", ".csv", ".txt")):
            return "file_analysis"
        if any(phrase in text for phrase in (
            "research", "search the web", "search online", "look this up",
            "look it up", "find information", "latest information",
            "what is happening",
        )):
            return "web_research"
        if "http://" in text or "https://" in text:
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
        match = re.search(r"https?://[^\s<>\"']+", str(message), re.IGNORECASE)
        if not match:
            return None
        return match.group(0).rstrip(".,!?;:)")

    @staticmethod
    def is_valid_url_shape(url):
        parsed = urlparse(url or "")
        return parsed.scheme in {"http", "https"} and bool(parsed.hostname)
