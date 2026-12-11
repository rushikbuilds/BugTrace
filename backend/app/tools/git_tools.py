"""Read-only Git commit history and diff analysis tools."""

from __future__ import annotations

from typing import Any

from git import Repo
from pydantic import BaseModel, Field

from app.core.security import SecurityError, wrap_untrusted_content
from app.tools.base import RegisteredTool, ToolContext


class ListCommitsArgs(BaseModel):
    limit: int = Field(default=15, ge=1, le=50)


class SearchCommitsArgs(BaseModel):
    query: str = Field(..., min_length=1, max_length=200)
    limit: int = Field(default=15, ge=1, le=40)


class CommitShaArgs(BaseModel):
    commit_sha: str = Field(..., min_length=4, max_length=64)


class FileHistoryArgs(BaseModel):
    file_path: str = Field(..., min_length=1)
    limit: int = Field(default=15, ge=1, le=40)


class CompareRevisionsArgs(BaseModel):
    old_sha: str = Field(..., min_length=4, max_length=64)
    new_sha: str = Field(default="HEAD", min_length=1, max_length=64)
    file_path: str | None = Field(default=None)


class SymbolCommitsArgs(BaseModel):
    symbol_name: str = Field(..., min_length=1, max_length=200)
    limit: int = Field(default=10, ge=1, le=30)


async def _list_recent_commits(ctx: ToolContext, args: ListCommitsArgs) -> dict[str, Any]:
    commits = await ctx.doc_store.find(
        "commits",
        filters={"repository_id": ctx.repository.id},
        sort_by="timestamp",
        descending=True,
        limit=args.limit,
    )
    return {
        "commits": [
            {
                "sha": c.get("sha"),
                "short_sha": c.get("short_sha"),
                "message": wrap_untrusted_content("commit_message", c.get("message", ""), 500),
                "author_name": c.get("author_name"),
                "timestamp": c.get("timestamp"),
                "changed_files": c.get("changed_files", []),
                "insertions": c.get("insertions", 0),
                "deletions": c.get("deletions", 0),
            }
            for c in commits
        ]
    }


async def _search_commits(ctx: ToolContext, args: SearchCommitsArgs) -> dict[str, Any]:
    commits = await ctx.doc_store.find(
        "commits",
        filters={"repository_id": ctx.repository.id},
        sort_by="timestamp",
        descending=True,
        limit=200,
    )
    q = args.query.lower()
    matched = []
    for c in commits:
        haystack = " ".join(
            [
                c.get("message", ""),
                " ".join(c.get("changed_files", [])),
                c.get("diff_summary", ""),
            ]
        ).lower()
        if q in haystack:
            matched.append(
                {
                    "sha": c.get("sha"),
                    "short_sha": c.get("short_sha"),
                    "message": wrap_untrusted_content("commit_message", c.get("message", ""), 500),
                    "author_name": c.get("author_name"),
                    "timestamp": c.get("timestamp"),
                    "changed_files": c.get("changed_files", []),
                }
            )
            if len(matched) >= args.limit:
                break
    return {"commits": matched, "count": len(matched)}


async def _find_commit_record(ctx: ToolContext, sha_prefix: str) -> dict[str, Any] | None:
    commits = await ctx.doc_store.find(
        "commits", filters={"repository_id": ctx.repository.id}, limit=200
    )
    for c in commits:
        if c.get("sha", "").startswith(sha_prefix):
            return c
    return None


async def _get_commit_details(ctx: ToolContext, args: CommitShaArgs) -> dict[str, Any]:
    record = await _find_commit_record(ctx, args.commit_sha)
    if record:
        return {
            "sha": record.get("sha"),
            "message": wrap_untrusted_content("commit_message", record.get("message", ""), 1000),
            "author_name": record.get("author_name"),
            "timestamp": record.get("timestamp"),
            "changed_files": record.get("changed_files", []),
            "insertions": record.get("insertions", 0),
            "deletions": record.get("deletions", 0),
            "parents": record.get("parents", []),
        }
    return {"error": f"Commit '{args.commit_sha}' not found."}


async def _get_commit_diff(ctx: ToolContext, args: CommitShaArgs) -> dict[str, Any]:
    record = await _find_commit_record(ctx, args.commit_sha)
    if record and record.get("diff_summary"):
        return {
            "sha": record.get("sha"),
            "diff": wrap_untrusted_content(f"commit:{record.get('short_sha')}", record["diff_summary"], 8000),
        }
    try:
        repo = Repo(ctx.repo_root)
        commit = repo.commit(args.commit_sha)
        diff_text = repo.git.show(commit.hexsha, "--stat", "-p", "--no-color")
        return {
            "sha": commit.hexsha,
            "diff": wrap_untrusted_content(f"commit:{commit.hexsha[:8]}", diff_text, 8000),
        }
    except Exception as exc:
        return {"error": f"Unable to inspect diff for '{args.commit_sha}': {exc}"}


