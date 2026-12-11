"""Git cloning and read-only Git history extraction."""

from __future__ import annotations

import logging
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from git import GitCommandError, InvalidGitRepositoryError, Repo

from app.core.config import Settings, get_settings
from app.models.domain import CommitRecord

logger = logging.getLogger(__name__)


class GitRepositoryError(RuntimeError):
    """Raised when a Git clone or history inspection fails."""


def is_git_repository(path: Path) -> bool:
    try:
        Repo(path, search_parent_directories=False)
        return True
    except (InvalidGitRepositoryError, Exception):
        return False


def get_head_info(repo_path: Path) -> tuple[str, str]:
    """Return (commit_sha, branch_name) for a local Git repository, or ('', 'main') if not git."""
    try:
        repo = Repo(repo_path)
        if repo.head.is_detached:
            branch = "HEAD"
        else:
            branch = repo.active_branch.name
        sha = repo.head.commit.hexsha if repo.head.is_valid() else ""
        return sha, branch
    except Exception:
        return "", "main"


def clone_remote_repository(
    clone_url: str,
    target_dir: Path,
    settings: Optional[Settings] = None,
) -> tuple[str, str]:
    """
    Clone a remote GitHub repository into an isolated workspace directory.
    Returns (head_commit_sha, default_branch).
    """
    cfg = settings or get_settings()
    target_dir = target_dir.resolve()
    if target_dir.exists() and (target_dir / ".git").exists():
        # Pull latest cleanly (read-only mirror refresh)
        try:
            repo = Repo(target_dir)
            repo.remotes.origin.fetch()
            branch = repo.active_branch.name if not repo.head.is_detached else "main"
            return repo.head.commit.hexsha, branch
        except Exception as exc:
            raise GitRepositoryError(f"Failed to refresh cloned repository: {exc}") from exc

    target_dir.parent.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"

    cmd = ["git", "clone", "--depth", "200"]
    # Pass GitHub token via HTTP extraHeader so it is NEVER written to .git/config
    if cfg.github_token:
        import base64

        token_b64 = base64.b64encode(f"x-access-token:{cfg.github_token}".encode("utf-8")).decode(
            "ascii"
        )
        cmd.extend(["-c", f"http.extraHeader=Authorization: Basic {token_b64}"])

    cmd.extend([clone_url, str(target_dir)])

    try:
        proc = subprocess.run(
            cmd,
            env=env,
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise GitRepositoryError("Git clone timed out.") from exc

    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "Unknown git clone error").strip()
        raise GitRepositoryError(f"Git clone failed: {err}")

    return get_head_info(target_dir)


def extract_commit_history(
    repository_id: str,
    repo_path: Path,
    max_commits: int = 100,
) -> list[CommitRecord]:
    """Extract structured commit metadata and diff summaries from a Git repository."""
    try:
        repo = Repo(repo_path)
        if not repo.head.is_valid():
            return []
    except Exception:
        return []

    records: list[CommitRecord] = []
    try:
        commits = list(repo.iter_commits(max_count=max_commits))
    except GitCommandError:
        return []

    for commit in commits:
        changed_files: list[str] = []
        insertions = 0
        deletions = 0
        diff_summary_parts: list[str] = []

        try:
            stats = commit.stats
            insertions = int(stats.total.get("insertions", 0))
            deletions = int(stats.total.get("deletions", 0))
            changed_files = sorted(list(stats.files.keys()))[:50]

            if commit.parents:
                diffs = commit.parents[0].diff(commit, create_patch=True)
            else:
                diffs = commit.diff(None, create_patch=True)

            for d in diffs[:10]:
                fpath = d.b_path or d.a_path or "unknown"
                patch_bytes = d.diff if isinstance(d.diff, (bytes, bytearray)) else (d.diff or "").encode()
                patch_text = patch_bytes.decode("utf-8", errors="replace")[:800]
                if patch_text:
                    diff_summary_parts.append(f"--- {fpath}\n{patch_text}")
        except Exception:
            pass

        ts = datetime.fromtimestamp(commit.committed_date, tz=timezone.utc)
        records.append(
            CommitRecord(
                id=f"{repository_id}_commit_{commit.hexsha}",
                repository_id=repository_id,
                sha=commit.hexsha,
                short_sha=commit.hexsha[:8],
                message=commit.message.strip(),
                author_name=commit.author.name or "unknown",
                author_email=commit.author.email or "",
                timestamp=ts,
                changed_files=changed_files,
                insertions=insertions,
                deletions=deletions,
                parents=[p.hexsha for p in commit.parents],
                diff_summary="\n".join(diff_summary_parts)[:4000],
            )
        )
    return records


def get_changed_files_between_commits(
    repo_path: Path,
    old_sha: str,
    new_sha: str,
) -> tuple[list[str], list[str]]:
    """Return (modified_or_added_files, deleted_files) between two commits."""
    try:
        repo = Repo(repo_path)
        old_commit = repo.commit(old_sha)
        new_commit = repo.commit(new_sha)
        diffs = old_commit.diff(new_commit)
        changed: list[str] = []
        deleted: list[str] = []
        for d in diffs:
            if d.change_type == "D" and d.a_path:
                deleted.append(d.a_path)
            elif d.b_path:
                changed.append(d.b_path)
        return changed, deleted
    except Exception:
        return [], []
