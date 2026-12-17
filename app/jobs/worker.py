"""Background job runner: DB-backed queue, exponential backoff retries, 'dead' status + ALERT log after max attempts."""
from __future__ import annotations

import logging
import threading
from typing import Callable

from app.data.repo import Repo
from app.db import utc_in, utcnow

log = logging.getLogger("jobs")


class Worker:
    def __init__(self, repo: Repo, handlers: dict[str, Callable[[dict], None]], backoff_base: float, poll: float = 0.5):
        self.repo, self.handlers, self.base, self.poll = repo, handlers, backoff_base, poll
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def run_once(self) -> int:
        """Process every currently-due job. Returns how many were attempted."""
        n = 0
        while True:
            job = self.repo.claim_job(utcnow())
            if not job:
                return n
            n += 1
            try:
                handler = self.handlers[job["kind"]]
                handler(job["payload"])
                self.repo.finish_job(job["id"], "done", utcnow())
            except Exception as e:
                err = f"{type(e).__name__}: {e}"[:500]
                if job["attempts"] >= job["max_attempts"]:
                    self.repo.finish_job(job["id"], "dead", utcnow(), error=err)
                    log.error("ALERT: job %s (%s) is dead after %d attempts: %s", job["id"], job["kind"], job["attempts"], err)
                else:
                    delay = self.base ** job["attempts"]
                    self.repo.finish_job(job["id"], "pending", utcnow(), error=err, run_at=utc_in(delay))
                    log.warning("job %s (%s) failed (attempt %d/%d), retry in %.1fs: %s",
                                job["id"], job["kind"], job["attempts"], job["max_attempts"], delay, err)

    def start(self) -> None:
        self.repo.requeue_running(utcnow())  # jobs interrupted by a crash get another go
        self._thread = threading.Thread(target=self._loop, name="job-worker", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                if self.run_once() == 0:
                    self._stop.wait(self.poll)
            except Exception:
                log.exception("worker loop error")
                self._stop.wait(self.poll)
