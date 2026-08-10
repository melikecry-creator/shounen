"""Entry point aplikasi FastAPI.

Menjalankan:
    uvicorn app.main:app --reload

Jika folder `web/` ada, halaman depan (frontend SPA) disajikan di `/`
dan endpoint API tetap di `/api/*`.
"""

import hashlib
import logging
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Callable, Optional

import httpx
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from app import db, scraper
from app.cache import Cache, make_key
from app.config import get_settings
from app.models import (
    Chapter,
    ChapterResponse,
    ComicDetail,
    LatestItem,
    LatestResponse,
    SearchResponse,
    SearchResultItem,
)
from app.rate_limit import RateLimiter

settings = get_settings()

logging.basicConfig(
    level=getattr(logging, settings.log_level.upper(), logging.INFO),
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)

# Inisialisasi cache & rate limiter sekali saat module di-load.
cache = Cache(settings)
limiter = RateLimiter(
    max_requests=settings.rate_limit_max_requests,
    window_seconds=settings.rate_limit_window_seconds,
)


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.init_db()
    logger.info(
        "Aplikasi siap — cache backend=%s TTL=%ds rate-limit=%d/%ds",
        cache.backend_name,
        cache.ttl,
        settings.rate_limit_max_requests,
        settings.rate_limit_window_seconds,
    )
    yield


