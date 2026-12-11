"""Deterministic runtime log parsing and stack-trace correlation tools."""

from __future__ import annotations

import json
import re
from collections import Counter
from typing import Any, Optional

from pydantic import BaseModel, Field

from app.core.security import wrap_untrusted_content
from app.tools.base import RegisteredTool, ToolContext

TIMESTAMP_RE = re.compile(
    r"\b\d{4}-\d{2}-\d{2}[T\s]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?\b"
)
PYTHON_FRAME_RE = re.compile(r'File "([^"]+)", line (\d+), in ([A-Za-z0-9_<>.]+)')
JS_FRAME_RE = re.compile(r"at\s+(?:([A-Za-z0-9_$.<>]+)\s+\()?([^\s()]+):(\d+):(\d+)\)?")
JS_SYMBOL_ONLY_RE = re.compile(r"at\s+([A-Za-z0-9_$.<>]+)\s*$")
JAVA_FRAME_RE = re.compile(r"at\s+([A-Za-z0-9_$.]+)\(([^:()]+):(\d+)\)")
EXCEPTION_LINE_RE = re.compile(
    r"^([A-Za-z0-9_.]*(?:Error|Exception|Panic|Fault|Failure)):\s*(.+)$"
)
ERROR_LEVEL_RE = re.compile(r"\b(ERROR|CRITICAL|FATAL|EXCEPTION|TRACEBACK|PANIC)\b", re.IGNORECASE)


def parse_log_content_deterministic(log_content: str) -> dict[str, Any]:
    """Safely parse plain text, stack traces, or JSON logs without executing any content."""
    lines = log_content.splitlines()
    timestamps: list[str] = []
    exceptions: list[dict[str, str]] = []
    frames: list[dict[str, Any]] = []
    error_lines: list[str] = []
    json_records: list[dict[str, Any]] = []

    for line in lines[:5000]:
        stripped = line.strip()
        if not stripped:
            continue

        # Attempt JSON line parsing
        if stripped.startswith("{") and stripped.endswith("}"):
            try:
                obj = json.loads(stripped)
                if isinstance(obj, dict):
                    json_records.append(obj)
                    level = str(obj.get("level") or obj.get("severity") or "").upper()
                    msg = str(obj.get("message") or obj.get("msg") or obj.get("error") or "")
                    ts = obj.get("timestamp") or obj.get("time") or obj.get("@timestamp")
                    if ts:
                        timestamps.append(str(ts))
                    if level in {"ERROR", "FATAL", "CRITICAL"} or obj.get("error") or obj.get("stack"):
                        error_lines.append(msg or stripped[:200])
                    if isinstance(obj.get("stack"), str):
                        for sline in obj["stack"].splitlines():
                            _extract_frames_from_line(sline, frames)
                    continue
            except json.JSONDecodeError:
                pass

        ts_match = TIMESTAMP_RE.search(stripped)
        if ts_match:
            timestamps.append(ts_match.group(0))

        exc_match = EXCEPTION_LINE_RE.match(stripped)
        if exc_match:
            exceptions.append(
                {"error_type": exc_match.group(1), "error_message": exc_match.group(2).strip()}
            )

        _extract_frames_from_line(stripped, frames)

        if ERROR_LEVEL_RE.search(stripped) or exc_match:
            error_lines.append(stripped[:300])

    counts = Counter(error_lines)
    recurring = [{"message": msg, "count": cnt} for msg, cnt in counts.most_common(10)]

    return {
        "line_count": len(lines),
        "timestamps_found": len(timestamps),
        "first_timestamp": timestamps[0] if timestamps else None,
        "last_timestamp": timestamps[-1] if timestamps else None,
        "exceptions": exceptions[:20],
        "stack_frames": frames[:40],
        "recurring_errors": recurring,
        "json_log_entries": len(json_records),
    }


