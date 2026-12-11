"""Base tool schema generator, Pydantic validator, and scoped execution context."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable, Type

from pydantic import BaseModel, ValidationError

from app.core.security import resolve_safe_repo_path
from app.ingestion.embedding_service import EmbeddingService
from app.integrations.mongodb.store import DocumentStore
from app.integrations.qdrant.vector_store import QdrantVectorStore
from app.models.domain import RepositoryRecord

logger = logging.getLogger(__name__)


@dataclass
class ToolContext:
    repository: RepositoryRecord
    doc_store: DocumentStore
    vector_store: QdrantVectorStore
    embedding_service: EmbeddingService
    session_id: str = ""

    @property
    def repo_root(self) -> Path:
        return Path(self.repository.local_path).resolve()

    def safe_path(self, relative_path: str) -> Path:
        return resolve_safe_repo_path(self.repo_root, relative_path)


ToolHandler = Callable[[ToolContext, BaseModel], Awaitable[dict[str, Any]]]


@dataclass
class RegisteredTool:
    name: str
    description: str
    args_schema: Type[BaseModel]
    handler: ToolHandler

    def to_openai_schema(self) -> dict[str, Any]:
        schema = self.args_schema.model_json_schema()
        schema.pop("title", None)
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": schema,
            },
        }

    async def invoke(self, ctx: ToolContext, raw_args: dict[str, Any]) -> dict[str, Any]:
        try:
            validated = self.args_schema.model_validate(raw_args)
        except ValidationError as exc:
            return {"error": f"Invalid arguments for '{self.name}': {exc.errors()}"}
        try:
            return await self.handler(ctx, validated)
        except Exception as exc:
            logger.warning("Tool '%s' execution failed: %s", self.name, exc)
            return {"error": f"Tool '{self.name}' failed: {exc}"}
