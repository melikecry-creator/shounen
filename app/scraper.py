"""Seluruh logika scraping komiku.org — terpisah dari route API.

- Halaman detail/chapter/beranda: dirender server -> diambil pakai httpx (cepat).
- Halaman pencarian: hasil dimuat lewat JavaScript/hTMX -> wajib StealthyFetcher.
- Semua selector terpusat di app/selectors.py.
"""

import logging
import re
import threading
import time
from typing import Any, Dict, List, Optional
from urllib.parse import quote, urljoin, urlparse

from app import selectors
from app.config import get_settings
from app.models import (
    Chapter,
    ChapterResponse,
    ComicDetail,
    LatestItem,
    SearchResultItem,
)

logger = logging.getLogger(__name__)

_HTTP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
    ),
    "Accept-Language": "id,en;q=0.8",
}


class ScrapeError(Exception):
    """Error saat scraping situs target (down, timeout, struktur berubah)."""


# ════════════════════════════════════════════════════════════════════════
# Fetch helpers
# ════════════════════════════════════════════════════════════════════════


# Batasi jumlah browser (StealthyFetcher) yang berjalan bersamaan.
# Satu browser Camoufox bisa memakai 400-800MB RAM — semaphore global ini
# memaksa request lain menunggu supaya tidak jebol memori (OOM).
_BROWSER_SEM = threading.Semaphore(1)


def _fetch_http(url: str):
    """Ambil halaman server-rendered pakai httpx (cepat).

    Return Selector komiku atau None jika gagal/ditantang (untuk fallback).
    """
    import httpx
    from scrapling.parser import Selector

    settings = get_settings()
    try:
        resp = httpx.get(
            url,
            headers=_HTTP_HEADERS,
            timeout=max(15, settings.scrape_timeout_ms / 1000),
            follow_redirects=True,
        )
    except Exception as exc:
        logger.warning("httpx gagal %s: %s", url[:70], exc)
        return None
    if resp.status_code >= 400:
        logger.warning("HTTP %s untuk %s", resp.status_code, url[:70])
        return None
    ctype = (resp.headers.get("content-type") or "").lower()
    if ctype and "html" not in ctype and not ctype.startswith("text/"):
        logger.warning("Respon bukan HTML (%s): %s", ctype, url[:70])
        return None
    return Selector(resp.text, url=url)


def _fetch_browser(url: str):
    """Ambil halaman pakai StealthyFetcher (browser + JS). Dipakai pencarian."""
    from scrapling.fetchers import StealthyFetcher

    settings = get_settings()
    try:
        with _BROWSER_SEM:
            page = StealthyFetcher.fetch(
                url,
                headless=settings.scrape_headless,
                solve_cloudflare=settings.scrape_solve_cloudflare,
                network_idle=True,
                timeout=settings.scrape_timeout_ms,
            )
    except Exception as exc:
        raise ScrapeError(f"Gagal memuat halaman {url}: {exc}") from exc
    status = getattr(page, "status", None)
    if status is not None and int(status) >= 400:
        raise ScrapeError(f"Situs target mengembalikan HTTP {status} untuk {url}")
    return page


def _fetch_page(url: str, *, use_browser: bool = False):
    """Fetch halaman; pakai httpx dulu, fallback browser kalau gagal/ditantang."""
    if not use_browser:
        page = _fetch_http(url)
        if page is not None:
            return page
        logger.info("httpx gagal, fallback browser: %s", url[:70])
    return _fetch_browser(url)


def _fetch_with_retry(url: str, *, use_browser: bool = False):
    """Fetch dengan retry (max 2x default) dan backoff 2s, 4s."""
    settings = get_settings()
    attempts = max(1, settings.scrape_max_retries + 1)
    last_error: Optional[Exception] = None
    for attempt in range(1, attempts + 1):
        try:
            logger.info("Fetch %s (attempt %d/%d)", url, attempt, attempts)
            return _fetch_page(url, use_browser=use_browser)
        except ScrapeError as exc:
            last_error = exc
            logger.warning("Attempt %d/%d gagal untuk %s: %s", attempt, attempts, url, exc)
            if attempt < attempts:
                time.sleep(attempt * 2)
    raise ScrapeError(
        f"Gagal mengambil {url} setelah {attempts} percobaan. "
        f"Situs target mungkin down atau mengubah struktur halamannya. "
        f"Error terakhir: {last_error}"
    )


