"""Async GitHub REST API client with pagination, rate-limit handling, and incremental sync."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Optional

import httpx

from app.core.config import Settings, get_settings
from app.models.domain import IssueRecord, PullRequestRecord

logger = logging.getLogger(__name__)


class GitHubAPIError(RuntimeError):
    """Raised on GitHub API failure or rate exhaustion."""


def _parse_dt(val: Optional[str]) -> Optional[datetime]:
    if not val:
        return None
    try:
        return datetime.fromisoformat(val.replace("Z", "+00:00"))
    except ValueError:
        return None


class GitHubClient:
    """Async GitHub REST API client for PRs, issues, reviews, and comments."""

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self.settings = settings or get_settings()
        self.base_url = self.settings.github_api_base_url.rstrip("/")

    def _headers(self) -> dict[str, str]:
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self.settings.github_token:
            headers["Authorization"] = f"Bearer {self.settings.github_token}"
        return headers

    async def _get_paginated(
        self,
        client: httpx.AsyncClient,
        path: str,
        params: Optional[dict[str, Any]] = None,
        max_items: int = 100,
    ) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        url: Optional[str] = f"{self.base_url}{path}"
        query = dict(params or {})
        query.setdefault("per_page", min(100, max_items))

        while url and len(results) < max_items:
            resp = await client.get(url, headers=self._headers(), params=query)
            query = {}  # Next URL already carries query params
            if resp.status_code == 404:
                raise GitHubAPIError(f"GitHub resource not found: {path}")
            if resp.status_code in {403, 429}:
                remaining = resp.headers.get("X-RateLimit-Remaining", "0")
                if remaining == "0" or resp.status_code == 429:
                    reset_at = resp.headers.get("X-RateLimit-Reset", "unknown")
                    raise GitHubAPIError(
                        f"GitHub API rate limit reached (resets at {reset_at})."
                    )
                raise GitHubAPIError(f"GitHub API access forbidden ({resp.status_code}).")
            resp.raise_for_status()
            batch = resp.json()
            if not isinstance(batch, list):
                break
            results.extend(batch)
            if len(batch) < 100:
                break
            url = self._parse_next_link(resp.headers.get("Link"))

        return results[:max_items]

    @staticmethod
    def _parse_next_link(link_header: Optional[str]) -> Optional[str]:
        if not link_header:
            return None
        for part in link_header.split(","):
            section = part.strip().split(";")
            if len(section) == 2 and 'rel="next"' in section[1]:
                return section[0].strip().strip("<>")
        return None

    async def fetch_repo_metadata(self, owner: str, repo: str) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.get(
                f"{self.base_url}/repos/{owner}/{repo}",
                headers=self._headers(),
            )
            if resp.status_code >= 400:
                raise GitHubAPIError(f"Failed to fetch repo metadata ({resp.status_code})")
            return resp.json()

    async def sync_pull_requests(
        self,
        repository_id: str,
        owner: str,
        repo: str,
        max_items: int = 50,
    ) -> list[PullRequestRecord]:
        async with httpx.AsyncClient(timeout=30.0) as client:
            raw_prs = await self._get_paginated(
                client,
                f"/repos/{owner}/{repo}/pulls",
                params={"state": "all", "sort": "updated", "direction": "desc"},
                max_items=max_items,
            )
            records: list[PullRequestRecord] = []
            for pr in raw_prs:
                number = int(pr["number"])
                changed_files: list[str] = []
                patch_parts: list[str] = []
                review_comments: list[dict[str, Any]] = []
                issue_comments: list[dict[str, Any]] = []

                try:
                    files_data = await self._get_paginated(
                        client,
                        f"/repos/{owner}/{repo}/pulls/{number}/files",
                        max_items=50,
                    )
                    for f in files_data:
                        changed_files.append(f.get("filename", ""))
                        if f.get("patch"):
                            patch_parts.append(
                                f"--- {f.get('filename')}\n{f.get('patch', '')[:1000]}"
                            )
                except Exception as exc:
                    logger.debug("Skipping PR #%s files: %s", number, exc)

                try:
                    rev = await self._get_paginated(
                        client,
                        f"/repos/{owner}/{repo}/pulls/{number}/comments",
                        max_items=50,
                    )
                    review_comments = [
                        {
                            "id": c.get("id"),
                            "author": (c.get("user") or {}).get("login", ""),
                            "path": c.get("path", ""),
                            "body": c.get("body", ""),
                            "created_at": c.get("created_at"),
                        }
                        for c in rev
                    ]
                except Exception as exc:
                    logger.debug("Skipping PR #%s review comments: %s", number, exc)

                try:
                    disc = await self._get_paginated(
                        client,
                        f"/repos/{owner}/{repo}/issues/{number}/comments",
                        max_items=50,
                    )
                    issue_comments = [
                        {
                            "id": c.get("id"),
                            "author": (c.get("user") or {}).get("login", ""),
                            "body": c.get("body", ""),
                            "created_at": c.get("created_at"),
                        }
                        for c in disc
                    ]
                except Exception as exc:
                    logger.debug("Skipping PR #%s comments: %s", number, exc)

                state = "merged" if pr.get("merged_at") else pr.get("state", "open")
                records.append(
                    PullRequestRecord(
                        id=f"{repository_id}_pr_{number}",
                        repository_id=repository_id,
                        number=number,
                        title=pr.get("title", ""),
                        description=pr.get("body") or "",
                        author=(pr.get("user") or {}).get("login", ""),
                        state=state,
                        base_branch=(pr.get("base") or {}).get("ref", ""),
                        head_branch=(pr.get("head") or {}).get("ref", ""),
                        changed_files=changed_files,
                        patch_summary="\n".join(patch_parts)[:6000],
                        review_comments=review_comments,
                        comments=issue_comments,
                        merged_commit_sha=pr.get("merge_commit_sha"),
                        created_at=_parse_dt(pr.get("created_at")),
                        updated_at=_parse_dt(pr.get("updated_at")),
                    )
                )
            return records

    async def sync_issues(
        self,
        repository_id: str,
        owner: str,
        repo: str,
        since: Optional[datetime] = None,
        max_items: int = 50,
    ) -> list[IssueRecord]:
        async with httpx.AsyncClient(timeout=30.0) as client:
            params: dict[str, Any] = {
                "state": "all",
                "sort": "updated",
                "direction": "desc",
            }
            if since:
                params["since"] = since.isoformat()

            raw_items = await self._get_paginated(
                client,
                f"/repos/{owner}/{repo}/issues",
                params=params,
                max_items=max_items * 2,
            )
            records: list[IssueRecord] = []
            for item in raw_items:
                if "pull_request" in item:
                    continue  # GitHub /issues returns PRs too
                number = int(item["number"])
                comments: list[dict[str, Any]] = []
                if item.get("comments", 0) > 0:
                    try:
                        raw_comments = await self._get_paginated(
                            client,
                            f"/repos/{owner}/{repo}/issues/{number}/comments",
                            max_items=50,
                        )
                        comments = [
                            {
                                "id": c.get("id"),
                                "author": (c.get("user") or {}).get("login", ""),
                                "body": c.get("body", ""),
                                "created_at": c.get("created_at"),
                            }
                            for c in raw_comments
                        ]
                    except Exception as exc:
                        logger.debug("Skipping issue #%s comments: %s", number, exc)

                records.append(
                    IssueRecord(
                        id=f"{repository_id}_issue_{number}",
                        repository_id=repository_id,
                        number=number,
                        title=item.get("title", ""),
                        description=item.get("body") or "",
                        labels=[lbl.get("name", "") for lbl in item.get("labels", [])],
                        state=item.get("state", "open"),
                        author=(item.get("user") or {}).get("login", ""),
                        assignees=[a.get("login", "") for a in item.get("assignees", [])],
                        comments=comments,
                        created_at=_parse_dt(item.get("created_at")),
                        updated_at=_parse_dt(item.get("updated_at")),
                    )
                )
                if len(records) >= max_items:
                    break
            return records
