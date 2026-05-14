"""PydanticAI agent: schema injection, SQL generation, and self-correction."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from pydantic_ai import Agent, RunContext
from pydantic_ai.models.openai import OpenAIModel
from pydantic_ai.providers.openai import OpenAIProvider

from app.database import Database
from app.models import SQLResult

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Agent dependencies – injected at runtime via RunContext
# ---------------------------------------------------------------------------


@dataclass
class AgentDeps:
    """Dependencies provided to every tool call."""

    db: Database
    schema: str
    max_retries: int


# ---------------------------------------------------------------------------
# System prompt builder
# ---------------------------------------------------------------------------

SYSTEM_PROMPT = """\
You are an expert SQL assistant that converts natural-language questions into
valid SQLite queries for a Spotify music dataset.

## Database schema
{schema}

## Rules
1. Write only valid SQLite SELECT queries — no INSERT / UPDATE / DELETE / DROP.
2. Always alias columns with readable names (e.g. `AVG(popularity) AS avg_popularity`).
3. Limit result sets to 100 rows unless the user asks for more.
4. If a question is ambiguous, make a reasonable assumption and note it in the explanation.
5. If a query fails you will receive the error message — analyse it and produce a corrected query.
6. Return your answer as a structured JSON object matching the SQLResult schema.

## Output format
Return a JSON object with:
- "sql": the final SQL query (string)
- "result": [] (leave empty — the system will fill this in)
- "explanation": concise plain-English explanation of what the SQL does and what the results mean
- "retries": number of correction attempts needed (integer, starts at 0)
"""


# ---------------------------------------------------------------------------
# PydanticAI agent definition
# ---------------------------------------------------------------------------

def build_agent(model_name: str, api_key: str) -> Agent[AgentDeps, SQLResult]:
    """Construct and return the configured PydanticAI agent."""

    model = OpenAIModel(model_name, provider=OpenAIProvider(api_key=api_key))

    agent: Agent[AgentDeps, SQLResult] = Agent(
        model=model,
        deps_type=AgentDeps,
        output_type=SQLResult,
        instructions=_dynamic_system_prompt,
    )

    # ------------------------------------------------------------------
    # Tool: execute_sql
    # ------------------------------------------------------------------

    @agent.tool
    async def execute_sql(
        ctx: RunContext[AgentDeps], sql: str
    ) -> dict[str, Any]:
        """
        Execute a SQLite SELECT query and return the results.

        Args:
            sql: A valid SQLite SELECT statement.

        Returns:
            On success: {"success": true, "rows": [...], "row_count": N}
            On failure: {"success": false, "error": "<error message>"}

        Use this tool to validate your generated SQL. If you receive an error,
        analyse it carefully and call this tool again with a corrected query.
        """
        try:
            rows = await ctx.deps.db.execute_query(sql)
            logger.info(
                "SQL executed successfully, returned %d rows.", len(rows)
            )
            return {"success": True, "rows": rows, "row_count": len(rows)}
        except Exception as exc:
            error_msg = str(exc)
            logger.warning("SQL execution failed: %s | SQL: %s", error_msg, sql)
            return {"success": False, "error": error_msg}

    return agent


# ---------------------------------------------------------------------------
# Dynamic system prompt (receives deps at call time)
# ---------------------------------------------------------------------------


async def _dynamic_system_prompt(ctx: RunContext[AgentDeps]) -> str:
    return SYSTEM_PROMPT.format(schema=ctx.deps.schema)


# ---------------------------------------------------------------------------
# High-level runner
# ---------------------------------------------------------------------------


async def run_query(
    question: str,
    db: Database,
    model_name: str,
    api_key: str,
    max_retries: int = 3,
) -> SQLResult:
    """
    Translate a natural-language question into SQL, execute it, and return
    a structured result with self-correction on failures.

    Args:
        question:    The user's natural-language question.
        db:          Connected Database instance.
        model_name:  OpenAI model identifier (e.g. "gpt-4o-mini").
        max_retries: Maximum self-correction iterations.

    Returns:
        SQLResult with sql, result rows, explanation, and retry count.
    """
    logger.info("Processing question: %r", question)

    schema = await db.get_schema()
    deps = AgentDeps(db=db, schema=schema, max_retries=max_retries)

    agent = build_agent(model_name, api_key=api_key)

    result = await agent.run(question, deps=deps)
    output: SQLResult = result.output

    # The agent may have populated result rows itself via the tool.
    # If it left result empty (pure structured-output path), execute now.
    if not output.result and output.sql:
        logger.debug("Agent returned empty result set — executing SQL directly.")
        try:
            rows = await db.execute_query(output.sql)
            output = SQLResult(
                sql=output.sql,
                result=rows,
                explanation=output.explanation,
                retries=output.retries,
            )
        except Exception as exc:
            logger.error(
                "Final SQL execution failed after agent returned: %s", exc
            )
            raise

    logger.info(
        "Query complete. retries=%d, rows=%d", output.retries, len(output.result)
    )
    return output
