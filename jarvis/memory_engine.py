import json
import os
import re
import threading
import uuid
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
                data = json.load(file)
                self.last_load_error = None
                return data
        except FileNotFoundError:
            self.last_load_error = None
            return {"memories": []}
        except Exception as exc:
            import logging
            self.last_load_error = type(exc).__name__
            logging.getLogger(__name__).warning(
                "Memory load failed (%s) for %s",
                type(exc).__name__,
                os.path.basename(self.memory_file),
            )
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
                r"[\"']?\s*[:=]\s*(?:Bearer\s+[A-Za-z0-9._~+/-]{12,}=*|"
                r"\"[A-Za-z0-9._~+/-]{12,}={0,2}\"|'[A-Za-z0-9._~+/-]{12,}={0,2}'|"
                r"[A-Za-z0-9._~+/-]{12,}={0,2})(?=$|[\s,;&?.!])"
            ),
            r"\1=[REDACTED]",
        ),
        (
            re.compile(r"(?i)\b(Bearer)\s+[A-Za-z0-9._~+/-]{8,}=*"),
            r"\1 [REDACTED]",
        ),
        (
            re.compile(
                r"(?i)\b(?:gsk_[A-Za-z0-9_-]{12,}|sk-or-[A-Za-z0-9_-]{12,}|"
                r"sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9_]{20,}|"
                r"github_pat_[A-Za-z0-9_]{20,}|xox[baprs]-[A-Za-z0-9-]{12,}|"
                r"AKIA[A-Z0-9]{16})\b"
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
                r"key|password|secret|token)=)[A-Za-z0-9._~+/-]{12,}"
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


class JarvisConversations:
    """Atomic, bounded per-thread storage using the same redaction as chat history."""

    MAX_CONVERSATIONS = 30
    MAX_MESSAGES = 100
    MAX_CONTENT_CHARS = 6000
    TITLE_CHARS = 80

    def __init__(self, conversations_file):
        self.conversations_file = conversations_file
        self._lock = threading.RLock()
        folder = os.path.dirname(self.conversations_file)
        if folder:
            os.makedirs(folder, exist_ok=True)
        if os.path.exists(self.conversations_file):
            os.chmod(self.conversations_file, 0o600)

    @staticmethod
    def _now():
        return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

    @classmethod
    def _clean_text(cls, value, limit=MAX_CONTENT_CHARS):
        return JarvisChatHistory.redact_secrets(value)[:limit]

    @classmethod
    def _clean_attachments(cls, attachments):
        cleaned = []
        for item in attachments if isinstance(attachments, list) else []:
            if not isinstance(item, dict):
                continue
            upload_id = str(item.get("id", ""))
            if not re.fullmatch(r"[a-f0-9]{32}", upload_id):
                continue
            try:
                size_bytes = int(item.get("size_bytes", 0) or 0)
            except (TypeError, ValueError):
                size_bytes = 0
            entry = {
                "id": upload_id,
                "name": cls._clean_text(item.get("name", "attachment"), 160),
                "kind": item.get("kind") if item.get("kind") in {"image", "file"} else "file",
                "size_bytes": max(0, min(size_bytes, 5_000_000)),
                "url": f"/api/uploads/{upload_id}",
            }
            if item.get("kind") == "image":
                for dimension in ("width", "height"):
                    value = item.get(dimension)
                    if isinstance(value, int) and 0 < value <= 100_000:
                        entry[dimension] = value
                entry["format"] = cls._clean_text(item.get("format", ""), 12)
            cleaned.append(entry)
        return cleaned[:10]

    def _load(self):
        if not os.path.exists(self.conversations_file):
            return {"conversations": []}
        with open(self.conversations_file, "r", encoding="utf-8") as file:
            data = json.load(file)
        conversations = data.get("conversations", []) if isinstance(data, dict) else []
        return {"conversations": [
            item for item in conversations
            if isinstance(item, dict) and re.fullmatch(r"[a-f0-9]{32}", str(item.get("id", "")))
        ][-self.MAX_CONVERSATIONS:]}

    def _save(self, data):
        temporary_file = self.conversations_file + ".tmp"
        descriptor = os.open(temporary_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as file:
            json.dump(data, file, indent=2, ensure_ascii=False)
        os.replace(temporary_file, self.conversations_file)

    def _clean_conversation(self, item):
        messages = []
        for message in item.get("messages", [])[-self.MAX_MESSAGES:]:
            if not isinstance(message, dict) or message.get("role") not in {"user", "assistant"}:
                continue
            cleaned_message = {
                "id": str(message.get("id") or uuid.uuid4().hex),
                "role": message["role"],
                "content": self._clean_text(message.get("content", "")),
                "created_at": str(message.get("created_at", ""))[:40],
                "attachments": self._clean_attachments(message.get("attachments", [])),
            }
            if message.get("feedback") in {"up", "down"}:
                cleaned_message["feedback"] = message["feedback"]
            messages.append(cleaned_message)
        title = self._clean_text(item.get("title", "New chat"), self.TITLE_CHARS).strip() or "New chat"
        return {
            "id": item["id"],
            "title": title,
            "created_at": str(item.get("created_at", ""))[:40],
            "updated_at": str(item.get("updated_at", ""))[:40],
            "user_id": str(item.get("user_id", "owner")),
            "messages": messages,
        }

    def list_conversations(self, user_id="owner"):
        with self._lock:
            data = self._load()
            all_cleaned = [self._clean_conversation(item) for item in data["conversations"]]
            if all_cleaned != data["conversations"]:
                self._save({"conversations": all_cleaned})
            cleaned = [item for item in all_cleaned if item["user_id"] == user_id]
            return [
                {key: item[key] for key in ("id", "title", "created_at", "updated_at")}
                | {"message_count": len(item["messages"])}
                for item in reversed(cleaned)
            ]

    def create_conversation(self, user_id="owner"):
        with self._lock:
            data = self._load()
            now = self._now()
            conversation = {
                "id": uuid.uuid4().hex,
                "title": "New chat",
                "created_at": now,
                "updated_at": now,
                "user_id": user_id,
                "messages": [],
            }
            data["conversations"].append(conversation)
            user_conversations = [entry for entry in data["conversations"] if entry.get("user_id", "owner") == user_id]
            keep_ids = {entry["id"] for entry in user_conversations[-self.MAX_CONVERSATIONS:]}
            data["conversations"] = [
                entry for entry in data["conversations"]
                if entry.get("user_id", "owner") != user_id or entry["id"] in keep_ids
            ]
            self._save(data)
            return self._clean_conversation(conversation)

    def ensure_default(self, user_id="owner"):
        with self._lock:
            data = self._load()
            existing = next(
                (item for item in data["conversations"] if item.get("user_id", "owner") == user_id),
                None,
            )
            if existing:
                return existing["id"]
            return self.create_conversation(user_id)["id"]

    def get_conversation(self, conversation_id, user_id="owner"):
        with self._lock:
            data = self._load()
            item = next((
                entry for entry in data["conversations"]
                if entry["id"] == conversation_id and entry.get("user_id", "owner") == user_id
            ), None)
            return self._clean_conversation(item) if item else None

    def import_legacy_history(self, conversation_id, legacy_messages, user_id="owner"):
        with self._lock:
            data = self._load()
            item = next((
                entry for entry in data["conversations"]
                if entry["id"] == conversation_id and entry.get("user_id", "owner") == user_id
            ), None)
            if item is None or item.get("messages") or not isinstance(legacy_messages, list):
                return False
            messages = []
            for message in legacy_messages[-self.MAX_MESSAGES:]:
                if not isinstance(message, dict) or message.get("role") not in {"user", "assistant"}:
                    continue
                messages.append({
                    "id": uuid.uuid4().hex,
                    "role": message["role"],
                    "content": self._clean_text(message.get("content", "")),
                    "created_at": str(message.get("created_at", ""))[:40],
                    "attachments": [],
                })
            if not messages:
                return False
            item["messages"] = messages
            first_user_message = next(
                (message["content"] for message in messages if message["role"] == "user"),
                "New chat",
            )
            item["title"] = self._clean_text(first_user_message, self.TITLE_CHARS).strip() or "New chat"
            item["updated_at"] = messages[-1]["created_at"] or self._now()
            self._save(data)
            return True

    def save_turn(self, conversation_id, user_message, assistant_message, attachments=None, user_id="owner"):
        with self._lock:
            data = self._load()
            item = next((
                entry for entry in data["conversations"]
                if entry["id"] == conversation_id and entry.get("user_id", "owner") == user_id
            ), None)
            if item is None:
                raise ValueError("Conversation does not exist.")
            now = self._now()
            user_content = self._clean_text(user_message)
            item["messages"].extend((
                {
                    "id": uuid.uuid4().hex,
                    "role": "user", "content": user_content, "created_at": now,
                    "attachments": self._clean_attachments(attachments),
                },
                {
                    "id": uuid.uuid4().hex,
                    "role": "assistant", "content": self._clean_text(assistant_message),
                    "created_at": now, "attachments": [],
                },
            ))
            item["messages"] = item["messages"][-self.MAX_MESSAGES:]
            if item.get("title") == "New chat" and user_content:
                item["title"] = self._clean_text(user_content, self.TITLE_CHARS).strip() or "New chat"
            item["updated_at"] = now
            self._save(data)
            return self._clean_conversation(item)

    def delete_conversation(self, conversation_id, user_id="owner"):
        with self._lock:
            data = self._load()
            remaining = [
                item for item in data["conversations"]
                if not (item["id"] == conversation_id and item.get("user_id", "owner") == user_id)
            ]
            if len(remaining) == len(data["conversations"]):
                return False
            self._save({"conversations": remaining})
            return True

    def clear_conversation(self, conversation_id, user_id="owner"):
        with self._lock:
            data = self._load()
            item = next((
                entry for entry in data["conversations"]
                if entry["id"] == conversation_id and entry.get("user_id", "owner") == user_id
            ), None)
            if item is None:
                return False
            item["messages"] = []
            item["title"] = "New chat"
            item["updated_at"] = self._now()
            self._save(data)
            return True

    def update_message(self, conversation_id, message_id, user_id="owner", *, feedback=None, delete=False):
        with self._lock:
            data = self._load()
            item = next((
                entry for entry in data["conversations"]
                if entry["id"] == conversation_id and entry.get("user_id", "owner") == user_id
            ), None)
            if item is None:
                return False
            message = next((entry for entry in item.get("messages", []) if entry.get("id") == message_id), None)
            if message is None or message.get("role") != "assistant":
                return False
            if delete:
                item["messages"].remove(message)
            elif feedback in {"up", "down", None}:
                if feedback is None:
                    message.pop("feedback", None)
                else:
                    message["feedback"] = feedback
            item["updated_at"] = self._now()
            self._save(data)
            return True
