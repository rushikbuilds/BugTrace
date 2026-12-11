"""Safe repository file scanner and structural analyzer."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.ingestion.language_detector import (
    BUILD_SCRIPT_NAMES,
    CONFIG_FILENAMES,
    detect_language,
    is_documentation_file,
)
from app.models.domain import RepositoryStructure

EXCLUDED_DIRS = {
    ".git",
    "node_modules",
    "venv",
    ".venv",
    "env",
    "dist",
    "build",
    "coverage",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
    ".next",
    "target",
    "out",
    ".idea",
    ".vscode",
    "vendor",
}

BINARY_EXTENSIONS = {
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".ico",
    ".svg",
    ".pdf",
    ".zip",
    ".tar",
    ".gz",
    ".bz2",
    ".7z",
    ".exe",
    ".dll",
    ".so",
    ".dylib",
    ".bin",
    ".o",
    ".a",
    ".pyc",
    ".pyo",
    ".class",
    ".jar",
    ".woff",
    ".woff2",
    ".ttf",
    ".eot",
    ".mp3",
    ".mp4",
    ".sqlite",
    ".db",
}

SECRET_FILENAME_PATTERNS = (
    re.compile(r"^\.env($|\.(?!example$|sample$|template$))", re.IGNORECASE),
    re.compile(r".*\.(pem|key|p12|pfx|keystore|jks)$", re.IGNORECASE),
    re.compile(r"^(id_rsa|id_ed25519|credentials\.json|secrets?\.(json|yaml|yml|toml))$", re.IGNORECASE),
)

ROUTE_PATTERNS = (
    re.compile(r"@(?:app|router|bp)\.(?:get|post|put|patch|delete)\(\s*['\"]([^'\"]+)['\"]"),
    re.compile(r"(?:app|router)\.(?:get|post|put|patch|delete)\(\s*['\"]([^'\"]+)['\"]"),
    re.compile(r"@(?:GetMapping|PostMapping|PutMapping|DeleteMapping|RequestMapping)\(\s*['\"]?([^'\")]+)"),
)

MODEL_PATTERNS = (
    re.compile(r"class\s+([A-Za-z_][A-Za-z0-9_]*)\s*\((?:[^)]*(?:Base|Model|Document|BaseModel))"),
    re.compile(r"mongoose\.Schema|new\s+Schema\(|interface\s+([A-Za-z_][A-Za-z0-9_]*)"),
)


@dataclass
class ScannedFile:
    relative_path: str
    absolute_path: Path
    language: str
    size_bytes: int
    content_hash: str
    content: str


def is_secret_file(filename: str) -> bool:
    return any(pat.match(filename) for pat in SECRET_FILENAME_PATTERNS)


def is_binary_bytes(raw: bytes) -> bool:
    if not raw:
        return False
    if b"\x00" in raw[:4096]:
        return True
    return False


def _insert_into_tree(tree: dict[str, Any], parts: tuple[str, ...]) -> None:
    node = tree
    for part in parts[:-1]:
        node = node.setdefault(part, {})
    node[parts[-1]] = "file"


def scan_repository(
    repo_root: Path,
    max_file_size_bytes: int = 524_288,
    max_files: int = 5000,
) -> tuple[list[ScannedFile], RepositoryStructure]:
    """
    Scan a repository directory safely without executing code or reading secret/binary files.
    Returns (scanned_files, RepositoryStructure).
    """
    root = repo_root.resolve()
    scanned: list[ScannedFile] = []

    language_counts: dict[str, int] = {}
    frameworks: set[str] = set()
    package_managers: set[str] = set()
    dependencies: list[str] = []
    entry_points: list[str] = []
    source_dirs: set[str] = set()
    test_dirs: set[str] = set()
    config_files: list[str] = []
    build_scripts: list[str] = []
    api_routes: list[str] = []
    db_models: list[str] = []
    doc_files: list[str] = []
    tree: dict[str, Any] = {}

    for path in sorted(root.rglob("*")):
        if len(scanned) >= max_files:
            break
        try:
            rel = path.relative_to(root)
        except ValueError:
            continue

        if any(part in EXCLUDED_DIRS for part in rel.parts):
            continue
        if path.is_symlink() or not path.is_file():
            continue
        if path.suffix.lower() in BINARY_EXTENSIONS:
            continue
        if is_secret_file(path.name):
            continue

        try:
            stat = path.stat()
        except OSError:
            continue
        if stat.st_size > max_file_size_bytes:
            continue

        try:
            raw = path.read_bytes()
        except OSError:
            continue
        if is_binary_bytes(raw):
            continue

        text = raw.decode("utf-8", errors="replace")
        rel_posix = rel.as_posix()
        lang = detect_language(path)
        content_hash = hashlib.sha256(raw).hexdigest()

        scanned.append(
            ScannedFile(
                relative_path=rel_posix,
                absolute_path=path,
                language=lang,
                size_bytes=stat.st_size,
                content_hash=content_hash,
                content=text,
            )
        )
        _insert_into_tree(tree, rel.parts)

        if lang not in {"unknown", "text", "markdown", "json", "yaml", "toml", "ini"}:
            language_counts[lang] = language_counts.get(lang, 0) + 1

        lower_name = path.name.lower()
        parts_lower = [p.lower() for p in rel.parts[:-1]]

        if any("test" in p or "__tests__" in p or "spec" in p for p in parts_lower):
            if len(rel.parts) > 1:
                test_dirs.add(rel.parts[0])
        elif len(rel.parts) > 1 and rel.parts[0] in {"src", "app", "backend", "frontend", "lib", "pkg", "cmd", "services"}:
            source_dirs.add(rel.parts[0])

        if lower_name in CONFIG_FILENAMES:
            config_files.append(rel_posix)
        if lower_name in BUILD_SCRIPT_NAMES or path.suffix.lower() == ".sh":
            build_scripts.append(rel_posix)
        if is_documentation_file(rel_posix):
            doc_files.append(rel_posix)
        if lower_name in {"main.py", "app.py", "server.py", "index.ts", "index.js", "main.go", "main.java", "main.cpp"}:
            entry_points.append(rel_posix)

        # Package manager & dependency detection
        if lower_name == "package.json":
            package_managers.add("npm")
            try:
                pkg = json.loads(text)
                deps = {**(pkg.get("dependencies") or {}), **(pkg.get("devDependencies") or {})}
                dependencies.extend(sorted(deps.keys())[:40])
                for fw_key, fw_name in (
                    ("next", "Next.js"),
                    ("react", "React"),
                    ("express", "Express"),
                    ("nestjs", "NestJS"),
                    ("@nestjs/core", "NestJS"),
                    ("fastify", "Fastify"),
                    ("vue", "Vue"),
                ):
                    if fw_key in deps:
                        frameworks.add(fw_name)
            except json.JSONDecodeError:
                pass
        elif lower_name == "pyproject.toml":
            package_managers.add("uv/pip/poetry")
            for fw_key, fw_name in (
                ("fastapi", "FastAPI"),
                ("django", "Django"),
                ("flask", "Flask"),
                ("langgraph", "LangGraph"),
                ("sqlalchemy", "SQLAlchemy"),
                ("pydantic", "Pydantic"),
            ):
                if fw_key in text.lower():
                    frameworks.add(fw_name)
        elif lower_name == "requirements.txt":
            package_managers.add("pip")
            for line in text.splitlines():
                clean = line.strip().split("==")[0].split(">=")[0].split("<=")[0]
                if clean and not clean.startswith("#"):
                    dependencies.append(clean)
                    if "fastapi" in clean.lower():
                        frameworks.add("FastAPI")
                    elif "django" in clean.lower():
                        frameworks.add("Django")
                    elif "flask" in clean.lower():
                        frameworks.add("Flask")
        elif lower_name == "go.mod":
            package_managers.add("go modules")
        elif lower_name == "pom.xml":
            package_managers.add("maven")
        elif lower_name == "build.gradle":
            package_managers.add("gradle")

        # Route and model heuristics
        for pat in ROUTE_PATTERNS:
            for m in pat.findall(text):
                api_routes.append(f"{rel_posix}: {m}")
        for pat in MODEL_PATTERNS:
            for m in pat.findall(text):
                if isinstance(m, str) and m:
                    db_models.append(f"{rel_posix}: {m}")

    top_langs = ", ".join(
        f"{k} ({v})" for k, v in sorted(language_counts.items(), key=lambda kv: kv[1], reverse=True)
    ) or "None detected"
    fw_str = ", ".join(sorted(frameworks)) or "None detected"
    overview = (
        f"Repository contains {len(scanned)} indexable files. "
        f"Primary languages: {top_langs}. "
        f"Detected frameworks: {fw_str}. "
        f"Entry points: {', '.join(entry_points[:5]) or 'None explicitly identified'}."
    )

    structure = RepositoryStructure(
        languages=language_counts,
        frameworks=sorted(frameworks),
        package_managers=sorted(package_managers),
        dependencies=sorted(set(dependencies))[:80],
        entry_points=entry_points[:20],
        source_directories=sorted(source_dirs),
        test_directories=sorted(test_dirs),
        config_files=config_files[:40],
        build_scripts=build_scripts[:20],
        api_routes=api_routes[:40],
        db_models=db_models[:40],
        documentation_files=doc_files[:40],
        tree=tree,
        overview=overview,
    )
    return scanned, structure
