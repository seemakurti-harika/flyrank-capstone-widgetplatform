"""IP -> geolocation with a fallback chain: provider A, then provider B, then give up (never raise)."""
from __future__ import annotations

import ipaddress
import logging
import threading
import time

import httpx

from app.faults import Faults

log = logging.getLogger("geo")


class GeoError(Exception):
    pass


class IpApiProvider:  # provider A: free, no key
    name = "ip-api.com"

    def lookup(self, ip: str, timeout: float) -> dict:
        r = httpx.get(f"http://ip-api.com/json/{ip}", params={"fields": "status,message,country,countryCode,city"}, timeout=timeout)
        r.raise_for_status()
        j = r.json()
        if j.get("status") != "success":
            raise GeoError(j.get("message", "lookup failed"))
        return {"country": j.get("country"), "country_code": j.get("countryCode"), "city": j.get("city")}


class IpapiCoProvider:  # provider B: free tier, no key
    name = "ipapi.co"

    def lookup(self, ip: str, timeout: float) -> dict:
        r = httpx.get(f"https://ipapi.co/{ip}/json/", timeout=timeout, headers={"User-Agent": "flyrank-widget-capstone/1.0"})
        r.raise_for_status()
        j = r.json()
        if j.get("error"):
            raise GeoError(str(j.get("reason", "lookup failed")))
        return {"country": j.get("country_name"), "country_code": j.get("country_code"), "city": j.get("city")}


class MockProvider:
    """Deterministic stand-in: answers instantly with a fixed location that identifies which provider answered."""

    def __init__(self, name: str, country: str, code: str, city: str):
        self.name, self._r = name, {"country": country, "country_code": code, "city": city}

    def lookup(self, ip: str, timeout: float) -> dict:
        return dict(self._r)


def build_providers(mode: str) -> list[tuple[str, object]]:
    """Slots are (fault_key, provider). Order = priority."""
    if mode == "real":
        return [("geo_a_down", IpApiProvider()), ("geo_b_down", IpapiCoProvider())]
    return [("geo_a_down", MockProvider("mock-a", "United States", "US", "Mountain View")),
            ("geo_b_down", MockProvider("mock-b", "Germany", "DE", "Berlin"))]


class GeoChain:
    def __init__(self, slots: list[tuple[str, object]], faults: Faults, timeout: float, mode: str,
                 cache_ttl: float = 3600, cache_max: int = 2000):
        self.slots, self.faults, self.timeout, self.mode = slots, faults, timeout, mode
        self._cache: dict[str, tuple[float, dict, str]] = {}
        self._ttl, self._max, self._lock = cache_ttl, cache_max, threading.Lock()

    def lookup(self, ip: str | None) -> tuple[dict | None, str | None]:
        """Returns (geo, provider_name). (None, None) when every provider failed. Never raises."""
        try:
            if not ip:
                return None, None
            if self.mode == "real":  # private/loopback addresses have no public geo
                try:
                    a = ipaddress.ip_address(ip)
                except ValueError:
                    return None, None
                if not a.is_global:
                    return None, None
            hit = self._cache_get(ip) if self.mode == "real" else None  # no cache in mock mode: faults must take effect at once
            if hit:
                return hit
            for fault_key, provider in self.slots:
                try:
                    if self.faults.is_down(fault_key):
                        raise GeoError("provider disabled (fault injection)")
                    geo = provider.lookup(ip, self.timeout)  # type: ignore[attr-defined]
                    if self.mode == "real":
                        self._cache_put(ip, geo, provider.name)  # type: ignore[attr-defined]
                    return geo, provider.name  # type: ignore[attr-defined]
                except Exception as e:  # any provider failure -> try the next one
                    log.warning("geo provider %s failed: %s", getattr(provider, "name", "?"), e)
            log.warning("all geo providers failed; storing submission without geo")
            return None, None
        except Exception:  # absolute safety net: enrichment can never fail the submission
            log.exception("geo chain crashed")
            return None, None

    def _cache_get(self, ip: str):
        with self._lock:
            v = self._cache.get(ip)
            if v and v[0] > time.monotonic():
                return v[1], v[2]
            self._cache.pop(ip, None)
        return None

    def _cache_put(self, ip: str, geo: dict, name: str) -> None:
        with self._lock:
            if len(self._cache) >= self._max:
                self._cache.pop(next(iter(self._cache)))
            self._cache[ip] = (time.monotonic() + self._ttl, geo, name)
