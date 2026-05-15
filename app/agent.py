"""PydanticAI agent: schema injection, SQL generation, and self-correction."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from typing import Any

import sqlglot
import sqlglot.errors
from pydantic_ai import Agent, ModelRetry, RunContext
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.openai import OpenAIProvider

from app.database import Database
from app.models import SQLResult
from app.prompts import SYSTEM_PROMPT

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Agent dependencies – injected at runtime via RunContext
# ---------------------------------------------------------------------------


@dataclass
class AgentDeps:
    """Dependencies provided to every tool call and the dynamic instructions."""

    db: Database
    schema: str
    max_retries: int
    event_queue: asyncio.Queue | None = field(default=None, repr=False)


# ---------------------------------------------------------------------------
# Dynamic instructions (injected schema at each run)
# ---------------------------------------------------------------------------


async def _dynamic_instructions(ctx: RunContext[AgentDeps]) -> str:
    return SYSTEM_PROMPT.format(schema=ctx.deps.schema)


# ---------------------------------------------------------------------------
# PydanticAI agent definition
# ---------------------------------------------------------------------------


def build_agent(model_name: str, api_key: str) -> Agent:
    """Construct and return the configured PydanticAI agent."""

    model = OpenAIChatModel(model_name, provider=OpenAIProvider(api_key=api_key))

    agent = Agent(
        model=model,
        deps_type=AgentDeps,
        output_type=SQLResult,
        instructions=_dynamic_instructions,
        output_retries=3,
    )

    # ------------------------------------------------------------------
    # Output validator: catch SQL syntax errors before DB execution
    # ------------------------------------------------------------------

    @agent.output_validator
    async def validate_sql(_ctx: RunContext[AgentDeps], output: SQLResult) -> SQLResult:
        try:
            sqlglot.parse_one(output.sql, dialect="sqlite", error_level=sqlglot.errors.ErrorLevel.RAISE)
        except sqlglot.errors.SqlglotError as exc:
            logger.warning("SQL syntax validation failed: %s | SQL: %s", exc, output.sql)
            raise ModelRetry(f"The SQL has a syntax error: {exc}. Fix it and try again.")
        return output

    # ------------------------------------------------------------------
    # Tool: execute_sql
    # ------------------------------------------------------------------

    @agent.tool
    async def execute_sql(ctx: RunContext[AgentDeps], sql: str) -> dict[str, Any]:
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
        if ctx.deps.event_queue is not None:
            await ctx.deps.event_queue.put({"type": "sql_attempt", "sql": sql})

        try:
            rows = await ctx.deps.db.execute_query(sql)
            logger.info("SQL executed successfully, returned %d rows.", len(rows))

            if ctx.deps.event_queue is not None:
                await ctx.deps.event_queue.put({"type": "sql_success", "row_count": len(rows)})

            return {"success": True, "rows": rows, "row_count": len(rows)}

        except Exception as exc:
            error_msg = str(exc)
            logger.warning("SQL execution failed: %s | SQL: %s", error_msg, sql)

            if ctx.deps.event_queue is not None:
                await ctx.deps.event_queue.put({"type": "sql_error", "error": error_msg})

            return {"success": False, "error": error_msg}

    return agent


# ---------------------------------------------------------------------------
# High-level runner
# ---------------------------------------------------------------------------


async def run_query(
    question: str,
    db: Database,
    model_name: str,
    api_key: str,
    max_retries: int = 3,
    event_queue: asyncio.Queue | None = None,
) -> SQLResult:
    """
    Translate a natural-language question into SQL, execute it, and return
    a structured result with self-correction on failures.
    """
    logger.info("Processing question: %r", question)

    schema = await db.get_schema()
    deps = AgentDeps(db=db, schema=schema, max_retries=max_retries, event_queue=event_queue)
    agent = build_agent(model_name, api_key=api_key)

    result = await agent.run(question, deps=deps)
    output: SQLResult = result.output

    # If the agent left result empty (structured-output path without tool use), execute now.
    if not output.result and output.sql:
        logger.debug("Agent returned empty result set — executing SQL directly.")
        try:
            rows = await db.execute_query(output.sql)
            output = SQLResult(
                sql=output.sql,
                result=rows,
                explanation=output.explanation,
                retries=output.retries,
                confidence=output.confidence,
            )
        except Exception as exc:
            logger.error("Final SQL execution failed after agent returned: %s", exc)
            raise

    logger.info("Query complete. retries=%d, rows=%d", output.retries, len(output.result))
    return output
