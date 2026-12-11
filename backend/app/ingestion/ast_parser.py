"""Tree-sitter AST parser for Python, JS, TS/TSX, Java, C++, and Go."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Optional

import tree_sitter_cpp
import tree_sitter_go
import tree_sitter_java
import tree_sitter_javascript
import tree_sitter_python
import tree_sitter_typescript
from tree_sitter import Language, Node, Parser

logger = logging.getLogger(__name__)


@dataclass
class ASTSymbol:
    symbol_name: str
    symbol_type: str  # "class" | "function" | "method" | "interface" | "struct" | "type"
    start_line: int  # 1-based inclusive
    end_line: int  # 1-based inclusive
    parent_symbol: Optional[str] = None
    signature: Optional[str] = None
    docstring: Optional[str] = None
    referenced_symbols: list[str] = field(default_factory=list)
    content: str = ""


@dataclass
class ParsedFileAST:
    language: str
    imports: list[str] = field(default_factory=list)
    symbols: list[ASTSymbol] = field(default_factory=list)
    parse_succeeded: bool = True


_LANGUAGES: dict[str, Language] = {}


def _get_language(lang: str) -> Optional[Language]:
    if lang in _LANGUAGES:
        return _LANGUAGES[lang]
    loaders = {
        "python": lambda: Language(tree_sitter_python.language()),
        "javascript": lambda: Language(tree_sitter_javascript.language()),
        "typescript": lambda: Language(tree_sitter_typescript.language_typescript()),
        "tsx": lambda: Language(tree_sitter_typescript.language_tsx()),
        "java": lambda: Language(tree_sitter_java.language()),
        "cpp": lambda: Language(tree_sitter_cpp.language()),
        "go": lambda: Language(tree_sitter_go.language()),
    }
    loader = loaders.get(lang)
    if not loader:
        return None
    _LANGUAGES[lang] = loader()
    return _LANGUAGES[lang]


# Language-specific AST node categories
IMPORT_NODE_TYPES = {
    "import_statement",
    "import_from_statement",
    "import_declaration",
    "preproc_include",
    "using_declaration",
}

CONTAINER_NODE_TYPES = {
    "class_definition": "class",
    "class_declaration": "class",
    "interface_declaration": "interface",
    "type_alias_declaration": "type",
    "struct_specifier": "struct",
    "type_spec": "type",
}

FUNCTION_NODE_TYPES = {
    "function_definition": "function",
    "function_declaration": "function",
    "method_declaration": "method",
    "method_definition": "method",
    "arrow_function": "function",
}


def _node_text(source_bytes: bytes, node: Node) -> str:
    return source_bytes[node.start_byte : node.end_byte].decode("utf-8", errors="replace")


def _extract_identifier(source_bytes: bytes, node: Node) -> str:
    for field_name in ("name", "declarator"):
        child = node.child_by_field_name(field_name)
        if child is not None:
            if child.type in {"identifier", "type_identifier", "property_identifier", "field_identifier"}:
                return _node_text(source_bytes, child)
            # C++ function_declarator -> nested declarator
            nested = _extract_identifier(source_bytes, child)
            if nested:
                return nested
    for child in node.children:
        if child.type in {"identifier", "type_identifier", "property_identifier", "field_identifier"}:
            return _node_text(source_bytes, child)
    return ""


def _extract_python_docstring(source_bytes: bytes, node: Node) -> Optional[str]:
    body = node.child_by_field_name("body")
    if body is None or not body.children:
        return None
    first = body.children[0]
    if first.type == "expression_statement" and first.children:
        expr = first.children[0]
        if expr.type == "string":
            raw = _node_text(source_bytes, expr).strip()
            return raw.strip("\"'")[:400]
    return None


def _extract_referenced_identifiers(code_text: str, self_name: str) -> list[str]:
    calls = re.findall(r"\b([A-Za-z_][A-Za-z0-9_]{2,})\s*\(", code_text)
    seen: list[str] = []
    for c in calls:
        if c != self_name and c not in seen and c not in {"if", "for", "while", "return", "switch", "catch", "sizeof"}:
            seen.append(c)
        if len(seen) >= 20:
            break
    return seen


def parse_source_ast(code: str, language: str) -> ParsedFileAST:
    """Parse source code with Tree-sitter and extract imports and semantic symbols."""
    ts_lang = _get_language(language)
    if ts_lang is None:
        return ParsedFileAST(language=language, parse_succeeded=False)

    try:
        parser = Parser(ts_lang)
        source_bytes = code.encode("utf-8", errors="replace")
        tree = parser.parse(source_bytes)
    except Exception as exc:
        logger.warning("Tree-sitter parse error for %s: %s", language, exc)
        return ParsedFileAST(language=language, parse_succeeded=False)

    imports: list[str] = []
    symbols: list[ASTSymbol] = []
    lines = code.splitlines()

    def _slice_lines(start_row: int, end_row: int) -> str:
        return "\n".join(lines[start_row : end_row + 1])

    def _walk(node: Node, parent_container: Optional[str] = None) -> None:
        ntype = node.type

        if ntype in IMPORT_NODE_TYPES:
            imp_text = " ".join(_node_text(source_bytes, node).split())
            if imp_text and imp_text not in imports:
                imports.append(imp_text[:200])
            return

        # Handle decorated definitions in Python by unwrapping inner class/function
        if ntype == "decorated_definition":
            for child in node.children:
                if child.type in CONTAINER_NODE_TYPES or child.type in FUNCTION_NODE_TYPES:
                    # Include decorator lines in start_line
                    _handle_symbol_node(child, parent_container, override_start_row=node.start_point.row)
                    return

        if ntype in CONTAINER_NODE_TYPES or ntype in FUNCTION_NODE_TYPES:
            _handle_symbol_node(node, parent_container)
            return

        # Handle variable declarations holding arrow functions (JS/TS const foo = () => ...)
        if ntype in {"lexical_declaration", "variable_declaration"}:
            for child in node.children:
                if child.type == "variable_declarator":
                    val = child.child_by_field_name("value")
                    name_node = child.child_by_field_name("name")
                    if val is not None and val.type == "arrow_function" and name_node is not None:
                        sym_name = _node_text(source_bytes, name_node)
                        start_row = node.start_point.row
                        end_row = node.end_point.row
                        content = _slice_lines(start_row, end_row)
                        symbols.append(
                            ASTSymbol(
                                symbol_name=sym_name,
                                symbol_type="function",
                                start_line=start_row + 1,
                                end_line=end_row + 1,
                                parent_symbol=parent_container,
                                signature=content.splitlines()[0][:200] if content else None,
                                referenced_symbols=_extract_referenced_identifiers(content, sym_name),
                                content=content,
                            )
                        )
                        return

        for child in node.children:
            _walk(child, parent_container)

    def _handle_symbol_node(
        node: Node,
        parent_container: Optional[str],
        override_start_row: Optional[int] = None,
    ) -> None:
        ntype = node.type
        start_row = override_start_row if override_start_row is not None else node.start_point.row
        end_row = node.end_point.row
        sym_name = _extract_identifier(source_bytes, node) or f"anonymous_{start_row + 1}"
        content = _slice_lines(start_row, end_row)
        first_line = content.splitlines()[0][:200] if content else ""
        docstring = _extract_python_docstring(source_bytes, node) if language == "python" else None

        if ntype in CONTAINER_NODE_TYPES:
            sym_type = CONTAINER_NODE_TYPES[ntype]
            symbols.append(
                ASTSymbol(
                    symbol_name=sym_name,
                    symbol_type=sym_type,
                    start_line=start_row + 1,
                    end_line=end_row + 1,
                    parent_symbol=parent_container,
                    signature=first_line,
                    docstring=docstring,
                    referenced_symbols=_extract_referenced_identifiers(content, sym_name),
                    content=content,
                )
            )
            for child in node.children:
                _walk(child, parent_container=sym_name)
        else:
            sym_type = FUNCTION_NODE_TYPES.get(ntype, "function")
            if sym_type == "function" and parent_container:
                sym_type = "method"
            symbols.append(
                ASTSymbol(
                    symbol_name=sym_name,
                    symbol_type=sym_type,
                    start_line=start_row + 1,
                    end_line=end_row + 1,
                    parent_symbol=parent_container,
                    signature=first_line,
                    docstring=docstring,
                    referenced_symbols=_extract_referenced_identifiers(content, sym_name),
                    content=content,
                )
            )

    _walk(tree.root_node, None)
    return ParsedFileAST(language=language, imports=imports[:40], symbols=symbols, parse_succeeded=True)
