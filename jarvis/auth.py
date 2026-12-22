import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
import unicodedata
import uuid
from datetime import datetime, timezone


class JarvisAuth:
    """Small JSON-backed passcode manager with signed, stateless session cookies."""

    COOKIE_NAME = "jarvis_session"
    PBKDF2_ROUNDS = 240_000
    SESSION_SECONDS = 12 * 60 * 60
    ROLES = {"owner", "trusted", "guest"}
    MAX_USERS = 200
    VOICE_WORDS = (
        "amber", "birch", "cobalt", "dawn", "ember", "fern", "harbor",
        "indigo", "juniper", "maple", "meadow", "orbit", "river", "willow",
    )

    def __init__(
        self,
        users_file,
        secret=None,
        enabled=None,
        inactivity_days=None,
        session_seconds=None,
    ):
        self.users_file = str(users_file)
        self.secret = (secret or os.getenv("JARVIS_SESSION_SECRET") or secrets.token_urlsafe(48)).encode()
        self.enabled = (
            os.getenv("JARVIS_AUTH_ENABLED", "false").strip().lower() in {"1", "true", "yes", "on"}
            if enabled is None else bool(enabled)
        )
        self.inactivity_days = max(
            1, int(inactivity_days or os.getenv("JARVIS_VOICE_REVERIFY_DAYS", "7"))
        )
        self.session_seconds = max(60, int(session_seconds or self.SESSION_SECONDS))
        self._lock = threading.RLock()
        os.makedirs(os.path.dirname(self.users_file) or ".", exist_ok=True)
        self._ensure_store()
        self._bootstrap_owner()

    @staticmethod
    def normalize_phrase(value):
        normalized = unicodedata.normalize("NFKC", str(value or "")).casefold()
        return " ".join(re.findall(r"[\w]+", normalized, flags=re.UNICODE))

    @staticmethod
    def _now():
        return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

    @staticmethod
    def _hash_secret(value, salt=None):
        salt = salt or secrets.token_bytes(16)
        digest = hashlib.pbkdf2_hmac(
            "sha256", str(value).encode("utf-8"), salt, JarvisAuth.PBKDF2_ROUNDS
        )
        return {
            "salt": base64.urlsafe_b64encode(salt).decode(),
            "hash": base64.urlsafe_b64encode(digest).decode(),
        }

    @classmethod
    def _verify_secret(cls, value, stored):
        if not isinstance(stored, dict):
            return False
        try:
            salt = base64.urlsafe_b64decode(stored["salt"].encode())
            expected = base64.urlsafe_b64decode(stored["hash"].encode())
        except (KeyError, ValueError, TypeError):
            return False
        candidate = hashlib.pbkdf2_hmac("sha256", str(value).encode(), salt, cls.PBKDF2_ROUNDS)
        return hmac.compare_digest(candidate, expected)

    def _ensure_store(self):
        if not os.path.exists(self.users_file):
            self._save({"users": []})
        else:
            os.chmod(self.users_file, 0o600)

    def _load(self):
        with open(self.users_file, "r", encoding="utf-8") as file:
            data = json.load(file)
        users = data.get("users", []) if isinstance(data, dict) else []
        return {"users": [user for user in users if isinstance(user, dict)]}

    def _save(self, data):
        temporary = self.users_file + ".tmp"
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as file:
            json.dump(data, file, ensure_ascii=False, indent=2)
        os.replace(temporary, self.users_file)

    def _bootstrap_owner(self):
        passcode = os.getenv("JARVIS_OWNER_PASSCODE", "")
        if len(passcode) < 8:
            return
        with self._lock:
            data = self._load()
            owner = next((user for user in data["users"] if user.get("role") == "owner"), None)
            if owner:
                return
            owner = self._new_user(
                "owner",
                "owner",
                passcode,
                os.getenv("JARVIS_OWNER_VOICE_PHRASE", ""),
                daily_limit=0,
            )
            owner["id"] = "owner"
            data["users"].append(owner)
            self._save(data)

    def _new_user(self, username, role, passcode, voice_phrase, daily_limit):
        if role not in self.ROLES:
            raise ValueError("Role must be owner, trusted, or guest.")
        if len(str(passcode)) < 8:
            raise ValueError("Passcodes must contain at least 8 characters.")
        now = self._now()
        if not voice_phrase:
            voice_phrase = " ".join(secrets.choice(self.VOICE_WORDS) for _ in range(4))
        voice = self._hash_secret(self.normalize_phrase(voice_phrase)) if voice_phrase else None
        return {
            "id": uuid.uuid4().hex,
            "username": re.sub(r"[^a-zA-Z0-9_.-]", "", str(username))[:40] or role,
            "role": role,
            "passcode": self._hash_secret(passcode),
            "voice_phrase": voice,
            "voice_prompt": str(voice_phrase).strip()[:240] if voice_phrase else "",
            "created_at": now,
            "last_active_at": now,
            "daily_limit": max(1, min(int(daily_limit), 500)) if role == "guest" else 0,
            "message_day": "",
            "messages_today": 0,
        }

    def public_user(self, user):
        return {
            "id": user["id"],
            "username": user["username"],
            "role": user["role"],
            "created_at": user.get("created_at"),
            "last_active_at": user.get("last_active_at"),
            "daily_limit": user.get("daily_limit", 0),
        }

    def status(self, user=None):
        users = self._load()["users"]
        owner_ready = any(item.get("role") == "owner" for item in users)
        requires_voice = False
        voice_prompt = ""
        if user:
            last_active = user.get("last_active_at")
            try:
                previous = datetime.fromisoformat(str(last_active).replace("Z", "+00:00"))
                requires_voice = (datetime.now(timezone.utc) - previous).total_seconds() > self.inactivity_days * 86400
            except (TypeError, ValueError):
                requires_voice = True
            voice_prompt = user.get("voice_prompt", "")
        return {
            "enabled": self.enabled,
            "authenticated": bool(user) or not self.enabled,
            "user": self.public_user(user) if user else ({"role": "owner", "username": "Owner"} if not self.enabled else None),
            "voice_reverify_days": self.inactivity_days,
            "owner_bootstrap_required": self.enabled and not owner_ready,
            "voice_reverify_required": requires_voice,
            "voice_phrase_prompt": voice_prompt if requires_voice else "",
            "voice_unlock_note": "Voice unlock checks speech-to-text phrase transcription plus your passcode; it is not biometric voiceprinting.",
        }

    def authenticate(self, username, passcode, voice_phrase=None, voice_verified=False):
        with self._lock:
            data = self._load()
            user = next((item for item in data["users"] if item.get("username", "").casefold() == str(username).casefold()), None)
            if user is None or not self._verify_secret(passcode, user.get("passcode")):
                return None, "Invalid username or passcode."
            now = datetime.now(timezone.utc)
            last_active = user.get("last_active_at")
            try:
                previous = datetime.fromisoformat(str(last_active).replace("Z", "+00:00"))
                needs_voice = (now - previous).total_seconds() > self.inactivity_days * 86400
            except (TypeError, ValueError):
                needs_voice = True
            if needs_voice:
                if not user.get("voice_phrase"):
                    return None, "Voice re-verification is required, but no verification phrase is configured."
                if not voice_verified:
                    return None, "Voice phrase verification is required before unlock."
                normalized = self.normalize_phrase(voice_phrase)
                if not normalized or not self._verify_secret(normalized, user["voice_phrase"]):
                    return None, "Please verify the configured voice phrase to unlock this account."
            elif voice_phrase:
                if not user.get("voice_phrase") or not self._verify_secret(
                    self.normalize_phrase(voice_phrase), user["voice_phrase"]
                ):
                    return None, "The voice phrase did not match."
            user["last_active_at"] = self._now()
            self._save(data)
            return user, None

    def touch(self, user_id):
        with self._lock:
            data = self._load()
            user = next((item for item in data["users"] if item["id"] == user_id), None)
            if user:
                user["last_active_at"] = self._now()
                self._save(data)

    def user_from_token(self, token):
        if not token or "." not in token:
            return None
        encoded, signature = token.rsplit(".", 1)
        expected = hmac.new(self.secret, encoded.encode(), hashlib.sha256).digest()
        try:
            supplied = base64.urlsafe_b64decode(signature + "=" * (-len(signature) % 4))
            payload = json.loads(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)))
        except (ValueError, json.JSONDecodeError):
            return None
        if not hmac.compare_digest(expected, supplied) or payload.get("exp", 0) < time.time():
            return None
        return next((user for user in self._load()["users"] if user.get("id") == payload.get("uid")), None)

    def issue_token(self, user):
        payload = json.dumps(
            {"uid": user["id"], "exp": int(time.time()) + self.session_seconds},
            separators=(",", ":"),
        ).encode()
        encoded = base64.urlsafe_b64encode(payload).decode().rstrip("=")
        signature = base64.urlsafe_b64encode(
            hmac.new(self.secret, encoded.encode(), hashlib.sha256).digest()
        ).decode().rstrip("=")
        return encoded + "." + signature

    def create_user(self, username, role, passcode, voice_phrase="", daily_limit=15):
        if role not in {"trusted", "guest"}:
            raise ValueError("Invites can create trusted or guest accounts.")
        with self._lock:
            data = self._load()
            if any(item.get("username", "").casefold() == str(username).casefold() for item in data["users"]):
                raise ValueError("That username is already in use.")
            if len(data["users"]) >= self.MAX_USERS:
                raise ValueError("The user limit has been reached.")
            user = self._new_user(username, role, passcode, voice_phrase, daily_limit)
            data["users"].append(user)
            self._save(data)
            return self.public_user(user)

    def list_users(self):
        return [self.public_user(item) for item in self._load()["users"]]

    def find_user(self, username):
        return next((
            item for item in self._load()["users"]
            if item.get("username", "").casefold() == str(username).casefold()
        ), None)

    def check_and_increment_guest(self, user):
        with self._lock:
            data = self._load()
            stored = next((item for item in data["users"] if item.get("id") == user["id"]), None)
            if stored is None:
                return False
            today = datetime.now(timezone.utc).date().isoformat()
            if stored.get("message_day") != today:
                stored["message_day"] = today
                stored["messages_today"] = 0
            if stored.get("messages_today", 0) >= stored.get("daily_limit", 15):
                return False
            stored["messages_today"] = stored.get("messages_today", 0) + 1
            stored["last_active_at"] = self._now()
            self._save(data)
            return True
