"""AST-aware semantic code chunker with oversized-symbol splitting and fallback windowing."""

from __future__ import annotations

import hashlib
import uuid

from app.ingestion.ast_parser import ASTSymbol, parse_source_ast
from app.ingestion.language_detector import is_tree_sitter_supported
from app.models.domain import CodeChunk

CHUNK_UUID_NAMESPACE = uuid.UUID("7f3b5c42-9c9a-4f38-9a28-72882f7e4911")


def _make_chunk_id(repository_id: str, file_path: str, start_line: int, end_line: int, idx: int) -> str:
    key = f"{repository_id}:{file_path}:{start_line}:{end_line}:{idx}"
    return str(uuid.uuid5(CHUNK_UUID_NAMESPACE, key))


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()


def _split_large_block(
    lines: list[str],
    base_start_line: int,
    max_lines: int = 80,
    overlap: int = 12,
) -> list[tuple[int, int, str]]:
    """Split an oversized block into overlapping logical sections preserving line numbers."""
    sections: list[tuple[int, int, str]] = []
    total = len(lines)
    if total <= max_lines:
        return [(base_start_line, base_start_line + total - 1, "\n".join(lines))]

    step = max(1, max_lines - overlap)
    offset = 0
    while offset < total:
        end_offset = min(total, offset + max_lines)
        sub_lines = lines[offset:end_offset]
        s_line = base_start_line + offset
        e_line = base_start_line + end_offset - 1
        sections.append((s_line, e_line, "\n".join(sub_lines)))
        if end_offset >= total:
            break
        offset += step
    return sections


def chunk_source_file(
    repository_id: str,
    file_path: str,
    language: str,
    content: str,
    commit_sha: str = "",
    max_symbol_lines: int = 80,
) -> list[CodeChunk]:
    """
    Generate AST-aware semantic chunks for supported languages, or bounded line-window
    chunks for unsupported/config/documentation files.
    """
    if not content.strip():
        return []

    chunks: list[CodeChunk] = []
    all_lines = content.splitlines()

    if is_tree_sitter_supported(language):
        parsed = parse_source_ast(content, language)
        if parsed.parse_succeeded and parsed.symbols:
            # Prefer methods/functions over full huge classes if class contains methods,
            # while still keeping compact classes or class headers.
            method_parents = {
                s.parent_symbol for s in parsed.symbols if s.parent_symbol and s.symbol_type == "method"
            }
            selected_symbols: list[ASTSymbol] = []
            for sym in parsed.symbols:
                line_count = sym.end_line - sym.start_line + 1
                if sym.symbol_type == "class" and sym.symbol_name in method_parents and line_count > max_symbol_lines:
                    # Keep class header (first 25 lines) so inheritance/fields remain searchable
                    header_end = min(sym.end_line, sym.start_line + 24)
                    header_content = "\n".join(all_lines[sym.start_line - 1 : header_end])
                    selected_symbols.append(
                        ASTSymbol(
                            symbol_name=sym.symbol_name,
                            symbol_type="class_header",
                            start_line=sym.start_line,
                            end_line=header_end,
                            parent_symbol=sym.parent_symbol,
                            signature=sym.signature,
                            docstring=sym.docstring,
                            referenced_symbols=sym.referenced_symbols,
                            content=header_content,
                        )
                    )
                else:
                    selected_symbols.append(sym)

            for idx, sym in enumerate(selected_symbols):
                sym_lines = sym.content.splitlines()
                sub_blocks = _split_large_block(
                    sym_lines,
                    base_start_line=sym.start_line,
                    max_lines=max_symbol_lines,
                )
                for part_idx, (s_line, e_line, part_text) in enumerate(sub_blocks):
                    contextual_content = part_text
                    if part_idx > 0 and sym.signature:
                        contextual_content = f"# Parent context: {sym.signature}\n{part_text}"
                    cid = _make_chunk_id(repository_id, file_path, s_line, e_line, idx * 100 + part_idx)
                    chunks.append(
                        CodeChunk(
                            chunk_id=cid,
                            repository_id=repository_id,
                            file_path=file_path,
                            language=language,
                            symbol_name=sym.symbol_name,
                            symbol_type=sym.symbol_type,
                            start_line=s_line,
                            end_line=e_line,
                            parent_symbol=sym.parent_symbol,
                            imports=parsed.imports,
                            signature=sym.signature,
                            docstring=sym.docstring,
                            referenced_symbols=sym.referenced_symbols,
                            content=contextual_content,
                            content_hash=_sha256(contextual_content),
                            commit_sha=commit_sha,
                        )
                    )
            return chunks

    # Fallback bounded text/module chunking for unsupported languages or files without symbols
    blocks = _split_large_block(all_lines, base_start_line=1, max_lines=max_symbol_lines, overlap=10)
    for idx, (s_line, e_line, part_text) in enumerate(blocks):
        cid = _make_chunk_id(repository_id, file_path, s_line, e_line, idx)
        chunks.append(
            CodeChunk(
                chunk_id=cid,
                repository_id=repository_id,
                file_path=file_path,
                language=language,
                symbol_name=file_path.rsplit("/", 1)[-1],
                symbol_type="module" if len(blocks) == 1 else "block",
                start_line=s_line,
                end_line=e_line,
                parent_symbol=None,
                imports=[],
                content=part_text,
                content_hash=_sha256(part_text),
                commit_sha=commit_sha,
            )
        )
    return chunks
