import csv
import json
from pathlib import Path


class FileIntelligence:
    SUPPORTED_EXTENSIONS = {".txt", ".md", ".csv", ".json", ".docx", ".pdf"}

    def get_file_info(self, file_path):
        path = Path(file_path)
        if not path.exists():
            return {"success": False, "error": "File does not exist."}
        if not path.is_file():
            return {"success": False, "error": "Path is not a file."}
        extension = path.suffix.lower()
        return {
            "success": True,
            "name": path.name,
            "path": str(path.resolve()),
            "extension": extension,
            "size_bytes": path.stat().st_size,
            "supported": extension in self.SUPPORTED_EXTENSIONS,
        }

    def read_file(self, file_path, max_chars=50000):
        info = self.get_file_info(file_path)
        if not info["success"]:
            return info
        extension = info["extension"]
        if extension not in self.SUPPORTED_EXTENSIONS:
            return {
                "success": False,
                "error": f"Unsupported file type: {extension}",
                "supported_extensions": sorted(self.SUPPORTED_EXTENSIONS),
            }
        try:
            if extension in (".txt", ".md"):
                content = self._read_text(file_path, max_chars)
            elif extension == ".csv":
                content = self._read_csv(file_path, max_chars)
            elif extension == ".json":
                content = self._read_json(file_path, max_chars)
            elif extension == ".docx":
                content = self._read_docx(file_path, max_chars)
            else:
                content = self._read_pdf(file_path, max_chars)
            return {"success": True, "file": info, "content": content, "source": "local_file"}
        except Exception as exc:
            return {"success": False, "file": info, "error": str(exc)}

    def _read_text(self, file_path, max_chars):
        for encoding in ("utf-8", "utf-8-sig", "cp1252", "latin-1"):
            try:
                with open(file_path, "r", encoding=encoding, errors="strict") as file:
                    return file.read(max_chars)
            except UnicodeDecodeError:
                continue
        raise ValueError("Unable to decode text file.")

    def _read_csv(self, file_path, max_chars):
        rows = []
        with open(file_path, "r", encoding="utf-8-sig", newline="") as file:
            for row in csv.reader(file):
                rows.append(" | ".join(str(value) for value in row))
                if len("\n".join(rows)) >= max_chars:
                    break
        return "\n".join(rows)[:max_chars]

    def _read_json(self, file_path, max_chars):
        with open(file_path, "r", encoding="utf-8") as file:
            data = json.load(file)
        return json.dumps(data, indent=2, ensure_ascii=False)[:max_chars]

    def _read_docx(self, file_path, max_chars):
        try:
            from docx import Document
        except ImportError as exc:
            raise ImportError("python-docx is not installed.") from exc
        document = Document(file_path)
        paragraphs = []
        for paragraph in document.paragraphs:
            text = paragraph.text.strip()
            if text:
                paragraphs.append(text)
            if len("\n".join(paragraphs)) >= max_chars:
                break
        return "\n".join(paragraphs)[:max_chars]

    def _read_pdf(self, file_path, max_chars):
        try:
            import pypdf
        except ImportError as exc:
            raise ImportError("pypdf is not installed.") from exc
        reader = pypdf.PdfReader(file_path)
        pages = []
        for page in reader.pages:
            text = page.extract_text()
            if text:
                pages.append(text)
            if len("\n".join(pages)) >= max_chars:
                break
        return "\n".join(pages)[:max_chars]

    def scan_directory(self, directory, recursive=True):
        path = Path(directory)
        if not path.exists():
            return {"success": False, "error": "Directory does not exist."}
        if not path.is_dir():
            return {"success": False, "error": "Path is not a directory."}
        pattern = "**/*" if recursive else "*"
        files = []
        for item in path.glob(pattern):
            if any(part.startswith(".") or part in {"__pycache__", "node_modules"} for part in item.relative_to(path).parts):
                continue
            if not item.is_symlink() and item.is_file() and item.suffix.lower() in self.SUPPORTED_EXTENSIONS:
                files.append({
                    "name": item.name,
                    "path": str(item.resolve()),
                    "extension": item.suffix.lower(),
                    "size_bytes": item.stat().st_size,
                })
        return {
            "success": True,
            "directory": str(path.resolve()),
            "count": len(files),
            "files": files,
        }

    def search_files(self, directory, keyword, recursive=True):
        scan = self.scan_directory(directory, recursive)
        if not scan["success"]:
            return scan
        matches = []
        for item in scan["files"]:
            result = self.read_file(item["path"], max_chars=100000)
            if result["success"] and keyword.lower() in result["content"].lower():
                matches.append({
                    "file": item["name"],
                    "path": item["path"],
                    "keyword": keyword,
                    "match": True,
                })
        return {"success": True, "keyword": keyword, "matches": matches, "count": len(matches)}
