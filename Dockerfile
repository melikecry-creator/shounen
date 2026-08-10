# ─────────────────────────────────────────────────────────────────────────
# Luvyaa Scraper API — Docker image (berbasis image resmi Scrapling)
#
# Image pyd4vinci/scrapling sudah berisi Python 3.12 + scrapling lengkap
# + browser. Catatan penting:
#   - ENTRYPOINT image dasar = `uv run scrapling`, jadi kita MATIKAN dengan
#     `ENTRYPOINT []` supaya perintah kita dijalankan langsung.
#   - Environment Python dikelola `uv` di /app/.venv — jadi dependensi kita
#     di-install ke venv itu (bukan pip sistem) agar scrapling + browser
#     ikut terbaca oleh app & worker.
# ─────────────────────────────────────────────────────────────────────────

FROM pyd4vinci/scrapling:0.4.12

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

USER root
WORKDIR /app

# Install dependensi kita ke dalam venv uv milik image dasar
COPY requirements-docker.txt ./
RUN uv pip install --python /app/.venv/bin/python -r requirements-docker.txt

# Salin kode aplikasi (web/ ikut — .dockerignore sudah diperbaiki)
COPY . .

RUN mkdir -p /app/.cache /app/data

# Matikan entrypoint scrapling dari image dasar
ENTRYPOINT []

EXPOSE 8000

CMD ["sh", "/app/start.sh"]

