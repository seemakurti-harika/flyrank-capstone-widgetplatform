from __future__ import annotations

import uuid

from sqlalchemy.exc import IntegrityError

from app.data.repo import Repo
from app.db import utcnow
from app.errors import ApiError
from app.security import DUMMY_HASH, hash_api_key, hash_password, new_api_key, verify_password


class AccountService:
    def __init__(self, repo: Repo):
        self.repo = repo

    def register(self, email: str, password: str) -> dict:
        key, tid = new_api_key(), uuid.uuid4().hex
        try:
            self.repo.create_tenant(tid, email, hash_password(password), hash_api_key(key), utcnow())
        except IntegrityError:
            raise ApiError(409, "conflict", "An account with this email already exists")
        return {"tenant_id": tid, "email": email, "api_key": key}

    def login(self, email: str, password: str) -> dict:
        """Verifies credentials and rotates the API key (the old key stops working)."""
        t = self.repo.tenant_by_email(email)
        ok = verify_password(password, t["password_hash"] if t else DUMMY_HASH)  # same cost either way
        if not t or not ok:
            raise ApiError(401, "unauthorized", "Invalid email or password")
        key = new_api_key()
        self.repo.set_api_key(t["id"], hash_api_key(key))
        return {"tenant_id": t["id"], "email": email, "api_key": key}

    def authenticate(self, api_key: str | None) -> dict:
        if not api_key:
            raise ApiError(401, "unauthorized", "Missing API key", headers={"WWW-Authenticate": "Bearer"})
        t = self.repo.tenant_by_key_hash(hash_api_key(api_key))
        if not t:
            raise ApiError(401, "unauthorized", "Invalid API key", headers={"WWW-Authenticate": "Bearer"})
        return t
