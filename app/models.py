"""Pydantic models for API request/response and agent output."""

from typing import Any, Literal
from pydantic import BaseModel, Field


class QueryRequest(BaseModel):
    """Incoming natural-language query from the user."""

    question: str = Field(
        ...,
        min_length=3,
        max_length=500,
        description="Natural language question about the Spotify dataset.",
        examples=["Top 5 artists by average popularity?"],
    )


class QueryResponse(BaseModel):
    """Full response returned to the caller."""

    sql: str = Field(..., description="The SQL query that was executed.")
    result: list[dict[str, Any]] = Field(
        ..., description="Rows returned by the query as a list of dicts."
    )
    explanation: str = Field(
        ..., description="Human-readable explanation of the query and results."
    )
    success: bool = Field(..., description="Whether the query executed successfully.")
    retries: int = Field(
        default=0,
        description="Number of self-correction retries needed before success.",
    )
    confidence: Literal["high", "medium", "low"] = Field(
        default="medium",
        description="Agent's confidence in the generated SQL.",
    )


class HealthResponse(BaseModel):
    """Health-check response."""

    status: str = Field(default="ok")
    database: str = Field(..., description="Path to the SQLite database in use.")
    model: str = Field(..., description="LLM model name in use.")


class SQLResult(BaseModel):
    """Structured output produced by the PydanticAI agent."""

    sql: str = Field(..., description="The final, valid SQL query.")
    result: list[dict[str, Any]] = Field(
        ..., description="Query result rows."
    )
    explanation: str = Field(
        ..., description="Concise explanation of the SQL and what the results mean."
    )
    retries: int = Field(default=0, description="Retry count needed to get valid SQL.")
    confidence: Literal["high", "medium", "low"] = Field(
        default="medium",
        description="Agent confidence: high = unambiguous query, medium = moderate complexity, low = ambiguous.",
    )