# ════════════════════════════════════════════════════════════════════════
# Extraction helpers
# ════════════════════════════════════════════════════════════════════════


def _all(root, selectors_) -> List:
    if root is None:
        return []
    if isinstance(selectors_, str):
        selectors_ = [selectors_]
    found: List = []
    seen: set = set()
    for sel in selectors_:
        if not sel:
            continue
        try:
            for el in root.css(sel):
                try:
                    key = id(el._root)
                except Exception:
                    key = None
                if key is not None:
                    if key in seen:
                        continue
                    seen.add(key)
                found.append(el)
        except Exception as exc:
            logger.debug("Selector error %r: %s", sel, exc)
    return found


def _first(root, selectors_):
    for el in _all(root, selectors_):
        return el
    return None


def _text(el) -> Optional[str]:
    if el is None:
        return None
    try:
        raw = el.text
    except Exception:
        raw = None
    if not raw:
        try:
            raw = el.get_all_text()
        except Exception:
            raw = None
    if raw is None:
        return None
    value = str(raw).strip()
    return value or None


def _attr(el, name: str) -> Optional[str]:
    if el is None:
        return None
    try:
        value = el.attrib.get(name)
    except Exception:
        return None
    if not value:
        return None
    value = str(value).strip()
    return value or None


def _abs_url(url: Optional[str]) -> Optional[str]:
    if not url:
        return None
    return urljoin(get_settings().target_base_url, url)


def _slug_from_url(url: Optional[str]) -> str:
    if not url:
        return ""
    path = urlparse(url).path or ""
    parts = [p for p in path.strip("/").split("/") if p]
    return parts[-1] if parts else ""


def _img_src(img) -> Optional[str]:
    return (
        _attr(img, "data-src")
        or _attr(img, "data-lazy-src")
        or _attr(img, "src")
    )


def _normalize_status(status: Optional[str]) -> Optional[str]:
    if not status:
        return None
    s = status.strip()
    low = s.lower()
    if low in ("end", "completed", "tamat", "selesai"):
        return "Completed"
    if low in ("ongoing", "on going", "berjalan"):
        return "Ongoing"
    return s


# ════════════════════════════════════════════════════════════════════════
# Parsing helpers
# ════════════════════════════════════════════════════════════════════════

_CHAPTER_URL_RE = re.compile(r"-chapter-\d", re.IGNORECASE)


def _parse_list_item(item) -> Dict[str, Any]:
    """Parse satu item daftar (beranda .ls4 / pencarian .bge) menjadi dict.

    Heuristik: tautan yang href-nya mengandung "-chapter-N" dianggap tautan
    chapter (yang TERAKHIR dipakai: di pencarian komiku urutannya Awal lalu
    Terbaru), sisanya tautan halaman manga.
    """
    sel = selectors.LIST
    series_a, chapter_a = None, None
    for a in _all(item, sel["link"]):
        href = _attr(a, "href") or ""
        if _CHAPTER_URL_RE.search(href):
            chapter_a = a  # last wins (Terbaru)
        else:
            series_a = series_a or a

    title = (
        _text(_first(item, sel["title"]))
        or _attr(series_a, "title")
        or _attr(_first(item, sel["thumbnail"]), "alt")
        or _attr(chapter_a, "title")
    )

    thumbnail = _abs_url(_img_src(_first(item, sel["thumbnail"])))

    series_url = _attr(series_a, "href") or ""
    # komiku: link manga ASLI selalu /manga/{slug}/ — buang promo/lain (mis. "plus")
    if series_url and ("/manga/" not in series_url or _CHAPTER_URL_RE.search(series_url)):
        series_url = ""

    chapter_url = _attr(chapter_a, "href")
    chapter_title = _text(chapter_a)
    # komiku .new1 a berisi <span>Awal:/Terbaru:</span><span>Chapter N</span>
    # -> ambil teks span terakhir agar tidak ikut label "Awal/Terbaru"
    spans = _all(chapter_a, "span")
    if spans:
        chapter_title = _text(spans[-1]) or chapter_title
    if not chapter_title:
        chapter_title = _text(_first(item, sel["latest_chapter_text"]))
    if not chapter_title and chapter_url:
        chapter_title = _slug_from_url(chapter_url)

    return {
        "title": (title or "").strip(),
        "slug": _slug_from_url(series_url) if series_url else "",
        "url": _abs_url(series_url) or "",
        "thumbnail": thumbnail,
        "latest_chapter_title": chapter_title,
        "latest_chapter_url": _abs_url(chapter_url) if chapter_url else None,
        "rating": None,
        "type": _list_type(item),
    }


