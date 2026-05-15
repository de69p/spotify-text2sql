"""
Basic integration and unit tests for the Spotify Text-to-SQL API.

Run with:
    pytest tests/ -v

Tests that hit the LLM are marked with @pytest.mark.llm and are skipped
unless OPENAI_API_KEY is set in the environment.
"""

from __future__ import annotations

import os
import tempfile

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from httpx import AsyncClient, ASGITransport

from app.database import Database
from app.main import app


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(scope="session")
def anyio_backend() -> str:
    return "asyncio"


@pytest_asyncio.fixture
async def tmp_db():
    """Create an in-memory / temp SQLite DB seeded with minimal data."""
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = f.name

    db = Database(db_path)
    await db.connect()

    # Minimal schema
    await db._conn.executescript(
        """
        CREATE TABLE artists (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            name       TEXT NOT NULL,
            genres     TEXT,
            popularity INTEGER
        );
        CREATE TABLE tracks (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            artist_id    INTEGER REFERENCES artists(id),
            track_name   TEXT NOT NULL,
            popularity   INTEGER,
            danceability REAL,
            energy       REAL,
            tempo        REAL,
            duration_ms  INTEGER,
            explicit     INTEGER
        );
        INSERT INTO artists (name, genres, popularity) VALUES
            ('Artist A', 'pop',    90),
            ('Artist B', 'rock',   70),
            ('Artist C', 'hip-hop',85);
        INSERT INTO tracks (artist_id, track_name, popularity, danceability, energy, tempo, duration_ms, explicit) VALUES
            (1, 'Song One',   88, 0.75, 0.80, 120.0, 200000, 0),
            (1, 'Song Two',   92, 0.65, 0.90, 130.0, 210000, 1),
            (2, 'Rock Track', 68, 0.55, 0.95, 140.0, 220000, 0),
            (3, 'Rap Song',   84, 0.80, 0.70, 100.0, 195000, 1);
        """
    )
    await db._conn.commit()

    yield db

    await db.close()
    os.unlink(db_path)


# ---------------------------------------------------------------------------
# Database unit tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_schema_returns_tables(tmp_db: Database) -> None:
    schema = await tmp_db.get_schema()
    assert "artists" in schema
    assert "tracks" in schema
    assert "popularity" in schema.lower()


@pytest.mark.asyncio
async def test_execute_query_basic(tmp_db: Database) -> None:
    rows = await tmp_db.execute_query("SELECT COUNT(*) AS cnt FROM artists")
    assert rows[0]["cnt"] == 3


@pytest.mark.asyncio
async def test_execute_query_returns_dicts(tmp_db: Database) -> None:
    rows = await tmp_db.execute_query("SELECT name, popularity FROM artists ORDER BY popularity DESC")
    assert isinstance(rows, list)
    assert isinstance(rows[0], dict)
    assert rows[0]["name"] == "Artist A"


@pytest.mark.asyncio
async def test_execute_query_invalid_sql(tmp_db: Database) -> None:
    with pytest.raises(Exception):
        await tmp_db.execute_query("SELECT * FROM nonexistent_table_xyz")


# ---------------------------------------------------------------------------
# API endpoint tests (no LLM calls)
# ---------------------------------------------------------------------------


def test_health_endpoint() -> None:
    """Health endpoint should return 200 when DB is reachable."""
    with TestClient(app) as client:
        response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert "model" in data
    assert "database" in data


def test_query_missing_body() -> None:
    with TestClient(app) as client:
        response = client.post("/query", json={})
    assert response.status_code == 422  # validation error


def test_query_short_question() -> None:
    with TestClient(app) as client:
        response = client.post("/query", json={"question": "hi"})
    # Either 422 (validation) or 500 (LLM error without key)
    assert response.status_code in (422, 500)


# ---------------------------------------------------------------------------
# LLM integration tests (skipped without OPENAI_API_KEY)
# ---------------------------------------------------------------------------

HAVE_API_KEY = bool(os.environ.get("OPENAI_API_KEY"))


@pytest.mark.asyncio
@pytest.mark.skipif(not HAVE_API_KEY, reason="OPENAI_API_KEY not set")
async def test_end_to_end_query() -> None:
    """Full pipeline test: question -> SQL -> results (requires real API key)."""
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        response = await ac.post(
            "/query",
            json={"question": "How many artists are in the database?"},
        )

    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert "SELECT" in data["sql"].upper()
    assert isinstance(data["result"], list)
    assert isinstance(data["explanation"], str)
    assert len(data["explanation"]) > 0


@pytest.mark.asyncio
@pytest.mark.skipif(not HAVE_API_KEY, reason="OPENAI_API_KEY not set")
async def test_query_response_schema() -> None:
    """Verify response schema matches QueryResponse model."""
    from app.models import QueryResponse

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        response = await ac.post(
            "/query",
            json={"question": "What is the average popularity of all tracks?"},
        )

    assert response.status_code == 200
    # This will raise if the shape doesn't match
    parsed = QueryResponse(**response.json())
    assert parsed.success is True
