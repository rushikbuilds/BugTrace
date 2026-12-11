"""Read-only repository and Qdrant code retrieval tools."""

from __future__ import annotations

import hashlib
import re
from typing import Any, Optional

from pydantic import BaseModel, Field

from app.core.security import SecurityError, wrap_untrusted_content
from app.ingestion.language_detector import detect_language
from app.ingestion.repository_scanner import is_secret_file
from app.tools.base import RegisteredTool, ToolContext


class CodeSearchArgs(BaseModel):
    query: str = Field(..., min_length=1, max_length=500, description="Natural language or identifier search query")
    language: Optional[str] = Field(default=None, description="Optional language filter (e.g., python, typescript)")
    symbol_type: Optional[str] = Field(default=None, description="Optional symbol type (function, class, method)")
    file_path: Optional[str] = Field(default=None, description="Optional exact relative file path filter")
    limit: int = Field(default=8, ge=1, le=20, description="Max chunks to return")


class FileContentArgs(BaseModel):
    file_path: str = Field(..., min_length=1, description="Relative path inside the repository")
    start_line: int = Field(default=1, ge=1, description="1-based start line")
    end_line: Optional[int] = Field(default=None, ge=1, description="1-based end line (max 250 lines per call)")


class SymbolLookupArgs(BaseModel):
    symbol_name: str = Field(..., min_length=1, max_length=200, description="Exact or partial function/class/method name")
    limit: int = Field(default=10, ge=1, le=25)


class FilePathArgs(BaseModel):
    file_path: str = Field(..., min_length=1, description="Relative file path inside the repository")


class EmptyArgs(BaseModel):
    pass


class SearchFilesArgs(BaseModel):
    query: str = Field(..., min_length=1, max_length=200, description="Substring or glob pattern for file paths")
    limit: int = Field(default=25, ge=1, le=100)


def _format_chunk_result(c: dict[str, Any]) -> dict[str, Any]:
    return {
        "chunk_id": c.get("chunk_id"),
        "file_path": c.get("file_path"),
        "language": c.get("language"),
        "symbol_name": c.get("symbol_name"),
        "symbol_type": c.get("symbol_type"),
        "start_line": c.get("start_line"),
        "end_line": c.get("end_line"),
        "parent_symbol": c.get("parent_symbol"),
        "score": c.get("score"),
        "content": wrap_untrusted_content(
            f"{c.get('file_path')}:{c.get('start_line')}-{c.get('end_line')}",
            c.get("content", ""),
            max_chars=3000,
        ),
    }


async def _semantic_code_search(ctx: ToolContext, args: CodeSearchArgs) -> dict[str, Any]:
    vec = await ctx.embedding_service.embed_query(args.query)
    hits = ctx.vector_store.semantic_search(
        repository_id=ctx.repository.id,
        query_vector=vec,
        limit=args.limit,
        language=args.language,
        symbol_type=args.symbol_type,
        file_path=args.file_path,
    )
    return {"results": [_format_chunk_result(h) for h in hits], "count": len(hits)}


async def _hybrid_code_search(ctx: ToolContext, args: CodeSearchArgs) -> dict[str, Any]:
    vec = await ctx.embedding_service.embed_query(args.query)
    hits = ctx.vector_store.hybrid_search(
        repository_id=ctx.repository.id,
        query=args.query,
        query_vector=vec,
        limit=args.limit,
        language=args.language,
        symbol_type=args.symbol_type,
        file_path=args.file_path,
    )
    return {"results": [_format_chunk_result(h) for h in hits], "count": len(hits)}


async def _keyword_code_search(ctx: ToolContext, args: CodeSearchArgs) -> dict[str, Any]:
    hits = ctx.vector_store.keyword_search(
        repository_id=ctx.repository.id,
        query=args.query,
        limit=args.limit,
        language=args.language,
        symbol_type=args.symbol_type,
        file_path=args.file_path,
    )
    return {"results": [_format_chunk_result(h) for h in hits], "count": len(hits)}


async def _get_file_content(ctx: ToolContext, args: FileContentArgs) -> dict[str, Any]:
    try:
        target = ctx.safe_path(args.file_path)
    except SecurityError as exc:
        return {"error": str(exc)}
    if not target.exists() or not target.is_file():
        return {"error": f"File not found: {args.file_path}"}
    if is_secret_file(target.name):
        return {"error": "Access to secret/credential files is prohibited."}

    raw = target.read_text(encoding="utf-8", errors="replace")
    lines = raw.splitlines()
    total = len(lines)
    start = min(max(1, args.start_line), max(1, total))
    requested_end = args.end_line if args.end_line is not None else start + 199
    end = min(total, max(start, min(requested_end, start + 249)))
    numbered = "\n".join(f"{idx}: {lines[idx - 1]}" for idx in range(start, end + 1))
    return {
        "file_path": args.file_path,
        "language": detect_language(target),
        "total_lines": total,
        "start_line": start,
        "end_line": end,
        "content": wrap_untrusted_content(args.file_path, numbered, max_chars=12000),
    }


