"""Seed two demo tenants (for isolation demos) and a demo widget with a fixed id.
Demo credentials are public on purpose - this is local demo data only."""
from __future__ import annotations

from app.config import Settings
from app.data.repo import Repo
from app.db import make_engine, migrate, utcnow
from app.main import ROOT
from app.security import hash_api_key, hash_password
from app.services.schemas import WidgetIn
from app.services.widgets import WidgetService

DEMO = {
    "a": {"id": "tenant-a", "email": "demo-a@example.com", "key": "fw_demo_key_tenant_a"},
    "b": {"id": "tenant-b", "email": "demo-b@example.com", "key": "fw_demo_key_tenant_b"},
}


def main() -> None:
    s = Settings.from_env()
    engine = make_engine(s.database_url)
    migrate(engine, ROOT / "migrations")
    repo = Repo(engine)
    for t in DEMO.values():
        if repo.tenant_by_email(t["email"]):
            repo.set_api_key(repo.tenant_by_email(t["email"])["id"], hash_api_key(t["key"]))
        else:
            repo.create_tenant(t["id"], t["email"], hash_password("demo-password"), hash_api_key(t["key"]), utcnow())
    svc = WidgetService(repo, s)
    specs = {
        "demo-signup": ("tenant-a", WidgetIn(type="signup_form", title="Join the Acme Coffee newsletter",
                        description="Get a free espresso on your first visit.", button_text="Sign me up",
                        success_message="You're in! Check your inbox.",
                        fields=[{"name": "name", "label": "Name", "required": True},
                                {"name": "email", "label": "Email", "type": "email", "required": True}],
                        notify_email="owner@example.com")),
        "demo-contact": ("tenant-b", WidgetIn(type="contact_form", title="Contact Beta Bakery",
                         fields=[{"name": "email", "label": "Email", "type": "email", "required": True},
                                 {"name": "message", "label": "Message", "type": "textarea", "required": True, "max_length": 1000}])),
    }
    for wid, (tenant, body) in specs.items():
        if not repo.get_widget_public(wid):
            svc.create(tenant, body, widget_id=wid)
    print("Seeded.\n  Tenant A: demo-a@example.com / demo-password  API key: fw_demo_key_tenant_a  widget: demo-signup")
    print("  Tenant B: demo-b@example.com / demo-password  API key: fw_demo_key_tenant_b  widget: demo-contact")
    print("  Embed:    <script src=\"%s/widget.js?id=demo-signup\"></script>" % s.public_base_url)


if __name__ == "__main__":
    main()
