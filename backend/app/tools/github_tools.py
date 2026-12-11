"""Read-only GitHub PR and Issue retrieval tools backed by MongoDB/store."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from app.core.security import wrap_untrusted_content
from app.tools.base import RegisteredTool, ToolContext


class SearchGitHubArgs(BaseModel):
    query: str = Field(..., min_length=1, max_length=300)
    state: str | None = Field(default=None, description="Optional state filter (open, closed, merged)")
    limit: int = Field(default=10, ge=1, le=30)


class NumberArgs(BaseModel):
    number: int = Field(..., ge=1)


async def _search_issues(ctx: ToolContext, args: SearchGitHubArgs) -> dict[str, Any]:
    issues = await ctx.doc_store.find(
        "issues", filters={"repository_id": ctx.repository.id}, limit=200
    )
    q_tokens = [t for t in args.query.lower().split() if len(t) >= 2]
    scored: list[tuple[int, dict[str, Any]]] = []
    for issue in issues:
        if args.state and issue.get("state") != args.state:
            continue
        blob = " ".join(
            [
                issue.get("title", ""),
                issue.get("description", ""),
                " ".join(issue.get("labels", [])),
                " ".join(c.get("body", "") for c in issue.get("comments", [])),
            ]
        ).lower()
        score = sum(1 for tok in q_tokens if tok in blob)
        if score > 0 or args.query.lower() in blob:
            scored.append(
                (
                    score,
                    {
                        "number": issue.get("number"),
                        "title": wrap_untrusted_content("issue_title", issue.get("title", ""), 300),
                        "state": issue.get("state"),
                        "labels": issue.get("labels", []),
                        "author": issue.get("author"),
                        "comment_count": len(issue.get("comments", [])),
                    },
                )
            )
    scored.sort(key=lambda x: x[0], reverse=True)
    return {"issues": [item for _, item in scored[: args.limit]], "count": len(scored)}


async def _get_issue_details(ctx: ToolContext, args: NumberArgs) -> dict[str, Any]:
    doc = await ctx.doc_store.get_one("issues", f"{ctx.repository.id}_issue_{args.number}")
    if not doc:
        return {"error": f"Issue #{args.number} not found."}
    return {
        "number": doc.get("number"),
        "title": wrap_untrusted_content("issue_title", doc.get("title", ""), 300),
        "description": wrap_untrusted_content("issue_body", doc.get("description", ""), 3000),
        "state": doc.get("state"),
        "labels": doc.get("labels", []),
        "author": doc.get("author"),
        "assignees": doc.get("assignees", []),
        "comments": [
            {
                "author": c.get("author"),
                "body": wrap_untrusted_content("issue_comment", c.get("body", ""), 1000),
                "created_at": c.get("created_at"),
            }
            for c in doc.get("comments", [])[:20]
        ],
    }


async def _search_pull_requests(ctx: ToolContext, args: SearchGitHubArgs) -> dict[str, Any]:
    prs = await ctx.doc_store.find(
        "pull_requests", filters={"repository_id": ctx.repository.id}, limit=200
    )
    q_tokens = [t for t in args.query.lower().split() if len(t) >= 2]
    scored: list[tuple[int, dict[str, Any]]] = []
    for pr in prs:
        if args.state and pr.get("state") != args.state:
            continue
        blob = " ".join(
            [
                pr.get("title", ""),
                pr.get("description", ""),
                " ".join(pr.get("changed_files", [])),
                " ".join(c.get("body", "") for c in pr.get("comments", [])),
                " ".join(c.get("body", "") for c in pr.get("review_comments", [])),
            ]
        ).lower()
        score = sum(1 for tok in q_tokens if tok in blob)
        if score > 0 or args.query.lower() in blob:
            scored.append(
                (
                    score,
                    {
                        "number": pr.get("number"),
                        "title": wrap_untrusted_content("pr_title", pr.get("title", ""), 300),
                        "state": pr.get("state"),
                        "author": pr.get("author"),
                        "changed_files": pr.get("changed_files", [])[:20],
                        "merged_commit_sha": pr.get("merged_commit_sha"),
                    },
                )
            )
    scored.sort(key=lambda x: x[0], reverse=True)
    return {"pull_requests": [item for _, item in scored[: args.limit]], "count": len(scored)}


async def _get_pr_details(ctx: ToolContext, args: NumberArgs) -> dict[str, Any]:
    doc = await ctx.doc_store.get_one("pull_requests", f"{ctx.repository.id}_pr_{args.number}")
    if not doc:
        return {"error": f"Pull request #{args.number} not found."}
    return {
        "number": doc.get("number"),
        "title": wrap_untrusted_content("pr_title", doc.get("title", ""), 300),
        "description": wrap_untrusted_content("pr_body", doc.get("description", ""), 3000),
        "state": doc.get("state"),
        "author": doc.get("author"),
        "base_branch": doc.get("base_branch"),
        "head_branch": doc.get("head_branch"),
        "changed_files": doc.get("changed_files", []),
        "merged_commit_sha": doc.get("merged_commit_sha"),
    }


async def _get_pr_diff(ctx: ToolContext, args: NumberArgs) -> dict[str, Any]:
    doc = await ctx.doc_store.get_one("pull_requests", f"{ctx.repository.id}_pr_{args.number}")
    if not doc:
        return {"error": f"Pull request #{args.number} not found."}
    return {
        "number": doc.get("number"),
        "changed_files": doc.get("changed_files", []),
        "patch_summary": wrap_untrusted_content(
            f"pr_{args.number}_patch", doc.get("patch_summary", "No patch available."), 6000
        ),
    }


async def _get_pr_comments(ctx: ToolContext, args: NumberArgs) -> dict[str, Any]:
    doc = await ctx.doc_store.get_one("pull_requests", f"{ctx.repository.id}_pr_{args.number}")
    if not doc:
        return {"error": f"Pull request #{args.number} not found."}
    return {
        "number": doc.get("number"),
        "review_comments": [
            {
                "author": c.get("author"),
                "path": c.get("path"),
                "body": wrap_untrusted_content("pr_review_comment", c.get("body", ""), 1000),
            }
            for c in doc.get("review_comments", [])[:25]
        ],
        "discussion_comments": [
            {
                "author": c.get("author"),
                "body": wrap_untrusted_content("pr_comment", c.get("body", ""), 1000),
            }
            for c in doc.get("comments", [])[:25]
        ],
    }


async def _find_related_discussions(ctx: ToolContext, args: SearchGitHubArgs) -> dict[str, Any]:
    issues = await _search_issues(ctx, args)
    prs = await _search_pull_requests(ctx, args)
    return {
        "issues": issues.get("issues", []),
        "pull_requests": prs.get("pull_requests", []),
    }


def get_github_tools() -> list[RegisteredTool]:
    return [
        RegisteredTool(
            name="search_issues",
            description="Search synchronized GitHub issues for bug reports and error descriptions.",
            args_schema=SearchGitHubArgs,
            handler=_search_issues,
        ),
        RegisteredTool(
            name="get_issue_details",
            description="Retrieve full description and comments for a GitHub issue number.",
            args_schema=NumberArgs,
            handler=_get_issue_details,
        ),
        RegisteredTool(
            name="search_pull_requests",
            description="Search synchronized GitHub pull requests by title, description, or changed files.",
            args_schema=SearchGitHubArgs,
            handler=_search_pull_requests,
        ),
        RegisteredTool(
            name="get_pr_details",
            description="Retrieve full metadata and changed files for a GitHub pull request number.",
            args_schema=NumberArgs,
            handler=_get_pr_details,
        ),
        RegisteredTool(
            name="get_pr_diff",
            description="Inspect patch/diff summary for a GitHub pull request.",
            args_schema=NumberArgs,
            handler=_get_pr_diff,
        ),
        RegisteredTool(
            name="get_pr_comments",
            description="Retrieve code review and discussion comments on a pull request.",
            args_schema=NumberArgs,
            handler=_get_pr_comments,
        ),
        RegisteredTool(
            name="find_related_discussions",
            description="Search both GitHub issues and pull requests for related historical discussions.",
            args_schema=SearchGitHubArgs,
            handler=_find_related_discussions,
        ),
    ]
