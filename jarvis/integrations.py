import os
import ipaddress
import re
import socket
from urllib.parse import urlparse

import requests


class IntegrationsRegistry:
    """Metadata-only integration registry; credentials are read from the environment."""

    def list_integrations(self):
        wordpress_ready = all(os.getenv(name, "").strip() for name in (
            "WORDPRESS_SITE_URL", "WORDPRESS_USERNAME", "WORDPRESS_APP_PASSWORD",
        ))
        blogger_ready = all(os.getenv(name, "").strip() for name in (
            "BLOGGER_BLOG_ID", "BLOGGER_ACCESS_TOKEN",
        ))
        github_ready = all(os.getenv(name, "").strip() for name in (
            "GITHUB_TOKEN", "GITHUB_REPO",
        ))
        return [
            {
                "id": "wordpress", "name": "WordPress",
                "status": "Connected" if wordpress_ready else "Not Configured",
                "mode": "Read-Only",
                "setup_variables": ["WORDPRESS_SITE_URL", "WORDPRESS_USERNAME", "WORDPRESS_APP_PASSWORD"],
                "capabilities": ["Check REST API connectivity", "Read site metadata"],
            },
            {
                "id": "blogger", "name": "Blogger",
                "status": "Connected" if blogger_ready else "Not Configured",
                "mode": "Approval Required",
                "setup_variables": ["BLOGGER_BLOG_ID", "BLOGGER_ACCESS_TOKEN"],
                "capabilities": ["List posts", "Draft posts"],
            },
            {
                "id": "github", "name": "GitHub",
                "status": "Connected" if github_ready else "Not Configured",
                "mode": "Approval Required",
                "setup_variables": ["GITHUB_TOKEN", "GITHUB_REPO"],
                "capabilities": ["Create branches", "Open upgrade pull requests"],
            },
            {
                "id": "gmail", "name": "Gmail",
                "status": "Planned / Not Connected",
                "mode": "Approval Required",
                "setup_variables": [],
                "capabilities": ["Future OAuth integration"],
            },
        ]

    @staticmethod
    def check_wordpress(timeout=(3, 5)):
        site = os.getenv("WORDPRESS_SITE_URL", "").strip()
        username = os.getenv("WORDPRESS_USERNAME", "").strip()
        password = os.getenv("WORDPRESS_APP_PASSWORD", "").strip()
        parsed = urlparse(site)
        if (
            parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
            or not username or not password
        ):
            return {"success": False, "error": "Configure an HTTPS site URL, username, and application password."}
        try:
            addresses = {
                item[4][0] for item in socket.getaddrinfo(parsed.hostname, 443, type=socket.SOCK_STREAM)
            }
            if not addresses or any(not ipaddress.ip_address(address).is_global for address in addresses):
                return {"success": False, "error": "WordPress host must resolve only to public IP addresses."}
            response = requests.get(
                site.rstrip("/") + "/wp-json/wp/v2/users/me",
                auth=(username, password),
                timeout=timeout,
                allow_redirects=False,
            )
            if response.status_code == 200:
                return {"success": True, "status_code": response.status_code}
            return {"success": False, "status_code": response.status_code, "error": "WordPress REST API check failed."}
        except requests.RequestException:
            return {"success": False, "error": "WordPress REST API could not be reached."}
        except (OSError, ValueError):
            return {"success": False, "error": "WordPress host could not be resolved safely."}

    @staticmethod
    def blogger_list_posts(timeout=(3, 8)):
        blog_id = os.getenv("BLOGGER_BLOG_ID", "").strip()
        token = os.getenv("BLOGGER_ACCESS_TOKEN", "").strip()
        if not blog_id or not token:
            return {"success": False, "error": "Blogger is not configured."}
        try:
            response = requests.get(
                f"https://www.googleapis.com/blogger/v3/blogs/{blog_id}/posts",
                params={"fetchBodies": "false"},
                headers={"Authorization": f"Bearer {token}"},
                timeout=timeout,
            )
            response.raise_for_status()
            return {"success": True, "posts": response.json().get("items", [])}
        except (requests.RequestException, ValueError):
            return {"success": False, "error": "Blogger posts could not be loaded."}

    @staticmethod
    def blogger_draft_post(title, content, *, approved=False, timeout=(3, 8)):
        if not approved:
            return {"success": False, "error": "Owner approval is required before creating a draft."}
        blog_id = os.getenv("BLOGGER_BLOG_ID", "").strip()
        token = os.getenv("BLOGGER_ACCESS_TOKEN", "").strip()
        if not blog_id or not token:
            return {"success": False, "error": "Blogger is not configured."}
        try:
            response = requests.post(
                f"https://www.googleapis.com/blogger/v3/blogs/{blog_id}/posts",
                params={"isDraft": "true"},
                headers={"Authorization": f"Bearer {token}"},
                json={"title": str(title)[:300], "content": str(content)[:50_000]},
                timeout=timeout,
            )
            response.raise_for_status()
            return {"success": True, "post": response.json()}
        except (requests.RequestException, ValueError):
            return {"success": False, "error": "Blogger draft could not be created."}

    @staticmethod
    def github_create_branch(branch, base="main", *, approved=False, timeout=(3, 8)):
        if not approved:
            return {"success": False, "error": "Owner approval is required before creating a branch."}
        token = os.getenv("GITHUB_TOKEN", "").strip()
        repository = os.getenv("GITHUB_REPO", "").strip()
        if not token or not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository):
            return {"success": False, "error": "GitHub is not configured with a valid owner/repository."}
        if (
            not re.fullmatch(r"[A-Za-z0-9._/-]{1,120}", branch)
            or ".." in branch
            or not re.fullmatch(r"[A-Za-z0-9._/-]{1,120}", base)
            or ".." in base
        ):
            return {"success": False, "error": "Branch name is invalid."}
        api = f"https://api.github.com/repos/{repository}"
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        try:
            ref = requests.get(
                f"{api}/git/ref/heads/{base}", headers=headers,
                timeout=timeout, allow_redirects=False,
            )
            ref.raise_for_status()
            sha = ref.json()["object"]["sha"]
            created = requests.post(
                f"{api}/git/refs",
                headers=headers,
                json={"ref": f"refs/heads/{branch}", "sha": sha},
                timeout=timeout,
                allow_redirects=False,
            )
            created.raise_for_status()
            return {"success": True, "branch": branch, "url": created.json().get("url")}
        except (requests.RequestException, KeyError, ValueError):
            return {"success": False, "error": "The approved GitHub branch could not be created."}

    @staticmethod
    def github_open_upgrade_pr(branch, title, body, *, approved=False, timeout=(3, 8)):
        if not approved:
            return {"success": False, "error": "Owner approval is required before opening a pull request."}
        token = os.getenv("GITHUB_TOKEN", "").strip()
        repository = os.getenv("GITHUB_REPO", "").strip()
        if not token or not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository):
            return {"success": False, "error": "GitHub is not configured with a valid owner/repository."}
        if not re.fullmatch(r"[A-Za-z0-9._/-]{1,120}", branch) or ".." in branch:
            return {"success": False, "error": "Branch name is invalid."}
        try:
            response = requests.post(
                f"https://api.github.com/repos/{repository}/pulls",
                headers={
                    "Authorization": f"Bearer {token}",
                    "Accept": "application/vnd.github+json",
                    "X-GitHub-Api-Version": "2022-11-28",
                },
                json={"head": branch, "base": "cloud-edition-v1", "title": str(title)[:250], "body": str(body)[:10_000]},
                timeout=timeout,
                allow_redirects=False,
            )
            response.raise_for_status()
            result = response.json()
            return {"success": True, "number": result.get("number"), "url": result.get("html_url")}
        except (requests.RequestException, ValueError):
            return {"success": False, "error": "The approved GitHub pull request could not be opened."}


integrations = IntegrationsRegistry()