app = FastAPI(
    title="Luvyaa Scraper API",
    description=(
        "REST API yang men-scrape data manga/manhwa dari v4.luvyaa.co "
        "menggunakan Scrapling (StealthyFetcher). Gunakan dengan bijak dan "
        "hormati situs target."
    ),
    version="1.0.0",
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ─────────────────────────── Middleware & handler ───────────────────────────


@app.middleware("http")
async def rate_limit_middleware(request: Request, call_next):
    """Rate limiting per IP hanya untuk endpoint scraping (/api/search, comic,
    chapter, latest). `/api/proxy-img` di-exempt karena gambar sudah di-cache
    per-URL di disk — membatasinya malah akan memecah halaman baca chapter
    yang bisa memuat 100+ gambar sekaligus."""
    path = request.url.path
    if not path.startswith(("/api/search", "/api/comic", "/api/chapter", "/api/latest")):
        return await call_next(request)

    ip = request.client.host if request.client else "unknown"
    allowed, retry_after = limiter.check(ip)
    if not allowed:
        return JSONResponse(
            status_code=429,
            content={
                "error": "rate_limited",
                "message": (
                    f"Terlalu banyak request. Maksimal "
                    f"{settings.rate_limit_max_requests} request per "
                    f"{settings.rate_limit_window_seconds} detik per IP."
                ),
                "retry_after_seconds": retry_after,
            },
            headers={"Retry-After": str(retry_after)},
        )
    return await call_next(request)


@app.exception_handler(scraper.ScrapeError)
async def scrape_error_handler(_: Request, exc: scraper.ScrapeError):
    """Situs target down / struktur berubah -> HTTP 502 dengan pesan jelas."""
    logger.error("ScrapeError: %s", exc)
    return JSONResponse(
        status_code=502,
        content={
            "error": "upstream_error",
            "message": str(exc),
            "hint": "Periksa koneksi ke situs target, atau sesuaikan selector di app/selectors.py.",
        },
    )


@app.exception_handler(Exception)
async def unhandled_error_handler(_: Request, exc: Exception):
    logger.exception("Unhandled error: %s", exc)
    return JSONResponse(
        status_code=500,
        content={"error": "internal_error", "message": "Terjadi kesalahan internal server."},
    )


# ─────────────────────────── SWR helper ───────────────────────────
# Stale-while-revalidate: kalau cache kedaluwarsa, kirim data lama secara
# instan lalu refresh di background — user tidak pernah menunggu scrape
# untuk data yang pernah dimuat. Kunci per-key mencegah refresh berulang.

_refresh_locks: dict = {}


def _spawn_refresh(key: str, fetch_fn: Callable, ttl: int) -> None:
    lock = _refresh_locks.setdefault(key, threading.Lock())
    if not lock.acquire(blocking=False):
        return  # refresh untuk key ini sudah berjalan

    def worker():
        try:
            value = fetch_fn()
            cache.set(key, value, ttl)
            logger.info("Background refresh selesai: %s", key)
        except Exception as exc:
            logger.warning("Background refresh gagal %s: %s", key, exc)
        finally:
            lock.release()
            _refresh_locks.pop(key, None)

    threading.Thread(target=worker, daemon=True, name=f"cache-refresh").start()


def get_or_scrape(cache_key: str, fetch_fn: Callable, ttl: int):
    """Ambil dari cache; jika kedaluwarsa kirim stale + refresh background."""
    value = cache.get(cache_key)
    if value is not None:
        return value

    stale = cache.get_stale(cache_key)
    if stale is not None:
        _spawn_refresh(cache_key, fetch_fn, ttl)
        return stale

    # Hard miss (belum pernah dimuat) — harus scrape, tak terhindarkan.
    value = fetch_fn()
    cache.set(cache_key, value, ttl)
    return value


# ─────────────────────────── DB → payload helpers ───────────────────────────
# Jalur baca utama: user dilayani dari DB (instan); scrape hanya fallback.


def _series_to_search_item(row) -> SearchResultItem:
    return SearchResultItem(
        title=row.title or row.slug,
        slug=row.slug,
        url=row.url or "",
        thumbnail=row.thumbnail,
    )


def _series_to_latest_item(row) -> LatestItem:
    ch = None
    if row.latest_chapter_title or row.latest_chapter_url:
        ch = Chapter(
            title=row.latest_chapter_title or "",
            slug=row.latest_chapter_slug or "",
            url=row.latest_chapter_url or "",
            date=row.latest_chapter_date,
        )
    return LatestItem(
        title=row.title or row.slug,
        slug=row.slug,
        url=row.url or "",
        thumbnail=row.thumbnail,
        type=row.type,
        latest_chapter=ch,
    )


def _chapter_row_to_model(row) -> Chapter:
    return Chapter(title=row.title or row.slug, slug=row.slug, url=row.url or "", date=row.date)


def _series_row_to_comic(row, chapter_rows) -> ComicDetail:
    return ComicDetail(
        title=row.title or row.slug,
        slug=row.slug,
        url=row.url or "",
        thumbnail=row.thumbnail,
        synopsis=row.synopsis,
        genres=db._uj(row.genres),
        type=row.type,
        status=row.status,
        rating=row.rating,
        alternative_titles=db._uj(row.alternative_titles),
        released=row.released,
        author=row.author,
        artist=row.artist,
        chapters=[_chapter_row_to_model(c) for c in chapter_rows],
        total_chapters=len(chapter_rows),
    )


# ─────────────────────────── Routes ───────────────────────────


@app.get("/health", tags=["system"])
def health():
    return {
        "status": "ok",
        "cache_backend": cache.backend_name,
        "cache_ttl_seconds": cache.ttl,
    }


@app.get("/api/search", response_model=SearchResponse, tags=["search"])
def api_search(
    query: str = Query(..., min_length=1, max_length=200, description="Kata kunci pencarian"),
):
    key = make_key("search", query)

    # 1) Jalur DB (instan) — cari di judul yang sudah tersimpan
    rows = db.search_series(query.strip())
    if rows:
        items = [_series_to_search_item(r) for r in rows]
        return SearchResponse(query=query, count=len(items), results=items).model_dump()

    # 2) Fallback: scrape situs target (lalu simpan ke DB)
    def fetch():
        results = scraper.search(query)
        for it in results:
            db.upsert_series_from_latest(it.model_dump(), update_seen=False)
        return SearchResponse(query=query, count=len(results), results=results).model_dump()

    return get_or_scrape(key, fetch, settings.cache_ttl_search_seconds)


@app.get("/api/comic/{slug}", response_model=ComicDetail, tags=["comic"])
def api_comic(slug: str):
    key = make_key("comic", slug)

    # 1) Jalur DB (instan) — detail sudah lengkap
    row = db.get_series(slug)
    if row is not None and row.detail_updated_at:
        return _series_row_to_comic(row, db.get_chapters(slug)).model_dump()

    # 2) Fallback: scrape detail situs target (lalu simpan ke DB)
    def fetch():
        detail = scraper.get_comic(slug)
        db.upsert_series_detail(detail.model_dump())
        return detail.model_dump()

    return get_or_scrape(key, fetch, settings.cache_ttl_comic_seconds)


@app.get("/api/chapter/{slug}", response_model=ChapterResponse, tags=["chapter"])
def api_chapter(slug: str):
    key = make_key("chapter", slug)

    # 1) Jalur DB (instan) — daftar gambar sudah tersimpan
    row = db.get_chapter(slug)
    if row is not None and row.images:
        images = db._uj(row.images)
        return ChapterResponse(
            title=row.title or slug,
            slug=slug,
            url=row.url or "",
            images=images,
        ).model_dump()

    # 2) Fallback: scrape halaman chapter (lalu simpan daftar gambar ke DB)
    def fetch():
        chapter = scraper.get_chapter(slug)
        db.set_chapter_images(slug, chapter.images)
        return chapter.model_dump()

    return get_or_scrape(key, fetch, settings.cache_ttl_chapter_seconds)


@app.get("/api/latest", response_model=LatestResponse, tags=["latest"])
def api_latest(
    type_: Optional[str] = Query(None, alias="type", description="Tipe: manhwa, manhua, manga, novel"),
    page: int = Query(1, ge=1, description="Nomor halaman"),
):
    key = make_key("latest", type_ or "", page)

    # 1) Jalur DB (instan) — worker yang menjaga kesegaran daftar latest
    rows = db.get_latest_series(limit=60, type_=type_)
    if rows:
        items = [_series_to_latest_item(r) for r in rows]
        return LatestResponse(type=type_, page=page, count=len(items), results=items).model_dump()

    # 2) Fallback: scrape daftar latest situs target (lalu simpan ke DB)
    def fetch():
        items = scraper.get_latest(type_=type_, page=page)
        for it in items:
            db.upsert_series_from_latest(it.model_dump())
        return LatestResponse(type=type_, page=page, count=len(items), results=items).model_dump()

    return get_or_scrape(key, fetch, settings.cache_ttl_seconds)


# ─────────────────────────── Proxy gambar & frontend ───────────────────────────

# CDN gambar chapter memakai hotlink protection (wajib header Referer situs sumber).
_IMG_FETCH_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
    ),
    "Referer": settings.target_base_url.rstrip("/") + "/",
}

