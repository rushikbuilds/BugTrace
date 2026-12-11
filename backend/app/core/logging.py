"""Structured logging with automatic secret redaction."""

import logging
import re
from typing import Iterable

SECRET_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(Bearer\s+)[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE), r"\1[REDACTED]"),
    (re.compile(r"(https?://)[^:@\s]+:[^@\s]+@"), r"\1[REDACTED]@"),
    (re.compile(r"\b(xai-|ghp_|gho_|github_pat_|sk-)[A-Za-z0-9_]{8,}"), "[REDACTED_TOKEN]"),
    (
        re.compile(r"(api[_-]?key|token|secret|password)\s*[=:]\s*['\"]?[^\s'\";]+", re.IGNORECASE),
        r"\1=[REDACTED]",
    ),
]


def redact_secrets(text: str, extra_secrets: Iterable[str] = ()) -> str:
    """Redact credentials, tokens, and API keys from log text."""
    if not text:
        return text
    sanitized = text
    for secret in extra_secrets:
        if secret and len(secret) >= 6:
            sanitized = sanitized.replace(secret, "[REDACTED]")
    for pattern, replacement in SECRET_PATTERNS:
        sanitized = pattern.sub(replacement, sanitized)
    return sanitized


class SecretRedactingFilter(logging.Filter):
    """Logging filter that strips secrets from log records."""

    def __init__(self, secrets_to_mask: Iterable[str] = ()) -> None:
        super().__init__()
        self._secrets = [s for s in secrets_to_mask if s and len(s) >= 6]

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact_secrets(record.msg, self._secrets)
        if record.args:
            if isinstance(record.args, tuple):
                record.args = tuple(
                    redact_secrets(arg, self._secrets) if isinstance(arg, str) else arg
                    for arg in record.args
                )
            elif isinstance(record.args, dict):
                record.args = {
                    k: redact_secrets(v, self._secrets) if isinstance(v, str) else v
                    for k, v in record.args.items()
                }
        return True


def configure_logging(level: str = "INFO", secrets_to_mask: Iterable[str] = ()) -> None:
    """Configure root application logger with redaction."""
    root_logger = logging.getLogger()
    root_logger.setLevel(getattr(logging, level.upper(), logging.INFO))

    if not root_logger.handlers:
        handler = logging.StreamHandler()
        formatter = logging.Formatter(
            "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
        )
        handler.setFormatter(formatter)
        root_logger.addHandler(handler)

    redactor = SecretRedactingFilter(secrets_to_mask)
    for handler in root_logger.handlers:
        handler.addFilter(redactor)
