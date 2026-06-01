# PSX Dashboard — backend image
# Uses the official Playwright Python image so the headless browser + all its
# system libraries are already present (your scrapers in scrapers/fetch_and_save.py
# need a real Chromium). The pinned tag should be >= the playwright version in
# requirements.txt; `playwright install chromium` then fetches the matching browser.
FROM mcr.microsoft.com/playwright/python:v1.47.0-jammy

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /app

# Install Python deps first so Docker layer-caching skips this step when only
# app code changes (much faster redeploys).
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Make sure the Chromium build matches the installed playwright wheel.
RUN playwright install chromium

# App code
COPY . .

EXPOSE 8000

# On boot: apply DB migrations to Neon, then start the API.
# Single uvicorn worker on purpose: your pipeline uses an in-process lock
# (_pipeline_lock) and SSE streaming, which assume one process. The Worker in
# front pins all traffic to ONE container instance, so this stays correct.
# `alembic upgrade head` is idempotent — safe to run on every container start.
CMD ["sh", "-c", "alembic upgrade head && uvicorn backend.main:app --host 0.0.0.0 --port 8000 --workers 1"]
