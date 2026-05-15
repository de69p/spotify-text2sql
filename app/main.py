"""FastAPI application entry point."""

from __future__ import annotations

import asyncio
import json
import logging
import sys
from contextlib import asynccontextmanager
from typing import AsyncGenerator, AsyncIterator

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from app.agent import run_query
from app.config import Settings
from app.database import Database
from app.models import HealthResponse, QueryRequest, QueryResponse
from app.observability import setup_observability

# ---------------------------------------------------------------------------
# Config & logging
# ---------------------------------------------------------------------------

settings = Settings()

logging.basicConfig(
    level=getattr(logging, settings.log_level.upper(), logging.INFO),
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
    stream=sys.stdout,
)
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# App lifespan
# ---------------------------------------------------------------------------

db: Database = Database(settings.database_path)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    logger.info("Starting up — connecting to database.")
    await db.connect()
    setup_observability(
        public_key=settings.langfuse_public_key,
        secret_key=settings.langfuse_secret_key,
        host=settings.langfuse_host,
    )
    yield
    logger.info("Shutting down — closing database.")
    await db.close()


# ---------------------------------------------------------------------------
# FastAPI application
# ---------------------------------------------------------------------------

app = FastAPI(
    title="Spotify Text-to-SQL",
    description=(
        "Natural-language query interface for a Spotify music dataset, "
        "powered by PydanticAI + GPT-4o-mini."
    ),
    version="2.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Serve the static frontend at /
try:
    app.mount("/ui", StaticFiles(directory="frontend", html=True), name="frontend")
except Exception:
    pass  # frontend dir may not exist in tests


# ---------------------------------------------------------------------------
# Exception handlers
# ---------------------------------------------------------------------------


@app.exception_handler(Exception)
async def generic_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled exception for %s %s", request.method, request.url)
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={"detail": f"Internal server error: {exc}"},
    )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _sse(data: dict) -> str:
    return f"data: {json.dumps(data)}\n\n"


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@app.get("/health", response_model=HealthResponse, tags=["meta"])
async def health() -> HealthResponse:
    """Liveness check — verifies the DB is reachable."""
    try:
        await db.execute_query("SELECT 1")
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Database unreachable: {exc}",
        ) from exc

    return HealthResponse(
        status="ok",
        database=settings.database_path,
        model=settings.model_name,
    )


@app.post("/query", response_model=QueryResponse, tags=["query"])
async def query(body: QueryRequest) -> QueryResponse:
    """
    Translate a natural-language question into SQL, execute it, and return
    the SQL, result rows, explanation, and confidence level.
    """
    logger.info("Received question: %r", body.question)

    try:
        result = await run_query(
            question=body.question,
            db=db,
            model_name=settings.model_name,
            api_key=settings.openai_api_key,
            max_retries=settings.max_retries,
        )
    except Exception as exc:
        logger.error("Query pipeline failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Query failed: {exc}",
        ) from exc

    return QueryResponse(
        sql=result.sql,
        result=result.result,
        explanation=result.explanation,
        success=True,
        retries=result.retries,
        confidence=result.confidence,
    )


@app.post("/query/stream", tags=["query"])
async def query_stream(body: QueryRequest) -> StreamingResponse:
    """
    Same as /query but streams Server-Sent Events so the UI can show
    progress in real time: sql_attempt -> sql_success/error -> result.
    """
    logger.info("Stream request: %r", body.question)

    async def generate() -> AsyncIterator[str]:
        queue: asyncio.Queue = asyncio.Queue()
        result_holder: list = []
        error_holder: list = []

        async def _run() -> None:
            try:
                r = await run_query(
                    question=body.question,
                    db=db,
                    model_name=settings.model_name,
                    api_key=settings.openai_api_key,
                    max_retries=settings.max_retries,
                    event_queue=queue,
                )
                result_holder.append(r)
            except Exception as exc:
                error_holder.append(exc)
            finally:
                await queue.put(None)  # sentinel

        yield _sse({"type": "status", "message": "Generating SQL with GPT-4o-mini…"})

        task = asyncio.create_task(_run())

        while True:
            item = await queue.get()
            if item is None:
                break
            yield _sse(item)

        await task

        if error_holder:
            yield _sse({"type": "error", "message": str(error_holder[0])})
        else:
            out = result_holder[0]
            yield _sse({"type": "result", "data": out.model_dump()})

        yield "data: [DONE]\n\n"

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
