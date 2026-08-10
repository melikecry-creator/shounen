"""Lapisan database SQL (SQLAlchemy) — sumber kebenaran data manga.

Arsitektur baru:
    situs target ──(worker terjadwal)──▶ DB SQL ──▶ REST API (baca DB) ──▶ website

Dengan ini, request user hanya menyentuh DB (instan) dan tidak pernah
memicu scraping. Worker (worker.py) yang mengisi & memperbarui DB.

Default pakai SQLite (file, tanpa konfigurasi). Untuk cPanel bisa ganti ke
MySQL/MariaDB lewat env DATABASE_URL:
    mysql+pymysql://user:password@localhost/dbname
"""

import json
import logging
import time

from sqlalchemy import Column, Float, Integer, String, Text, create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

from app.config import get_settings

logger = logging.getLogger(__name__)
Base = declarative_base()


class Series(Base):
    """Satu judul manga/manhwa/manhua."""

    __tablename__ = "series"

    slug = Column(String(255), primary_key=True)
    title = Column(String(512))
    url = Column(String(1024))
    thumbnail = Column(String(1024))
    synopsis = Column(Text)
    genres = Column(Text)              # JSON list[str]
    type = Column(String(64))
    status = Column(String(64))
    rating = Column(String(32))
    alternative_titles = Column(Text)  # JSON list[str]
    released = Column(String(32))
    author = Column(String(255))
    artist = Column(String(255))

    latest_chapter_title = Column(String(512))
    latest_chapter_slug = Column(String(512))
    latest_chapter_url = Column(String(1024))
    latest_chapter_date = Column(String(64))

    last_seen = Column(Float)           # terakhir muncul di daftar latest
    detail_updated_at = Column(Float)   # terakhir detail di-scrape
    created_at = Column(Float, default=time.time)


class Chapter(Base):
    """Satu chapter (termasuk URL gambar halamannya)."""

    __tablename__ = "chapters"

    slug = Column(String(512), primary_key=True)
    series_slug = Column(String(255), index=True)
    title = Column(String(512))
    url = Column(String(1024))
    date = Column(String(64))
    position = Column(Integer)          # urutan; 0 = terbaru
    images = Column(Text)               # JSON list[str]
    updated_at = Column(Float, default=time.time)


_engine = None
_Session = None


def _safe_database_url(url: str) -> str:
    """Validasi DATABASE_URL; fallback ke SQLite kalau kosong/tidak valid.

    Mencegah app crash di startup akibat DATABASE_URL yang salah format
    (mis. ada spasi, karakter khusus tak ter-encode, dsb.).
    """
    if not url or not url.strip():
        logger.warning("DATABASE_URL kosong — fallback ke SQLite.")
        return "sqlite:///data/mangaku.db"
    url = url.strip()
    try:
        from sqlalchemy.engine import make_url

        make_url(url)
        return url
    except Exception as exc:
        logger.warning(
            "DATABASE_URL tidak valid (%s…) — fallback ke SQLite. Error: %s",
            url[:60],
            exc,
        )
        return "sqlite:///data/mangaku.db"


def get_engine():
    global _engine
    if _engine is None:
        settings = get_settings()
        url = _safe_database_url(settings.database_url)
        if url.startswith("sqlite"):
            _engine = create_engine(
                url,
                connect_args={"check_same_thread": False},
            )
        else:
            _engine = create_engine(url, pool_pre_ping=True)
    return _engine


def get_session():
    global _Session
    if _Session is None:
        _Session = sessionmaker(bind=get_engine(), expire_on_commit=False)
    return _Session()


def init_db() -> None:
    """Buat tabel jika belum ada. Tidak mematikan app kalau DB gagal —
    error dicatat ke log supaya deploy Railway/Render tetap sukses."""
    engine = get_engine()
    if engine.url.get_backend_name() == "sqlite":
        from pathlib import Path

        db_path = Path(engine.url.database)
        db_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        Base.metadata.create_all(engine)
        logger.info("Database siap: %s", get_settings().database_url)
    except Exception as exc:
        logger.error(
            "Gagal inisialisasi database (%s). App tetap jalan; periksa DATABASE_URL.",
            exc,
        )


def _j(vals) -> str:
    """Encode list/dict Python ke JSON string."""
    return json.dumps(vals or [], ensure_ascii=False)


def _uj(raw) -> list:
    """Decode JSON string ke list; [] jika gagal."""
    if not raw:
        return []
    try:
        return json.loads(raw)
    except Exception:
        return []


# ─────────────────────────────── Upsert ───────────────────────────────


