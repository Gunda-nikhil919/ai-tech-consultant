"""Knowledge Brain API entry point.

Run:  uvicorn app.main:app --host 0.0.0.0 --port 8000
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app import config
from app.db import init_db
from app.models import HealthResponse
from app.routes.api import router
from retrieval.search import get_index


@asynccontextmanager
async def lifespan(app: FastAPI):
    conn = init_db()
    try:
        n = get_index().rebuild(conn)
        print(f"[kb] search index ready: {n} chunks, "
              f"llm={'mock' if config.LLM_MOCK else 'claude:' + config.LLM_MODEL}")
    finally:
        conn.close()
    yield


app = FastAPI(
    title="Knowledge Brain API",
    version="0.1.0",
    description=(
        "Shared knowledge service: RAG over a help center with citations, "
        "image-aware retrieval, daily ingestion and human escalation. "
        "Tasks 2 (Inbox Agent) and 3 (Meeting to Scope) consume this API."
    ),
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Optional API key auth (enabled when KB_API_KEY is set).
if config.API_KEY:
    @app.middleware("http")
    async def require_api_key(request: Request, call_next):
        if request.url.path in ("/health", "/docs", "/openapi.json"):
            return await call_next(request)
        if request.headers.get("X-API-Key") != config.API_KEY:
            return JSONResponse(
                status_code=401,
                content={"detail": "missing or invalid X-API-Key header"},
            )
        return await call_next(request)

app.include_router(router)


@app.get("/", include_in_schema=False)
async def root():
    return {
        "service": "knowledge-brain",
        "docs": "/docs",
        "endpoints": ["/query", "/ingestion/run", "/ingestion/status",
                      "/escalations", "/health", "/stats"],
    }
