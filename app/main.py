"""FastAPI application entry point."""

from __future__ import annotations

import logging
import sys
from contextlib import asynccontextmanager
from typing import AsyncGenerator

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.agent import run_query
from app.config import Settings
from app.database import Database
from app.models import HealthResponse, QueryRequest, QueryResponse

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

settings = Settings()

logging.basicConfig(
    level=getattr(logging, settings.log_level.upper(), logging.INFO),
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
    stream=sys.stdout,
)
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# App lifespan – open / close DB connection once per process
# ---------------------------------------------------------------------------

db: Database = Database(settings.database_path)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    logger.info("Starting up — connecting to database.")
    await db.connect()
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
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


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
    Translate a natural-language question into SQL, execute it against the
    Spotify SQLite database, and return the SQL, result rows, and an
    explanation.

    Self-correction is automatic: if the generated SQL fails, the agent sees
    the error and retries up to `MAX_RETRIES` times.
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
    )