# Profil browser persisten untuk fallback gambar (cookie CF disimpan di sini).
_BROWSER_PROFILE_DIR = Path(settings.cache_dir) / "browser_profile"


def _sniff_image_type(data: bytes) -> str:
    """Deteksi content-type dari magic bytes (dipakai saat baca cache)."""
    if data[:4] == b"\x89PNG":
        return "image/png"
    if data[:3] == b"GIF":
        return "image/gif"
    if data[:2] == b"\xff\xd8":
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:12].endswith(b"AVIF"):
        return "image/avif"
    return "application/octet-stream"


def _fetch_image_via_browser(url: str, user_data_dir: Path):
    """Fallback: ambil gambar lewat browser (solve Cloudflare).

    Cloudflare kadang menantang server (403 "Just a moment") untuk path
    gambar. Endpoint ini memakai StealthyFetcher untuk menyelesaikan
    tantangan lalu mengambil bytes gambar lewat fetch di dalam halaman
    (yang sudah membawa cookie CF). Profil browser dipersistenkan supaya
    cookie tersimpan untuk permintaan berikutnya.
    """
    from scrapling.fetchers import StealthyFetcher

    captured: dict = {}

    def _page_action(page):
        try:
            result = page.evaluate(
                """async (u) => {
                    const r = await fetch(u, { credentials: 'include' });
                    if (!r.ok) return { ok: false, status: r.status };
                    const ct = r.headers.get('content-type') || '';
                    if (!ct.startsWith('image/')) return { ok: false, status: r.status, ct };
                    const buf = new Uint8Array(await r.arrayBuffer());
                    let bin = '';
                    const CH = 0x8000;
                    for (let i = 0; i < buf.length; i += CH) {
                        bin += String.fromCharCode.apply(null, buf.subarray(i, i + CH));
                    }
                    return { ok: true, status: r.status, ct, b64: btoa(bin) };
                }""",
                url,
            )
            captured.update(result or {})
        except Exception as exc:  # pragma: no cover - error path
            captured["error"] = str(exc)

    with scraper._BROWSER_SEM:  # batasi browser: maksimal 1 bersamaan (cegah OOM)
        StealthyFetcher.fetch(
            url,
            headless=True,
            solve_cloudflare=True,
            network_idle=True,
            timeout=90000,
            user_data_dir=str(user_data_dir),
            page_action=_page_action,
        )
    if not captured.get("ok"):
        raise RuntimeError(captured.get("error") or f"Fallback browser gagal (status {captured.get('status')}).")

    import base64

    data = base64.b64decode(captured["b64"])
    ctype = captured.get("ct") or _sniff_image_type(data)
    return data, ctype


