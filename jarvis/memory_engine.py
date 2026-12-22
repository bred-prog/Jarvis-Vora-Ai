import json
import os
from datetime import datetime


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
