FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    BARKEEP_SQL_DIR=/app/sql

WORKDIR /app

COPY pyproject.toml ./
COPY src ./src
COPY sql ./sql
COPY scripts ./scripts

# Git checkout honours the host umask, so a freshly pulled file can arrive as
# 0600/0640. The image runs as UID 10001 and must be able to read its code, SQL
# migrations, and helper scripts regardless of the host's umask.
RUN chmod -R a+rX /app/src /app/sql /app/scripts

RUN pip install --no-cache-dir '.[loader]'

RUN useradd --system --uid 10001 --create-home barkeep
USER barkeep

CMD ["python", "-m", "barkeep.ingest"]
