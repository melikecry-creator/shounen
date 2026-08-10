"""Worker scraper terjadwal: mengisi & memperbarui DB SQL dari situs target.

Alur satu round:
  1. Scrape halaman "latest" (beberapa halaman) -> upsert Series + chapter terakhir
  2. Scrape detail untuk judul yang belum lengkap / sudah lama (batch terbatas)
  3. Opsional: pre-fetch gambar chapter terbaru (--fetch-images)

Cara pakai (cocok untuk cron di cPanel):
    python worker.py              # satu round lalu selesai

Mode loop (untuk VPS):
    python worker.py --loop --interval 600

Contoh cron cPanel (tiap 10 menit):
    0-59/10 * * * * cd /home/USER/mangaku && /home/USER/virtualenv/mangaku/bin/python worker.py >> worker.log 2>&1
"""

import argparse
import logging
import time

from app import db, scraper
from app.config import get_settings

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
)
logger = logging.getLogger("worker")


def run_round(fetch_images: bool = False) -> None:
    settings = get_settings()
    db.init_db()

    # 1) Daftar update terbaru -> simpan info dasar judul + chapter terakhir
    seen = 0
    for page in range(1, settings.worker_latest_pages + 1):
        logger.info("Scrape latest halaman %d...", page)
        try:
            items = scraper.get_latest(type_=None, page=page)
        except scraper.ScrapeError as exc:
            logger.error("Latest halaman %d gagal: %s", page, exc)
            break
        for item in items:
            db.upsert_series_from_latest(item.model_dump())
            seen += 1
        if len(items) < 20:
            break
    logger.info("Latest selesai: %d judul diproses", seen)

    # 2) Detail lengkap untuk judul yang belum ada / sudah kedaluwarsa
    batch = settings.worker_detail_batch
    need = db.series_needing_detail(settings.db_refresh_detail_seconds, limit=batch)
    logger.info("%d judul butuh refresh detail (batch maks %d)", len(need), batch)

    for s in need:
        logger.info("Scrape detail: %s", s.slug)
        try:
            detail = scraper.get_comic(s.slug)
        except scraper.ScrapeError as exc:
            logger.warning("Detail %s gagal: %s", s.slug, exc)
            continue
        db.upsert_series_detail(detail.model_dump())
        logger.info("  -> %d chapter disimpan", detail.total_chapters)

        if fetch_images and detail.chapters:
            latest = detail.chapters[0]
            try:
                ch = scraper.get_chapter(latest.slug)
                db.set_chapter_images(latest.slug, ch.images)
                logger.info("  -> gambar %s: %d halaman", latest.slug, len(ch.images))
            except scraper.ScrapeError as exc:
                logger.warning("  -> gambar %s gagal: %s", latest.slug, exc)


def main() -> None:
    parser = argparse.ArgumentParser(description="Worker scraper untuk mengisi DB SQL")
    parser.add_argument("--loop", action="store_true", help="Jalankan terus-menerus (VPS)")
    parser.add_argument("--interval", type=int, default=None, help="Interval loop dalam detik")
    parser.add_argument(
        "--fetch-images",
        action="store_true",
        help="Pre-fetch URL gambar chapter terbaru setiap judul",
    )
    args = parser.parse_args()

    while True:
        t0 = time.time()
        try:
            run_round(fetch_images=args.fetch_images)
        except Exception as exc:
            logger.exception("Round gagal: %s", exc)

        if not args.loop:
            break
        interval = args.interval or get_settings().worker_interval_seconds
        elapsed = time.time() - t0
        logger.info("Round selesai dalam %ds. Tidur %ds...", int(elapsed), interval)
        time.sleep(max(1, interval - elapsed))


if __name__ == "__main__":
    main()
