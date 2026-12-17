"""Settings come from environment variables only (see .env.example)."""
from __future__ import annotations

import os
from dataclasses import dataclass


def _s(name: str, default: str) -> str:
    return os.getenv(name, default)


def _b(name: str, default: bool) -> bool:
    v = os.getenv(name)
    return default if v is None else v.strip().lower() in ("1", "true", "yes", "on")


def _i(name: str, default: int) -> int:
    return int(os.getenv(name, default))


def _f(name: str, default: float) -> float:
    return float(os.getenv(name, default))


@dataclass
class Settings:
    database_url: str = "sqlite:///./data/dev.db"
    public_base_url: str = "http://localhost:8000"
    admin_token: str = ""
    enable_fault_injection: bool = False
    geo_mode: str = "mock"  # "mock" | "real"
    geo_timeout: float = 2.0
    geo_a_down: bool = False
    geo_b_down: bool = False
    notifier_down: bool = False
    trust_proxy: bool = False
    max_body_bytes: int = 16384          # public submission endpoint
    admin_max_body_bytes: int = 65536    # authenticated admin API
    ip_rate_capacity: int = 10
    ip_rate_refill_per_sec: float = 5.0
    widget_rate_capacity: int = 100
    widget_rate_refill_per_sec: float = 20.0
    read_rate_capacity: int = 120
    read_rate_refill_per_sec: float = 30.0
    auth_rate_capacity: int = 5
    auth_rate_refill_per_sec: float = 0.2
    job_max_attempts: int = 5
    job_backoff_base: float = 2.0
    run_worker: bool = True
    smtp_host: str = ""
    smtp_port: int = 1025
    mail_from: str = "widgets@example.com"
    allow_private_webhooks: bool = False

    @classmethod
    def from_env(cls) -> "Settings":
        d = cls()
        return cls(
            database_url=_s("DATABASE_URL", d.database_url),
            public_base_url=_s("PUBLIC_BASE_URL", d.public_base_url).rstrip("/"),
            admin_token=_s("ADMIN_TOKEN", d.admin_token),
            enable_fault_injection=_b("ENABLE_FAULT_INJECTION", d.enable_fault_injection),
            geo_mode=_s("GEO_MODE", d.geo_mode),
            geo_timeout=_f("GEO_TIMEOUT_SECONDS", d.geo_timeout),
            geo_a_down=_b("GEO_A_DOWN", d.geo_a_down),
            geo_b_down=_b("GEO_B_DOWN", d.geo_b_down),
            notifier_down=_b("NOTIFIER_DOWN", d.notifier_down),
            trust_proxy=_b("TRUST_PROXY", d.trust_proxy),
            max_body_bytes=_i("MAX_BODY_BYTES", d.max_body_bytes),
            admin_max_body_bytes=_i("ADMIN_MAX_BODY_BYTES", d.admin_max_body_bytes),
            ip_rate_capacity=_i("IP_RATE_CAPACITY", d.ip_rate_capacity),
            ip_rate_refill_per_sec=_f("IP_RATE_REFILL_PER_SEC", d.ip_rate_refill_per_sec),
            widget_rate_capacity=_i("WIDGET_RATE_CAPACITY", d.widget_rate_capacity),
            widget_rate_refill_per_sec=_f("WIDGET_RATE_REFILL_PER_SEC", d.widget_rate_refill_per_sec),
            read_rate_capacity=_i("READ_RATE_CAPACITY", d.read_rate_capacity),
            read_rate_refill_per_sec=_f("READ_RATE_REFILL_PER_SEC", d.read_rate_refill_per_sec),
            auth_rate_capacity=_i("AUTH_RATE_CAPACITY", d.auth_rate_capacity),
            auth_rate_refill_per_sec=_f("AUTH_RATE_REFILL_PER_SEC", d.auth_rate_refill_per_sec),
            job_max_attempts=_i("JOB_MAX_ATTEMPTS", d.job_max_attempts),
            job_backoff_base=_f("JOB_BACKOFF_BASE", d.job_backoff_base),
            run_worker=_b("RUN_WORKER", d.run_worker),
            smtp_host=_s("SMTP_HOST", d.smtp_host),
            smtp_port=_i("SMTP_PORT", d.smtp_port),
            mail_from=_s("MAIL_FROM", d.mail_from),
            allow_private_webhooks=_b("ALLOW_PRIVATE_WEBHOOKS", d.allow_private_webhooks),
        )
