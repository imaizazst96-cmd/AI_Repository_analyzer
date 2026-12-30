"""Three genuine CrewAI tools backed by GitHub REST. Per-analysis cache and audit trail."""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Type

from crewai.tools import BaseTool
from pydantic import BaseModel, Field, PrivateAttr

from github_client import GitHubClient, GitHubError, RepositoryRef

READ_ME_AI_LIMIT = 12_000


@dataclass
class AnalysisContext:
    ref: RepositoryRef
    results: dict = field(default_factory=dict)
    activity: list[dict] = field(default_factory=list)

    def record(self, **event):
        self.activity.append({
            "time": datetime.now(timezone.utc).strftime("%H:%M:%S UTC"),
            **event,
        })
        self.activity[:] = self.activity[-100:]

    def evidence(self) -> dict:
        """Bound evidence passed to the LLM; full captured README remains in the UI."""
        data = {name: dict(value) for name, value in self.results.items()}
        readme = data.get("readme")
        if readme and readme.get("available"):
            original = readme.get("text", "")
            readme["text"] = original[:READ_ME_AI_LIMIT]
            readme["ai_excerpt_truncated"] = bool(readme.get("truncated") or len(original) > READ_ME_AI_LIMIT)
        return data


def extract_readme_preview(content: str) -> dict:
    """Extract real headings and introductory prose, without fabricating a summary."""
    headings, lines = [], []
    fenced = False
    for line in content.splitlines():
        clean = line.strip()
        if clean.startswith(("~~~", "```")):
            fenced = not fenced
            continue
        if fenced or not clean:
            continue
        heading = re.match(r"^#{1,6}\s+(.+)$", clean)
        if heading:
            headings.append(heading.group(1)[:150])
        elif not clean.startswith(("<", "!", "[!", "|", "---", "[")):
            lines.append(clean)
    return {"headings": headings[:20], "extractive_preview": " ".join(lines)[:850]}


class ToolArgs(BaseModel):
    reason: str = Field(default="", description="Optional short purpose for inspecting this already-selected repository.", max_length=300)


class GitHubTool(BaseTool):
    args_schema: Type[BaseModel] = ToolArgs
    _context: AnalysisContext = PrivateAttr()
    _client: GitHubClient = PrivateAttr()
    _origin: str = PrivateAttr(default="agent-selected")
    _key: str = PrivateAttr()
    _suffix: str = PrivateAttr()

    def __init__(self, *, context: AnalysisContext, origin="agent-selected", **kwargs):
        super().__init__(**kwargs)
        self._context = context
        self._client = GitHubClient(context.ref)
        self._origin = origin

    def _fetch(self) -> dict:
        raise NotImplementedError

    def _run(self, reason: str = "") -> str:
        start = time.monotonic()
        cached = self._key in self._context.results and "error" not in self._context.results[self._key]
        status = "success"
        detail = "Retrieved GitHub data."
        try:
            if cached:
                result = self._context.results[self._key]
                detail = "Reused previously retrieved GitHub data."
            else:
                result = self._fetch()
                self._context.results[self._key] = result
            if result.get("available") is False:
                status, detail = "unavailable", result.get("reason", "Not available.")
        except GitHubError as exc:
            result = {"error": str(exc), "source": self._context.ref.endpoint + self._suffix, "http_status": exc.status}
            self._context.results[self._key] = result
            status, detail = "error", str(exc)
        self._context.record(
            kind="tool", name=self.name, origin=self._origin,
            endpoint=self._context.ref.endpoint + self._suffix,
            source="cache" if cached else "GitHub REST",
            status=status, detail=detail, elapsed_ms=round((time.monotonic() - start) * 1000),
        )
        return json.dumps(self._context.evidence().get(self._key, result), ensure_ascii=False)


class RepositoryInfoTool(GitHubTool):
    name: str = "repository_info"
    description: str = "Retrieve public repository name, owner, description, stars, forks, open issues including pull requests, default branch and license from GitHub."
    _key: str = "info"
    _suffix: str = ""

    def _fetch(self) -> dict:
        return self._client.get_info()


class LanguageAnalyzerTool(GitHubTool):
    name: str = "language_analyzer"
    description: str = "Retrieve GitHub programming-language byte counts and calculate each language's percentage of detected code bytes."
    _key: str = "languages"
    _suffix: str = "/languages"

    def _fetch(self) -> dict:
        return self._client.get_languages()


class READMEReaderTool(GitHubTool):
    name: str = "readme_reader"
    description: str = "Fetch and decode the README from GitHub, extract actual headings and introductory prose, and provide bounded documentation text for technical summarization."
    _key: str = "readme"
    _suffix: str = "/readme"

    def _fetch(self) -> dict:
        data = self._client.get_readme()
        if data.get("available"):
            data.update(extract_readme_preview(data["text"]))
        return data


def build_tools(context: AnalysisContext, origin="agent-selected") -> list[GitHubTool]:
    return [
        RepositoryInfoTool(context=context, origin=origin),
        LanguageAnalyzerTool(context=context, origin=origin),
        READMEReaderTool(context=context, origin=origin),
    ]


def collect_repository(context: AnalysisContext) -> None:
    """Explicit app-directed retrieval guarantees all three tools run for a valid repo."""
    for index, tool in enumerate(build_tools(context, "app-directed")):
        tool.run(reason="Initial repository analysis")
        if index == 0 and context.results.get("info", {}).get("error"):
            break
