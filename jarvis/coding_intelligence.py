from pathlib import Path


class CodingIntelligence:
    LANGUAGE_EXTENSIONS = {
        ".py": "Python", ".js": "JavaScript", ".ts": "TypeScript",
        ".jsx": "React JSX", ".tsx": "React TypeScript", ".html": "HTML",
        ".htm": "HTML", ".css": "CSS", ".json": "JSON", ".xml": "XML",
        ".php": "PHP", ".java": "Java", ".c": "C", ".cpp": "C++",
        ".cs": "C#", ".go": "Go", ".rs": "Rust", ".sql": "SQL",
        ".sh": "Shell", ".bat": "Windows Batch", ".ps1": "PowerShell",
        ".md": "Markdown",
    }

    def __init__(self, project_root=None):
        self.project_root = Path(project_root or Path(__file__).resolve().parent)

    def detect_language(self, filename=None, code=None):
        if filename:
            extension = Path(filename).suffix.lower()
            if extension in self.LANGUAGE_EXTENSIONS:
                return self.LANGUAGE_EXTENSIONS[extension]
        if code:
            code_lower = code.lower()
            if "def " in code_lower:
                return "Python"
            if "function " in code_lower or "console.log" in code_lower:
                return "JavaScript"
            if "<html" in code_lower or "<!doctype html" in code_lower:
                return "HTML"
            if "background:" in code_lower or "display:" in code_lower:
                return "CSS"
        return "Unknown"

    def analyze_code(self, code, filename=None):
        if not code or not code.strip():
            return {"success": False, "error": "No code was provided."}
        language = self.detect_language(filename=filename, code=code)
        lines = code.splitlines()
        return {
            "success": True,
            "language": language,
            "filename": filename,
            "line_count": len(lines),
            "character_count": len(code),
            "has_comments": self._has_comments(code, language),
            "possible_issues": self._detect_common_issues(code, language),
        }

    def explain_code(self, code, filename=None):
        analysis = self.analyze_code(code, filename=filename)
        if not analysis["success"]:
            return analysis
        return {
            "success": True, "task": "explain_code",
            "language": analysis["language"], "filename": filename,
            "line_count": analysis["line_count"], "code": code,
            "analysis": analysis,
        }

    def debug_code(self, code, error_message=None, filename=None):
        analysis = self.analyze_code(code, filename=filename)
        if not analysis["success"]:
            return analysis
        return {
            "success": True, "task": "debug_code",
            "language": analysis["language"], "filename": filename,
            "code": code, "error_message": error_message,
            "analysis": analysis,
            "debugging_guidance": self._debugging_guidance(analysis["language"]),
        }

    def improve_code(self, code, filename=None):
        analysis = self.analyze_code(code, filename=filename)
        if not analysis["success"]:
            return analysis
        return {
            "success": True, "task": "improve_code",
            "language": analysis["language"], "filename": filename,
            "code": code, "analysis": analysis,
            "improvement_areas": [
                "Readability", "Maintainability", "Error handling", "Security",
                "Performance", "Code organization", "Best practices",
            ],
        }

    def plan_project(self, project_description):
        if not project_description or not project_description.strip():
            return {"success": False, "error": "No project description was provided."}
        return {
            "success": True, "task": "project_plan",
            "project_description": project_description.strip(),
            "recommended_phases": [
                "Requirements", "Architecture", "Project structure",
                "Core implementation", "Testing", "Security review",
                "Performance review", "Deployment",
            ],
        }

    def _has_comments(self, code, language):
        if language == "Python":
            return "#" in code
        if language in {
            "JavaScript", "TypeScript", "React JSX", "React TypeScript",
            "Java", "C", "C++", "C#", "Go", "Rust", "PHP",
        }:
            return "//" in code or "/*" in code
        if language == "HTML":
            return "<!--" in code
        if language == "CSS":
            return "/*" in code
        return False

    def _detect_common_issues(self, code, language):
        issues = []
        if language == "Python":
            if "eval(" in code:
                issues.append("Use of eval() can create security risks.")
            if "except:" in code:
                issues.append("Bare except blocks can hide unexpected errors.")
            if "password" in code.lower():
                issues.append("Possible password or secret handling detected.")
            if "api_key" in code.lower():
                issues.append("Possible API key handling detected.")
        if language == "JavaScript":
            if "eval(" in code:
                issues.append("Use of eval() can create security risks.")
            if "document.write" in code:
                issues.append("document.write() can create maintainability and security concerns.")
        if "TODO" in code.upper():
            issues.append("TODO markers were found and may represent unfinished work.")
        if len(code.splitlines()) > 500:
            issues.append("Large file detected. Consider splitting responsibilities into smaller modules.")
        return issues

    def _debugging_guidance(self, language):
        guidance = {
            "Python": [
                "Check the traceback from the bottom upward.",
                "Verify imports and package availability.",
                "Check variable names and data types.",
                "Inspect function inputs and return values.",
                "Test the smallest failing section.",
            ],
            "JavaScript": [
                "Check the browser or Node.js console.",
                "Verify variable names and scope.",
                "Inspect asynchronous operations.",
                "Check network requests and responses.",
                "Test the smallest failing section.",
            ],
            "HTML": ["Check tag nesting.", "Check missing closing tags.", "Validate attributes.", "Inspect browser developer tools."],
            "CSS": ["Check selector specificity.", "Inspect computed styles.", "Check inheritance and conflicting rules.", "Inspect browser developer tools."],
        }
        return guidance.get(language, [
            "Identify the exact error.",
            "Reduce the problem to the smallest failing section.",
            "Check inputs, outputs, dependencies, and assumptions.",
            "Test the correction before applying it broadly.",
        ])

    def get_capabilities(self):
        return {
            "success": True,
            "capabilities": [
                "Language detection", "Code analysis", "Code explanation",
                "Debugging assistance", "Code improvement", "Project planning",
                "Common issue detection", "Development best-practice guidance",
            ],
        }
