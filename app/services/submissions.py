"""The hardened submission path (after HTTP parsing/IP rate limit):
widget lookup -> origin allow-list -> per-widget rate limit -> honeypot -> field validation
-> idempotency -> geo enrichment (fallback chain) -> store -> enqueue side-effect jobs."""
from __future__ import annotations

import logging
import uuid

from sqlalchemy.exc import IntegrityError

from app.config import Settings
from app.data.repo import Repo
from app.db import utcnow
from app.errors import ApiError
from app.providers.geo import GeoChain
from app.ratelimit import TokenBucketLimiter
from app.services.schemas import SubmissionIn
from app.services.validation import validate_data

log = logging.getLogger("submissions")


class SubmissionService:
    def __init__(self, repo: Repo, geo: GeoChain, widget_limiter: TokenBucketLimiter, settings: Settings):
        self.repo, self.geo, self.widget_limiter, self.s = repo, geo, widget_limiter, settings

    def handle(self, body: SubmissionIn, ip: str, origin: str | None, idem_key: str | None) -> tuple[dict, bool]:
        """Returns (response_body, created). created=False means an idempotent replay."""
        widget = self.repo.get_widget_public(body.widget_id)
        if not widget:
            raise ApiError(404, "not_found", "Widget not found")

        allowed = widget["allowed_origins"]
        if allowed and origin and origin not in allowed:
            raise ApiError(403, "origin_not_allowed", "This origin is not allowed to submit to this widget")

        ok, retry = self.widget_limiter.check(widget["id"])
        if not ok:
            raise ApiError(429, "rate_limited", "This widget is receiving too many submissions", headers={"Retry-After": str(retry)})

        if body.hp_website:  # honeypot: humans never fill it. Look like success, store nothing, say nothing.
            log.info("honeypot tripped for widget %s", widget["id"])
            return {"id": uuid.uuid4().hex, "status": "received"}, True

        cleaned = validate_data(widget["fields"], body.data)

        if idem_key:
            prior = self.repo.submission_by_idem(widget["id"], idem_key)
            if prior:
                return {"id": prior["id"], "status": "received", "replayed": True}, False

        geo, provider = self.geo.lookup(ip)  # never raises
        sub_id = uuid.uuid4().hex
        row = {"id": sub_id, "widget_id": widget["id"], "tenant_id": widget["tenant_id"], "data": cleaned, "ip": ip[:64],
               "country": (geo or {}).get("country"), "country_code": (geo or {}).get("country_code"),
               "city": (geo or {}).get("city"), "geo_provider": provider, "page_url": body.page_url,
               "idempotency_key": idem_key, "created_at": utcnow()}
        try:
            self.repo.insert_submission(row)
        except IntegrityError:  # two concurrent retries with the same key: the loser replays the winner
            prior = idem_key and self.repo.submission_by_idem(widget["id"], idem_key)
            if prior:
                return {"id": prior["id"], "status": "received", "replayed": True}, False
            raise

        self._enqueue_side_effects(widget, sub_id)  # after commit; failures here never affect the response
        return {"id": sub_id, "status": "received"}, True

    def _enqueue_side_effects(self, widget: dict, sub_id: str) -> None:
        try:
            now = utcnow()
            if widget.get("notify_email"):
                self.repo.enqueue_job(uuid.uuid4().hex, "send_email", {"submission_id": sub_id}, self.s.job_max_attempts, now)
            if widget.get("webhook_url"):
                self.repo.enqueue_job(uuid.uuid4().hex, "send_webhook", {"submission_id": sub_id}, self.s.job_max_attempts, now)
        except Exception:
            log.exception("could not enqueue side-effect jobs for submission %s (submission itself is stored)", sub_id)
