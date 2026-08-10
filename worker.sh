#!/bin/sh
# ─────────────────────────────────────────────────────────────────────
# Entry point Worker (dipakai service mangaku-worker di Railway).
# Memakai python dari venv uv image dasar (/app/.venv) supaya scrapling
# + semua dependensi (sqlalchemy, fastapi, dll.) ikut terbaca.
# ─────────────────────────────────────────────────────────────────────
set -e
cd /app
exec /app/.venv/bin/python worker.py --loop --fetch-images