def _list_type(item) -> Optional[str]:
    """Genre/tipe dari beranda (.ls4s "Fantasi · 55.6jt views" -> "Fantasi")."""
    el = _first(item, selectors.LIST["type_label"])
    if el is None:
        return None
    text = _text(el)
    if text:
        return text.split("·")[0].strip() or None
    return None


def _parse_meta(page) -> Dict[str, str]:
    """Parse tabel info komiku: <tr><td>Label:</td><td>nilai</td> di table.inftable."""
    sel = selectors.DETAIL
    meta: Dict[str, str] = {}
    for tr in _all(page, sel["meta_items"]):
        label = _text(_first(tr, sel["meta_label"]))
        if not label:
            continue
        label = label.rstrip(":").strip()
        value = _text(_first(tr, sel["meta_pill"]))
        if value:
            meta[label] = value
    return meta


# ════════════════════════════════════════════════════════════════════════
# Domain functions (dipanggil dari route API)
# ════════════════════════════════════════════════════════════════════════


def search(query: str) -> List[SearchResultItem]:
    """Endpoint /api/search — hasil pencarian komiku.

    Hasil dimuat lewat JS/hTMX, jadi wajib browser (StealthyFetcher).
    """
    settings = get_settings()
    url = selectors.SEARCH_URL.format(
        base=settings.target_base_url, query=quote(query.strip())
    )
    page = _fetch_with_retry(url, use_browser=True)

    results: List[SearchResultItem] = []
    seen = set()
    for parsed in (_parse_list_item(it) for it in _all(page, selectors.LIST_CONTAINERS)):
        if not parsed["title"] or not parsed["slug"]:
            continue
        if parsed["slug"] in seen:
            continue
        seen.add(parsed["slug"])
        results.append(
            SearchResultItem(
                title=parsed["title"],
                slug=parsed["slug"],
                url=parsed["url"],
                thumbnail=parsed["thumbnail"],
            )
        )
    if not results:
        logger.warning("search('%s') kosong — cek selectors.LIST", query)
    return results


