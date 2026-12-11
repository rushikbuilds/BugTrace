"""Programming language, framework, and file classification utilities."""

from __future__ import annotations

from pathlib import Path

EXTENSION_LANGUAGE_MAP: dict[str, str] = {
    ".py": "python",
    ".pyi": "python",
    ".js": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".jsx": "javascript",
    ".ts": "typescript",
    ".mts": "typescript",
    ".tsx": "tsx",
    ".java": "java",
    ".cpp": "cpp",
    ".cc": "cpp",
    ".cxx": "cpp",
    ".hpp": "cpp",
    ".hh": "cpp",
    ".h": "cpp",
    ".c": "cpp",
    ".go": "go",
    ".rs": "rust",
    ".rb": "ruby",
    ".php": "php",
    ".cs": "csharp",
    ".sql": "sql",
    ".sh": "shell",
    ".bash": "shell",
    ".ps1": "powershell",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".json": "json",
    ".toml": "toml",
    ".ini": "ini",
    ".cfg": "ini",
    ".md": "markdown",
    ".rst": "rst",
    ".txt": "text",
    ".html": "html",
    ".css": "css",
    ".scss": "scss",
}

TREE_SITTER_LANGUAGES = {"python", "javascript", "typescript", "tsx", "java", "cpp", "go"}

CONFIG_FILENAMES = {
    "package.json",
    "package-lock.json",
    "tsconfig.json",
    "pyproject.toml",
    "requirements.txt",
    "setup.py",
    "setup.cfg",
    "pipfile",
    "poetry.lock",
    "uv.lock",
    "go.mod",
    "go.sum",
    "pom.xml",
    "build.gradle",
    "cmakelists.txt",
    "dockerfile",
    "docker-compose.yml",
    "docker-compose.yaml",
    ".eslintrc.json",
    ".prettierrc",
    "next.config.js",
    "next.config.mjs",
    "next.config.ts",
    "vite.config.ts",
    "tailwind.config.ts",
}

BUILD_SCRIPT_NAMES = {
    "makefile",
    "dockerfile",
    "build.sh",
    "deploy.sh",
    "justfile",
}


def detect_language(file_path: Path | str) -> str:
    """Detect programming or config language from filename or extension."""
    path = Path(file_path)
    name_lower = path.name.lower()
    if name_lower == "dockerfile":
        return "dockerfile"
    if name_lower == "makefile":
        return "makefile"
    return EXTENSION_LANGUAGE_MAP.get(path.suffix.lower(), "unknown")


def is_tree_sitter_supported(language: str) -> bool:
    return language in TREE_SITTER_LANGUAGES


def is_documentation_file(rel_path: str) -> bool:
    p = Path(rel_path)
    lower = p.name.lower()
    parts = {part.lower() for part in p.parts}
    if p.suffix.lower() in {".md", ".rst", ".adoc"}:
        return True
    if "docs" in parts or "doc" in parts:
        return True
    if lower in {"readme", "readme.txt", "changelog", "contributing"}:
        return True
    return False
