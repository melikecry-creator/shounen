"""Lapisan caching untuk semua endpoint.

Mendukung **stale-while-revalidate (SWR)**:
- `get()`       -> nilai hanya jika masih segar (masih dalam TTL).
- `get_stale()` -> nilai meskipun sudah kedaluwarsa — dipakai route untuk
  langsung mengirim data lama (instan) sambil scrape ulang di background.

Format nilai tersimpan (JSON string):
    {"expires_at": <timestamp>, "value": <payload>}

Backend dipilih lewat env CACHE_BACKEND:
  auto   -> coba Redis dulu; fallback ke file cache
  redis  -> wajib Redis
  file   -> cache file JSON di CACHE_DIR
  memory -> cache in-memory (hilang saat restart)
"""

import hashlib
import json
import logging
import threading
import time
from pathlib import Path

logger = logging.getLogger(__name__)


def make_key(*parts) -> str:
    """Buat cache key yang stabil dari kombinasi endpoint + parameter."""
    raw = "|".join(str(p).strip().lower() for p in parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


# ─────────────────────────────── Backends ───────────────────────────────
# Backend bersifat "storage polos": menyimpan & mengambil JSON string.
# Logika TTL/kedaluwarsa sepenuhnya ditangani oleh kelas Cache (facade).


class MemoryCache:
    def __init__(self):
        self._store = {}
        self._lock = threading.Lock()

    def ping(self) -> bool:
        return True

    def get(self, key: str):
        with self._lock:
            return self._store.get(key)

    def set(self, key: str, value: str, ex: int | None = None) -> None:
        with self._lock:
            self._store[key] = value

    def clear(self, key=None) -> None:
        with self._lock:
            if key is None:
                self._store.clear()
            else:
                self._store.pop(key, None)


class FileCache:
    def __init__(self, directory: str = ".cache"):
        self._dir = Path(directory)
        self._dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def ping(self) -> bool:
        return True

    def _path(self, key: str) -> Path:
        return self._dir / f"{key}.json"

    def get(self, key: str):
        try:
            with self._lock, open(self._path(key), "r", encoding="utf-8") as fh:
                return fh.read()
        except FileNotFoundError:
            return None
        except Exception as exc:
            logger.debug("File cache read error: %s", exc)
            return None

    def set(self, key: str, value: str, ex: int | None = None) -> None:
        try:
            with self._lock, open(self._path(key), "w", encoding="utf-8") as fh:
                fh.write(value)
        except Exception as exc:
            logger.warning("File cache write error: %s", exc)

    def clear(self, key=None) -> None:
        if key is None:
            for p in self._dir.glob("*.json"):
                try:
                    p.unlink()
                except OSError:
                    pass
        else:
            try:
                self._path(key).unlink()
            except OSError:
                pass


class RedisCache:
    def __init__(self, url: str):
        import redis  # lazy import agar redis tetap opsional

        self._client = redis.Redis.from_url(url, decode_responses=True)

    def ping(self) -> bool:
        try:
            return bool(self._client.ping())
        except Exception:
            return False

    def get(self, key: str):
        try:
            return self._client.get(key)
        except Exception as exc:
            logger.warning("Redis get error: %s", exc)
            return None

    def set(self, key: str, value: str, ex: int | None = None) -> None:
        try:
            self._client.set(key, value, ex=ex)
        except Exception as exc:
            logger.warning("Redis set error: %s", exc)


# ─────────────────────────────── Facade ───────────────────────────────


class Cache:
    def __init__(self, settings):
        self.ttl = settings.cache_ttl_seconds
        self.stale_grace = settings.cache_stale_grace_seconds
        self.backend_name: str = ""
        self._backend = self._init_backend(settings)

    def _init_backend(self, settings):
        backend = settings.cache_backend.lower().strip()

        if backend == "memory":
            self.backend_name = "memory"
            return MemoryCache()

        if backend == "file":
            self.backend_name = "file"
            return FileCache(settings.cache_dir)

        if backend == "redis":
            bc = RedisCache(settings.redis_url)
            if bc.ping():
                self.backend_name = "redis"
                return bc
            raise RuntimeError(
                f"Redis tidak dapat dijangkau di {settings.redis_url} "
                f"(CACHE_BACKEND=redis). Perbaiki REDIS_URL atau ganti "
                f"CACHE_BACKEND=auto/file."
            )

        # auto: coba Redis, fallback ke file cache
        try:
            bc = RedisCache(settings.redis_url)
            if bc.ping():
                self.backend_name = "redis"
                logger.info("Redis tersedia - memakai Redis cache.")
                return bc
            logger.warning("Redis tidak tersedia di %s - fallback ke file cache.", settings.redis_url)
        except Exception as exc:
            logger.warning("Redis tidak tersedia (%s) - fallback ke file cache.", exc)

        self.backend_name = "file"
        return FileCache(settings.cache_dir)

    # ── Public API ──

    def set(self, key: str, value, ttl=None) -> None:
        """Simpan nilai cache (payload JSON-serializable).

        `expires_at` disimpan di dalam nilai; Redis memakai `ex = ttl + grace`
        supaya key masih bisa dibaca (stale) selama periode SWR.
        """
        ttl = ttl or self.ttl
        entry = {"expires_at": time.time() + ttl, "value": value}
        payload = json.dumps(entry, ensure_ascii=False, default=str)
        try:
            self._backend.set(key, payload, ex=ttl + self.stale_grace)
        except Exception as exc:
            logger.warning("Cache set error: %s", exc)

    def get(self, key: str):
        """Nilai cache hanya jika masih segar; None jika kedaluwarsa/miss."""
        entry = self._read(key)
        if entry is None:
            return None
        if entry.get("expires_at", 0) > time.time():
            return entry.get("value")
        return None

    def get_stale(self, key: str):
        """Nilai cache meskipun sudah kedaluwarsa (untuk SWR), None jika miss."""
        entry = self._read(key)
        if entry is None:
            return None
        return entry.get("value")

    def _read(self, key: str):
        try:
            raw = self._backend.get(key)
        except Exception:
            return None
        if raw is None:
            return None
        if isinstance(raw, str):
            try:
                return json.loads(raw)
            except Exception:
                return None
        return raw

    def clear(self, key=None) -> None:
        """Hapus satu key, atau seluruh cache JSON (bukan folder gambar)."""
        if hasattr(self._backend, "clear"):
            self._backend.clear(key)

