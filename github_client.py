"""Read-only, unauthenticated GitHub REST API access."""
from __future__ import annotations

import base64
import binascii
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.parse import urlsplit

import requests

API_ROOT = "https://api.github.com"
README_LIMIT = 24_000
MAX_README_BYTES = 2_000_000


class GitHubError(Exception):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class RepositoryRef:
    owner: str
    name: str

    @property
    def full_name(self) -> str:
        return f"{self.owner}/{self.name}"

    @property
    def url(self) -> str:
        return f"https://github.com/{self.full_name}"

    @property
    def endpoint(self) -> str:
        return f"{API_ROOT}/repos/{self.full_name}"


def parse_repo_url(value: str) -> RepositoryRef:
    try:
        value = value.strip()
        if value.startswith("github.com/"):
            value = "https://" + value
        parsed = urlsplit(value)
        if (
            parsed.scheme != "https"
            or parsed.hostname != "github.com"
            or parsed.username or parsed.password or parsed.port
        ):
            raise ValueError
        parts = parsed.path.strip("/").split("/")
        if len(parts) != 2:
            raise ValueError
        owner, name = parts
        if name.endswith(".git"):
            name = name[:-4]
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}", owner):
            raise ValueError
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", name) or name in {".", ".."}:
            raise ValueError
        return RepositoryRef(owner, name)
    except (ValueError, AttributeError):
        raise GitHubError("Enter a public repository URL such as https://github.com/streamlit/streamlit (not a file, branch or GitHub Pages URL).") from None


class GitHubClient:
    def __init__(self, ref: RepositoryRef):
        self.ref = ref

    def _get(self, suffix: str = "", *, raw: bool = False) -> requests.Response:
        headers = {
            "Accept": "application/vnd.github.raw+json" if raw else "application/vnd.github+json",
            "User-Agent": "RepoPilot-AI/1.0",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        # Fixed GitHub API origin. Never fetch links found in documentation.
        try:
            response = requests.get(
                self.ref.endpoint + suffix, headers=headers, timeout=(5, 18),
                allow_redirects=False,
            )
        except requests.Timeout:
            raise GitHubError("GitHub request timed out. Try again.") from None
        except requests.RequestException:
            raise GitHubError("Could not connect to GitHub. Check the network and retry.") from None
        code = response.status_code
        if code in {301, 302, 307, 308}:
            raise GitHubError("GitHub reports that this repository moved. Open its current GitHub URL and analyze that URL.", code)
        if code == 404:
            raise GitHubError("GitHub could not find this resource. The repository may be private, deleted or renamed.", code)
        if code in {403, 429}:
            hint = ""
            reset = response.headers.get("X-RateLimit-Reset")
            if reset and response.headers.get("X-RateLimit-Remaining") == "0":
                try:
                    stamp = datetime.fromtimestamp(int(reset), tz=timezone.utc)
                    hint = f" Rate limit resets at {stamp:%H:%M UTC}."
                except (ValueError, OverflowError, OSError):
                    pass
            retry = response.headers.get("Retry-After", "")
            if retry.isdigit():
                hint += f" Retry after {retry} seconds."
            raise GitHubError("GitHub denied the request or its public API rate limit was reached." + hint, code)
        if code >= 500:
            raise GitHubError("GitHub is temporarily unavailable. Try again later.", code)
        if code != 200:
            raise GitHubError(f"GitHub returned HTTP {code}.", code)
        return response

    @staticmethod
    def _json(response: requests.Response) -> dict:
        try:
            data = response.json()
            if isinstance(data, dict):
                return data
        except ValueError:
            pass
        raise GitHubError("GitHub returned an unexpected response format.", response.status_code)

    def get_info(self) -> dict:
        data = self._json(self._get())
        if data.get("private") or not data.get("full_name"):
            raise GitHubError("A public repository could not be verified.")
        return {
            "name": str(data.get("name") or self.ref.name),
            "full_name": str(data["full_name"]),
            "owner": str((data.get("owner") or {}).get("login") or self.ref.owner),
            "description": str(data.get("description") or "No repository description provided."),
            "stars": data.get("stargazers_count"),
            "forks": data.get("forks_count"),
            "open_issues_and_prs": data.get("open_issues_count"),
            "default_branch": data.get("default_branch"),
            "license": (data.get("license") or {}).get("spdx_id"),
            "archived": bool(data.get("archived")),
            "updated_at": data.get("updated_at"),
            "url": self.ref.url,
            "source": self.ref.endpoint,
        }

    def get_languages(self) -> dict:
        data = self._json(self._get("/languages"))
        counts = {str(k): v for k, v in data.items() if isinstance(v, int) and v > 0}
        total = sum(counts.values())
        rows = [
            {"language": k, "bytes": v, "percent": round(v * 100 / total, 2)}
            for k, v in sorted(counts.items(), key=lambda kv: -kv[1])
        ]
        return {"languages": rows, "total_bytes": total, "source": self.ref.endpoint + "/languages"}

    def get_readme(self) -> dict:
        endpoint = self.ref.endpoint + "/readme"
        try:
            data = self._json(self._get("/readme"))
        except GitHubError as exc:
            if exc.status == 404:
                return {"available": False, "reason": "No README was found at the repository's default branch.", "source": endpoint}
            raise
        size = data.get("size")
        if isinstance(size, int) and size > MAX_README_BYTES:
            return {"available": False, "reason": "README exceeds the 2 MB safety limit.", "source": endpoint}
        try:
            if data.get("encoding") == "base64" and isinstance(data.get("content"), str):
                encoded = re.sub(r"\s+", "", data["content"])
                if len(encoded) > MAX_README_BYTES * 2:
                    raise GitHubError("README exceeds the local safety limit.")
                decoded = base64.b64decode(encoded, validate=True)
            else:
                decoded = self._get("/readme", raw=True).content
        except (ValueError, binascii.Error):
            raise GitHubError("README could not be decoded from GitHub's response.") from None
        if len(decoded) > MAX_README_BYTES:
            raise GitHubError("README exceeds the 2 MB safety limit.")
        content = decoded.decode("utf-8", errors="replace")
        return {
            "available": True,
            "path": str(data.get("path") or data.get("name") or "README"),
            "text": content[:README_LIMIT],
            "truncated": len(content) > README_LIMIT,
            "characters": len(content),
            "source": endpoint,
        }
