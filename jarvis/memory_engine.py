import json
import os
import re
from datetime import datetime
from datetime import timezone


class JarvisMemory:
    def __init__(self, memory_file):
        self.memory_file = memory_file
        self._ensure_memory_file()

    def _ensure_memory_file(self):
        folder = os.path.dirname(self.memory_file)
        if folder:
            os.makedirs(folder, exist_ok=True)
        if not os.path.exists(self.memory_file):
            self._save({"memories": []})

    def _load(self):
        try:
            with open(self.memory_file, "r", encoding="utf-8") as file:
                return json.load(file)
        except Exception:
            return {"memories": []}

    def _save(self, data):
        temporary_file = self.memory_file + ".tmp"
        with open(temporary_file, "w", encoding="utf-8") as file:
            json.dump(data, file, indent=2, ensure_ascii=False)
        os.replace(temporary_file, self.memory_file)

    def remember(self, category, information, importance="normal"):
        data = self._load()
        memories = data.setdefault("memories", [])
        information = information.strip()
        if not information:
            return False
        for memory in memories:
            if (memory.get("category") == category
                    and memory.get("information", "").lower() == information.lower()):
                return False
        timestamp = datetime.now().isoformat(timespec="seconds")
        memories.append({
            "category": category,
            "information": information,
            "importance": importance,
            "created_at": timestamp,
            "updated_at": timestamp,
        })
        self._save(data)
        return True

    def get_all(self):
        return self._load().get("memories", [])

    def get_relevant(self, query, limit=10):
        memories = self.get_all()
        query_words = {
            word.lower().strip(".,!?;:()[]{}\"'")
            for word in query.split()
            if len(word.strip(".,!?;:()[]{}\"'")) > 2
        }
        scored = []
        for memory in memories:
            text = (
                memory.get("category", "") + " "
                + memory.get("information", "")
            ).lower()
            score = sum(1 for word in query_words if word in text)
            if score:
                scored.append((score, memory))
        scored.sort(key=lambda item: item[0], reverse=True)
        return [memory for _, memory in scored[:limit]]

    def delete_memory(self, information):
        data = self._load()
        memories = data.get("memories", [])
        filtered = [
            memory for memory in memories
            if memory.get("information", "").lower() != information.lower()
        ]
        data["memories"] = filtered
        self._save(data)
        return len(filtered) != len(memories)

    def clear_all(self):
        self._save({"memories": []})


class JarvisChatHistory:
    """Atomic, bounded conversation storage with best-effort secret redaction."""

    MAX_MESSAGES = 100
    MAX_CONTENT_CHARS = 6000
    SECRET_PATTERNS = (
        (
            re.compile(
            r"(?i)\b([A-Z0-9_.-]*(?:API[_ -]?(?:KEY|TOKEN|SECRET)|ACCESS[_ -]?(?:KEY|TOKEN)|"
            r"SESSION[_ -]?TOKEN|TOKEN|SECRET|PASSWORD|PASSWD|AUTHORIZATION|"
            r"PRIVATE[_ -]?KEY|CLIENT[_ -]?SECRET)[A-Z0-9_.-]*)"
            r"[\"']?\s*(?:[:=]|\bis\b)\s*(?:Bearer\s+[A-Za-z0-9._~+/-]+=*|"
            r"\"[^\"]*\"|'[^']*'|[^\s,;]+)"
            ),
            r"\1=[REDACTED]",
        ),
        (
            re.compile(r"(?i)\b(Bearer)\s+[A-Za-z0-9._~+/-]+=*"),
            r"\1 [REDACTED]",
        ),
        (
            re.compile(
            r"(?i)\b(?:gsk_[A-Za-z0-9_-]{12,}|sk-[A-Za-z0-9_-]{16,}|"
            r"gh[pousr]_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]{20,}|"
            r"xox[baprs]-[A-Za-z0-9-]{12,}|AKIA[A-Z0-9]{16})\b"
            ),
            "[REDACTED]",
        ),
        (
            re.compile(r"(?i)\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"),
            "[REDACTED]",
        ),
        (
            re.compile(
                r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----[\s\S]*?"
                r"-----END (?:RSA |EC |OPENSSH )?PRIVATE KEY-----",
                re.IGNORECASE,
            ),
            "[REDACTED PRIVATE KEY]",
        ),
        (
            re.compile(
            r"(?i)([?&](?:access[_-]?token|api[_-]?(?:key|token)|client_secret|"
            r"key|password|secret|token)=)[^&#\s]+"
            ),
            r"\1[REDACTED]",
        ),
    )

    def __init__(self, history_file, max_messages=None, max_content_chars=None):
        self.history_file = history_file
        self.max_messages = max_messages or self.MAX_MESSAGES
        self.max_content_chars = max_content_chars or self.MAX_CONTENT_CHARS
        folder = os.path.dirname(self.history_file)
        if folder:
            os.makedirs(folder, exist_ok=True)

    @classmethod
    def redact_secrets(cls, value):
        text = str(value or "")
        for pattern, replacement in cls.SECRET_PATTERNS:
            text = pattern.sub(replacement, text)
        return text

    def _clean_message(self, message):
        return self.redact_secrets(message)[:self.max_content_chars]

    def _load(self):
        if not os.path.exists(self.history_file):
            return []
        with open(self.history_file, "r", encoding="utf-8") as file:
            data = json.load(file)
        messages = data.get("messages", []) if isinstance(data, dict) else []
        cleaned = []
        for item in messages[-self.max_messages:]:
            if not isinstance(item, dict) or item.get("role") not in {"user", "assistant"}:
                continue
            cleaned.append({
                "role": item["role"],
                "content": self._clean_message(item.get("content", "")),
                "created_at": item.get("created_at", ""),
            })
        if cleaned != messages[-self.max_messages:]:
            self._save(cleaned)
        return cleaned

    def _save(self, messages):
        temporary_file = self.history_file + ".tmp"
        with open(temporary_file, "w", encoding="utf-8") as file:
            json.dump({"messages": messages[-self.max_messages:]}, file, indent=2, ensure_ascii=False)
        os.replace(temporary_file, self.history_file)

    def get_chat_history(self):
        messages = self._load()
        return messages

    def save_chat_turn(self, user_message, assistant_message):
        messages = self._load()
        timestamp = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        messages.extend((
            {
                "role": "user",
                "content": self._clean_message(user_message),
                "created_at": timestamp,
            },
            {
                "role": "assistant",
                "content": self._clean_message(assistant_message),
                "created_at": timestamp,
            },
        ))
        self._save(messages)
        return messages[-2:]

    def clear_chat_history(self):
        self._save([])