async def _get_file_history(ctx: ToolContext, args: FileHistoryArgs) -> dict[str, Any]:
    try:
        ctx.safe_path(args.file_path)
    except SecurityError as exc:
        return {"error": str(exc)}

    commits = await ctx.doc_store.find(
        "commits",
        filters={"repository_id": ctx.repository.id},
        sort_by="timestamp",
        descending=True,
        limit=200,
    )
    relevant = [
        {
            "sha": c.get("sha"),
            "short_sha": c.get("short_sha"),
            "message": wrap_untrusted_content("commit_message", c.get("message", ""), 500),
            "author_name": c.get("author_name"),
            "timestamp": c.get("timestamp"),
        }
        for c in commits
        if args.file_path in (c.get("changed_files") or [])
    ][: args.limit]
    return {"file_path": args.file_path, "commits": relevant, "count": len(relevant)}


async def _compare_revisions(ctx: ToolContext, args: CompareRevisionsArgs) -> dict[str, Any]:
    if args.file_path:
        try:
            ctx.safe_path(args.file_path)
        except SecurityError as exc:
            return {"error": str(exc)}
    try:
        repo = Repo(ctx.repo_root)
        git_args = [args.old_sha, args.new_sha, "--no-color"]
        if args.file_path:
            git_args.extend(["--", args.file_path])
        diff_text = repo.git.diff(*git_args)
        return {
            "old_sha": args.old_sha,
            "new_sha": args.new_sha,
            "diff": wrap_untrusted_content("git_diff", diff_text or "No differences.", 8000),
        }
    except Exception as exc:
        return {"error": f"Failed to compare revisions: {exc}"}


async def _find_commits_affecting_symbol(ctx: ToolContext, args: SymbolCommitsArgs) -> dict[str, Any]:
    chunks = ctx.vector_store.scroll_chunks(
        repository_id=ctx.repository.id, symbol_name=args.symbol_name, limit=10
    )
    candidate_files = {c.get("file_path") for c in chunks if c.get("file_path")}
    commits = await ctx.doc_store.find(
        "commits",
        filters={"repository_id": ctx.repository.id},
        sort_by="timestamp",
        descending=True,
        limit=200,
    )
    matches = []
    sym_lower = args.symbol_name.lower()
    for c in commits:
        changed = set(c.get("changed_files") or [])
        in_file = bool(changed & candidate_files)
        in_diff = sym_lower in (c.get("diff_summary") or "").lower() or sym_lower in (c.get("message") or "").lower()
        if in_file or in_diff:
            matches.append(
                {
                    "sha": c.get("sha"),
                    "short_sha": c.get("short_sha"),
                    "message": wrap_untrusted_content("commit_message", c.get("message", ""), 500),
                    "timestamp": c.get("timestamp"),
                    "changed_files": c.get("changed_files", []),
                }
            )
            if len(matches) >= args.limit:
                break
    return {"symbol": args.symbol_name, "commits": matches, "count": len(matches)}


def get_git_tools() -> list[RegisteredTool]:
    return [
        RegisteredTool(
            name="list_recent_commits",
            description="List recent commits in the repository with changed files and stats.",
            args_schema=ListCommitsArgs,
            handler=_list_recent_commits,
        ),
        RegisteredTool(
            name="search_commits",
            description="Search commit messages, changed files, and diff summaries by keyword.",
            args_schema=SearchCommitsArgs,
            handler=_search_commits,
        ),
        RegisteredTool(
            name="get_commit_details",
            description="Retrieve metadata and changed files for a specific commit SHA.",
            args_schema=CommitShaArgs,
            handler=_get_commit_details,
        ),
        RegisteredTool(
            name="get_commit_diff",
            description="Inspect the patch diff introduced by a commit SHA.",
            args_schema=CommitShaArgs,
            handler=_get_commit_diff,
        ),
        RegisteredTool(
            name="get_file_history",
            description="Get commits that modified a specific repository file.",
            args_schema=FileHistoryArgs,
            handler=_get_file_history,
        ),
        RegisteredTool(
            name="compare_file_revisions",
            description="Compare two Git revisions (optionally scoped to a single file path).",
            args_schema=CompareRevisionsArgs,
            handler=_compare_revisions,
        ),
        RegisteredTool(
            name="find_commits_affecting_symbol",
            description="Find commits touching a symbol's file or mentioning the symbol in diffs/messages.",
            args_schema=SymbolCommitsArgs,
            handler=_find_commits_affecting_symbol,
        ),
    ]
