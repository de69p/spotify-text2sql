"""
Evaluation suite for the Spotify Text-to-SQL agent.

Each test sends a natural-language question through the full pipeline and
checks that the generated SQL contains expected keywords/patterns.

Run all evals:
    pytest tests/evals/ -v -m llm

These tests require a live OPENAI_API_KEY and will make real API calls.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

import pytest
import pytest_asyncio

from app.agent import run_query
from app.database import Database

HAVE_API_KEY = bool(os.environ.get("OPENAI_API_KEY"))
MODEL = os.environ.get("MODEL_NAME", "gpt-4o-mini")
API_KEY = os.environ.get("OPENAI_API_KEY", "")
DB_PATH = os.environ.get("DATABASE_PATH", "data/spotify.db")


@dataclass
class EvalCase:
    question: str
    must_contain: list[str]
    must_not_contain: list[str] = None

    def __post_init__(self):
        if self.must_not_contain is None:
            self.must_not_contain = []


EVAL_CASES: list[EvalCase] = [
    EvalCase(
        question="How many tracks are in the database?",
        must_contain=["COUNT", "tracks"],
    ),
    EvalCase(
        question="Who are the top 5 artists by average track popularity?",
        must_contain=["AVG", "popularity", "artists", "tracks", "LIMIT 5"],
        must_not_contain=["INSERT", "UPDATE", "DELETE"],
    ),
    EvalCase(
        question="Which album has the highest average danceability?",
        must_contain=["AVG", "danceability", "albums"],
    ),
    EvalCase(
        question="How many explicit tracks are there in total?",
        must_contain=["COUNT", "explicit"],
    ),
    EvalCase(
        question="What is the average track duration in minutes?",
        must_contain=["AVG", "duration_ms"],
    ),
    EvalCase(
        question="Which artist has the most followers?",
        must_contain=["followers", "artists"],
    ),
    EvalCase(
        question="What are the top 3 most energetic tracks?",
        must_contain=["energy", "tracks", "LIMIT 3"],
    ),
    EvalCase(
        question="How many tracks does Taylor Swift have?",
        must_contain=["Taylor Swift", "COUNT"],
    ),
    EvalCase(
        question="List all unique genres in the dataset.",
        must_contain=["genres", "artists"],
    ),
    EvalCase(
        question="Which album has the most tracks?",
        must_contain=["COUNT", "albums"],
    ),
    EvalCase(
        question="What is the average popularity across all tracks?",
        must_contain=["AVG", "popularity", "tracks"],
    ),
    EvalCase(
        question="Which artist released an album most recently?",
        must_contain=["release_year", "albums", "artists"],
    ),
    EvalCase(
        question="What is the fastest track by BPM?",
        must_contain=["tempo", "tracks"],
    ),
    EvalCase(
        question="How many albums were released after 2020?",
        must_contain=["release_year", "albums", "2020"],
    ),
    EvalCase(
        question="What is the average energy of tracks grouped by artist?",
        must_contain=["AVG", "energy", "GROUP BY"],
    ),
    EvalCase(
        question="Which tracks have danceability above 0.9?",
        must_contain=["danceability", "0.9"],
    ),
    EvalCase(
        question="What is the total number of albums in the database?",
        must_contain=["COUNT", "albums"],
    ),
    EvalCase(
        question="Which tracks are both explicit and have energy above 0.8?",
        must_contain=["explicit", "energy", "0.8"],
    ),
    EvalCase(
        question="What is the difference in average popularity between explicit and non-explicit tracks?",
        must_contain=["AVG", "popularity", "explicit"],
    ),
    EvalCase(
        question="Who are the top 3 artists by number of albums?",
        must_contain=["COUNT", "albums", "artists", "LIMIT 3"],
    ),
]


@pytest_asyncio.fixture(scope="module")
async def eval_db():
    db = Database(DB_PATH)
    await db.connect()
    yield db
    await db.close()


@pytest.mark.llm
@pytest.mark.asyncio
@pytest.mark.skipif(not HAVE_API_KEY, reason="OPENAI_API_KEY not set")
@pytest.mark.parametrize("case", EVAL_CASES, ids=[c.question[:50] for c in EVAL_CASES])
async def test_eval(case: EvalCase, eval_db: Database) -> None:
    """Run an eval case and assert the generated SQL matches expectations."""
    result = await run_query(
        question=case.question,
        db=eval_db,
        model_name=MODEL,
        api_key=API_KEY,
    )

    sql_upper = result.sql.upper()

    for keyword in case.must_contain:
        assert keyword.upper() in sql_upper, (
            f"Expected '{keyword}' in SQL for question: {case.question!r}\n"
            f"Got SQL: {result.sql}"
        )

    for keyword in case.must_not_contain:
        assert keyword.upper() not in sql_upper, (
            f"Found forbidden '{keyword}' in SQL for question: {case.question!r}\n"
            f"Got SQL: {result.sql}"
        )

    assert result.result is not None, "result.result should not be None"
    assert result.explanation, "explanation should not be empty"
    assert result.confidence in ("high", "medium", "low")
