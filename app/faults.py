"""Runtime fault switches so geo providers / notifier can be 'taken down' deterministically for proofs."""
from __future__ import annotations

import threading

KEYS = ("geo_a_down", "geo_b_down", "notifier_down")


class Faults:
    def __init__(self, **initial: bool):
        self._lock = threading.Lock()
        self._f = {k: bool(initial.get(k, False)) for k in KEYS}

    def is_down(self, key: str) -> bool:
        with self._lock:
            return self._f.get(key, False)

    def set(self, **kw: bool) -> dict:
        with self._lock:
            for k, v in kw.items():
                if k in self._f and v is not None:
                    self._f[k] = bool(v)
            return dict(self._f)

    def snapshot(self) -> dict:
        with self._lock:
            return dict(self._f)