def get_comic(slug: str) -> ComicDetail:
    """Endpoint /api/comic/{slug} — detail manga + daftar chapter."""
    settings = get_settings()
    slug = slug.strip().strip("/")
    url = selectors.DETAIL_URL.format(base=settings.target_base_url, slug=slug)
    page = _fetch_with_retry(url)

    title = _text(_first(page, selectors.DETAIL["title"])) or slug
    if title.startswith("Komik "):
        title = title[6:]

    thumbnail = _abs_url(_img_src(_first(page, selectors.DETAIL["thumbnail"])))
    synopsis = _text(_first(page, selectors.DETAIL["synopsis"]))
    genres = [g for g in (_attr(m, "content") for m in _all(page, selectors.DETAIL["genres"])) if g]
    type_ = _attr(_first(page, selectors.DETAIL["type_meta"]), "content")
    status = _normalize_status(_attr(_first(page, selectors.DETAIL["status"]), "content"))

    released_raw = _attr(_first(page, selectors.DETAIL["released_meta"]), "content")
    released = released_raw[:4] if released_raw else None

    meta = _parse_meta(page)

    alt_raw = meta.get("Judul Alternatif")
    alternative_titles = [a.strip() for a in (alt_raw.split(",") if alt_raw else []) if a.strip()]

    chapters: List[Chapter] = []
    for tr in _all(page, selectors.DETAIL["chapters_list"]):
        href = _attr(_first(tr, selectors.DETAIL["chapter_link"]), "href")
        if not href:
            continue
        c_title = _text(_first(tr, selectors.DETAIL["chapter_title"])) or _slug_from_url(href)
        c_date = _text(_first(tr, selectors.DETAIL["chapter_date"]))
        chapters.append(
            Chapter(title=c_title, slug=_slug_from_url(href), url=_abs_url(href) or "", date=c_date)
        )

    return ComicDetail(
        title=title,
        slug=slug,
        url=_abs_url(url) or "",
        thumbnail=thumbnail,
        synopsis=synopsis,
        genres=genres,
        type=type_ or meta.get("Tipe"),
        status=status,
        rating=meta.get("Rating"),
        alternative_titles=alternative_titles,
        released=released,
        author=meta.get("Author"),
        artist=meta.get("Ilustrator") or meta.get("Artist"),
        chapters=chapters,
        total_chapters=len(chapters),
    )


def get_chapter(slug: str) -> ChapterResponse:
    """Endpoint /api/chapter/{slug} — semua URL gambar halaman komik."""
    settings = get_settings()
    slug = slug.strip().strip("/")
    url = selectors.CHAPTER_URL.format(base=settings.target_base_url, slug=slug)
    page = _fetch_with_retry(url)

    title = _text(_first(page, selectors.CHAPTER["title"]))

    images: List[str] = []
    container = _first(page, selectors.CHAPTER["container"])
    source = container if container is not None else page
    for img in _all(source, selectors.CHAPTER["image"]):
        src = _img_src(img)
        if not src or src.lower().startswith("data:"):
            continue
        abs_src = _abs_url(src)
        if abs_src and abs_src not in images:
            images.append(abs_src)

    prev_url = _abs_url(_attr(_first(page, selectors.CHAPTER["prev"]), "href"))
    next_url = _abs_url(_attr(_first(page, selectors.CHAPTER["next"]), "href"))

    return ChapterResponse(
        title=title,
        slug=slug,
        url=_abs_url(url) or "",
        images=images,
        prev_chapter_url=prev_url,
        next_chapter_url=next_url,
    )


def get_latest(type_: Optional[str] = None, page: int = 1) -> List[LatestItem]:
    """Endpoint /api/latest — daftar teratas dari beranda komiku.

    Komiku tidak punya pagination untuk daftar ini; halaman > 1 mengembalikan
    kosong (frontend otomatis menyembunyikan tombol "Muat Lebih").
    """
    settings = get_settings()
    if page and page > 1:
        return []

    url = selectors.LATEST_URL.format(base=settings.target_base_url)
    page_obj = _fetch_with_retry(url)

    items: List[LatestItem] = []
    seen = set()
    for parsed in (_parse_list_item(it) for it in _all(page_obj, selectors.LIST_CONTAINERS)):
        if not parsed["title"] or not parsed["slug"]:
            continue
        if parsed["slug"] in seen:
            continue
        seen.add(parsed["slug"])
        latest_chapter = None
        if parsed["latest_chapter_url"] or parsed["latest_chapter_title"]:
            latest_chapter = Chapter(
                title=parsed["latest_chapter_title"] or "",
                slug=_slug_from_url(parsed["latest_chapter_url"]),
                url=parsed["latest_chapter_url"] or "",
                date=None,
            )
        items.append(
            LatestItem(
                title=parsed["title"],
                slug=parsed["slug"],
                url=parsed["url"],
                thumbnail=parsed["thumbnail"],
                type=parsed["type"],
                latest_chapter=latest_chapter,
            )
        )
    return items




