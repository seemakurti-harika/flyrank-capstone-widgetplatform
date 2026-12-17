"""App factory. Layers: http (routes/middleware) -> services (rules) -> data (SQL) | providers | jobs."""
from __future__ import annotations

import hashlib
import logging
import re
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI

from app.config import Settings
from app.data.repo import Repo
from app.db import make_engine, migrate
from app.errors import install_handlers
from app.faults import Faults
from app.http.deps import Ctx
from app.http.middleware import PublicSurfaceMiddleware
from app.http import routes_admin, routes_public
from app.jobs.worker import Worker
from app.providers.geo import GeoChain, build_providers
from app.ratelimit import TokenBucketLimiter
from app.services.accounts import AccountService
from app.services.notifier import Notifier
from app.services.submissions import SubmissionService
from app.services.widgets import WidgetService

ROOT = Path(__file__).resolve().parent.parent
BUNDLE_RE = re.compile(r"^widget\.v(\d+)\.js$")


def load_bundles(directory: Path) -> tuple[int, dict]:
    files, latest = {}, 0
    for p in directory.glob("widget.v*.js"):
        m = BUNDLE_RE.match(p.name)
        if m:
            data = p.read_bytes()
            files[p.name] = (data, '"' + hashlib.sha1(data).hexdigest()[:16] + '"')
            latest = max(latest, int(m.group(1)))
    if not latest:
        raise RuntimeError("no public/widget.vN.js bundle found")
    return latest, files


def create_app(settings: Settings | None = None) -> FastAPI:
    s = settings or Settings.from_env()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    engine = make_engine(s.database_url)
    migrate(engine, ROOT / "migrations")
    repo = Repo(engine)
    faults = Faults(geo_a_down=s.geo_a_down, geo_b_down=s.geo_b_down, notifier_down=s.notifier_down)
    geo = GeoChain(build_providers(s.geo_mode), faults, s.geo_timeout, s.geo_mode)
    widget_limiter = TokenBucketLimiter(s.widget_rate_capacity, s.widget_rate_refill_per_sec)
    notifier = Notifier(repo, s, faults)
    worker = Worker(repo, {"send_email": notifier.send_email, "send_webhook": notifier.send_webhook}, s.job_backoff_base)
    version, files = load_bundles(ROOT / "public")

    ctx = Ctx(settings=s, repo=repo, faults=faults, accounts=AccountService(repo), widgets=WidgetService(repo, s),
              submissions=SubmissionService(repo, geo, widget_limiter, s), worker=worker,
              ip_limiter=TokenBucketLimiter(s.ip_rate_capacity, s.ip_rate_refill_per_sec),
              read_limiter=TokenBucketLimiter(s.read_rate_capacity, s.read_rate_refill_per_sec),
              auth_limiter=TokenBucketLimiter(s.auth_rate_capacity, s.auth_rate_refill_per_sec),
              bundle_version=version, static_files=files)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        if s.run_worker:
            worker.start()
        yield
        worker.stop()
        engine.dispose()

    app = FastAPI(title="Embeddable Widget & Lead-Capture Platform", version="1.0.0", lifespan=lifespan)
    app.state.ctx = ctx
    app.add_middleware(PublicSurfaceMiddleware, public_max_body=s.max_body_bytes, admin_max_body=s.admin_max_body_bytes)
    install_handlers(app)
    app.include_router(routes_admin.router)
    app.include_router(routes_public.router)
    return app
