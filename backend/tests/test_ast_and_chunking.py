"""Unit tests for Tree-sitter AST parsing across languages and AST-aware chunking."""

from app.ingestion.ast_parser import parse_source_ast
from app.ingestion.chunker import chunk_source_file


def test_python_ast_parsing_and_chunking() -> None:
    code = '''import os
from typing import Optional

class AuthManager:
    """Manages tokens."""
    def validate(self, token: str) -> Optional[str]:
        if not token:
            return None
        return token
'''
    parsed = parse_source_ast(code, "python")
    assert parsed.parse_succeeded
    assert len(parsed.imports) == 2
    names = {s.symbol_name: s for s in parsed.symbols}
    assert "AuthManager" in names
    assert "validate" in names
    assert names["validate"].parent_symbol == "AuthManager"
    assert names["validate"].symbol_type == "method"

    chunks = chunk_source_file("repo_1", "auth.py", "python", code, commit_sha="abc123")
    assert any(c.symbol_name == "validate" and c.start_line == 6 for c in chunks)
    assert all(c.repository_id == "repo_1" and c.commit_sha == "abc123" for c in chunks)


def test_multi_language_tree_sitter_support() -> None:
    samples = {
        "typescript": "export interface User { id: string; }\nexport function getUser(id: string): string { return id; }\n",
        "javascript": "class Router { handle(req) { return req; } }\nfunction ping() { return 'pong'; }\n",
        "java": "public class Payment { public int charge(int amt) { return amt; } }\n",
        "go": "package main\nfunc HandleLogin(user string) bool { return user != \"\" }\n",
        "cpp": "int addNumbers(int a, int b) { return a + b; }\n",
    }
    for lang, src in samples.items():
        parsed = parse_source_ast(src, lang)
        assert parsed.parse_succeeded, f"Failed parsing {lang}"
        assert len(parsed.symbols) >= 1, f"Expected symbols for {lang}"


def test_oversized_function_splitting_and_fallback() -> None:
    long_fn = "def big_fn():\n" + "\n".join(f"    x_{i} = {i}" for i in range(130))
    chunks = chunk_source_file("repo_1", "big.py", "python", long_fn, max_symbol_lines=50)
    assert len(chunks) >= 3
    assert "Parent context" in chunks[1].content

    # Unsupported language fallback
    yaml_chunks = chunk_source_file("repo_1", "config.yaml", "yaml", "port: 8000\nhost: localhost\n")
    assert len(yaml_chunks) == 1
    assert yaml_chunks[0].symbol_type == "module"
