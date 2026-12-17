"""In-memory token-bucket limiter (single process). Swap for Redis to scale horizontally."""
from __future__ import annotations

import math
import threading
import time
from collections import OrderedDict


class TokenBucketLimiter:
    def __init__(self, capacity: float, refill_per_sec: float, max_keys: int = 50_000, clock=time.monotonic):
        self.capacity, self.refill, self.max_keys, self.clock = float(capacity), float(refill_per_sec), max_keys, clock
        self._b: "OrderedDict[str, tuple[float, float]]" = OrderedDict()
        self._lock = threading.Lock()

    def check(self, key: str) -> tuple[bool, int]:
        """Returns (allowed, retry_after_seconds)."""
        now = self.clock()
        with self._lock:
            tokens, last = self._b.get(key, (self.capacity, now))
            tokens = min(self.capacity, tokens + (now - last) * self.refill)
            if tokens >= 1:
                self._b[key] = (tokens - 1, now)
                self._b.move_to_end(key)
                allowed, retry = True, 0
            else:
                self._b[key] = (tokens, now)
                self._b.move_to_end(key)
                allowed, retry = False, max(1, math.ceil((1 - tokens) / self.refill)) if self.refill > 0 else 60
            while len(self._b) > self.max_keys:  # bound memory: drop least-recently-seen keys
                self._b.popitem(last=False)
            return allowed, retry