@app.get("/api/proxy-img", tags=["system"])
def proxy_image(url: str = Query(..., min_length=8, max_length=2000)):
    """Proxy gambar chapter + cache disk.

    CDN gambar (mis. img2.cdn-nyaa.link) memblokir request tanpa header
    `Referer` dari situs sumber, sehingga frontend tidak bisa menampilkan
    gambar lewat `<img>` biasa. Endpoint ini mengunduh gambar dengan header
    yang benar lalu men-stream-nya, sekaligus menyimpannya di `.cache/img/`.
    """
    if not url.startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="URL tidak valid.")

    cache_dir = Path(settings.cache_dir) / "img"
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_file = cache_dir / f"{hashlib.sha256(url.encode('utf-8')).hexdigest()}.img"

    if cache_file.exists():
        data = cache_file.read_bytes()
        return Response(content=data, media_type=_sniff_image_type(data))

    try:
        with httpx.Client(timeout=60, follow_redirects=True, headers=_IMG_FETCH_HEADERS) as client:
            resp = client.get(url)
        direct_ok = resp.status_code < 400 and (resp.headers.get("content-type") or "").lower().startswith("image/")
    except Exception:
        direct_ok = False

    if direct_ok:
        data = resp.content
        ctype = resp.headers["content-type"].lower()
    else:
        # Cloudflare menantang fetch langsung -> fallback browser (solve CF).
        try:
            logger.warning("Fetch langsung gambar ditantang, fallback browser: %s", url[:80])
            data, ctype = _fetch_image_via_browser(url, _BROWSER_PROFILE_DIR)
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Gagal mengunduh gambar (langsung & browser): {exc}") from exc

    try:
        cache_file.write_bytes(data)
    except OSError as exc:
        logger.warning("Gagal menulis cache gambar: %s", exc)

    return Response(content=data, media_type=ctype)


# Sajikan frontend (folder web/) di root — dipasang TERAKHIR supaya route
# /api/* dan /docs tetap dimenangkan oleh router FastAPI.
WEB_DIR = Path(__file__).resolve().parent.parent / "web"
if WEB_DIR.is_dir():
    app.mount("/", StaticFiles(directory=str(WEB_DIR), html=True), name="web")

