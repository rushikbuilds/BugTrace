"""Read-only repository documentation retrieval tools."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from app.core.security import SecurityError, wrap_untrusted_content
from app.ingestion.language_detector import is_documentation_file
from app.tools.base import RegisteredTool, ToolContext


class SearchDocsArgs(BaseModel):
    query: str = Field(..., min_length=1, max_length=300)
    limit: int = Field(default=6, ge=1, le=20)


class DocPathArgs(BaseModel):
    file_path: str = Field(..., min_length=1)


async def _search_repository_docs(ctx: ToolContext, args: SearchDocsArgs) -> dict[str, Any]:
    doc_paths = [p for p in ctx.repository.structure.documentation_files]
    if not doc_paths:
        doc_paths = [p for p in ctx.repository.file_hashes.keys() if is_documentation_file(p)]

    q_tokens = [t for t in args.query.lower().split() if len(t) >= 2]
    results: list[tuple[int, dict[str, Any]]] = []
    for rel_path in doc_paths:
        try:
            target = ctx.safe_path(rel_path)
            if not target.exists():
                continue
            text = target.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        lower = text.lower()
        score = sum(lower.count(tok) for tok in q_tokens)
        if score > 0 or args.query.lower() in rel_path.lower():
            results.append(
                (
                    score,
                    {
                        "file_path": rel_path,
                        "score": score,
                        "excerpt": wrap_untrusted_content(rel_path, text[:2500], 2500),
                    },
                )
            )
    results.sort(key=lambda x: x[0], reverse=True)
    return {"documents": [item for _, item in results[: args.limit]], "count": len(results)}


async def _get_documentation_file(ctx: ToolContext, args: DocPathArgs) -> dict[str, Any]:
    try:
        target = ctx.safe_path(args.file_path)
    except SecurityError as exc:
        return {"error": str(exc)}
    if not target.exists() or not target.is_file():
        return {"error": f"Documentation file not found: {args.file_path}"}
    content = target.read_text(encoding="utf-8", errors="replace")
    return {
        "file_path": args.file_path,
        "content": wrap_untrusted_content(args.file_path, content, 10000),
    }


def get_documentation_tools() -> list[RegisteredTool]:
    return [
        RegisteredTool(
            name="search_repository_docs",
            description="Search README, markdown, and documentation files in the repository.",
            args_schema=SearchDocsArgs,
            handler=_search_repository_docs,
        ),
        RegisteredTool(
            name="get_documentation_file",
            description="Read a documentation file from the repository.",
            args_schema=DocPathArgs,
            handler=_get_documentation_file,
        ),
    ]
