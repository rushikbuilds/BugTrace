# AI Repository Root Cause Analyzer

An automated, evidence-driven multi-agent root cause analysis platform for software repositories built with **FastAPI**, **LangGraph**, **xAI Grok API**, **Tree-sitter**, **Qdrant**, **MongoDB**, **Redis/Celery**, and **Next.js 15**.

## Architecture

- **AST-Aware Code Indexing**: Uses Tree-sitter (`python`, `javascript`, `typescript`, `tsx`, `java`, `cpp`, `go`) to extract semantic classes, functions, methods, imports, and line ranges, falling back safely to bounded text windows for config and documentation files.
- **Hybrid Retrieval (Qdrant)**: Combines semantic vector embeddings with exact identifier/keyword scoring using Reciprocal Rank Fusion (RRF), scoped by `repository_id`.
- **Development History Intelligence**: Extracts Git commit history, diffs, and file revisions, plus GitHub REST API pull requests, review comments, and issues stored in MongoDB.
- **Multi-Agent LangGraph Workflow**:
  - `OrchestratorAgent`: Classifies queries, selects relevant specialized agents, evaluates evidence gaps across iterative rounds, and synthesizes a structured Root Cause Report using a documented confidence rubric.
  - `CodeSearchAgent`: Traces code paths, symbols, and imports.
  - `CommitHistoryAgent`: Investigates recent commits and regression diffs.
  - `LogsAnalyzerAgent`: Parses plain text, `.log`, stack traces (Python/JS/Java), and JSON logs, correlating frames with indexed code.
  - `PRIssuesAnalyzerAgent`: Searches historical issues, PR patches, and review discussions.
- **Strict Read-Only Safety**: Source code is never modified; repository filesystem access is sandboxed against path traversal; remote Git URLs are SSRF-validated; retrieved content is framed inside `<untrusted_data>` tags to resist prompt injection.

## Quick Start (Docker Compose)

1. Copy `.env.example` to `.env` and set your `XAI_API_KEY` (and optional `GITHUB_TOKEN`):
   ```bash
   cp .env.example .env
   ```
2. Launch MongoDB, Qdrant, Redis, FastAPI Backend, Celery Worker, and Next.js Frontend:
   ```bash
   docker compose up --build
   ```
3. Open the UI at `http://localhost:3000` (API docs at `http://localhost:8000/docs`).

## Local Development (Without Docker)

The backend supports an in-memory document store (`STORAGE_BACKEND=memory`), in-memory Qdrant (`QDRANT_URL=:memory:`), and deterministic embeddings (`EMBEDDING_PROVIDER=deterministic`) out of the box for local development and testing.

### Backend
```bash
cd backend
uv venv
uv pip install -e ".[dev]"
.venv/Scripts/uvicorn app.main:app --reload --port 8000
```

### Frontend
```bash
cd frontend
npm install
npm run dev
```

## Running Tests

### Backend (`pytest`)
```bash
cd backend
.venv/Scripts/python -m pytest -v
```

### Frontend (`vitest` & production build)
```bash
cd frontend
npm test
npm run build
```
