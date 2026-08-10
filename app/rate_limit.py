"""Rate limiter sederhana (sliding window) berbasis memori, keyed per IP.

Bukan pengganti rate limiter produksi (mis. Redis-based distributed limiter),
tapi cukup untuk menjaga API sendiri supaya tidak membebani situs target.
"""

import threading
import time
from collections import defaultdict
from typing import Dict, List, Optional, Tuple


class RateLimiter:
    def __init__(self, max_requests: int, window_seconds: int):
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: Dict[str, List[float]] = defaultdict(list)
        self._lock = threading.Lock()

    def check(self, key: str) -> Tuple[bool, int]:
        """Catat satu request untuk `key`.

        Returns:
            (diizinkan: bool, retry_after_detik: int)
        """
        now = time.time()
        cutoff = now - self.window_seconds
        with self._lock:
            hits = [t for t in self._hits.get(key, []) if t > cutoff]
            if len(hits) >= self.max_requests:
                retry_after = max(1, int(self.window_seconds - (now - hits[0])) + 1)
                self._hits[key] = hits
                return False, retry_after
            hits.append(now)
            self._hits[key] = hits
            return True, 0

    def clear(self, key: Optional[str] = None) -> None:
        with self._lock:
            if key is None:
                self._hits.clear()
            else:
                self._hits.pop(key, None)