def _extract_frames_from_line(line: str, frames: list[dict[str, Any]]) -> None:
    m_py = PYTHON_FRAME_RE.search(line)
    if m_py:
        frames.append(
            {
                "file": m_py.group(1),
                "line": int(m_py.group(2)),
                "function": m_py.group(3),
                "runtime": "python",
            }
        )
        return

    m_java = JAVA_FRAME_RE.search(line)
    if m_java:
        frames.append(
            {
                "file": m_java.group(2),
                "line": int(m_java.group(3)),
                "function": m_java.group(1),
                "runtime": "java",
            }
        )
        return

    m_js = JS_FRAME_RE.search(line)
    if m_js:
        frames.append(
            {
                "file": m_js.group(2),
                "line": int(m_js.group(3)),
                "function": m_js.group(1) or "anonymous",
                "runtime": "javascript",
            }
        )
        return

    m_js_sym = JS_SYMBOL_ONLY_RE.search(line)
    if m_js_sym:
        frames.append(
            {
                "file": None,
                "line": None,
                "function": m_js_sym.group(1),
                "runtime": "javascript",
            }
        )


class LogInputArgs(BaseModel):
    log_id: Optional[str] = Field(default=None, description="Optional uploaded log ID")
    log_content: Optional[str] = Field(default=None, description="Raw log snippet if log_id not specified")


class LocateErrorArgs(BaseModel):
    file_hint: Optional[str] = Field(default=None)
    function_hint: Optional[str] = Field(default=None)
    line: Optional[int] = Field(default=None, ge=1)
    error_message: Optional[str] = Field(default=None)


async def _load_log_text(ctx: ToolContext, args: LogInputArgs) -> str:
    if args.log_id:
        doc = await ctx.doc_store.get_one("logs", args.log_id)
        if doc:
            return str(doc.get("content", ""))
    if args.log_content:
        return args.log_content
    if ctx.session_id:
        logs = await ctx.doc_store.find("logs", filters={"session_id": ctx.session_id}, limit=10)
        return "\n".join(str(entry.get("content", "")) for entry in logs)
    return ""


async def _parse_log_file(ctx: ToolContext, args: LogInputArgs) -> dict[str, Any]:
    text = await _load_log_text(ctx, args)
    if not text:
        return {"error": "No diagnostic logs available in this session."}
    parsed = parse_log_content_deterministic(text)
    parsed["raw_preview"] = wrap_untrusted_content("log_preview", text, 2000)
    return parsed


async def _extract_stack_trace(ctx: ToolContext, args: LogInputArgs) -> dict[str, Any]:
    text = await _load_log_text(ctx, args)
    if not text:
        return {"error": "No diagnostic logs available."}
    parsed = parse_log_content_deterministic(text)
    return {
        "exceptions": parsed["exceptions"],
        "stack_frames": parsed["stack_frames"],
    }


async def _identify_error_patterns(ctx: ToolContext, args: LogInputArgs) -> dict[str, Any]:
    text = await _load_log_text(ctx, args)
    if not text:
        return {"error": "No diagnostic logs available."}
    parsed = parse_log_content_deterministic(text)
    return {
        "recurring_errors": parsed["recurring_errors"],
        "first_timestamp": parsed["first_timestamp"],
        "last_timestamp": parsed["last_timestamp"],
        "exceptions": parsed["exceptions"],
    }


