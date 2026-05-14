# ─────────────────────────────────────────────────────────
# Stage 1 — builder: install Python deps into a clean venv
# ─────────────────────────────────────────────────────────
FROM python:3.11-slim AS builder

WORKDIR /build

# System deps needed for compilation (aiosqlite is pure-python, but
# some optional deps might need build tools)
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN python -m venv /opt/venv \
    && /opt/venv/bin/pip install --upgrade pip \
    && /opt/venv/bin/pip install --no-cache-dir -r requirements.txt


# ─────────────────────────────────────────────────────────
# Stage 2 — runtime: lean final image
# ─────────────────────────────────────────────────────────
FROM python:3.11-slim AS runtime

# Security: run as non-root
RUN groupadd --gid 1001 appgroup \
    && useradd --uid 1001 --gid appgroup --no-create-home appuser

WORKDIR /app

# Copy virtual environment from builder
COPY --from=builder /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# Copy application source
COPY app/       ./app/
COPY scripts/   ./scripts/
COPY data/      ./data/

# Ensure the data directory is writable by the app user
RUN chown -R appuser:appgroup /app/data

USER appuser

# Environment variable defaults (override at runtime via -e / --env-file)
ENV DATABASE_PATH=data/spotify.db \
    MODEL_NAME=gpt-4o-mini \
    LOG_LEVEL=INFO \
    MAX_RETRIES=3

EXPOSE 8000

# Seed the database on first run if it doesn't exist, then start the server.
# The shell wrapper allows passing additional uvicorn flags via CMD.
ENTRYPOINT ["sh", "-c", \
    "[ -f \"$DATABASE_PATH\" ] || python scripts/load_data.py --db-path \"$DATABASE_PATH\" \
     && uvicorn app.main:app --host 0.0.0.0 --port 8000 \"$@\"", "--"]

CMD []
