# PowerShell helper to start backend and frontend locally in memory-store mode
$env:STORAGE_BACKEND = "memory"
$env:QDRANT_URL = ":memory:"
$env:EMBEDDING_PROVIDER = "deterministic"

Start-Process -NoNewWindow -FilePath "backend\.venv\Scripts\uvicorn.exe" -ArgumentList "app.main:app", "--app-dir", "backend", "--port", "8000", "--reload"
Start-Process -NoNewWindow -FilePath "npm" -ArgumentList "run", "dev", "--prefix", "frontend"
