"""Konfigurasi aplikasi dari environment variables (file .env)."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # ── Target ────────────────────────────────────────────────────────────
    target_base_url: str = "https://komiku.org"

    # ── Caching ───────────────────────────────────────────────────────────
    cache_ttl_seconds: int = 1800          # TTL default (endpoint latest)
    cache_ttl_comic_seconds: int = 86400        # 24 jam
    cache_ttl_chapter_seconds: int = 86400      # 24 jam
    cache_ttl_search_seconds: int = 21600       # 6 jam
    cache_stale_grace_seconds: int = 900        # 15 menit
    cache_backend: str = "auto"            # auto | redis | file | memory
    redis_url: str = "redis://localhost:6379/0"
    cache_dir: str = ".cache"

    # ── Server ────────────────────────────────────────────────────────────
    api_host: str = "0.0.0.0"
    api_port: int = 8000

    # ── Rate limiting (per IP) ────────────────────────────────────────────
    rate_limit_max_requests: int = 30
    rate_limit_window_seconds: int = 60

    # ── Scraping ──────────────────────────────────────────────────────────
    scrape_max_retries: int = 2
    scrape_timeout_ms: int = 45000
    scrape_headless: bool = True
    scrape_solve_cloudflare: bool = True

    # ── Logging ───────────────────────────────────────────────────────────
    log_level: str = "INFO"

    # ── Database (SQL) — sumber kebenaran data ───────────────────────────
    database_url: str = "sqlite:///data/komiku.db"
    db_refresh_detail_seconds: int = 86400       # 24 jam
    db_refresh_latest_seconds: int = 600         # 10 menit

    # ── Worker (scraper terjadwal) ───────────────────────────────────────
    worker_latest_pages: int = 1
    worker_detail_batch: int = 10
    worker_interval_seconds: int = 600           # 10 menit


@lru_cache
def get_settings() -> Settings:
    return Settings()