async def _get_symbol_definition(ctx: ToolContext, args: SymbolLookupArgs) -> dict[str, Any]:
    exact = ctx.vector_store.scroll_chunks(
        repository_id=ctx.repository.id,
        symbol_name=args.symbol_name,
        limit=args.limit,
    )
    if exact:
        return {"matches": [_format_chunk_result(c) for c in exact], "count": len(exact)}

    # Fallback partial match
    all_chunks = ctx.vector_store.scroll_chunks(repository_id=ctx.repository.id, limit=1000)
    target_lower = args.symbol_name.lower()
    partial = [
        c
        for c in all_chunks
        if target_lower in (c.get("symbol_name") or "").lower()
    ][: args.limit]
    return {"matches": [_format_chunk_result(c) for c in partial], "count": len(partial)}


async def _find_symbol_references(ctx: ToolContext, args: SymbolLookupArgs) -> dict[str, Any]:
    chunks = ctx.vector_store.scroll_chunks(repository_id=ctx.repository.id, limit=1500)
    pattern = re.compile(rf"\b{re.escape(args.symbol_name)}\b")
    matches: list[dict[str, Any]] = []
    for c in chunks:
        content = c.get("content", "")
        if pattern.search(content):
            matching_lines = [
                c.get("start_line", 1) + idx
                for idx, line in enumerate(content.splitlines())
                if pattern.search(line)
            ]
            matches.append(
                {
                    "file_path": c.get("file_path"),
                    "symbol_name": c.get("symbol_name"),
                    "symbol_type": c.get("symbol_type"),
                    "start_line": c.get("start_line"),
                    "end_line": c.get("end_line"),
                    "matching_lines": matching_lines[:10],
                    "snippet": wrap_untrusted_content(
                        f"{c.get('file_path')}",
                        content[:800],
                        max_chars=800,
                    ),
                }
            )
            if len(matches) >= args.limit:
                break
    return {"symbol": args.symbol_name, "references": matches, "count": len(matches)}


async def _get_file_imports(ctx: ToolContext, args: FilePathArgs) -> dict[str, Any]:
    chunks = ctx.vector_store.scroll_chunks(
        repository_id=ctx.repository.id,
        file_path=args.file_path,
        limit=20,
    )
    imports: list[str] = []
    for c in chunks:
        for imp in c.get("imports") or []:
            if imp not in imports:
                imports.append(imp)
    return {"file_path": args.file_path, "imports": imports}


async def _get_repository_structure(ctx: ToolContext, _: EmptyArgs) -> dict[str, Any]:
    return {
        "repository_id": ctx.repository.id,
        "name": ctx.repository.name,
        "indexed_commit": ctx.repository.indexed_commit,
        "structure": ctx.repository.structure.model_dump(mode="json"),
    }


async def _search_files(ctx: ToolContext, args: SearchFilesArgs) -> dict[str, Any]:
    q = args.query.lower()
    matched = [
        path
        for path in sorted(ctx.repository.file_hashes.keys())
        if q in path.lower()
    ][: args.limit]
    return {"files": matched, "count": len(matched)}


async def _get_file_metadata(ctx: ToolContext, args: FilePathArgs) -> dict[str, Any]:
    try:
        target = ctx.safe_path(args.file_path)
    except SecurityError as exc:
        return {"error": str(exc)}
    if not target.exists() or not target.is_file():
        return {"error": f"File not found: {args.file_path}"}
    raw = target.read_bytes()
    return {
        "file_path": args.file_path,
        "language": detect_language(target),
        "size_bytes": len(raw),
        "line_count": len(raw.splitlines()),
        "content_hash": hashlib.sha256(raw).hexdigest(),
    }


def get_code_tools() -> list[RegisteredTool]:
    return [
        RegisteredTool(
            name="semantic_code_search",
            description="Search Qdrant vector index semantically for relevant source code chunks.",
            args_schema=CodeSearchArgs,
            handler=_semantic_code_search,
        ),
        RegisteredTool(
            name="hybrid_code_search",
            description="Combine semantic vector search and exact identifier/keyword search over repository code.",
            args_schema=CodeSearchArgs,
            handler=_hybrid_code_search,
        ),
        RegisteredTool(
            name="keyword_code_search",
            description="Search indexed code chunks for exact identifiers, error codes, or text matches.",
            args_schema=CodeSearchArgs,
            handler=_keyword_code_search,
        ),
        RegisteredTool(
            name="get_file_content",
            description="Read a line range from a repository file (read-only, path-sandboxed).",
            args_schema=FileContentArgs,
            handler=_get_file_content,
        ),
        RegisteredTool(
            name="get_symbol_definition",
            description="Retrieve AST-indexed function, class, or method definition by symbol name.",
            args_schema=SymbolLookupArgs,
            handler=_get_symbol_definition,
        ),
        RegisteredTool(
            name="find_symbol_references",
            description="Find code chunks referencing a given function, class, or variable symbol.",
            args_schema=SymbolLookupArgs,
            handler=_find_symbol_references,
        ),
        RegisteredTool(
            name="get_file_imports",
            description="Inspect import declarations extracted from a source file.",
            args_schema=FilePathArgs,
            handler=_get_file_imports,
        ),
        RegisteredTool(
            name="get_repository_structure",
            description="Inspect repository overview, detected languages, frameworks, routes, models, and directory tree.",
            args_schema=EmptyArgs,
            handler=_get_repository_structure,
        ),
        RegisteredTool(
            name="search_files",
            description="Search indexed repository file paths by substring.",
            args_schema=SearchFilesArgs,
            handler=_search_files,
        ),
        RegisteredTool(
            name="get_file_metadata",
            description="Get language, byte size, line count, and content hash of a repository file.",
            args_schema=FilePathArgs,
            handler=_get_file_metadata,
        ),
    ]
