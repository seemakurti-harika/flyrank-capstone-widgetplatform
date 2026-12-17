"""Side effects (email / webhook). These run in background jobs; they may raise and be retried."""
from __future__ import annotations

import ipaddress
import logging
import smtplib
import socket
from email.message import EmailMessage
from urllib.parse import urlparse

import httpx

from app.config import Settings
from app.data.repo import Repo
from app.faults import Faults

log = logging.getLogger("notifier")


class Notifier:
    def __init__(self, repo: Repo, settings: Settings, faults: Faults):
        self.repo, self.s, self.faults = repo, settings, faults

    def _load(self, payload: dict):
        sub = self.repo.submission_by_id(payload["submission_id"])
        w = self.repo.get_widget_public(sub["widget_id"]) if sub else None
        return sub, w

    def send_email(self, payload: dict) -> None:
        sub, w = self._load(payload)
        if not sub or not w or not w.get("notify_email"):
            return  # widget/submission deleted meanwhile: nothing to do
        if self.faults.is_down("notifier_down"):
            raise RuntimeError("simulated email outage")
        lines = "\n".join(f"{k}: {v}" for k, v in sub["data"].items())
        subject = f"New submission on '{w['title']}'"
        if self.s.smtp_host:
            msg = EmailMessage()
            msg["From"], msg["To"], msg["Subject"] = self.s.mail_from, w["notify_email"], subject
            msg.set_content(lines or "(no fields)")
            with smtplib.SMTP(self.s.smtp_host, self.s.smtp_port, timeout=5) as smtp:
                smtp.send_message(msg)
        else:
            log.info("EMAIL (console) to=%s subject=%r body=%r", w["notify_email"], subject, lines)

    def send_webhook(self, payload: dict) -> None:
        sub, w = self._load(payload)
        if not sub or not w or not w.get("webhook_url"):
            return
        if self.faults.is_down("notifier_down"):
            raise RuntimeError("simulated webhook outage")
        self._assert_public(w["webhook_url"])
        body = {"event": "submission.created", "submission_id": sub["id"], "widget_id": w["id"],
                "data": sub["data"], "created_at": sub["created_at"]}
        r = httpx.post(w["webhook_url"], json=body, timeout=5, follow_redirects=False)
        r.raise_for_status()

    def _assert_public(self, url: str) -> None:
        """SSRF guard: refuse webhooks that resolve to private/loopback addresses (unless explicitly allowed)."""
        if self.s.allow_private_webhooks:
            return
        host = urlparse(url).hostname or ""
        for info in socket.getaddrinfo(host, None):
            if not ipaddress.ip_address(info[4][0]).is_global:
                raise RuntimeError("webhook host resolves to a non-public address")