async def _locate_error_in_repository(ctx: ToolContext, args: LocateErrorArgs) -> dict[str, Any]:
    matches: list[dict[str, Any]] = []
    if args.file_hint:
        norm_hint = args.file_hint.replace("\\", "/").lstrip("./")
        candidate_files = [
            f for f in ctx.repository.file_hashes.keys() if norm_hint.endswith(f) or f.endswith(norm_hint) or norm_hint in f
        ]
        for fpath in candidate_files[:5]:
            chunks = ctx.vector_store.scroll_chunks(
                repository_id=ctx.repository.id, file_path=fpath, limit=30
            )
            for c in chunks:
                if args.line is None or (c.get("start_line", 0) <= args.line <= c.get("end_line", 10**9)):
                    matches.append(
                        {
                            "file_path": c.get("file_path"),
                            "symbol_name": c.get("symbol_name"),
                            "start_line": c.get("start_line"),
                            "end_line": c.get("end_line"),
                            "content": wrap_untrusted_content(fpath, c.get("content", ""), 2000),
                        }
                    )

    if args.function_hint and not matches:
        func_name = args.function_hint.split(".")[-1]
        chunks = ctx.vector_store.scroll_chunks(
            repository_id=ctx.repository.id, symbol_name=func_name, limit=10
        )
        for c in chunks:
            matches.append(
                {
                    "file_path": c.get("file_path"),
                    "symbol_name": c.get("symbol_name"),
                    "start_line": c.get("start_line"),
                    "end_line": c.get("end_line"),
                    "content": wrap_untrusted_content(str(c.get("file_path")), c.get("content", ""), 2000),
                }
            )

    if args.error_message and not matches:
        kw_hits = ctx.vector_store.keyword_search(
            repository_id=ctx.repository.id, query=args.error_message, limit=5
        )
        for c in kw_hits:
            matches.append(
                {
                    "file_path": c.get("file_path"),
                    "symbol_name": c.get("symbol_name"),
                    "start_line": c.get("start_line"),
                    "end_line": c.get("end_line"),
                    "content": wrap_untrusted_content(str(c.get("file_path")), c.get("content", ""), 1500),
                }
            )

    return {"matches": matches[:10], "count": len(matches)}


async def _correlate_log_with_code(ctx: ToolContext, args: LogInputArgs) -> dict[str, Any]:
    text = await _load_log_text(ctx, args)
    if not text:
        return {"error": "No diagnostic logs available."}
    parsed = parse_log_content_deterministic(text)
    correlations: list[dict[str, Any]] = []
    for frame in parsed["stack_frames"][:10]:
        res = await _locate_error_in_repository(
            ctx,
            LocateErrorArgs(
                file_hint=frame.get("file"),
                function_hint=frame.get("function"),
                line=frame.get("line"),
            ),
        )
        if res["matches"]:
            correlations.append({"frame": frame, "code_matches": res["matches"][:3]})
    return {
        "exceptions": parsed["exceptions"],
        "correlations": correlations,
    }


async def _search_related_errors(ctx: ToolContext, args: LocateErrorArgs) -> dict[str, Any]:
    query = " ".join(filter(None, [args.error_message, args.function_hint, args.file_hint])) or "error"
    vec = await ctx.embedding_service.embed_query(query)
    hits = ctx.vector_store.hybrid_search(
        repository_id=ctx.repository.id, query=query, query_vector=vec, limit=8
    )
    return {
        "matches": [
            {
                "file_path": h.get("file_path"),
                "symbol_name": h.get("symbol_name"),
                "start_line": h.get("start_line"),
                "end_line": h.get("end_line"),
                "content": wrap_untrusted_content(str(h.get("file_path")), h.get("content", ""), 1500),
            }
            for h in hits
        ]
    }


def get_log_tools() -> list[RegisteredTool]:
    return [
        RegisteredTool(
            name="parse_log_file",
            description="Parse uploaded session logs to extract timestamps, exceptions, stack traces, and recurring errors.",
            args_schema=LogInputArgs,
            handler=_parse_log_file,
        ),
        RegisteredTool(
            name="extract_stack_trace",
            description="Extract structured stack frames and exception headers from diagnostic logs.",
            args_schema=LogInputArgs,
            handler=_extract_stack_trace,
        ),
        RegisteredTool(
            name="identify_error_patterns",
            description="Identify recurring error messages and timestamp ranges in logs.",
            args_schema=LogInputArgs,
            handler=_identify_error_patterns,
        ),
        RegisteredTool(
            name="locate_error_in_repository",
            description="Map a file path, line number, function name, or error message to indexed repository code.",
            args_schema=LocateErrorArgs,
            handler=_locate_error_in_repository,
        ),
        RegisteredTool(
            name="correlate_log_with_code",
            description="Automatically correlate stack-trace frames in session logs with repository source chunks.",
            args_schema=LogInputArgs,
            handler=_correlate_log_with_code,
        ),
        RegisteredTool(
            name="search_related_errors",
            description="Search repository code for error messages, exception classes, or failing symbols.",
            args_schema=LocateErrorArgs,
            handler=_search_related_errors,
        ),
    ]
