"""Async SQLite database layer with schema introspection."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import Any, AsyncGenerator

import aiosqlite

logger = logging.getLogger(__name__)


class Database:
    """Thin async wrapper around aiosqlite with schema introspection."""

    def __init__(self, path: str) -> None:
        self.path = path
        self._conn: aiosqlite.Connection | None = None

    async def connect(self) -> None:
        """Open a persistent connection (called once at startup)."""
        logger.info("Connecting to SQLite database at %s", self.path)
        self._conn = await aiosqlite.connect(self.path)
        self._conn.row_factory = aiosqlite.Row
        # Enable WAL for better concurrent read performance.
        await self._conn.execute("PRAGMA journal_mode=WAL")
        await self._conn.execute("PRAGMA foreign_keys=ON")
        logger.info("Database connection established.")

    async def close(self) -> None:
        """Close the database connection gracefully."""
        if self._conn:
            await self._conn.close()
            self._conn = None
            logger.info("Database connection closed.")

    def _require_connection(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise RuntimeError(
                "Database is not connected. Call Database.connect() first."
            )
        return self._conn

    async def execute_query(
        self, sql: str, params: tuple[Any, ...] = ()
    ) -> list[dict[str, Any]]:
        """Execute a SELECT query and return results as a list of dicts."""
        conn = self._require_connection()
        logger.debug("Executing SQL: %s | params=%s", sql, params)
        async with conn.execute(sql, params) as cursor:
            rows = await cursor.fetchall()
            if rows:
                columns = [desc[0] for desc in cursor.description]
                return [dict(zip(columns, row)) for row in rows]
            return []

    async def get_schema(self) -> str:
        """
        Return a formatted schema string describing all user tables.

        Example output:
            Table: artists
              - id INTEGER (PRIMARY KEY)
              - name TEXT
              - genres TEXT

            Table: tracks
              - id INTEGER (PRIMARY KEY)
              - title TEXT
              ...
        """
        conn = self._require_connection()

        # Fetch all non-system tables.
        async with conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        ) as cursor:
            tables = [row[0] async for row in cursor]

        if not tables:
            return "No tables found in the database."

        schema_parts: list[str] = []
        for table in tables:
            # Fetch column info via PRAGMA.
            async with conn.execute(f"PRAGMA table_info({table})") as cursor:  # noqa: S608
                columns = await cursor.fetchall()

            col_lines: list[str] = []
            for col in columns:
                # col: (cid, name, type, notnull, dflt_value, pk)
                pk_marker = " (PRIMARY KEY)" if col[5] else ""
                not_null = " NOT NULL" if col[3] else ""
                col_lines.append(f"  - {col[1]} {col[2]}{pk_marker}{not_null}")

            # Fetch foreign keys.
            async with conn.execute(f"PRAGMA foreign_key_list({table})") as cursor:  # noqa: S608
                fks = await cursor.fetchall()

            fk_lines: list[str] = []
            for fk in fks:
                # fk: (id, seq, table, from, to, ...)
                fk_lines.append(f"  FK: {fk[3]} -> {fk[2]}.{fk[4]}")

            block = f"Table: {table}\n" + "\n".join(col_lines)
            if fk_lines:
                block += "\n" + "\n".join(fk_lines)

            # Include a sample row count for context.
            async with conn.execute(f"SELECT COUNT(*) FROM {table}") as cursor:  # noqa: S608
                count_row = await cursor.fetchone()
                row_count = count_row[0] if count_row else 0
            block += f"\n  ({row_count} rows)"

            schema_parts.append(block)

        return "\n\n".join(schema_parts)

    @asynccontextmanager
    async def transaction(self) -> AsyncGenerator[None, None]:
        """Context manager that commits or rolls back a write transaction."""
        conn = self._require_connection()
        try:
            yield
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise
