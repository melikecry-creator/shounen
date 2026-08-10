#!/bin/sh
# ─────────────────────────────────────────────────────────────────────
# Entry point API (dipakai Docker/Railway/Render).
# Membaca ${PORT} dari environment (Railway/Render menyetelnya), default 8000.
# Memakai uvicorn dari venv uv image dasar (/app/.venv).
# ─────────────────────────────────────────────────────────────────────
set -e

PORT="${PORT:-8000}"
echo ">>> Memulai API di port ${PORT}"
exec /app/.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port "${PORT}"
