import ast
import json
import re
from html.parser import HTMLParser
from pathlib import Path


class _HTMLValidator(HTMLParser):
    VOID_TAGS = {
        "area", "base", "br", "col", "embed", "hr", "img", "input",
        "link", "meta", "param", "source", "track", "wbr",
    }

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.issues = []

    def handle_starttag(self, tag, attrs):
        if tag not in self.VOID_TAGS:
            self.stack.append(tag)

    def handle_endtag(self, tag):
        if tag in self.stack:
            while self.stack and self.stack[-1] != tag:
                opened = self.stack.pop()
                self.issues.append(f"Opening <{opened}> is missing a closing tag.")
            if self.stack:
                self.stack.pop()
        else:
            self.issues.append(f"Closing </{tag}> has no matching opening tag.")

    def finish(self):
        for tag in reversed(self.stack):
            self.issues.append(f"Opening <{tag}> is missing a closing tag.")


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
            language_names = {
                "python": "Python", "py": "Python",
                "javascript": "JavaScript", "js": "JavaScript",
                "typescript": "TypeScript", "ts": "TypeScript",
                "html": "HTML", "json": "JSON", "css": "CSS",
            }
            if filename.lower() in language_names:
                return language_names[filename.lower()]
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
        syntax = self._syntax_check(code, language)
        issues = self._detect_common_issues(code, language)
        issues.extend(syntax["issues"])
        return {
            "success": True,
            "language": language,
            "filename": filename,
            "line_count": len(lines),
            "character_count": len(code),
            "has_comments": self._has_comments(code, language),
            "syntax_valid": syntax["valid"],
            "syntax_error": syntax.get("error"),
            "possible_issues": issues,
            "suggestions": syntax["suggestions"],
        }

    def _syntax_check(self, code, language):
        result = {"valid": True, "issues": [], "suggestions": []}
        try:
            if language == "Python":
                ast.parse(code)
            elif language == "JSON":
                json.loads(code)
            elif language == "HTML":
                parser = _HTMLValidator()
                parser.feed(code)
                parser.close()
                parser.finish()
                result["issues"].extend(parser.issues)
                if parser.issues:
                    result["valid"] = False
                    result["error"] = parser.issues[0]
                    result["suggestions"].append(
                        "Balance the HTML tags; close each non-void element in nesting order."
                    )
            elif language in {"JavaScript", "TypeScript"}:
                if re.search(r"\b(?:const|let|var)\s+[A-Za-z_$][\w$]*\s*=\s*;", code):
                    result["issues"].append("A variable declaration has no initializer value.")
                    result["suggestions"].append("Add a value after '=' or remove the assignment.")
                if code.count("{") != code.count("}"):
                    result["issues"].append("Opening and closing brace counts do not match.")
                    result["suggestions"].append("Match every opening brace with a closing brace.")
        except (SyntaxError, json.JSONDecodeError) as exc:
            result["valid"] = False
            result["error"] = str(exc)
            location = f"line {exc.lineno}" if getattr(exc, "lineno", None) else "the reported location"
            result["issues"].append(f"{language} syntax error at {location}: {exc.msg if hasattr(exc, 'msg') else exc}")
            if language == "Python":
                result["suggestions"].append(
                    "Inspect the indicated line for indentation, a missing colon, unmatched delimiters, or a misspelled construct."
                )
            elif language == "JSON":
                result["suggestions"].append(
                    "Check double-quoted keys and strings, commas between values, and trailing commas."
                )
        return result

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
        if error_message:
            analysis["possible_issues"].append(
                f"Reported error: {error_message.strip()}"
            )
            analysis["suggestions"].append(
                "Use the traceback or error location to identify the first failing operation, then test the smallest correction."
            )
        return {
            "success": True, "task": "debug_code",
            "language": analysis["language"], "filename": filename,
            "code": code, "error_message": error_message,
            "analysis": analysis,
            "diagnosis": (
                analysis.get("syntax_error")
                or (analysis["possible_issues"][0] if analysis["possible_issues"] else "No static syntax or common-pattern issues detected.")
            ),
            "suggested_fixes": analysis["suggestions"],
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
            "suggested_fixes": analysis["suggestions"],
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