def upsert_series_from_latest(item: dict, update_seen: bool = True) -> bool:
    """Simpan info dasar dari daftar latest/search. Return True jika data berubah.

    `update_seen=False` dipakai untuk hasil *search* supaya tidak menggeser
    urutan daftar "latest".
    """
    s = item.get("slug")
    if not s:
        return False
    with get_session() as db:
        row = db.get(Series, s)
        changed = row is None
        if row is None:
            row = Series(slug=s)
            db.add(row)
        for field, val in (
            ("title", item.get("title")),
            ("url", item.get("url")),
            ("thumbnail", item.get("thumbnail")),
            ("type", item.get("type")),
        ):
            if val and getattr(row, field) != val:
                setattr(row, field, val)
                changed = True
        ch = item.get("latest_chapter") or {}
        for field, key in (
            ("latest_chapter_title", "title"),
            ("latest_chapter_slug", "slug"),
            ("latest_chapter_url", "url"),
            ("latest_chapter_date", "date"),
        ):
            val = ch.get(key)
            if val and getattr(row, field) != val:
                setattr(row, field, val)
                changed = True
        row.last_seen = time.time() if update_seen else (row.last_seen or time.time())
        db.commit()
        return changed


def upsert_series_detail(detail: dict) -> None:
    """Simpan detail lengkap satu judul (termasuk daftar chapter)."""
    s = detail.get("slug")
    if not s:
        return
    with get_session() as db:
        row = db.get(Series, s)
        if row is None:
            row = Series(slug=s)
            db.add(row)
        for field, val in (
            ("title", detail.get("title")),
            ("url", detail.get("url")),
            ("thumbnail", detail.get("thumbnail")),
            ("synopsis", detail.get("synopsis")),
            ("genres", _j(detail.get("genres"))),
            ("type", detail.get("type")),
            ("status", detail.get("status")),
            ("rating", detail.get("rating")),
            ("alternative_titles", _j(detail.get("alternative_titles"))),
            ("released", detail.get("released")),
            ("author", detail.get("author")),
            ("artist", detail.get("artist")),
        ):
            setattr(row, field, val)
        row.detail_updated_at = time.time()
        row.last_seen = row.last_seen or time.time()
        db.commit()

        chapters = detail.get("chapters") or []
        upsert_chapters(s, chapters)

        # Isi juga info chapter terbaru (chapters[0] = terbaru di situs)
        if chapters:
            first = chapters[0]
            for field, key in (
                ("latest_chapter_title", "title"),
                ("latest_chapter_slug", "slug"),
                ("latest_chapter_url", "url"),
                ("latest_chapter_date", "date"),
            ):
                val = first.get(key)
                if val:
                    setattr(row, field, val)
            db.commit()


def upsert_chapters(series_slug: str, chapters: list) -> None:
    """Simpan daftar chapter. `chapters` = list dict (title, slug, url, date),
    urutan daftar = posisi (0 = terbaru)."""
    if not chapters:
        return
    with get_session() as db:
        for pos, ch in enumerate(chapters):
            slug = ch.get("slug")
            if not slug:
                continue
            row = db.get(Chapter, slug)
            if row is None:
                row = Chapter(slug=slug, series_slug=series_slug)
                db.add(row)
            row.title = ch.get("title") or row.title or slug
            row.url = ch.get("url") or row.url or ""
            row.date = ch.get("date") or row.date
            row.position = pos
            row.updated_at = time.time()
        db.commit()


def set_chapter_images(slug: str, images: list) -> None:
    with get_session() as db:
        row = db.get(Chapter, slug)
        if row is None:
            row = Chapter(slug=slug)
            db.add(row)
        row.images = _j(images)
        row.updated_at = time.time()
        db.commit()


# ─────────────────────────────── Query ───────────────────────────────


def get_latest_series(limit: int = 60, type_: str | None = None):
    """Judul terbaru (urut dari yang paling akhir muncul di daftar latest)."""
    with get_session() as db:
        q = db.query(Series)
        if type_:
            q = q.filter(Series.type.ilike(f"%{type_}%"))
        rows = q.order_by(Series.last_seen.desc()).limit(limit).all()
        return rows


def get_series(slug: str):
    with get_session() as db:
        return db.get(Series, slug)


def get_chapters(series_slug: str, limit: int | None = None):
    with get_session() as db:
        q = (
            db.query(Chapter)
            .filter(Chapter.series_slug == series_slug)
            .order_by(Chapter.position.asc())
        )
        if limit:
            q = q.limit(limit)
        return q.all()


def get_chapter(slug: str):
    with get_session() as db:
        return db.get(Chapter, slug)


def search_series(query: str, limit: int = 30):
    with get_session() as db:
        return (
            db.query(Series)
            .filter(Series.title.ilike(f"%{query}%"))
            .order_by(Series.last_seen.desc())
            .limit(limit)
            .all()
        )


def series_needing_detail(threshold_seconds: int, limit: int = 10):
    """Judul yang detail-nya belum ada atau sudah kedaluwarsa."""
    cutoff = time.time() - threshold_seconds
    with get_session() as db:
        return (
            db.query(Series)
            .filter(
                (Series.detail_updated_at.is_(None)) | (Series.detail_updated_at < cutoff)
            )
            .order_by(Series.last_seen.desc().nullslast())
            .limit(limit)
            .all()
        )

