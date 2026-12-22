class JarvisToolRouter:
    def route(self, message):
        text = str(message).lower().strip()

        routes = {
            "memory": (
                "remember this", "remember that", "save this", "save that",
                "store this", "store that", "what do you remember",
                "show my memories", "my memories",
            ),
            "web_research": (
                "research", "search the web", "search online", "look this up",
                "look it up", "find information", "latest information",
                "what is happening",
            ),
            "files": (
                "read this file", "read the file", "open this file",
                "open the file", "read my file", "read my document",
                "read this document", "search my files", "search files",
                "find in my files", "scan my files", "scan this folder",
                "list my files", "show my files", "file", "document", "pdf",
                "spreadsheet", "csv", "json", "txt",
            ),
            "coding": (
                "write code", "create code", "fix this code", "debug",
                "debug this", "debug my code", "program", "programming",
                "python code", "javascript", "typescript", "html", "css",
                "coding", "code", "developer", "explain this code",
                "improve this code", "review this code", "build a program",
                "build an app", "build an application", "software project",
            ),
            "seo": (
                "seo", "search engine optimization", "rank on google",
                "google ranking", "keyword research", "meta description",
                "schema markup",
            ),
            "content": (
                "write an article", "write a blog post", "create an article",
                "create content", "write content", "blog post", "content plan",
            ),
            "website": (
                "my website", "website", "wordpress", "woocommerce",
                "simplyvora.com",
            ),
            "automation": (
                "automate", "automation", "schedule", "remind me",
                "create a reminder",
            ),
        }

        for route, phrases in routes.items():
            if any(phrase in text for phrase in phrases):
                return route
        return "general"
